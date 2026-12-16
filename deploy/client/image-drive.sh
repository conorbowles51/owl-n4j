#!/usr/bin/env bash
# Copies one evidence drive into an image file and proves the copy. The drive is only ever read.
#
#   sudo bash image-drive.sh --list
#   sudo bash image-drive.sh /dev/sdX NAME [--examiner INITIALS] [--out FOLDER]
#
# Use a hardware write-blocker. As a second guard this script sets the drive read-only in Linux before it reads
# anything, and refuses a drive that is in use, or that holds this system or the copies.
# It writes NAME.E01, NAME.E02 ... and NAME.txt (hashes, sizes, times), then reads the copy back and compares.
set -Eeuo pipefail
LOUPE_DATA=/var/lib/loupe; [ ! -r /etc/loupe.conf ] || . /etc/loupe.conf
OUT="$LOUPE_DATA/evidence-images"; EXAMINER=""; DRIVE=""; NAME=""
die(){ echo "STOPPED: $*" >&2; exit 1; }
list(){ echo "Drives on this machine. Find yours by its size and model:"; lsblk -dp -e 7,11 -o NAME,SIZE,MODEL,TRAN,RO; }
while [ $# -gt 0 ]; do
  case "$1" in
    --list) list; exit 0 ;;
    --examiner|--out) [ $# -ge 2 ] || die "$1 needs a value"; [ "$1" = --out ] && OUT=$2 || EXAMINER=$2; shift 2 ;;
    -h|--help) sed -n '2,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) if [ -z "$DRIVE" ]; then DRIVE=$1; elif [ -z "$NAME" ]; then NAME=$1; else die "too many words: $1"; fi; shift ;;
  esac
done
[ "$(id -u)" = 0 ] || die "run this with sudo."
[ -n "$DRIVE" ] && [ -n "$NAME" ] || die "name the drive and the copy, for example: sudo bash image-drive.sh /dev/sdb laptop"
[[ "$NAME" =~ ^[A-Za-z0-9._-]+$ ]] || die "use letters, numbers, dots and dashes in the name."
[ -b "$DRIVE" ] || die "$DRIVE is not a drive. $(list)"
case "$(lsblk -dno TYPE "$DRIVE")" in disk|loop) ;; *) die "$DRIVE is one part of a drive. Name the whole drive." ;; esac
command -v ewfacquire >/dev/null || die "ewf-tools is missing. Run the install script first."
install -d "$OUT"
[ -z "$(ls "$OUT/$NAME".E* "$OUT/$NAME.txt" 2>/dev/null)" ] || die "a copy called $NAME is already in $OUT."
[ -z "$(lsblk -no MOUNTPOINTS "$DRIVE" | tr -d '[:space:]')" ] || die "$DRIVE is in use: part of it is mounted. If this is an evidence drive it may have been written to. Unplug it and write that down."
for folder in / "$OUT"; do
  part=$(findmnt -no SOURCE -T "$folder" | sed 's/\[.*//')
  [ -b "$part" ] && lsblk -nspo NAME "$part" | grep -oE '/dev/[^ ]+' | grep -qx "$DRIVE" && die "$DRIVE holds this system or the copies."
done

blockdev --setro "$DRIVE"; for part in $(lsblk -lnpo NAME "$DRIVE" | tail -n +2); do blockdev --setro "$part"; done
[ "$(blockdev --getro "$DRIVE")" = 1 ] || die "$DRIVE could not be set read-only."
size=$(blockdev --getsize64 "$DRIVE"); free=$(df -PB1 "$OUT" | awk 'NR==2{print $4}')
[ "$free" -gt $((size + size / 50)) ] || die "the copy may need $((size / 1000000000)) GB and $OUT has $((free / 1000000000)) GB free."

{ label=$(lsblk -dno MODEL,SERIAL "$DRIVE" | xargs); echo "Drive: ${label:-it gives no model or serial number}"; echo "Size: $size bytes"; echo "Set read-only: yes"
  echo "Started: $(date -u '+%Y-%m-%d %H:%M:%S') UTC"; } > "$OUT/$NAME.txt"
echo "Copying $DRIVE ($(numfmt --to=si "$size")B) to $OUT/$NAME.E01"
ewfacquire -u -q -d sha256 -c deflate:fast -f encase6 -S 4GiB -b 128 -C "$NAME" -E "$NAME" -D "$NAME" -e "${EXAMINER:-not given}" -N "" \
  -m fixed -M physical -t "$OUT/$NAME" -l "$OUT/$NAME.acquire.log" "$DRIVE" > "$OUT/$NAME.acquire.txt" 2>&1 || { tail -5 "$OUT/$NAME.acquire.txt"; die "the drive could not be read to the end. Nothing was written to it. Keep it unplugged and see 'A drive does not read' in the runbook."; }
bad=$(grep -iE 'read error|errors? (at|while)' "$OUT/$NAME.acquire.txt" | head -3 || true)
echo "Reading the copy back"
ewfverify -q -d sha256 "$OUT/$NAME.E01" > "$OUT/$NAME.verify.txt" 2>&1 || { tail -5 "$OUT/$NAME.verify.txt"; die "the copy does not match what was read. Do not use it."; }
# This image format stores the MD5 only, so ewfverify compares that one. The SHA-256 is compared here.
hash_in(){ sed -nE "s/^$1 hash calculated over data:[[:space:]]+([0-9a-f]+).*/\1/p" "$2" | head -1; }
read_sha=$(hash_in SHA256 "$OUT/$NAME.acquire.txt"); copy_sha=$(hash_in SHA256 "$OUT/$NAME.verify.txt")
[ -n "$read_sha" ] && [ "$read_sha" = "$copy_sha" ] || die "the copy does not match what was read. Do not use it."
{ echo "SHA-256 of the drive, as read:  $read_sha"; echo "SHA-256 of the copy, read back: $copy_sha"
  echo "MD5 of both: $(hash_in MD5 "$OUT/$NAME.verify.txt")"; } >> "$OUT/$NAME.txt"
echo "Finished: $(date -u '+%Y-%m-%d %H:%M:%S') UTC" >> "$OUT/$NAME.txt"
[ -z "$bad" ] || { echo "Parts of the drive could not be read: $bad" | tee -a "$OUT/$NAME.txt"; }
chmod 0440 "$OUT/$NAME".E*
echo; cat "$OUT/$NAME.txt"; echo; echo "Copied and checked. Unplug the drive and put it away."
