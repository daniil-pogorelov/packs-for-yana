import os
import io
import re
import time
import threading
import asyncio
import tempfile
import db
from http.server import BaseHTTPRequestHandler, HTTPServer
from PIL import Image, ImageDraw
from moviepy import VideoFileClip
from moviepy.video.fx import Crop, Resize
from telegram import Update, InputSticker, MessageEntity, InputFile, InlineKeyboardMarkup, InlineKeyboardButton, BotCommand
from telegram.error import Conflict, RetryAfter, Forbidden
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

# Global strict serial queue to prevent Telegram Flood Control limits
processing_queue = asyncio.Queue()
active_tasks = {}  # Map message_id to status: "QUEUED", "RUNNING", "CANCELLED"
from telegram.request import HTTPXRequest

BOT_TOKEN    = os.environ.get("BOT_TOKEN")
BOT_USERNAME = os.environ.get("BOT_USERNAME", "").lstrip("@")

# ── Web API server ────────────────────────────────────────────────────────
def run_web_server():
    from web import app
    port = int(os.environ.get("PORT", 8000))
    # Running with threaded=True to support concurrent clients
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False, threaded=True)

# ── Image helpers (CPU-bound – run in thread) ──────────────────────────────────
def compute_grid(W, H, target=80, max_cols=10, max_total=100):
    """Return (cols, rows) that best preserve aspect ratio within Telegram limits."""
    for c in range(max_cols, 0, -1):
        r = max(1, round(c * H / W))
        if c * r <= max_total:
            return c, r
    return 1, 1

def compute_exact_grid(W, H, n):
    best_c, best_r = 1, n
    best_diff = float('inf')
    target_ratio = W / H
    for c in range(1, n + 1):
        if n % c == 0:
            r = n // c
            ratio = c / r
            diff = abs(ratio - target_ratio)
            if diff < best_diff:
                best_diff = diff
                best_c, best_r = c, r
    return best_c, best_r

def slice_image(img_bytes: bytearray, check_cancelled=None, target_tiles=None):
    """
    Returns (blobs, cols, rows) or None if cancelled.
    Each blob is a 100×100 WEBP BytesIO, center-cropped for full coverage.
    """
    img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
    W, H = img.size
    
    if target_tiles:
        cols, rows = compute_exact_grid(W, H, target_tiles)
    else:
        cols, rows = compute_grid(W, H)
    piece_w, piece_h = W // cols, H // rows

    blobs = []
    for r in range(rows):
        for c in range(cols):
            if check_cancelled and check_cancelled(): return None
            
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

    print(f"[slice_image] {W}×{H} → {cols}×{rows} ({cols*rows} static tiles)")
    return blobs, cols, rows

def slice_gif(vid_bytes: bytearray, check_cancelled=None, target_tiles=None):
    """
    Reads animated GIF/video, slices into max 3s VP9 WebM videos (Telegram format), maintaining transparency.
    Returns (blobs, cols, rows) or None if cancelled.
    """
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f_in:
        f_in.write(vid_bytes)
        in_path = f_in.name
        
    blobs = []
    try:
        clip = VideoFileClip(in_path, has_mask=True)
        if clip.duration > 3.0:
            clip = clip.subclipped(0, 3.0)
            
        W, H = clip.size
        
        if target_tiles:
            cols, rows = compute_exact_grid(W, H, target_tiles)
        else:
            cols, rows = compute_grid(W, H)
        piece_w, piece_h = W // cols, H // rows
        blobs = []
        
        for r in range(rows):
            for c in range(cols):
                if check_cancelled and check_cancelled(): 
                    clip.close()
                    return None
                    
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
async def _log_user(update: Update):
    user = update.effective_user
    if user:
        db.log_user_activity(user.id, user.username, user.first_name)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _log_user(update)
    await update.message.reply_text(
        "👋 Скинь мне фотку для конвертации в emoji-пак!\n"
        "После конвертации ты получишь emoji-изображение и кнопку для добавления emoji-пака.\n\n"
        "Нужна помощь? –> /help"
    )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _log_user(update)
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

