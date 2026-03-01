import os
import io
import re
import time
import threading
import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
from PIL import Image, ImageDraw
from telegram import Update, InputSticker, MessageEntity, InputFile
from telegram.error import Conflict
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.request import HTTPXRequest

BOT_TOKEN    = os.environ.get("BOT_TOKEN")
BOT_USERNAME = os.environ.get("BOT_USERNAME", "").lstrip("@")

# ── Health-check server ────────────────────────────────────────────────────────
class DummyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()
        self.wfile.write(b"Bot is alive!")
    def log_message(self, *a): return

def run_dummy_server():
    port = int(os.environ.get("PORT", 8000))
    HTTPServer(("0.0.0.0", port), DummyHandler).serve_forever()

# ── Image helpers (CPU-bound – run in thread) ──────────────────────────────────
def compute_grid(W, H, target=80, max_cols=10, max_total=120):
    """Return (cols, rows) that best preserve aspect ratio within Telegram limits."""
    cols = max_cols
    rows = max(1, round(cols * H / W))
    if cols * rows > max_total:
        rows = max_total // cols
    return cols, rows

def slice_image(img_bytes: bytearray):
    """
    Returns (blobs, cols, rows, orig_img_bytes).
    Each blob is a 100×100 WEBP BytesIO (no alpha channel → always static).
    """
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")  # RGB – no alpha
    W, H = img.size
    cols, rows = compute_grid(W, H)
    piece_w, piece_h = W // cols, H // rows
    total = cols * rows

    blobs = []
    for r in range(rows):
        for c in range(cols):
            left   = c * piece_w
            top    = r * piece_h
            right  = min((c + 1) * piece_w, W)
            bottom = min((r + 1) * piece_h, H)
            piece  = img.crop((left, top, right, bottom))

            # 100×100 canvas; white fill so there's no alpha / animation flag
            canvas = Image.new("RGB", (100, 100), (255, 255, 255))
            piece.thumbnail((100, 100), Image.Resampling.LANCZOS)
            canvas.paste(piece, ((100 - piece.width) // 2, (100 - piece.height) // 2))

            buf = io.BytesIO()
            canvas.save(buf, format="WEBP", lossless=True)  # lossless = clearly static
            buf.name = "sticker.webp"
            buf.seek(0)
            blobs.append(buf)

    print(f"[slice] {W}×{H} → {cols}×{rows} ({total} tiles)")
    return blobs, cols, rows

def make_preview(img_bytes: bytearray, cols: int, rows: int) -> io.BytesIO:
    """
    Reassemble the grid with subtle dividing lines and return a JPEG BytesIO.
    Sent as a photo so non-Premium users can still see the full reconstruction.
    """
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    W, H = img.size
    piece_w, piece_h = W // cols, H // rows

    preview = img.crop((0, 0, cols * piece_w, rows * piece_h)).copy()
    draw = ImageDraw.Draw(preview, "RGBA")
    line = (220, 220, 220, 160)
    for c in range(1, cols):
        draw.line([(c * piece_w, 0), (c * piece_w, rows * piece_h)], fill=line, width=1)
    for r in range(1, rows):
        draw.line([(0, r * piece_h), (cols * piece_w, r * piece_h)], fill=line, width=1)

    buf = io.BytesIO()
    preview.save(buf, format="JPEG", quality=92)
    buf.name = "preview.jpg"
    buf.seek(0)
    return buf

# ── Bot handlers ───────────────────────────────────────────────────────────────
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Send me a photo!\n"
        "I'll slice it into a custom emoji grid that reconstructs your image in chat."
    )

async def process_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("⏳ Slicing your image…")
    try:
        # 1 ── Download ────────────────────────────────────────────────────────
        photo     = update.message.photo[-1]
        file      = await context.bot.get_file(photo.file_id)
        img_bytes = await file.download_as_bytearray()

        # 2 ── Slice (thread) ──────────────────────────────────────────────────
        loop = asyncio.get_event_loop()
        sticker_blobs, cols, rows = await loop.run_in_executor(None, slice_image, img_bytes)
        total = cols * rows

        await msg.edit_text(f"⏳ Uploading {total} emoji tiles ({cols}×{rows})…")

        # 3 ── Build unique pack name ──────────────────────────────────────────
        ts        = int(update.message.date.timestamp())
        uid       = update.message.from_user.id
        pack_name = re.sub(r"[^a-zA-Z0-9_]", "_", f"g{ts}_{uid}_by_{BOT_USERNAME}")
        print(f"[pack] Creating '{pack_name}' with {total} stickers")

        # 4 ── Create pack (first batch ≤ 50, then add one-by-one) ─────────────
        BATCH = 50
        first = [InputSticker(sticker=b, emoji_list=["🖼"], format="static")
                 for b in sticker_blobs[:BATCH]]
        await context.bot.create_new_sticker_set(
            user_id=uid,
            name=pack_name,
            title=f"Photo Grid @{BOT_USERNAME}",
            stickers=first,
            sticker_type="custom_emoji",
        )
        for i, blob in enumerate(sticker_blobs[BATCH:], start=BATCH):
            await context.bot.add_sticker_to_set(
                user_id=uid,
                name=pack_name,
                sticker=InputSticker(sticker=blob, emoji_list=["🖼"], format="static"),
            )
            if (i + 1) % 10 == 0:
                print(f"[pack] Uploaded {i+1}/{total}")

        # 5 ── Wait for Telegram to assign custom_emoji_ids ───────────────────
        stickers_list = None
        for attempt in range(8):          # polls up to ~36s total (2+3+4+5+6+7+8+9)
            await asyncio.sleep(2 + attempt)
            ss = await context.bot.get_sticker_set(pack_name)
            stickers_list = ss.stickers
            ids = [s.custom_emoji_id for s in stickers_list]
            animated = [s.is_animated for s in stickers_list]
            print(f"[pack] attempt {attempt+1}: ids={ids[:3]} animated={animated[:3]}")
            if all(cid is not None for cid in ids):
                print("[pack] ✓ All custom_emoji_ids ready")
                break
        else:
            raise RuntimeError(
                "Telegram did not assign custom_emoji_ids after multiple retries. "
                "The pack may not have been created as 'custom_emoji' type."
            )

        # 6 ── Build emoji-grid message ────────────────────────────────────────
        # UTF-16 offsets: 🖼 (U+1F5BC) is above U+FFFF → surrogate pair → 2 units
        # \n is U+000A → 1 unit
        ELEN   = 2
        text   = ""
        ents   = []
        offset = 0
        for i in range(total):
            text += "🖼"
            ents.append(MessageEntity(
                type=MessageEntity.CUSTOM_EMOJI,
                offset=offset,
                length=ELEN,
                custom_emoji_id=stickers_list[i].custom_emoji_id,
            ))
            offset += ELEN
            if (i + 1) % cols == 0:
                text += "\n"
                offset += 1

        # Use bot.send_message directly for clarity
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=text,
            entities=ents,
            reply_to_message_id=update.message.message_id,
        )

        # 7 ── Send composite preview (works for everyone, even non-Premium) ──
        await msg.edit_text("⏳ Generating preview image…")
        preview_buf = await loop.run_in_executor(None, make_preview, img_bytes, cols, rows)
        pack_link   = f"https://t.me/addemoji/{pack_name}"
        await context.bot.send_photo(
            chat_id=update.effective_chat.id,
            photo=InputFile(preview_buf, filename="preview.jpg"),
            caption=(
                f"✅ {cols}×{rows} grid — {total} custom emoji\n"
                f"📦 Add the emoji pack: {pack_link}\n"
                f"_(Custom emoji grid above requires Telegram Premium to display)_"
            ),
            reply_to_message_id=update.message.message_id,
        )
        await msg.delete()

    except Exception as e:
        print(f"[ERROR] {e}")
        if "msg" in locals():
            await msg.edit_text(f"❌ Failed: {e}")

# ── Main ───────────────────────────────────────────────────────────────────────
def main():
    if not BOT_TOKEN:
        print("Missing BOT_TOKEN")
        return

    threading.Thread(target=run_dummy_server, daemon=True).start()

    request = HTTPXRequest(read_timeout=180, write_timeout=180, connect_timeout=30)
    app = Application.builder().token(BOT_TOKEN).request(request).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.PHOTO, process_photo))

    while True:
        try:
            print("Bot polling…")
            app.run_polling(drop_pending_updates=True)
            break
        except Conflict:
            print("Conflict — retrying in 5s…")
            time.sleep(5)
        except Exception as e:
            print(f"Fatal: {e}")
            raise

if __name__ == "__main__":
    main()