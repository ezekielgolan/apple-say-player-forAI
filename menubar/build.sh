#!/bin/sh
# Build the Read Aloud menu bar control. Needs the Xcode command line tools and nothing
# else; there is no project file and no package to fetch.
#
#   ./build.sh            compile ReadAloudBar beside this script
#   ./build.sh --run      compile, then start it
#
# To have it there at every login, see login-item.plist beside this file.
set -e
cd "$(dirname "$0")"

if ! command -v swiftc >/dev/null 2>&1; then
  echo "swiftc not found. Install the Xcode command line tools:  xcode-select --install" >&2
  exit 1
fi

swiftc -O ReadAloudBar.swift Icon.swift -o ReadAloudBar
echo "Built $(pwd)/ReadAloudBar"

./ReadAloudBar --selftest || true

if [ "$1" = "--run" ]; then
  pkill -x ReadAloudBar 2>/dev/null || true
  nohup ./ReadAloudBar >/dev/null 2>&1 &
  echo "Running. Look for the speaker in the menu bar."
fi
