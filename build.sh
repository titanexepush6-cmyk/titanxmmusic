#!/usr/bin/env bash
# Exit on error
set -o errexit

echo "Installing Python dependencies..."
pip install -r requirements.txt

echo "Downloading ffmpeg for Linux..."
curl -L https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz | tar -xJ
mkdir -p bin
cp ffmpeg-master-latest-linux64-gpl/bin/ffmpeg bin/
cp ffmpeg-master-latest-linux64-gpl/bin/ffprobe bin/
chmod +x bin/ffmpeg bin/ffprobe
rm -rf ffmpeg-master-latest-linux64-gpl

echo "Build complete."
