#!/bin/bash
# ================================================================
#   GrabHawk for macOS
#   Double-click this file in Finder. It sets everything up, puts
#   GrabHawk in Applications and opens it.
#   First time only: if macOS won't open it, right-click it > Open.
#   On Windows use "Install on Windows.bat", on Linux "Install on Linux.sh".
# ================================================================
cd "$(dirname "$0")" || exit 1
clear
B=$'\e[1m'; O=$'\e[38;5;208m'; G=$'\e[32m'; N=$'\e[0m'
echo
echo "  ${O}==================================================${N}"
echo "  ${B}   GrabHawk for Mac${N}"
echo "     Download, convert, subtitles and clips"
echo "  ${O}==================================================${N}"
echo
echo "  This takes about 5 to 15 minutes the first time. Keep this window open."
echo

fail() { echo; echo "  Something went wrong: $1"; echo "  Check the internet and double-click \"Install on Mac\" again."; read -r -p "  Press Enter to close." _; exit 1; }
step() { echo "  ${O}[$1/5]${N} $2"; }

# 1. Python 3.10 or newer (installed with Homebrew when Homebrew is there)
PY=""
find_py() { for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then PY="$c"; return; fi; done; }
find_py
if [ -z "$PY" ] && command -v brew >/dev/null 2>&1; then step 1 "Installing Python..."; brew install python@3.12 >/dev/null && find_py; fi
if [ -z "$PY" ]; then
  echo "  GrabHawk needs Python 3.10 or newer. The download page opens now:"
  echo "  install it, then double-click \"Install on Mac\" again."
  open "https://www.python.org/downloads/macos/" 2>/dev/null
  read -r -p "  Press Enter to close." _; exit 1
fi
step 1 "Python is ready ($("$PY" --version))."

# 2. FFmpeg, needed for HD video and clips
if command -v ffmpeg >/dev/null 2>&1; then step 2 "FFmpeg is ready."
elif command -v brew >/dev/null 2>&1; then step 2 "Installing FFmpeg..."; brew install ffmpeg >/dev/null || echo "  FFmpeg did not install; GrabHawk can fetch it later from Settings."
else step 2 "FFmpeg is missing; GrabHawk will offer to fetch it (Settings > Check my setup)."; fi

# 3. Parts, in a private folder so the Mac's own Python is not touched
step 3 "Getting GrabHawk's parts. This is the long step..."
"$PY" -m venv .build-venv || fail "could not make the build folder (.build-venv)"
VPY=".build-venv/bin/python"
"$VPY" -m pip install -U -q --disable-pip-version-check pip >/dev/null
"$VPY" -m pip install -U -q --disable-pip-version-check -r requirements.txt pyinstaller || fail "the parts did not download"

# 4. Build
step 4 "Putting GrabHawk together..."
"$VPY" packaging/stamp_build.py >/dev/null
"$VPY" -m PyInstaller --noconfirm --clean --log-level WARN packaging/GrabHawk.spec || fail "the build stopped"
mkdir -p release && rm -f release/GrabHawk-macOS.zip
ditto -c -k --keepParent dist/GrabHawk.app release/GrabHawk-macOS.zip || fail "could not make the zip"

# 5. Install into Applications and open
step 5 "Putting GrabHawk in Applications..."
DEST="/Applications"; [ -w "$DEST" ] || DEST="$HOME/Applications"; mkdir -p "$DEST"
rm -rf "$DEST/OmniGrab.app" 2>/dev/null   # the copy from before the rename
rm -rf "$DEST/GrabHawk.app" && cp -R dist/GrabHawk.app "$DEST/" || fail "could not copy GrabHawk to $DEST"

echo
echo "  ${G}${B}Done. GrabHawk is in $DEST and opens now.${N}"
echo "  Find it later in Launchpad or Applications."
echo "  To give it to a friend, send release/GrabHawk-macOS.zip"
echo "  (they right-click GrabHawk > Open the first time, as it is not signed yet)."
open "$DEST/GrabHawk.app"
echo
read -r -p "  Press Enter to close this window." _
