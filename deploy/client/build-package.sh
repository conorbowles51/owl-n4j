#!/usr/bin/env bash
# Makes the install package: one folder with everything that travels to the client's machine, its file list signed by
# us. Run on our server, as root.
#
#   sudo bash deploy/client/build-package.sh --contents CONTENTS --out FOLDER --tag VERSION [--allow-unhardened]
#
# CONTENTS lists what goes in, one line each (words separated by tabs, # for a comment):
#   image   <image name with tag>   [name in the package]   saved into images/ (Docker keeps the layers compressed)
#   copy    <file or folder>    <path in the package>  a path that does not start with / is taken from this repo
#
# Our own images must pass the licence check that is built into them; --allow-unhardened skips that,
# for a rehearsal of the package only. Safe to run again: an image already saved is not saved twice.
set -Eeuo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
KEY="${LOUPE_PACKAGE_KEY:-/root/.config/loupe-release/package-signing.key}"
CONTENTS=""; OUT=""; HARDENED=1; TAG=""
die(){ echo "STOPPED: $*" >&2; exit 1; }
trap 'die "a command failed: $BASH_COMMAND"' ERR
while [ $# -gt 0 ]; do
  case "$1" in
    --contents) CONTENTS=$2; shift 2 ;;
    --out) OUT=$2; shift 2 ;;
    --tag) TAG=$2; shift 2 ;;
    --allow-unhardened) HARDENED=0; shift ;;
    *) die "unknown option: $1" ;;
  esac
done
[ -r "$CONTENTS" ] && [ -n "$OUT" ] && [ -n "$TAG" ] || die "use --contents FILE --out FOLDER --tag VERSION"
case "$OUT" in "$REPO"/*) die "the package never goes inside the repo" ;; esac
. "$REPO/deploy/client/image-id.sh"
licensed(){ # the licence check is switched on inside this image
  docker run --rm --network none --entrypoint python3 "$1" -c 'import sys; sys.path[:0] = ["/backend", "/app", "/opt/app"]
from loupe_licence import _build
sys.exit(0 if _build.ENFORCED is True else 1)' >/dev/null 2>&1
}
if [ ! -r "$KEY" ]; then
  install -d -m 700 "$(dirname "$KEY")"
  (umask 077; openssl genpkey -algorithm ed25519 -out "$KEY")
  echo "Made a signing key. It stays on this server: $KEY"
fi

umask 022
mkdir -p "$OUT/images" "$OUT/loupe"; rm -f "$OUT"/MANIFEST.sha256*
for f in install.sh preflight.sh image-drive.sh image-id.sh model-files.sh models.rocm.lock models.cpu.lock RUNBOOK.md; do install -m 644 "$REPO/deploy/client/$f" "$OUT/$f"; done
: > "$OUT/images/.list"
while IFS=$'\t' read -r kind from to; do
  from=${from//@TAG@/$TAG}
  case "$kind" in
    ''|'#'*) ;;
    image)
      docker image inspect "$from" >/dev/null 2>&1 || die "no image called $from"
      if [ -n "${to:-}" ]; then to=${to//@TAG@/$TAG}; docker tag "$from" "$to"; from=$to; fi
      case "$from" in loupe/backend:*|loupe/engine:*|loupe/triage:*) [ "$HARDENED" = 0 ] || licensed "$from" || die "$from runs without a licence" ;; esac
      id=$(image_id "$from"); file="$(echo "$from" | sed 's,/,_,g; s,:,-,g')-${id:0:12}.tar"
      if [ ! -e "$OUT/images/$file" ]; then
        echo "Saving $from"
        docker save -o "$OUT/images/.part" "$from"
        mv "$OUT/images/.part" "$OUT/images/$file"
      fi
      printf '%s\t%s\t%s\n' "$file" "$from" "$id" >> "$OUT/images/.list" ;;
    copy)
      [ -n "$to" ] || die "no place in the package given for $from"
      case "$from" in /*) ;; *) from="$REPO/$from" ;; esac
      [ -e "$from" ] || die "not found: $from"; to=${to%/}
      if [ -d "$from" ]; then mkdir -p "$OUT/$to"; rsync -a --no-owner --no-group --delete --exclude __pycache__ --exclude .git "$from/" "$OUT/$to/"
      else mkdir -p "$(dirname "$OUT/$to")"; rsync -a --no-owner --no-group "$from" "$OUT/$to"; fi ;;
    *) die "line not understood: $kind" ;;
  esac
done < "$CONTENTS"
mv "$OUT/images/.list" "$OUT/images/images.tsv"; echo "$TAG" > "$OUT/loupe/IMAGE-TAG"
for f in "$OUT"/images/*.tar; do  # an image from an earlier build does not travel
  [ -e "$f" ] || continue
  cut -f1 "$OUT/images/images.tsv" | grep -qx "$(basename "$f")" || rm -f "$f"
done

# A secret or a piece of case data must never be in here.
found=$(grep -rIlE --exclude-dir=images --exclude-dir=known 'BEGIN [A-Z ]*PRIVATE KEY|sk-[A-Za-z0-9_-]{32,}|AIza[0-9A-Za-z_-]{30,}' "$OUT" || true)
[ -z "$found" ] || die "a file holds what looks like a secret: $found"
chmod -R u=rwX,go=rX "$OUT"
{ git -C "$REPO" rev-parse HEAD; date -u '+%Y-%m-%dT%H:%MZ'; } | paste -sd' ' > "$OUT/VERSION"
openssl pkey -in "$KEY" -pubout -out "$OUT/signing.pub"
echo "Hashing the package"
(cd "$OUT" && find . -type f ! -name 'MANIFEST.sha256*' -printf '%P\0' | sort -z | xargs -0 sha256sum > MANIFEST.sha256)
openssl pkeyutl -sign -inkey "$KEY" -rawin -in "$OUT/MANIFEST.sha256" -out "$OUT/MANIFEST.sha256.sig"
echo "Package: $OUT, $(wc -l < "$OUT/MANIFEST.sha256") files, $(du -sh "$OUT" | cut -f1)"
echo "Signed with key $(openssl pkey -in "$KEY" -pubout -outform DER | sha256sum | cut -c1-16). This goes in the runbook's step 3 and to the client by another route than the package."
