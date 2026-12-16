#!/usr/bin/env bash
# Tests send_package.py with curl, the way the client's machine uses it.
set -u
here=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d "${TMPDIR:-/tmp}/send.XXXXXX"); fails=0; PID=""
trap '[ -z "$PID" ] || kill "$PID" 2>/dev/null; rm -rf "$T"' EXIT
ok(){ if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: got '$2', expected '$3'"; fails=$((fails + 1)); fi; }
port=$((20000 + RANDOM % 20000)); mkdir -p "$T/kit" "$T/in"; head -c 30M /dev/urandom > "$T/kit/big"; touch "$T/kit/MANIFEST.sha256.sig"
start(){ python3 -u "$here/send_package.py" "$T/kit" --address 127.0.0.1 --port $port --state "$T/state" "$@" > "$T/log" 2>&1 & PID=$!
  for _ in $(seq 60); do grep -q '^curl' "$T/log" && break; sleep 1; done; CMD=$(grep '^curl' "$T/log"); URL=$(echo "$CMD" | grep -oE 'https://[^ ]+'); }
start
ok "a wrong link finds nothing" "$(curl -sk -o /dev/null -w '%{http_code}' "${URL/install.tar/install.txt}")" 404
ok "a guessed link finds nothing" "$(curl -sk -o /dev/null -w '%{http_code}' "https://127.0.0.1:$port/$(printf 'A%.0s' $(seq 43))/loupe-install.tar")" 404
ok "the root lists nothing" "$(curl -sk "https://127.0.0.1:$port/" | wc -c)" 0
cd "$T/in"; curl -sk -r 0-99 "$URL" -o /dev/null
curl -sk --max-filesize 100000000 --limit-rate 4M --max-time 3 -o loupe-install.tar "$URL"
ok "a broken download leaves a part" "$([ "$(stat -c %s loupe-install.tar)" -lt 30000000 ] && echo part)" part
ok "another machine is refused" "$(curl -sk --interface 127.0.0.2 -o /dev/null -w '%{http_code}' "$URL")" 404
ok "the same command goes on and unpacks" "$(bash -c "$CMD" 2>/dev/null; echo $?)" 0
ok "what arrives is what was sent" "$(cmp "$T/kit/big" loupe-install/big && echo same)" same
for _ in $(seq 30); do kill -0 $PID 2>/dev/null || break; sleep 1; done
ok "the link stops by itself" "$(kill -0 $PID 2>/dev/null && echo running || echo stopped)" stopped
ok "the packed copy is gone" "$(ls "$T" | grep -c sending)" 0
ok "the link is in no log line after the command" "$(grep -v '^curl' "$T/log" | grep -c "$(basename "$(dirname "$URL")")")" 0
start; sed -E 's#sha256//[^"]+#sha256//AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=#; s/--retry 20 --retry-all-errors//' <<< "$CMD" > "$T/other"
rm -f loupe-install.tar; ok "another key in our place stops the download" "$(bash "$T/other" 2>/dev/null; echo $?)" 90
[ "$fails" = 0 ] && echo "All passed." || { cat "$T/log"; echo "$fails failed."; exit 1; }
