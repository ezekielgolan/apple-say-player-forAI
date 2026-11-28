#!/bin/sh
# Installs the Read Aloud player into ~/apple-say-player (macOS only).
set -e
[ "$(uname)" = "Darwin" ] || { echo "This player needs macOS (it uses the 'say' command)."; exit 1; }
command -v python3 >/dev/null || { echo "python3 is required. Install it from python.org or with 'xcode-select --install'."; exit 1; }
DIR="${1:-$HOME/apple-say-player}"
mkdir -p "$DIR"
curl -fsSL https://raw.githubusercontent.com/ezekielgolan/apple-say-player-forAI/main/readaloud.py -o "$DIR/readaloud.py"
echo "Installed: $DIR/readaloud.py"
echo "Try it:    echo 'Hello from the read aloud player.' | python3 $DIR/readaloud.py -"
