#!/bin/bash
# Open Autopsy on this desktop.   ./autopsy.sh <evidence folder> <cases folder>
# With sudo it still runs as you: the word search does not start for the root user.
# The evidence is mounted read-only and the program has no network.
set -euo pipefail
[ $# -eq 2 ] || { echo "Use: $0 <evidence folder> <cases folder>"; exit 2; }
evidence=$(realpath -e "$1"); mkdir -p "$2"; cases=$(realpath -e "$2")
case "$cases/" in "$evidence"/*) echo "The cases folder must not lie inside the evidence folder."; exit 2;; esac
[ -n "${DISPLAY:-}" ] || { echo "Run this from a terminal on the desktop: no display was found."; exit 2; }
uid=${SUDO_UID:-$(id -u)}; gid=${SUDO_GID:-$(id -g)}
[ "$uid" != 0 ] || { echo "Start this as an ordinary user, or with sudo from one."; exit 2; }
[ "$(id -u)" != 0 ] || chown "$uid:$gid" "$cases"
# Drive copies may be readable only by their group; Autopsy gets that group. It can still change nothing: the folder is mounted read-only.
groups=$(stat -c %g "$evidence" "$evidence"/* | sort -nu); more=(); for g in $groups; do more+=(--group-add "$g"); done
if [ "$(id -u)" = 0 ]; then
  # Looked at from inside the folder, as the container sees it: the folders above it may be closed to you.
  # bash's own test, because the test program of newer Ubuntu releases forgets the extra groups.
  cd "$evidence"
  for f in . *; do
    setpriv --reuid "$uid" --regid "$gid" --groups "$(echo $groups | tr ' ' ,)" bash -c '[ -r "$1" ]' _ "./$f" || { echo "Autopsy may not read $evidence/$f: neither you nor its group can."; exit 2; }
  done
else more=(); fi
tmp=$(mktemp -d /tmp/autopsy.XXXXXX); trap 'rm -rf "$tmp"' EXIT; auth=$tmp/auth; touch "$auth"
printf 'root:x:0:0::/root:/bin/bash\ninvestigator:x:%s:%s::/cases:/bin/bash\n' "$uid" "$gid" > "$tmp/passwd"
xauth nlist "$DISPLAY" | sed 's/^..../ffff/' | xauth -f "$auth" nmerge - 2>/dev/null || true
chmod 755 "$tmp"; chmod 644 "$tmp/passwd"; chmod 600 "$auth"; [ "$(id -u)" != 0 ] || chown "$uid:$gid" "$auth"
docker run --rm --network none --hostname autopsy --add-host autopsy:127.0.0.1 --shm-size 1g -m "${AUTOPSY_MEMORY:-32g}" \
  -u "$uid:$gid" ${more[@]+"${more[@]}"} -v "$tmp/passwd:/etc/passwd:ro" -e HOME=/cases -e DISPLAY -e XAUTHORITY=/tmp/.auth -v "$auth:/tmp/.auth:ro" -v /tmp/.X11-unix:/tmp/.X11-unix:ro \
  -v "$evidence:/evidence:ro" -v "$cases:/cases" "${AUTOPSY_IMAGE:-loupe-autopsy:4.23.1}"
