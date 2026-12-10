#!/bin/bash
# HashDeck launcher for macOS - double-click this file in Finder.
cd "$(dirname "$0")" || exit 1

if [ -x "./HashDeck" ]; then
  exec "./HashDeck"
fi
if [ -x "./HashDeck.app/Contents/MacOS/HashDeck" ]; then
  exec "./HashDeck.app/Contents/MacOS/HashDeck"
fi

PYTHON="${PYTHON:-python3}"
VENV=".venv"

if [ ! -x "$VENV/bin/python" ]; then
  echo "First run: setting up HashDeck in $VENV ..."
  "$PYTHON" -m venv "$VENV" || {
    echo
    echo "Python 3 was not found. Install it from https://www.python.org/downloads/macos/"
    echo "and then double-click this file again."
    read -r -p "Press Return to close..."
    exit 1
  }
  "$VENV/bin/python" -m pip install --upgrade pip >/dev/null
  "$VENV/bin/python" -m pip install -r requirements.txt
fi

export PYTHONUNBUFFERED=1
exec "$VENV/bin/python" app.py
