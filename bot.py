import os
import io
import math
from PIL import Image
from telegram import Update, InputSticker
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes

# Grab your token from Koyeb environment variables
BOT_TOKEN = os.environ.get("BOT_TOKEN")
BOT_USERNAME = os.environ.get("BOT_USERNAME")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("👋 Hi! Send me a photo, and I'll slice it into an emoji grid natively!")

async def process_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("Downloading and slicing your image natively... 🧩")
    
    try:
        # 1. Get the largest photo sent
        photo = update.message.photo[-1]
        file = await context.bot.get_file(photo.file_id)
        
        # 2. Download into memory
        img_bytes = await file.download_as_bytearray()
        img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
        
        # 3. Calculate grid (Max 25 pieces for a clean mobile grid)
        MAX_PIECES = 25
        ratio = img.width / img.height
        cols = max(1, round(math.sqrt(MAX_PIECES * ratio)))
        rows = max(1, round(math.sqrt(MAX_PIECES / ratio)))
        
        piece_w = img.width // cols
        piece_h = img.height // rows
        
        input_stickers = []
        
        # 4. Native Slicing & Perfect 512x512 Padding
        for r in range(rows):
            for c in range(cols):
                # Crop the exact piece
                left = c * piece_w
                top = r * piece_h
                right = (c + 1) * piece_w
                bottom = (r + 1) * piece_h
                piece = img.crop((left, top, right, bottom))
                
                # Resize piece so its longest edge is 512px
                piece.thumbnail((512, 512), Image.Resampling.LANCZOS)
                
                # Create a mathematically perfect 512x512 transparent canvas
                canvas = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
                
                # Center the piece on the canvas
                offset_x = (512 - piece.width) // 2
                offset_y = (512 - piece.height) // 2
                canvas.paste(piece, (offset_x, offset_y), piece)
                
                # Save to a virtual file (BytesIO) as WEBP
                out_io = io.BytesIO()
                canvas.save(out_io, format="WEBP")
                out_io.seek(0)
                
                # Add to Telegram's sticker payload
                input_stickers.append(
                    InputSticker(sticker=out_io, emoji_list=["🧩"], format="static")
                )
                
        # 5. Create the sticker set
        pack_name = f"grid_{int(update.message.date.timestamp())}_by_{BOT_USERNAME}"
        user_id = update.message.from_user.id
        
        await context.bot.create_new_sticker_set(
            user_id=user_id,
            name=pack_name,
            title=f"{cols}x{rows} Emoji Grid",
            stickers=input_stickers,
            sticker_type="custom_emoji"
        )
        
        # 6. Fetch the newly created set to get the unique emoji IDs
        sticker_set = await context.bot.get_sticker_set(pack_name)
        
        # 7. Construct the text message grid
        text = ""
        entities = []
        offset = 0
        emoji_char = "🧩"
        sticker_idx = 0
        
        for r in range(rows):
            for c in range(cols):
                text += emoji_char
                custom_emoji_id = sticker_set.stickers[sticker_idx].custom_emoji_id
                # In python-telegram-bot, we must construct the MessageEntity manually for custom emojis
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
            offset += 1 # Account for the newline
            
        # 8. Send the final compiled image
        await update.message.reply_text(text=text, entities=entities)
        await msg.delete() # Clean up the "Loading..." message
        
    except Exception as e:
        print(f"Error: {e}")
        await msg.edit_text(f"❌ Failed to process image: {str(e)}")

def main():
    if not BOT_TOKEN or not BOT_USERNAME:
        print("CRITICAL: BOT_TOKEN or BOT_USERNAME is missing from environment variables!")
        return

    # Initialize the bot using long polling
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.PHOTO, process_photo))
    
    print("Bot is alive and polling for messages...")
    app.run_polling()

if __name__ == "__main__":
    main()