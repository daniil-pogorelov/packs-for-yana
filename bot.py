import os
import io
import re
import time
import threading
import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
from PIL import Image
from telegram import Update, InputSticker, MessageEntity
from telegram.error import Conflict
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.request import HTTPXRequest

# Environment Variables
BOT_TOKEN = os.environ.get("BOT_TOKEN")
BOT_USERNAME = os.environ.get("BOT_USERNAME", "").lstrip("@")  # strip @ if present

# --- HEALTH CHECK SERVER ---
class DummyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()
        self.wfile.write(b"Bot is alive!")

    def log_message(self, format, *args):
        return  # Silence logs

def run_dummy_server():
    port = int(os.environ.get("PORT", 8000))
    server = HTTPServer(("0.0.0.0", port), DummyHandler)
    print(f"Health-check server active on port {port}")
    server.serve_forever()

# --- IMAGE SLICING (CPU-bound, run in thread) ---
def slice_image(img_bytes: bytearray):
    """
    Slice the image into a grid that preserves aspect ratio.
    Keeps cols=10 and derives rows from the image's H/W ratio.
    Returns (blobs, cols, rows).
    """
    img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
    W, H = img.size

    cols = 10
    rows = max(1, round(cols * H / W))
    # Telegram custom emoji packs cap at 200 stickers
    if cols * rows > 200:
        rows = 200 // cols

    piece_w = W // cols
    piece_h = H // rows

    blobs = []
    for r in range(rows):
        for c in range(cols):
            left  = c * piece_w
            top   = r * piece_h
            right = min((c + 1) * piece_w, W)
            bottom = min((r + 1) * piece_h, H)
            piece = img.crop((left, top, right, bottom))

            # Custom emoji must be exactly 100×100
            canvas = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
            piece.thumbnail((100, 100), Image.Resampling.LANCZOS)
            canvas.paste(piece, ((100 - piece.width) // 2, (100 - piece.height) // 2))

            out_io = io.BytesIO()
            canvas.save(out_io, format="PNG")
            out_io.name = "sticker.png"
            out_io.seek(0)
            blobs.append(out_io)

    print(f"[slice] Image {W}x{H} → grid {cols}x{rows} = {cols*rows} tiles")
    return blobs, cols, rows

# --- BOT COMMANDS ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Send me a photo and I'll slice it into a custom emoji grid that reconstructs your image!"
    )

async def process_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("⏳ Slicing your image…")

    try:
        # 1. Download
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)
        img_bytes = await file.download_as_bytearray()

        # 2. Slice in thread (CPU-bound)
        loop = asyncio.get_event_loop()
        sticker_blobs, cols, rows = await loop.run_in_executor(None, slice_image, img_bytes)
        total = cols * rows

        await msg.edit_text(f"⏳ Uploading {total} emoji tiles ({cols}×{rows}) …")

        # 3. Build pack name (must be unique and valid: letters/digits/underscores only)
        ts = int(update.message.date.timestamp())
        pack_name = f"grid{ts}_{update.message.from_user.id}_by_{BOT_USERNAME}"
        # Sanitise: only a-z, A-Z, 0-9, _
        pack_name = re.sub(r"[^a-zA-Z0-9_]", "_", pack_name)
        user_id = update.message.from_user.id

        print(f"[pack] Creating pack '{pack_name}' with {total} stickers")

        # 4. Upload in batches (first call max 50, then one-by-one)
        BATCH_SIZE = 50
        first_batch = [
            InputSticker(sticker=b, emoji_list=["🧩"], format="static")
            for b in sticker_blobs[:BATCH_SIZE]
        ]
        await context.bot.create_new_sticker_set(
            user_id=user_id,
            name=pack_name,
            title=f"Photo Grid by @{BOT_USERNAME}",
            stickers=first_batch,
            sticker_type="custom_emoji",
        )
        print(f"[pack] First {len(first_batch)} stickers created")

        for idx, blob in enumerate(sticker_blobs[BATCH_SIZE:], start=BATCH_SIZE):
            await context.bot.add_sticker_to_set(
                user_id=user_id,
                name=pack_name,
                sticker=InputSticker(sticker=blob, emoji_list=["🧩"], format="static"),
            )
            if (idx + 1) % 10 == 0:
                print(f"[pack] Added sticker {idx+1}/{total}")

        # 5. Retry fetching the sticker set until Telegram populates custom_emoji_ids.
        #    Telegram indexes them asynchronously, so they may be None right after creation.
        stickers_list = None
        for attempt in range(6):  # up to ~15s total
            await asyncio.sleep(2 + attempt)
            sticker_set = await context.bot.get_sticker_set(pack_name)
            stickers_list = sticker_set.stickers
            ids = [s.custom_emoji_id for s in stickers_list]
            print(f"[pack] Attempt {attempt+1}: custom_emoji_ids sample = {ids[:3]}")
            if all(cid is not None for cid in ids):
                print("[pack] All custom_emoji_ids populated ✓")
                break
        else:
            raise RuntimeError(
                f"custom_emoji_ids still None after {attempt+1} attempts. "
                "Pack may not have been created as custom_emoji type."
            )

        # 7. Build reconstruction message
        # Telegram measures entity offsets in UTF-16 code units.
        # 🧩 (U+1F9E9) is a surrogate pair → 2 UTF-16 units. \n → 1 unit.
        EMOJI_LEN = 2
        text = ""
        entities = []
        offset = 0

        for i in range(total):
            text += "🧩"
            cid = stickers_list[i].custom_emoji_id
            if cid:
                entities.append(MessageEntity(
                    type=MessageEntity.CUSTOM_EMOJI,
                    offset=offset,
                    length=EMOJI_LEN,
                    custom_emoji_id=cid,
                ))
            offset += EMOJI_LEN
            if (i + 1) % cols == 0:
                text += "\n"
                offset += 1  # \n = 1 UTF-16 unit

        # 8. Send reconstruction + pack link
        pack_link = f"https://t.me/addemoji/{pack_name}"
        await update.message.reply_text(text=text, entities=entities)
        await update.message.reply_text(
            f"✅ Done! {cols}×{rows} grid ({total} custom emojis)\n📦 Pack: {pack_link}"
        )
        await msg.delete()

    except Exception as e:
        print(f"[ERROR] {e}")
        if "msg" in locals():
            await msg.edit_text(f"❌ Failed: {str(e)}")

# --- MAIN ---
def main():
    if not BOT_TOKEN:
        print("Missing BOT_TOKEN")
        return

    threading.Thread(target=run_dummy_server, daemon=True).start()

    # 120s timeouts for 50+ sequential API calls
    request = HTTPXRequest(read_timeout=120, write_timeout=120, connect_timeout=30)
    app = Application.builder().token(BOT_TOKEN).request(request).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.PHOTO, process_photo))

    while True:
        try:
            print("Bot is polling…")
            app.run_polling(drop_pending_updates=True)
            break
        except Conflict:
            print("Conflict: another instance running. Retrying in 5s…")
            time.sleep(5)
        except Exception as e:
            print(f"Unexpected error: {e}")
            raise

if __name__ == "__main__":
    main()