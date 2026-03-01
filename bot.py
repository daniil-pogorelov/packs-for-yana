import os
import io
import math
import time
import threading
import asyncio
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from PIL import Image
from telegram import Update, InputSticker, MessageEntity
from telegram.error import Conflict
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
from telegram.request import HTTPXRequest

# Environment Variables
BOT_TOKEN = os.environ.get("BOT_TOKEN")
BOT_USERNAME = os.environ.get("BOT_USERNAME")

# --- KOYEB HEALTH CHECK BYPASS ---
class DummyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-type', 'text/html')
        self.end_headers()
        self.wfile.write(b"Bot is alive and slicing!")

    def log_message(self, format, *args):
        return # Silence logs

def run_dummy_server():
    port = int(os.environ.get("PORT", 8000))
    server = HTTPServer(("0.0.0.0", port), DummyHandler)
    print(f"Dummy server active on port {port}")
    server.serve_forever()

# --- BOT LOGIC ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("👋 Send me a photo, and I'll slice it into a 10x10 (100 pieces) emoji grid!")

# CPU-bound image slicing — runs in a thread so it doesn't block the event loop
def slice_image(img_bytes: bytearray) -> list:
    img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
    cols, rows = 10, 10
    piece_w = img.width // cols
    piece_h = img.height // rows
    blobs = []
    for r in range(rows):
        for c in range(cols):
            left, top = c * piece_w, r * piece_h
            right, bottom = (c + 1) * piece_w, (r + 1) * piece_h
            piece = img.crop((left, top, right, bottom))
            canvas = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
            piece.thumbnail((100, 100), Image.Resampling.LANCZOS)
            canvas.paste(piece, ((100 - piece.width) // 2, (100 - piece.height) // 2))
            out_io = io.BytesIO()
            canvas.save(out_io, format="WEBP", quality=80)
            out_io.name = "sticker.webp"
            out_io.seek(0)
            blobs.append(out_io)
    return blobs

async def process_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("Processing 100 pieces natively... 🧩")

    try:
        # 1. Download Image
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)
        img_bytes = await file.download_as_bytearray()

        # 2. Slice image in a thread (CPU-bound, must not block event loop)
        loop = asyncio.get_event_loop()
        sticker_blobs = await loop.run_in_executor(None, slice_image, img_bytes)

        # 4. Create the Sticker Set (Limit 50 per create call)
        pack_name = f"grid_{int(update.message.date.timestamp())}_by_{BOT_USERNAME}"
        user_id = update.message.from_user.id
        
        # Initial create (first 50)
        first_50 = [InputSticker(sticker=b, emoji_list=["🧩"], format="static") for b in sticker_blobs[:50]]
        
        await context.bot.create_new_sticker_set(
            user_id=user_id,
            name=pack_name,
            title="100-Piece Emoji Grid",
            stickers=first_50,
            sticker_type="custom_emoji"
        )
        
        # Add remaining 50
        for blob in sticker_blobs[50:]:
            await context.bot.add_sticker_to_set(
                user_id=user_id,
                name=pack_name,
                sticker=InputSticker(sticker=blob, emoji_list=["🧩"], format="static")
            )
            
        # 5. Fetch IDs and Build Text Message
        sticker_set = await context.bot.get_sticker_set(pack_name)
        text = ""
        entities = []
        offset = 0
        
        # Telegram uses UTF-16 code units for offsets/lengths.
        # 🧩 (U+1F9E9) is above U+FFFF → surrogate pair → 2 UTF-16 units.
        # \n is U+000A → 1 UTF-16 unit.
        EMOJI_UTF16_LEN = 2  # surrogate pair
        stickers_list = sticker_set.sticker_set.stickers if hasattr(sticker_set, 'sticker_set') else sticker_set.stickers
        for i in range(100):
            text += "🧩"
            entities.append(MessageEntity(
                type=MessageEntity.CUSTOM_EMOJI,
                offset=offset,
                length=EMOJI_UTF16_LEN,
                custom_emoji_id=stickers_list[i].custom_emoji_id
            ))
            offset += EMOJI_UTF16_LEN
            if (i + 1) % 10 == 0:
                text += "\n"
                offset += 1  # \n = 1 UTF-16 unit
                
        # 6. Success!
        await update.message.reply_text(text=text, entities=entities)
        await msg.delete()

    except Exception as e:
        print(f"Error logic: {e}")
        if 'msg' in locals():
            await msg.edit_text(f"❌ Failed: {str(e)}")

def main():
    if not BOT_TOKEN:
        print("Missing BOT_TOKEN")
        return

    # Start dummy server in background
    threading.Thread(target=run_dummy_server, daemon=True).start()

    # Build App — raise timeouts to 120s to handle 50+ sequential API calls
    request = HTTPXRequest(read_timeout=120, write_timeout=120, connect_timeout=30)
    app = Application.builder().token(BOT_TOKEN).request(request).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.PHOTO, process_photo))

    # Retry loop: handles Conflict errors that occur when Heroku
    # overlaps old and new dyno instances during a restart.
    while True:
        try:
            print("Bot is polling...")
            app.run_polling(drop_pending_updates=True)
            break  # clean exit
        except Conflict:
            print("Conflict: another instance is running. Retrying in 5s...")
            time.sleep(5)
        except Exception as e:
            print(f"Unexpected error: {e}")
            raise

if __name__ == "__main__":
    main()