async def resize_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _log_user(update)
    await update.message.reply_text(
        "🔢 Сколько частей (эмодзи) ты хочешь получить?\n"
        "Напиши число от 1 до 100 (оно должно делиться на 2 или 3, например: 6, 12, 15).\n"
        "Отправь 0, чтобы вернуть **автоматический размер**."
    )
    context.user_data["awaiting_resize"] = True

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _log_user(update)
    if context.user_data.get("awaiting_resize"):
        text = update.message.text.strip()
        try:
            num = int(text)
            if num == 0:
                context.user_data.pop("target_tiles", None)
                context.user_data["awaiting_resize"] = False
                await update.message.reply_text("✅ Включен автоматический размер сетки (динамический расчет)!")
                return
            if num < 0 or num > 100:
                await update.message.reply_text("❌ Число должно быть от 1 до 100 (или 0 для авто). Попробуй еще раз:")
                return
            if num % 2 != 0 and num % 3 != 0:
                await update.message.reply_text("❌ Число должно делиться на 2 или на 3 (простые числа вроде 7 или 13 нельзя). Попробуй еще раз:")
                return
            context.user_data["target_tiles"] = num
            context.user_data["awaiting_resize"] = False
            await update.message.reply_text(f"✅ Отлично! Следующая картинка будет разрезана ровно на {num} частей.\nОтправь мне фото или видео!")
        except ValueError:
            await update.message.reply_text("🤔 Пожалуйста, отправь просто число (например: 12) или 0.")
    else:
        await update.message.reply_text("Отправь мне фото/видео или используй команду /resize для настройки сетки.")

async def handle_photo_task(update: Update, context: ContextTypes.DEFAULT_TYPE):
    start_time = time.time()
    msg_id = update.message.message_id
    
    # Pre-flight check: Did the user cancel or block us while waiting?
    if active_tasks.get(msg_id) == "CANCELLED":
        return
    try:
        await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")
    except Forbidden:
        print(f"[{msg_id}] User blocked the bot before processing started. Aborting.")
        active_tasks[msg_id] = "CANCELLED"
        return
        
    active_tasks[msg_id] = "RUNNING"
    msg = await update.message.reply_text("\u23f3 Начинаю обработку файла\u2026")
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
        
        # Pop the resize preference so it is only used once, then returns to dynamic size
        target_tiles = context.user_data.pop("target_tiles", None)

        # Helper to allow the ThreadPoolExecutor to check for cancellations
        def is_cancelled():
            return active_tasks.get(msg_id) == "CANCELLED"

        loop = asyncio.get_event_loop()
        if is_video:
            result = await loop.run_in_executor(None, slice_gif, img_bytes, is_cancelled, target_tiles)
            sticker_format = "video"
        else:
            result = await loop.run_in_executor(None, slice_image, img_bytes, is_cancelled, target_tiles)
            sticker_format = "static"
            
        if result is None:
            await msg.edit_text("❌ Задача была отменена.")
            return
            
        sticker_blobs, cols, rows = result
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
                 
        try:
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
                await asyncio.sleep(0.1)  # Space out requests to avoid Flood Control
                if (i + 1) % 10 == 0:
                    print(f"[pack] Uploaded {i+1}/{total}")
        except RetryAfter as e:
            await msg.edit_text(f"❗ Telegram заблокировал действия бота из-за 너무 частых запросов.\nПожалуйста, подождите {e.retry_after} секунд перед созданием нового пака.")
            raise e

        # 5 ── Wait for Telegram to assign custom_emoji_ids and process all tiles ─
        stickers_list = None
        for attempt in range(15):         # Polls up to ~110s total 
            await asyncio.sleep(2 + attempt)
            ss = await context.bot.get_sticker_set(pack_name)
            stickers_list = ss.stickers
            
            # We must wait until Telegram actually registers ALL the stickers we added
            if len(stickers_list) == total:
                ids = [s.custom_emoji_id for s in stickers_list]
                animated = [s.is_animated for s in stickers_list]
                print(f"[pack] attempt {attempt+1}: {len(stickers_list)}/{total} items, ids={ids[:3]} animated={animated[:3]}")
                
                if all(cid is not None for cid in ids):
                    print("[pack] ✓ All custom_emoji_ids ready")
                    break
            else:
                print(f"[pack] attempt {attempt+1}: {len(stickers_list)}/{total} items processed... waiting")
        else:
            raise RuntimeError(
                f"Telegram did not process all {total} stickers (only got {len(stickers_list) if stickers_list else 0}) after multiple retries. "
                "The server might be under heavy load."
            )

        pack_link = f"https://t.me/addemoji/{pack_name}"
        keyboard  = InlineKeyboardMarkup([[InlineKeyboardButton("\u2795 \u0414\u043e\u0431\u0430\u0432\u0438\u0442\u044c emoji-\u043f\u0430\u043a", url=pack_link)]])

        # Log a sample ID so you can verify in Heroku logs
        print(f"[pack] sample custom_emoji_id: {stickers_list[0].custom_emoji_id!r}")

        # 6 ── Build & send emoji grid + button in ONE message ─────────────────
        # Filter out any stickers that Telegram hasn't assigned a custom ID to yet
        ready_stickers = [s for s in stickers_list if s.custom_emoji_id]
        
        html_text = ""
        for i, sticker in enumerate(ready_stickers):
            html_text += f'<tg-emoji emoji-id="{sticker.custom_emoji_id}">\u2b50</tg-emoji>'
            if (i + 1) % cols == 0:
                html_text += "\n"

        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=html_text,
            parse_mode="HTML",
            reply_markup=keyboard,
            reply_to_message_id=update.message.message_id,
        )
        await msg.delete()
        
        processing_time = time.time() - start_time
        user = update.effective_user
        if user:
            # log processing successful
            db.log_processing(user.id, cols, rows, sticker_format, processing_time)
        
    except Exception as e:
        if active_tasks.get(msg_id) != "CANCELLED":
            print(f"Error processing {msg_id}: {e}")
            await msg.edit_text(f"\u274c Все, доигрался! Ошибка: {e}")
    finally:
        active_tasks.pop(msg_id, None)

