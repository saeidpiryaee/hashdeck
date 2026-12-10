#!/usr/bin/env bash
# HashDeck Linux installer.
#
#   curl -fsSL https://raw.githubusercontent.com/saeidpiryaee/hashdeck/main/install.sh | bash
#
# Downloads the latest Linux release, installs it under ~/.local/share/hashdeck,
# adds a `hashdeck` command and a desktop shortcut, then starts the app.
set -euo pipefail

REPO="${HASHDECK_REPO:-saeidpiryaee/hashdeck}"
ASSET="HashDeck-linux.tar.gz"
DEST="${HASHDECK_DIR:-$HOME/.local/share/hashdeck}"
BIN_DIR="${HASHDECK_BIN_DIR:-$HOME/.local/bin}"
LAUNCH=1

for arg in "$@"; do
  case "$arg" in
    --no-launch) LAUNCH=0 ;;
    -h|--help)
      cat <<'EOF'
HashDeck Linux installer

Usage:
  install.sh              download, install and start HashDeck
  install.sh --no-launch  download and install without starting it

Environment:
  HASHDECK_DIR      install directory (default: ~/.local/share/hashdeck)
  HASHDECK_BIN_DIR  command directory (default: ~/.local/bin)
  HASHDECK_SKIP_DESKTOP=1  do not create a desktop shortcut
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

if [ "$(uname -s)" != "Linux" ]; then
  echo "This installer is for Linux. Download the Windows or macOS build from:" >&2
  echo "  https://github.com/$REPO/releases/latest" >&2
  exit 1
fi

case "$(uname -m)" in
  x86_64|amd64) ;;
  *)
    echo "This build is for 64-bit Intel/AMD Linux (x86_64)." >&2
    echo "Your architecture is $(uname -m); please open an issue with your details." >&2
    exit 1
    ;;
esac

command -v tar >/dev/null 2>&1 || {
  echo "The 'tar' command is required. Install it with your package manager." >&2
  exit 1
}

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
URL="https://github.com/$REPO/releases/latest/download/$ASSET"

echo
echo "  Downloading $ASSET ..."
if command -v curl >/dev/null 2>&1; then
  curl -fL --retry 3 --retry-delay 2 -o "$TMP_DIR/$ASSET" "$URL"
elif command -v wget >/dev/null 2>&1; then
  wget -O "$TMP_DIR/$ASSET" "$URL"
else
  echo "Install 'curl' or 'wget' and run this installer again." >&2
  exit 1
fi

if [ ! -s "$TMP_DIR/$ASSET" ]; then
  echo "The download failed or produced an empty file." >&2
  exit 1
fi

mkdir -p "$DEST"
tar -xzf "$TMP_DIR/$ASSET" -C "$DEST"
chmod +x "$DEST/HashDeck" "$DEST/start.sh" 2>/dev/null || true

if [ ! -x "$DEST/HashDeck" ]; then
  echo "The archive did not contain a runnable HashDeck binary." >&2
  echo "Check that the release download is complete and try again." >&2
  exit 1
fi

mkdir -p "$BIN_DIR"
ln -sf "$DEST/start.sh" "$BIN_DIR/hashdeck"

APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
if [ "${HASHDECK_SKIP_DESKTOP:-0}" != "1" ]; then
  mkdir -p "$APPS_DIR"
  cat > "$APPS_DIR/hashdeck.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=HashDeck
Comment=Find and configure Antminer, Whatsminer, AvalonMiner and Innosilicon miners
Exec=sh -c 'cd "$DEST" && exec ./start.sh'
Path=$DEST
Icon=$DEST/static/icon.svg
Terminal=false
Categories=Network;Utility;
StartupNotify=true
EOF
  chmod +x "$APPS_DIR/hashdeck.desktop"

  DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
  if [ -n "$DESKTOP_DIR" ] && [ -d "$DESKTOP_DIR" ]; then
    cp "$APPS_DIR/hashdeck.desktop" "$DESKTOP_DIR/HashDeck.desktop"
    chmod +x "$DESKTOP_DIR/HashDeck.desktop"
    gio set "$DESKTOP_DIR/HashDeck.desktop" metadata::trusted true 2>/dev/null || true
  fi
fi

echo
echo "  HashDeck is installed in: $DEST"
echo "  Command:                  hashdeck"
if [ "${HASHDECK_SKIP_DESKTOP:-0}" != "1" ]; then
  echo "  App menu:                 HashDeck"
fi
echo

if [ "$LAUNCH" = "1" ]; then
  echo "  Starting HashDeck ..."
  # Start it detached so the app keeps running after this terminal closes.
  ( cd "$DEST" && nohup ./start.sh >/dev/null 2>&1 & )

  port="${HASHDECK_PORT:-8787}"
  ready=0
  if command -v curl >/dev/null 2>&1; then
    for _ in $(seq 1 30); do
      if curl -fs --max-time 1 "http://127.0.0.1:$port/api/health" >/dev/null 2>&1; then
        ready=1
        break
      fi
      sleep 0.5
    done
  else
    sleep 2
    ready=1
  fi

  echo
  if [ "$ready" = "1" ]; then
    echo "  HashDeck is running at http://127.0.0.1:$port"
    echo "  Your browser should open it automatically."
  else
    echo "  HashDeck did not answer yet. Start it again with:"
    echo "      $BIN_DIR/hashdeck"
    echo "  If port $port is busy, try:"
    echo "      HASHDECK_PORT=8788 $BIN_DIR/hashdeck"
  fi
  echo "  To stop it: gear icon (top right) -> Quit HashDeck."
  echo
  exit 0
fi

echo "  Start it later with:  $BIN_DIR/hashdeck"
echo "  Or open the HashDeck shortcut in your application menu."
