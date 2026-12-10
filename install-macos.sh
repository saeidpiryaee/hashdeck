#!/usr/bin/env bash
# HashDeck macOS installer for Apple Silicon.
#
#   curl -fsSL https://raw.githubusercontent.com/saeidpiryaee/hashdeck/main/install-macos.sh | bash
#
# Downloads the latest release, installs HashDeck.app in ~/Applications/HashDeck,
# removes the download quarantine flag and opens the app.
set -euo pipefail

REPO="${HASHDECK_REPO:-saeidpiryaee/hashdeck}"
ASSET="HashDeck-macos.zip"
DEST="${HASHDECK_DIR:-$HOME/Applications/HashDeck}"
LAUNCH=1

for arg in "$@"; do
  case "$arg" in
    --no-launch) LAUNCH=0 ;;
    -h|--help)
      cat <<'EOF'
HashDeck macOS installer (Apple Silicon)

Usage:
  install-macos.sh              download, install and open HashDeck
  install-macos.sh --no-launch  download and install without opening it

Environment:
  HASHDECK_DIR  install directory (default: ~/Applications/HashDeck)
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

if [ "$(uname -s)" != "Darwin" ]; then
  echo "This installer is for macOS." >&2
  echo "Windows and Linux downloads: https://github.com/$REPO/releases/latest" >&2
  exit 1
fi

case "$(uname -m)" in
  arm64) ;;
  x86_64)
    echo "The downloadable HashDeck app is built for Apple Silicon (M1-M4)." >&2
    echo "This Mac reports an Intel processor." >&2
    echo
    echo "Run HashDeck from source instead:" >&2
    echo "  1. Install Python 3.10 or newer from https://www.python.org/downloads/macos/" >&2
    echo "  2. Download the source: https://github.com/$REPO/archive/refs/heads/main.zip" >&2
    echo "  3. Unzip it, then double-click 'Start HashDeck.command'." >&2
    exit 1
    ;;
  *)
    echo "Unsupported processor: $(uname -m)" >&2
    exit 1
    ;;
esac

if ! command -v curl >/dev/null 2>&1; then
  echo "The 'curl' command is missing. It is part of macOS; check your PATH." >&2
  exit 1
fi

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
URL="https://github.com/$REPO/releases/latest/download/$ASSET"

echo
echo "  Downloading $ASSET ..."
curl -fL --retry 3 --retry-delay 2 -o "$TMP_DIR/$ASSET" "$URL"

if [ ! -s "$TMP_DIR/$ASSET" ]; then
  echo "The download failed or produced an empty file." >&2
  exit 1
fi

echo "  Unpacking ..."
mkdir -p "$TMP_DIR/unpacked"
ditto -x -k "$TMP_DIR/$ASSET" "$TMP_DIR/unpacked"

APP_SRC="$TMP_DIR/unpacked/HashDeck/HashDeck.app"
if [ ! -d "$APP_SRC" ]; then
  APP_SRC="$(find "$TMP_DIR/unpacked" -maxdepth 3 -name 'HashDeck.app' -type d | head -1)"
fi
if [ -z "${APP_SRC:-}" ] || [ ! -d "$APP_SRC" ]; then
  echo "The archive did not contain HashDeck.app." >&2
  echo "Download the latest build manually from:" >&2
  echo "  https://github.com/$REPO/releases/latest" >&2
  exit 1
fi

echo "  Installing to $DEST ..."
rm -rf "$DEST"
mkdir -p "$DEST"
ditto "$APP_SRC" "$DEST/HashDeck.app"
if [ -f "$TMP_DIR/unpacked/HashDeck/QUICKSTART-macOS.txt" ]; then
  cp "$TMP_DIR/unpacked/HashDeck/QUICKSTART-macOS.txt" "$DEST/"
fi

# Browsers mark downloads as quarantined. The app is unsigned, so macOS
# would otherwise refuse the first launch.
xattr -dr com.apple.quarantine "$DEST" 2>/dev/null || true
chmod +x "$DEST/HashDeck.app/Contents/MacOS/HashDeck" 2>/dev/null || true

echo
echo "  HashDeck is installed in: $DEST/HashDeck.app"
echo "  The app will also appear in your personal Applications folder."
echo

if [ "$LAUNCH" = "1" ]; then
  echo "  Opening HashDeck. Your browser should open http://127.0.0.1:8787."
  open "$DEST/HashDeck.app"
  echo "  To stop it: gear icon (top right) -> Quit HashDeck."
  echo
  exit 0
fi

echo "  Open it later with:  open \"$DEST/HashDeck.app\""
