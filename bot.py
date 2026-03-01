import os
import io
import re
import time
import threading
import asyncio
import tempfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from PIL import Image, ImageDraw
from moviepy import VideoFileClip
from moviepy.video.fx import Crop, Resize
from telegram import Update, InputSticker, MessageEntity, InputFile, InlineKeyboardMarkup, InlineKeyboardButton, BotCommand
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
    Returns (blobs, cols, rows).
    Each blob is a 100×100 WEBP BytesIO, center-cropped for full coverage (no letterbox).
    """
    img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
    W, H = img.size
    cols, rows = compute_grid(W, H)
    piece_w, piece_h = W // cols, H // rows

    blobs = []
    for r in range(rows):
        for c in range(cols):
            left   = c * piece_w
            top    = r * piece_h
            right  = min((c + 1) * piece_w, W)
            bottom = min((r + 1) * piece_h, H)
            piece  = img.crop((left, top, right, bottom))

            # Center-crop to square so the tile fills 100×100 with no letterbox
            pw, ph = piece.size
            d      = min(pw, ph)
            piece  = piece.crop(((pw - d) // 2, (ph - d) // 2,
                                 (pw + d) // 2, (ph + d) // 2))
            tile   = piece.resize((100, 100), Image.Resampling.LANCZOS)

            buf = io.BytesIO()
            tile.save(buf, format="WEBP", lossless=True)
            buf.name = "sticker.webp"
            buf.seek(0)
            blobs.append(buf)

    print(f"[slice] {W}×{H} → {cols}×{rows} ({cols*rows} tiles)")
    return blobs, cols, rows

def slice_gif(vid_bytes: bytearray):
    """
    Returns (blobs, cols, rows) as VP9 WebM video files 100x100.
    """
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f_in:
        f_in.write(vid_bytes)
        in_path = f_in.name
        
    try:
        clip = VideoFileClip(in_path, has_mask=True)
        if clip.duration > 3.0:
            clip = clip.subclipped(0, 3.0)
            
        W, H = clip.size
        cols, rows = compute_grid(W, H)
        piece_w, piece_h = W // cols, H // rows
        blobs = []
        
        for r in range(rows):
            for c in range(cols):
                left   = c * piece_w
                top    = r * piece_h
                right  = min((c + 1) * piece_w, W)
                bottom = min((r + 1) * piece_h, H)
                
                # In moviepy v2.x, effects are objects applied via with_effects()
                piece = clip.with_effects([Crop(x1=left, y1=top, x2=right, y2=bottom)])
                pw, ph = piece.size
                d = min(pw, ph)
                piece = piece.with_effects([Crop(x_center=pw/2, y_center=ph/2, width=d, height=d)])
                piece = piece.with_effects([Resize(width=100, height=100)])
                
                with tempfile.NamedTemporaryFile(suffix=".webm", delete=False) as f_out:
                    out_path = f_out.name
                    
                piece.write_videofile(
                    out_path,
                    codec="libvpx-vp9",
                    ffmpeg_params=["-pix_fmt", "yuva420p", "-auto-alt-ref", "0"],
                    logger=None,
                    audio=False
                )
                
                buf = io.BytesIO()
                with open(out_path, "rb") as bf:
                    buf.write(bf.read())
                buf.name = "sticker.webm"
                buf.seek(0)
                blobs.append(buf)
                os.unlink(out_path)
        clip.close()
    finally:
        os.unlink(in_path)
        
    print(f"[slice_gif] {W}×{H} → {cols}×{rows} ({cols*rows} video tiles)")
    return blobs, cols, rows

def make_preview(img_bytes: bytearray, cols: int, rows: int) -> io.BytesIO:
    """NOT USED — kept for reference only."""
    return io.BytesIO()

# ── Bot handlers ───────────────────────────────────────────────────────────────
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Скинь мне фотку для конвертации в emoji-пак!\n"
        "После конвертации ты получишь emoji-изображение и кнопку для добавления emoji-пака.\n\n"
        "Нужна помощь? –> /help"
    )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🛠 **Как использовать бота:**\n"
        "1. Отправь мне любую фотку\n"
        "2. Я разрежу её на квадратики и создам emoji-пак\n"
        "3. Добавь emoji-пак\n"
        "_Подсказка: Отправь фотку как 'файл' чтобы сохранить прозрачность._\n"
        "\n"
        "Сделал @xqhefner для Яны",
        parse_mode="Markdown"
    )

async def process_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("\u23f3 Обрабатываю файл\u2026")
    try:
        is_video = False
        
        if update.message.animation:
            file = await context.bot.get_file(update.message.animation.file_id)
            is_video = True
        elif update.message.video:
            file = await context.bot.get_file(update.message.video.file_id)
            is_video = True
        elif update.message.document:
            file = await context.bot.get_file(update.message.document.file_id)
            if update.message.document.mime_type in ["video/mp4", "image/gif", "video/webm"]:
                is_video = True
        else:
            photo = update.message.photo[-1]
            file  = await context.bot.get_file(photo.file_id)
            
        img_bytes = await file.download_as_bytearray()

        loop = asyncio.get_event_loop()
        if is_video:
            sticker_blobs, cols, rows = await loop.run_in_executor(None, slice_gif, img_bytes)
            sticker_format = "video"
        else:
            sticker_blobs, cols, rows = await loop.run_in_executor(None, slice_image, img_bytes)
            sticker_format = "static"
            
        total = cols * rows

        await msg.edit_text(f"\u23f3 Загружаю {total} emoji ({cols}\u00d7{rows})\u2026")

        # 3 ── Build unique pack name ──────────────────────────────────────────
        ts        = int(update.message.date.timestamp())
        uid       = update.message.from_user.id
        pack_name = re.sub(r"[^a-zA-Z0-9_]", "_", f"g{ts}_{uid}_by_{BOT_USERNAME}")
        print(f"[pack] Creating '{pack_name}' with {total} stickers")

        # 4 ── Create pack (first batch ≤ 50, then add one-by-one) ─────────────
        BATCH = 50
        first = [InputSticker(sticker=b, emoji_list=["\u2b50"], format=sticker_format)
                 for b in sticker_blobs[:BATCH]]
        await context.bot.create_new_sticker_set(
            user_id=uid,
            name=pack_name,
            title=f"Emoji Grid @{BOT_USERNAME}",
            stickers=first,
            sticker_type="custom_emoji",
        )
        for i, blob in enumerate(sticker_blobs[BATCH:], start=BATCH):
            await context.bot.add_sticker_to_set(
                user_id=uid,
                name=pack_name,
                sticker=InputSticker(sticker=blob, emoji_list=["\u2b50"], format=sticker_format),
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

        pack_link = f"https://t.me/addemoji/{pack_name}"
        keyboard  = InlineKeyboardMarkup([[InlineKeyboardButton("\u2795 \u0414\u043e\u0431\u0430\u0432\u0438\u0442\u044c emoji-\u043f\u0430\u043a", url=pack_link)]])

        # Log a sample ID so you can verify in Heroku logs
        print(f"[pack] sample custom_emoji_id: {stickers_list[0].custom_emoji_id!r}")

        # 6 ── Build & send emoji grid + button in ONE message ─────────────────
        text_content = ""
        entities = []
        offset = 0

        # Telegram counts offsets in UTF-16 code units.
        # ⭐ (U+2B50) is in the BMP (Basic Multilingual Plane), so it's 1 UTF-16 unit.
        # \n (U+000A) is also 1 UTF-16 unit.
        for i in range(total):
            text_content += "\u2b50"
            entities.append(MessageEntity(
                type=MessageEntity.CUSTOM_EMOJI,
                offset=offset,
                length=1,
                custom_emoji_id=stickers_list[i].custom_emoji_id,
                # Setting the custom_emoji_sticker_set_name forces Telegram clients
                # to synchronize all animations that belong to this set.
                custom_emoji_sticker_set_name=pack_name
            ))
            offset += 1
            
            if (i + 1) % cols == 0:
                text_content += "\n"
                offset += 1

        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=text_content,
            entities=entities,
            reply_markup=keyboard,
            reply_to_message_id=update.message.message_id,
        )
        await msg.delete()

    except Exception as e:
        print(f"[ERROR] {e}")
        if "msg" in locals():
            await msg.edit_text(f"❌ Все, доигрался! Ошибка: {e}")

# ── Main ───────────────────────────────────────────────────────────────────────
async def post_init(application: Application):
    """Sets the bot menu commands on startup."""
    await application.bot.set_my_commands([
        BotCommand("start", "Стартуем!"),
        BotCommand("help", "Информация и помощь")
    ])

def main():
    if not BOT_TOKEN:
        print("Missing BOT_TOKEN")
        return

    threading.Thread(target=run_dummy_server, daemon=True).start()

    request = HTTPXRequest(read_timeout=180, write_timeout=180, connect_timeout=30)
    app = Application.builder().token(BOT_TOKEN).request(request).post_init(post_init).build()
    
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    
    # Register all possible media types that could be grids
    app.add_handler(MessageHandler(filters.PHOTO | filters.ANIMATION | filters.Document.IMAGE | filters.Document.VIDEO | filters.VIDEO, process_photo))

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