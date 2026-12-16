#!/usr/bin/env bash
# Tests send_package.py with curl, the way the client's machine uses it.
set -u
here=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d "${TMPDIR:-/tmp}/send.XXXXXX"); fails=0; PID=""
trap '[ -z "$PID" ] || kill "$PID" 2>/dev/null; rm -rf "$T"' EXIT
ok(){ if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got '$2', expected '$3'"; fails=$((fails + 1)); fi; }
port=$((20000 + RANDOM % 20000)); K=$T/kit; mkdir -p "$K/images" "$T/in"; export LOUPE_WAIT=1
head -c 30M /dev/urandom > "$K/images/big one.tar"; : > "$K/empty"; printf '#!/bin/sh\necho hi\n' > "$K/install.sh"; chmod 755 "$K/install.sh"
sign(){ (cd "$K" && rm -f MANIFEST* && find . -type f ! -name 'MANIFEST.sha256*' -printf '%P\0' | sort -z | xargs -0 sha256sum > "$T/m" && mv "$T/m" MANIFEST.sha256)
  openssl pkeyutl -sign -inkey "$T/key" -rawin -in "$K/MANIFEST.sha256" -out "$K/MANIFEST.sha256.sig"; }
openssl genpkey -algorithm ed25519 -out "$T/key" 2>/dev/null; openssl pkey -in "$T/key" -pubout -out "$K/signing.pub"; sign
start(){ python3 -u "$here/send_package.py" "$K" --address 127.0.0.1 --port $port --state "$T/state" "$@" > "$T/log" 2>&1 & PID=$!
  for _ in $(seq 60); do grep -q '^curl' "$T/log" && break; sleep 1; done; CMD=$(grep '^curl' "$T/log"); URL=$(echo "$CMD" | grep -oE 'https://[^ ]+/get'); URL=${URL%/get}; }
finish(){ kill $PID 2>/dev/null; wait $PID 2>/dev/null; PID=""; }
code(){ curl -sk -o /dev/null -w '%{http_code}' "$@"; }
start
ok "a wrong address finds nothing" "$(code "$URL/install.txt")" 404
ok "a guessed link finds nothing" "$(code "https://127.0.0.1:$port/$(printf 'A%.0s' $(seq 43))/get")" 404
ok "the root lists nothing" "$(curl -sk "https://127.0.0.1:$port/" | wc -c)" 0
ok "a file outside the package is not served" "$(code "$URL/f/99")" 404
cd "$T/in" || exit 1
curl -sk "$URL/get" -o get.sh; ok "another machine is refused" "$(code --interface 127.0.0.2 "$URL/list")" 404
# The session drops half way through the large file, and our side is restarted with a new link.
sed 's/curl -f -k/curl --limit-rate 4M -f -k/' get.sh > slow.sh; timeout 5 bash slow.sh > out 2>&1
P=$(find loupe-install.part -type f -size +1M); ok "a broken download leaves a part" "$([ -n "$P" ] && [ "$(stat -c %s "$P")" -lt 31457280 ] && echo part)" part
A=$(stat -c %s "$P"); finish; start
bash -c "$CMD" > out 2>&1; ok "a new link goes on from that part and finishes" $? 0
for _ in $(seq 70); do kill -0 $PID 2>/dev/null || break; sleep 1; done
ok "the link stops by itself when all is checked" "$(kill -0 $PID 2>/dev/null && echo running || echo stopped)" stopped
ok "what was there is not sent again" "$(python3 - "$T/log" "$A" <<'P'
import re, sys
sent = float(re.search(r'checked it \(([\d.]+) GB', open(sys.argv[1]).read())[1]) * 1e9
print('yes' if sent < 31.5e6 - int(sys.argv[2]) + 1e7 else 'no, %d' % sent)
P
)" yes
ok "what arrives is what was sent" "$(diff -r "$K" loupe-install && echo same)" same
ok "programs stay programs" "$(stat -c %a loupe-install/install.sh)" 755
ok "nothing else is left beside it" "$(ls -d loupe-install.part 2>/dev/null)" ""
ok "the link is in no log line after the command" "$(grep -v '^curl' "$T/log" | grep -c "$(basename "$URL")")" 0
# A file that was damaged on the disk is fetched again, alone.
printf 'x' | dd of="loupe-install/images/big one.tar" bs=1 seek=1000 conv=notrunc 2>/dev/null; start
bash -c "$CMD" > out 2>&1; ok "a damaged file is fetched again" "$? $(cmp "$K/images/big one.tar" "loupe-install/images/big one.tar" && echo same)" "0 same"; finish
# A newer package over an older one.
echo old > loupe-install/left-over; rm "$K/empty"; echo new > "$K/new file"; sign; start
bash -c "$CMD" > out 2>&1; ok "a newer package replaces an older one" "$? $(diff -r "$K" loupe-install && echo same)" "0 same"; finish
# The file list was changed after we signed it.
rm -rf loupe-install; sed -i '1s/^./0/;2s/^./0/' "$K/MANIFEST.sha256"; start
bash -c "$CMD" > out 2>&1; ok "a list we did not sign stops it" "$? $(grep -c 'not signed by us' out)" "1 1"
sed -E 's#sha256//[^"]+#sha256//AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=#' <<< "$CMD" > "$T/other"
ok "another key in our place stops the download" "$(bash "$T/other" 2>/dev/null; echo $?)" 90; finish
[ "$fails" = 0 ] && echo "All passed." || { cat "$T/log" out; echo "$fails failed."; exit 1; }
