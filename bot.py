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
    msg = await update.message.reply_text("Slicing into 100 pieces... 🧩")
    
    try:
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)
        img_bytes = await file.download_as_bytearray()
        img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
        
        # Fixed 10x10 grid = 100 stickers
        cols, rows = 10, 10
        piece_w = img.width // cols
        piece_h = img.height // rows
        
        sticker_blobs = []
        
        for r in range(rows):
            for c in range(cols):
                piece = img.crop((c * piece_w, r * piece_h, (c + 1) * piece_w, (r + 1) * piece_h))
                
                # FORCE 512x512 Canvas (This prevents the Dimension error)
                canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
                piece.thumbnail((512, 512), Image.Resampling.LANCZOS)
                canvas.paste(piece, ((512 - piece.width) // 2, (512 - piece.height) // 2))
                
                out_io = io.BytesIO()
                canvas.save(out_io, format="PNG")
                out_io.name = "sticker.png"  # <--- THE MAGIC FIX
                out_io.seek(0)
                sticker_blobs.append(out_io)

        # 1. Create Pack with first 50
        pack_name = f"grid_{int(update.message.date.timestamp())}_by_{BOT_USERNAME}"
        user_id = update.message.from_user.id
        
        # Prepare first 50
        first_50 = [InputSticker(sticker=b, emoji_list=["🧩"], format="static") for b in sticker_blobs[:50]]
        
        await context.bot.create_new_sticker_set(
            user_id=user_id, name=pack_name, title="100-Piece Emoji Grid",
            stickers=first_50, sticker_type="custom_emoji"
        )
        
        # 2. Add remaining 50
        for blob in sticker_blobs[50:]:
            await context.bot.add_sticker_to_set(
                user_id=user_id, name=pack_name, 
                sticker=InputSticker(sticker=blob, emoji_list=["🧩"], format="static")
            )
        
        # 3. Reconstruct message
        sticker_set = await context.bot.get_sticker_set(pack_name)
        text = ""
        entities = []
        offset = 0
        
        for i in range(100):
            text += "🧩"
            entities.append(MessageEntity(
                type=MessageEntity.CUSTOM_EMOJI, offset=offset, length=1,
                custom_emoji_id=sticker_set.stickers[i].custom_emoji_id
            ))
            offset += 1
            if (i + 1) % 10 == 0:
                text += "\n"
                offset += 1

        await update.message.reply_text(text=text, entities=entities)
        await msg.delete()

    except Exception as e:
        print(f"Error: {e}")
        await msg.edit_text(f"❌ Failed: {str(e)}")

def main():
    if not BOT_TOKEN or not BOT_USERNAME:
        print("CRITICAL: BOT_TOKEN or BOT_USERNAME is missing!")
        return

    # Start the fake web server in a background thread
    threading.Thread(target=run_dummy_server, daemon=True).start()

    # Start the actual bot
    app = Application.builder().token(BOT_TOKEN).drop_pending_updates(True).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.PHOTO, process_photo))
    
    print("Telegram Bot is polling for messages...")
    app.run_polling()

if __name__ == "__main__":
    main()