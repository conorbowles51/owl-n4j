#!/bin/bash
# Open Autopsy on this desktop.   ./autopsy.sh <evidence folder> <cases folder>
# The evidence is mounted read-only and the program has no network.
set -euo pipefail
[ $# -eq 2 ] || { echo "Use: $0 <evidence folder> <cases folder>"; exit 2; }
evidence=$(realpath -e "$1"); mkdir -p "$2"; cases=$(realpath -e "$2")
case "$cases/" in "$evidence"/*) echo "The cases folder must not lie inside the evidence folder."; exit 2;; esac
[ -n "${DISPLAY:-}" ] || { echo "Run this from a terminal on the desktop: no display was found."; exit 2; }
auth=$(mktemp /tmp/autopsy-auth.XXXXXX); trap 'rm -f "$auth"' EXIT
xauth nlist "$DISPLAY" | sed 's/^..../ffff/' | xauth -f "$auth" nmerge - 2>/dev/null || true
docker run --rm --network none --hostname autopsy --add-host autopsy:127.0.0.1 --shm-size 1g -m "${AUTOPSY_MEMORY:-32g}" \
  -u "$(id -u):$(id -g)" -e HOME=/cases -e DISPLAY -e XAUTHORITY=/tmp/.auth -v "$auth:/tmp/.auth:ro" -v /tmp/.X11-unix:/tmp/.X11-unix:ro \
  -v "$evidence:/evidence:ro" -v "$cases:/cases" "${AUTOPSY_IMAGE:-loupe-autopsy:4.23.1}"
