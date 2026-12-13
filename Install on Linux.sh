#!/usr/bin/env bash
# ================================================================
#   GrabHawk for LINUX (Ubuntu, Debian, Mint, Fedora, Arch...)
#   Open a terminal in this folder and run:   bash "Install on Linux.sh"
#   It sets everything up, adds GrabHawk to your apps menu and opens it.
#   On Windows use "Install on Windows.bat", on a Mac "Install on Mac.command".
# ================================================================
cd "$(dirname "$0")" || exit 1
B=$'\e[1m'; O=$'\e[38;5;208m'; G=$'\e[32m'; N=$'\e[0m'
echo
echo "  ${O}==================================================${N}"
echo "  ${B}   GrabHawk for Linux${N}"
echo "     Download, convert, subtitles and clips"
echo "  ${O}==================================================${N}"
echo
echo "  This takes about 5 to 15 minutes the first time."
echo

fail() { echo; echo "  Something went wrong: $1"; exit 1; }
step() { echo "  ${O}[$1/5]${N} $2"; }
pkg_hint() {   # the right install command for this Linux
  if command -v apt-get >/dev/null; then echo "sudo apt-get install -y $1"
  elif command -v dnf >/dev/null; then echo "sudo dnf install -y $2"
  elif command -v pacman >/dev/null; then echo "sudo pacman -S --noconfirm $3"
  else echo ""; fi; }

# 1. Python 3.10 or newer, with venv
PY=""
for c in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then PY="$c"; break; fi
done
[ -n "$PY" ] || fail "GrabHawk needs Python 3.10 or newer. Install it with: $(pkg_hint python3 python3 python)"
step 1 "Python is ready ($("$PY" --version))."

# 2. FFmpeg, needed for HD video and clips (asks before using sudo)
if command -v ffmpeg >/dev/null 2>&1; then step 2 "FFmpeg is ready."
else
  cmd=$(pkg_hint ffmpeg ffmpeg-free ffmpeg)
  if [ -n "$cmd" ] && [ -t 0 ]; then
    read -r -p "  [2/5] FFmpeg is missing. Install it now with \"$cmd\"? [Y/n] " a
    case "$a" in [nN]*) echo "  Skipped. GrabHawk will remind you in Settings > Check my setup.";; *) $cmd || echo "  FFmpeg did not install; you can add it later.";; esac
  else step 2 "FFmpeg is missing. Add it later with: $cmd"; fi
fi

# 3. Parts, in a private folder so the system Python is not touched
step 3 "Getting GrabHawk's parts. This is the long step..."
"$PY" -m venv .build-venv || fail "could not make .build-venv. Install venv with: $(pkg_hint python3-venv python3 python)"
VPY=".build-venv/bin/python"
"$VPY" -m pip install -U -q --disable-pip-version-check pip >/dev/null
"$VPY" -m pip install -U -q --disable-pip-version-check -r requirements.txt pyinstaller || fail "the parts did not download (check the internet)"

# 4. Build
step 4 "Putting GrabHawk together..."
"$VPY" packaging/stamp_build.py >/dev/null
"$VPY" -m PyInstaller --noconfirm --clean --log-level WARN packaging/GrabHawk.spec || fail "the build stopped"
mkdir -p release && tar -czf release/GrabHawk-Linux.tar.gz -C dist GrabHawk || fail "could not make the archive"

# 5. Install for this user: ~/.local/share/grabhawk, a menu entry and a command
step 5 "Adding GrabHawk to your apps..."
APPDIR="$HOME/.local/share/grabhawk"
# the copy from before the rename (OmniGrab) is taken away; its videos and settings in ~/.omnigrab stay
rm -rf "$HOME/.local/share/omnigrab" "$HOME/.local/share/applications/omnigrab.desktop" "$HOME/.local/share/applications/omnigrab-link.desktop" "$HOME/.local/bin/omnigrab" 2>/dev/null
rm -rf "$APPDIR" && mkdir -p "$APPDIR" "$HOME/.local/share/applications" "$HOME/.local/bin" && cp -a dist/GrabHawk/. "$APPDIR/" || fail "could not copy GrabHawk"
"$VPY" -c "from PIL import Image; Image.open('app/assets/icon.ico').save('$APPDIR/grabhawk.png')" 2>/dev/null
cat > "$HOME/.local/share/applications/grabhawk.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=GrabHawk
Comment=Download, convert, subtitle and clip videos
Exec="$APPDIR/GrabHawk"
Icon=$APPDIR/grabhawk.png
Categories=AudioVideo;Video;
Terminal=false
DESK
ln -sf "$APPDIR/GrabHawk" "$HOME/.local/bin/grabhawk"
cp -a extension "$APPDIR/browser-extension" 2>/dev/null
# grabhawk:// links from the GrabHawk browser button (they only offer the link in the app)
cat > "$HOME/.local/share/applications/grabhawk-link.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=GrabHawk link
Exec="$APPDIR/GrabHawk" --link %u
Icon=$APPDIR/grabhawk.png
MimeType=x-scheme-handler/grabhawk;
NoDisplay=true
Terminal=false
DESK
command -v xdg-mime >/dev/null && xdg-mime default grabhawk-link.desktop x-scheme-handler/grabhawk 2>/dev/null
command -v update-desktop-database >/dev/null && update-desktop-database "$HOME/.local/share/applications" 2>/dev/null

echo
echo "  ${G}${B}Done. GrabHawk is in your apps menu and opens now.${N}"
echo "  You can also start it with the command: grabhawk"
echo "  To give it to a friend, send release/GrabHawk-Linux.tar.gz"
( "$APPDIR/GrabHawk" >/dev/null 2>&1 & ) 2>/dev/null
