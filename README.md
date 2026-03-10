# Packs for Yana

A Telegram bot that converts your photos, GIFs, and videos into custom Telegram emoji packs! Simply send a media file, and the bot will slice it into a grid of 100x100 emojis, ready to be added to your Telegram account.

## Features

- **Media to Emoji**: Converts static images (photos/documents) and animated media (GIFs/videos) into custom emoji grids.
- **Auto-Grid Calculation**: Automatically calculates the best grid size (e.g., 5x5, 3x4) to preserve the original aspect ratio up to 100 tiles.
- **Custom Resizing**: Use the `/resize` command to explicitly specify the number of emojis (must be divisible by 2 or 3).
- **Safe Processing Queue**: Implements a strict background task queue to process one file at a time, preventing Telegram API bans (Flood Control).
- **Task Cancellation**: Users can cancel queued tasks via an inline keyboard button.
- **Analytics Dashboard**: Includes a built-in Basic Auth-protected web dashboard (Flask + Waitress) to view bot usage stats, popular grids, and processing times.
- **Database Support**: Uses SQLite by default for local development and automatically switches to PostgreSQL if a `DATABASE_URL` is provided (perfect for Koyeb, Heroku, etc.).

## Tech Stack

- **Python 3.10+**
- [python-telegram-bot (v21+)](https://python-telegram-bot.org/) - API Wrapper
- [Pillow (PIL)](https://python-pillow.org/) - Image processing and cropping
- [MoviePy](https://zulko.github.io/moviepy/) - Video and GIF processing
- [Flask](https://flask.palletsprojects.com/) & [Waitress](https://docs.pylonsproject.org/projects/waitress/en/latest/) - Web server and dashboard API
- **SQLite / PostgreSQL** - Data storage

## Getting Started

### Prerequisites

- Python 3.10 or higher
- A Telegram Bot Token from [@BotFather](https://t.me/BotFather)

### Installation

1. Clone the repository:

   ```bash
   git clone https://github.com/daniil-pogorelov/packs-for-yana.git
   cd packs-for-yana
   ```

2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

   _(Note: Ensure you have ffmpeg installed on your system, as it is required by MoviePy for video processing)._

3. Set up Environment Variables:
   Create a `.env` file or export the following variables in your terminal:

   ```env
   BOT_TOKEN="your_telegram_bot_token"
   BOT_USERNAME="your_bot_username"  # Without the '@' symbol

   # Optional Web Dashboard Credentials (Default: admin / admin)
   ADMIN_USER="admin"
   ADMIN_PASS="admin"

   # Optional Database configuration. Uses local SQLite if not provided.
   # DATABASE_URL="postgresql://user:password@host:port/dbname"
   ```

4. Run the bot:
   ```bash
   python bot.py
   ```

## Bot Commands

- `/start` - Start the bot and see instructions.
- `/help` - View detailed usage help.
- `/resize` - Set a custom amount of emojis for the next conversion (or send `0` to revert to automatic grid sizing).

## Deployment

This bot is designed to be easily deployable on platforms like Heroku, Koyeb, or Render. The web server runs on the port specified by the `PORT` environment variable (defaults to 8000), allowing it to bind to the cloud provider's web port while the Telegram bot polls in the background. If a `DATABASE_URL` is detected, it handles PostgreSQL automatically and runs the appropriate initialization queries.
