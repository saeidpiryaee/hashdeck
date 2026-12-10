#!/usr/bin/env bash
# HashDeck launcher for Linux and macOS (run from a terminal or a shortcut).
set -euo pipefail

# Resolve symlinks so `~/.local/bin/hashdeck` works from any directory.
SOURCE="${BASH_SOURCE[0]}"
while [ -L "$SOURCE" ]; do
  DIR="$(cd -P "$(dirname "$SOURCE")" && pwd)"
  SOURCE="$(readlink "$SOURCE")"
  [[ "$SOURCE" != /* ]] && SOURCE="$DIR/$SOURCE"
done
cd "$(cd -P "$(dirname "$SOURCE")" && pwd)"

# A packaged build placed next to this script always wins.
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
  "$PYTHON" -m venv "$VENV"
  "$VENV/bin/python" -m pip install --upgrade pip >/dev/null
  "$VENV/bin/python" -m pip install -r requirements.txt
fi

export PYTHONUNBUFFERED=1
exec "$VENV/bin/python" app.py
