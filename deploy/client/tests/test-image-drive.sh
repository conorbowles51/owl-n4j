#!/usr/bin/env bash
# Tests image-drive.sh on small loop devices. Needs root, ewf-tools. Usage: sudo bash test-image-drive.sh
set -u
here=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d "${TMPDIR:-/tmp}/image-drive.XXXXXX"); LOOP=""; fails=0
trap 'umount "$T/mnt" 2>/dev/null; [ -z "$LOOP" ] || losetup -d "$LOOP"; rm -rf "$T"' EXIT
ok(){ if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got '$2', expected '$3'"; fails=$((fails + 1)); fi; }
run(){ bash "$here/image-drive.sh" "$@" > "$T/log" 2>&1; echo $?; }
truncate -s 40M "$T/d.raw"; mkfs.ext4 -q "$T/d.raw"; head -c 3M /dev/urandom | dd of="$T/d.raw" bs=1M seek=10 conv=notrunc status=none
want=$(sha256sum "$T/d.raw" | cut -d' ' -f1); LOOP=$(losetup --show -f "$T/d.raw"); mkdir "$T/mnt"
mount "$LOOP" "$T/mnt"
ok "a mounted drive is refused" "$(run "$LOOP" a --out "$T/out")" 1
ok "the refusal says it is in use" "$(grep -c 'is in use' "$T/log")" 1
umount "$T/mnt"; want=$(sha256sum "$T/d.raw" | cut -d' ' -f1)
ok "a drive is copied" "$(run "$LOOP" a --examiner AB --out "$T/out")" 0
ok "the record holds the drive's SHA-256 twice" "$(grep -c "$want" "$T/out/a.txt")" 2
ok "the drive is unchanged" "$(sha256sum "$T/d.raw" | cut -d' ' -f1)" "$want"
ok "the drive was set read-only" "$(blockdev --getro "$LOOP")" 1
ok "the same name is refused" "$(run "$LOOP" a --out "$T/out")" 1
ok "a name with a space is refused" "$(run "$LOOP" 'a b' --out "$T/out")" 1
ok "a file is not a drive" "$(run "$T/d.raw" b --out "$T/out")" 1
root=$(lsblk -nspo NAME "$(findmnt -no SOURCE /)" 2>/dev/null | grep -oE '/dev/[^ ]+' | tail -1)
[ -z "$root" ] || ok "the system's own drive is refused" "$(run "$root" c --out "$T/out")" 1
# a copy damaged after it was written does not pass: ewfverify is replaced by one that damages first
mkdir "$T/bin"; printf '#!/bin/bash\nprintf X | dd of="${@: -1}" bs=1 seek=900000 conv=notrunc status=none\nexec /usr/bin/ewfverify "$@"\n' > "$T/bin/ewfverify"; chmod +x "$T/bin/ewfverify"
ok "a damaged copy is refused" "$(PATH="$T/bin:$PATH" run "$LOOP" d --out "$T/out")" 1
ok "and says not to use it" "$(grep -c 'Do not use it' "$T/log")" 1
[ "$fails" = 0 ] && echo "All passed." || { echo "$fails failed."; exit 1; }
