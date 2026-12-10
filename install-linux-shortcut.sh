#!/usr/bin/env bash
# Adds HashDeck to the Linux application menu and, when available, the desktop.
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ENTRY="$APPS_DIR/hashdeck.desktop"
mkdir -p "$APPS_DIR"

cat > "$ENTRY" <<EOF
[Desktop Entry]
Type=Application
Name=HashDeck
Comment=Find and configure Antminer, Whatsminer, AvalonMiner and Innosilicon miners
Exec=sh -c 'cd "$APP_DIR" && exec ./start.sh'
Path=$APP_DIR
Icon=$APP_DIR/static/icon.svg
Terminal=false
Categories=Network;Utility;
StartupNotify=true
EOF
chmod +x "$ENTRY"

DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
if [ -n "$DESKTOP_DIR" ] && [ -d "$DESKTOP_DIR" ]; then
  cp "$ENTRY" "$DESKTOP_DIR/HashDeck.desktop"
  chmod +x "$DESKTOP_DIR/HashDeck.desktop"
  # GNOME needs the launcher to be marked as trusted.
  gio set "$DESKTOP_DIR/HashDeck.desktop" metadata::trusted true 2>/dev/null || true
  echo "Desktop shortcut: $DESKTOP_DIR/HashDeck.desktop"
fi

echo "Application menu entry: $ENTRY"
echo "You can now launch HashDeck from your application menu."