async def cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _log_user(update)
    query = update.callback_query
    await query.answer()
    
    # "cancel_<msg_id>"
    data = query.data.split("_")
    if len(data) == 2:
        msg_id = int(data[1])
        if active_tasks.get(msg_id) == "QUEUED":
            active_tasks[msg_id] = "CANCELLED"
            await query.edit_message_text("❌ Задача удалена из очереди.")
        elif active_tasks.get(msg_id) == "RUNNING":
            active_tasks[msg_id] = "CANCELLED"
            await query.edit_message_text("⏳ Отменяю обработку... Это может занять пару секунд.")
        else:
            await query.edit_message_text("Задача уже завершена или отменена.")

async def process_queue():
    """Background worker that strictly processes one image at a time to prevent API bans."""
    while True:
        update, context = await processing_queue.get()
        try:
            await handle_photo_task(update, context)
        except Exception as e:
            print(f"Queue worker error: {e}")
        finally:
            processing_queue.task_done()

async def process_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Adds the incoming photo/document to the processing queue."""
    await _log_user(update)
    msg_id = update.message.message_id
    qsize = processing_queue.qsize()
    
    active_tasks[msg_id] = "QUEUED"
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("❌ Отмена", callback_data=f"cancel_{msg_id}")]])
    
    if qsize == 0:
        await update.message.reply_text("✅ Файл добавлен в очередь. Начинаю обработку...", reply_markup=keyboard)
    else:
        await update.message.reply_text(f"⏳ Файл в очереди. Перед вами {qsize} задач(и).", reply_markup=keyboard)
        
    await processing_queue.put((update, context))

# ── Main ───────────────────────────────────────────────────────────────────────
async def post_init(application: Application):
    """Sets the bot menu commands on startup."""
    await application.bot.set_my_commands([
        BotCommand("start", "Стартуем!"),
        BotCommand("help", "Информация и помощь"),
        BotCommand("resize", "Задать точное количество частей")
    ])
    # Start the background task queue worker
    application.create_task(process_queue())

def main():
    if not BOT_TOKEN:
        print("Missing BOT_TOKEN")
        return

    threading.Thread(target=run_web_server, daemon=True).start()

    request = HTTPXRequest(read_timeout=180, write_timeout=180, connect_timeout=30)
    app = Application.builder().token(BOT_TOKEN).request(request).post_init(post_init).build()
    
    # Start the background task queue worker
    asyncio.get_event_loop().create_task(process_queue())
    
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("resize", resize_command))
    app.add_handler(CallbackQueryHandler(cancel_callback, pattern=r"^cancel_\d+$"))
    
    # Register all possible media types that could be grids
    app.add_handler(MessageHandler(filters.PHOTO | filters.ANIMATION | filters.Document.IMAGE | filters.Document.VIDEO | filters.VIDEO, process_photo))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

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