import os
import io
import math
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from PIL import Image
from telegram import Update, InputSticker
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

# Grab your tokens
BOT_TOKEN = os.environ.get("BOT_TOKEN")
BOT_USERNAME = os.environ.get("BOT_USERNAME")

# --- THE KOYEB BYPASS: A Fake Web Server ---
class DummyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-type', 'text/html')
        self.end_headers()
        self.wfile.write(b"Bot is running beautifully!")

def run_dummy_server():
    # Koyeb passes the port via the PORT environment variable (defaulting to 8000)
    port = int(os.environ.get("PORT", 8000))
    server = HTTPServer(("0.0.0.0", port), DummyHandler)
    print(f"Dummy web server listening on port {port} to keep Koyeb happy...")
    server.serve_forever()
# ------------------------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("👋 Hi! Send me a photo, and I'll slice it into an emoji grid natively!")

async def process_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("Downloading and slicing your image natively... 🧩")
    
    try:
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)
        
        img_bytes = await file.download_as_bytearray()
        img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
        
        MAX_PIECES = 25
        ratio = img.width / img.height
        cols = max(1, round(math.sqrt(MAX_PIECES * ratio)))
        rows = max(1, round(math.sqrt(MAX_PIECES / ratio)))
        
        piece_w = img.width // cols
        piece_h = img.height // rows
        
        input_stickers = []
        
        for r in range(rows):
            for c in range(cols):
                left = c * piece_w
                top = r * piece_h
                right = (c + 1) * piece_w
                bottom = (r + 1) * piece_h
                piece = img.crop((left, top, right, bottom))
                
                piece.thumbnail((512, 512), Image.Resampling.LANCZOS)
                
                canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
                
                offset_x = (512 - piece.width) // 2
                offset_y = (512 - piece.height) // 2
                canvas.paste(piece, (offset_x, offset_y), piece)
                
                out_io = io.BytesIO()
                canvas.save(out_io, format="WEBP")
                out_io.seek(0)
                
                input_stickers.append(
                    InputSticker(sticker=out_io, emoji_list=["🧩"], format="static")
                )
                
        pack_name = f"grid_{int(update.message.date.timestamp())}_by_{BOT_USERNAME}"
        user_id = update.message.from_user.id
        
        await context.bot.create_new_sticker_set(
            user_id=user_id,
            name=pack_name,
            title=f"{cols}x{rows} Emoji Grid",
            stickers=input_stickers,
            sticker_type="custom_emoji"
        )
        
        sticker_set = await context.bot.get_sticker_set(pack_name)
        
        text = ""
        entities = []
        offset = 0
        emoji_char = "🧩"
        sticker_idx = 0
        
        for r in range(rows):
            for c in range(cols):
                text += emoji_char
                custom_emoji_id = sticker_set.stickers[sticker_idx].custom_emoji_id
                from telegram import MessageEntity
                entities.append(
                    MessageEntity(
                        type=MessageEntity.CUSTOM_EMOJI,
                        offset=offset,
                        length=len(emoji_char),
                        custom_emoji_id=custom_emoji_id
                    )
                )
                offset += len(emoji_char)
                sticker_idx += 1
            text += "\n"
            offset += 1 
            
        await update.message.reply_text(text=text, entities=entities)
        await msg.delete() 
        
    except Exception as e:
        print(f"Error: {e}")
        await msg.edit_text(f"❌ Failed to process image: {str(e)}")

def main():
    if not BOT_TOKEN or not BOT_USERNAME:
        print("CRITICAL: BOT_TOKEN or BOT_USERNAME is missing!")
        return

    # Start the fake web server in a background thread
    threading.Thread(target=run_dummy_server, daemon=True).start()

    # Start the actual bot
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.PHOTO, process_photo))
    
    print("Telegram Bot is polling for messages...")
    app.run_polling()

if __name__ == "__main__":
    main()