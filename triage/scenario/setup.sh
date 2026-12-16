#!/usr/bin/env bash
# Install what the build needs. Usage: setup.sh TOOLS_DIR CACHE_DIR   (root; Ubuntu 24.04 or later)
set -euo pipefail
tools=$1 cache=$2 here=$(cd "$(dirname "$0")" && pwd)
apt-get install -y --no-install-recommends sleuthkit ewf-tools ntfs-3g exfatprogs exfat-fuse libimage-exiftool-perl faketime 7zip ffmpeg python3-venv curl
mkdir -p "$tools" "$cache"/{photos,voices,fonts}
[ -d "$tools/venv" ] || python3 -m venv "$tools/venv"
"$tools/venv/bin/pip" install -q -r "$here/requirements.txt"
PLAYWRIGHT_BROWSERS_PATH="$tools/browsers" "$tools/venv/bin/python" -m playwright install chromium-headless-shell
(cd "$cache/voices" && for v in en_US-lessac-medium en_US-ryan-medium en_US-amy-medium en_US-joe-medium en_US-kusal-medium es_MX-claude-high; do
  [ -f "$v.onnx" ] || "$tools/venv/bin/python" -m piper.download_voices "$v"; done)
for f in "caveat Caveat%5Bwght%5D.ttf" "roboto Roboto%5Bwdth,wght%5D.ttf" "robotomono RobotoMono%5Bwght%5D.ttf"; do
  set -- $f; [ -f "$cache/fonts/$1.ttf" ] || curl -sfL -o "$cache/fonts/$1.ttf" "https://raw.githubusercontent.com/google/fonts/main/ofl/$1/$2"; done
"$tools/venv/bin/python" "$here/fetch_photos.py" --cache "$cache/photos" --from "$here/photos.json"
echo "Ready. Set PLAYWRIGHT_BROWSERS_PATH=$tools/browsers before you run build.py."
