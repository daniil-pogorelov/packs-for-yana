# Video and Images into emoji-packs

A Telegram bot that converts your photos, GIFs, and videos into custom Telegram emoji packs! Simply send a media file, and the bot will slice it into a grid of 100x100 emojis, ready to be added to your Telegram account.

## Features

- **Media to Emoji**: Converts static images (photos/documents) and animated media (GIFs/videos) into custom emoji grids.
- **Auto-Grid Calculation**: Automatically calculates the best grid size (e.g., 5x5, 3x4) to preserve the original aspect ratio up to 100 tiles.
- **Custom Resizing**: Use the `/resize` command to explicitly specify the number of emojis (must be divisible by 2 or 3).
- **Safe Processing Queue**: Implements a strict background task queue to process one file at a time, preventing Telegram API bans (Flood Control).
- **Task Cancellation**: Users can cancel queued tasks via an inline keyboard button.
- **Analytics Dashboard**: Includes a built-in Basic Auth-protected web dashboard (Flask + Waitress) to view bot usage stats, popular grids, and processing times.
- **Database Support**: Uses SQLite by default for local development and automatically switches to PostgreSQL if a `DATABASE_URL` is provided (perfect for Koyeb, Heroku, etc.).

![dmeo img](https://upwork-usw2-prod-agora-file-storage.s3.us-west-2.amazonaws.com/profile/portfolio/thumbnail/ae770c4ef7a874526c8798b8468fec4c?response-content-disposition=inline%3B%20filename%3D%22image_original%22%3B%20filename%2A%3Dutf-8%27%27image_original&X-Amz-Security-Token=IQoJb3JpZ2luX2VjEK7%2F%2F%2F%2F%2F%2F%2F%2F%2F%2FwEaCXVzLXdlc3QtMiJHMEUCIQCd1JCMJm0adXGccS7w9jmPedaZrSMx13o8V6nkuHHUQQIgZYX6g7hB3KIq77aCi78IE8JbwWiPJB1S%2BedJcobRV7UqkgUIdxAAGgw3Mzk5MzkxNzM4MTkiDODE%2FPalsFDGmzM5pirvBIGrN5CBGJ01Jco0mJl%2Fuhug7%2FweFGkKbprgby0orbbPmbLSq4IxtuHVy72W9J4SqsfsNZcCvNI0%2Bfp09Jr0pzX14zswhmaPg%2Fn5OzG2JfyOJuPuXAGEtj5GfSxy%2Bv2wXhWIkJKMN7z4fDELskLKf9EJ2%2BmTwVhgLY3ZQzR3xRr2fXomlOcaoTK9w49mETwaItaxKt2juojw9g10o6a4nMvVdlREYaEuZPpp9QUf5q3sam4t8rzv%2Bn6m39oLdaw79qXcKillaFy0Fd8Cc5vDgKtgdEhr8f4DqmOLT1LKEaC3ToVl4TBJWYMFKmhZtFxlssLqHawpMmZOUm884aMtuIdpfW4vPQ%2BBIXEYxLM5pv%2F0TzJtf3MB94LXAyoQEFS3zx7%2BfXJM3%2FVG4RwZIj2mGL%2FFhd0RjJZiTirss%2BfYpJCUIrsqxIsnM5pAsG0iDHpkUcsFInvSYGhAglxwJjTap%2BEBPhJnWZG0nkZPx4FVt49hm5w9Ue2HjebRGCZirH5JMk3DvrW3PZMFeyBgZ8lol118tqh5u97tFGXt1KbbHVYlPwGB4P1zUN9XyoZsUtxP1R3NV9vuiUyGPfKqhsba54OoxSQAeflqjlZaBr27ZGgN36Fth0ecUNWAcYsVgmmUYBZdeHLg%2BtRSODWuNfGQ%2FIAMEtMVgaSNzeOl3YIOgRwETdF78zHdvmhVi5uDHVkZax%2FJ1f%2FF3862E4hwZ%2BSb%2BytCInRiE1uxRPvHn%2FOP8x4lJi8yJDdqJtRLC65yYP2LZof8kYPxGAx%2B%2B2ExBYC36jgcsU8nWCUrcv5Bqa%2FAmpa88zkb4wIyKLG4rFteML%2BIMISIy80GOpkBIxxpwN3ZNILTZeFkgZhwpqZRCJznOXZ7XPcsn1X2Qifgk5g0kyzN1%2Fb0K9CIAuIEUObxzF%2FG6Y4XXcOJc15R2nI8FfYEndKWpbOK4KFzbcEE18UYuIJkzZEW%2Bq%2F%2Fy%2B35%2FIAKrS22I5yzgWUHG1LVokAZ2YiXhv7KHbdT0pd2ageZWg3qlAiGSViuZmRnDF9qPQykKTfrXzkw&X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Date=20260312T140050Z&X-Amz-SignedHeaders=host&X-Amz-Expires=1799&X-Amz-Credential=ASIA2YR6PYW543TEBQWL%2F20260312%2Fus-west-2%2Fs3%2Faws4_request&X-Amz-Signature=3ad884714b1cad7dd2c10106e76d98509d2500c87137664367f8d3f92eb249a8)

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
