import os
import io
import math
import threading
import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
from PIL import Image
from telegram import Update, InputSticker, MessageEntity
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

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

async def process_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("Processing 100 pieces natively... 🧩")
    
    try:
        # 1. Download Image
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)
        img_bytes = await file.download_as_bytearray()
        img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
        
        # 2. Grid Setup (10x10 = 100)
        cols, rows = 10, 10
        piece_w = img.width // cols
        piece_h = img.height // rows
        
        sticker_blobs = []
        
        # 3. Process each piece
        for r in range(rows):
            for c in range(cols):
                # Crop
                left, top = c * piece_w, r * piece_h
                right, bottom = (c + 1) * piece_w, (r + 1) * piece_h
                piece = img.crop((left, top, right, bottom))
                
                # Create perfect 512x512 Canvas (Solves Dimensions Error)
                canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
                piece.thumbnail((512, 512), Image.Resampling.LANCZOS)
                
                # Center piece on canvas
                canvas.paste(piece, ((512 - piece.width) // 2, (512 - piece.height) // 2))
                
                # Save to buffer as WEBP (Telegram's favorite)
                out_io = io.BytesIO()
                canvas.save(out_io, format="WEBP")
                out_io.name = "sticker.webp" # The "Secret Handshake"
                out_io.seek(0)
                sticker_blobs.append(out_io)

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
        
        for i in range(100):
            text += "🧩"
            entities.append(MessageEntity(
                type=MessageEntity.CUSTOM_EMOJI,
                offset=offset,
                length=1,
                custom_emoji_id=sticker_set.sticker_set.stickers[i].custom_emoji_id if hasattr(sticker_set, 'sticker_set') else sticker_set.stickers[i].custom_emoji_id
            ))
            offset += 1
            if (i + 1) % 10 == 0:
                text += "\n"
                offset += 1
                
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

    # Build App
    app = Application.builder().token(BOT_TOKEN).build()
    
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.PHOTO, process_photo))
    
    print("Bot is polling...")
    # drop_pending_updates is an argument for run_polling, not the builder
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()