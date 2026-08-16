#!/usr/bin/env bash
# Add the local bin folder to PATH so discord.py can find ffmpeg
export PATH=$PATH:$(pwd)/bin

# Start the bot
python bot.py
