#!/usr/bin/env bash
# Records every attempt the running stack makes to reach anything outside its own network. Run as root, here only; it is
# not part of what ships.
#
#   offline-proof.sh start PROJECT FOLDER    watch every running container of the compose project
#   offline-proof.sh stop FOLDER             stop watching and say what was attempted, and which parts restarted meanwhile
#                                            and so were not watched to the end (exit 1 for either)
#   offline-proof.sh selftest PROJECT        show that an attempt from inside the network is seen
#
# The stack's network is internal: nothing can leave it. An attempt would therefore fail without a trace, so each
# container is given a default route to an address that does not exist, and is watched for (1) name lookups of anything
# that is not a part of the stack and (2) packets to an address outside the stack's network. The page's answers to this
# machine's own browser (network "entry") are not counted.
set -euo pipefail
IMAGE=loupe-offline-watch
subnet() { docker network inspect "$1_${2:-loupe}" --format '{{(index .IPAM.Config 0).Subnet}}'; }
built() {
  docker image inspect $IMAGE >/dev/null 2>&1 || printf 'FROM redis:7-alpine\nRUN apk add --no-cache tcpdump iproute2\n' | docker build -t $IMAGE - >/dev/null 2>&1
}

start() {
  local project="$1" out="$2" net entry id name sink
  built; net="$(subnet "$project")"; entry="$(subnet "$project" entry)"; sink="${net%.*.*}.255.250"
  mkdir -p "$out"; rm -f "$out"/*.txt; : > "$out/services"; : > "$out/started"
  for id in $(docker ps -q --filter "label=com.docker.compose.project=$project"); do
    name="$(docker inspect --format '{{index .Config.Labels "com.docker.compose.service"}}' "$id")"
    echo "$name" >> "$out/services"
    echo "$name $id $(docker inspect --format '{{.State.StartedAt}}' "$id")" >> "$out/started"
    docker run -d --rm --name "watch-$project-$name" --label loupe-offline-watch="$project" --network "container:$id" \
      --cap-add NET_ADMIN --cap-add NET_RAW --cpus 0.2 --memory 64m -v "$(readlink -f "$out"):/out" $IMAGE sh -c "
        ip -o route show default | grep -q . || { ip route add default via $sink dev eth0 onlink; ip neigh replace $sink lladdr 02:00:00:00:00:fe dev eth0 nud permanent; }
        exec tcpdump -i any -n -l -T domain '(dst host 127.0.0.11) or (ip and not dst net $net and not dst net $entry and not dst net 127.0.0.0/8 and not dst net 224.0.0.0/4 and not dst host 255.255.255.255)' > /out/$name.txt 2>> /out/watchers.log" >/dev/null
  done
  echo "$project" > "$out/project"; sleep 5
  echo "watching $(docker ps -q --filter "label=loupe-offline-watch=$project" | wc -l) of $(wc -l < "$out/services") containers"
}

attempts() { # names that are not parts of the stack, and packets that were to leave
  local out="$1" file
  for file in "$out"/*.txt; do
    [ "$(basename "$file")" != attempts.txt ] || continue
    grep -hE " (A|AAAA|HTTPS|SRV|PTR)\? " "$file" 2>/dev/null | sed -E 's/.* (A|AAAA|HTTPS|SRV|PTR)\? ([^ ]+)\. .*/\2/' | sort | uniq -c \
      | while read -r n host; do
          grep -qxF "${host%%.*}" "$out/services" && [ "${host#*.}" = "$host" ] && continue
          case "$host" in ollama|whisper|localhost|*.in-addr.arpa) continue ;; esac
          echo "$(basename "$file" | cut -d. -f1) looked up $host ($n)"
        done
    grep -vE "127\.0\.0\.11" "$file" 2>/dev/null | grep -E " IP " | sed -E 's/.* > ([0-9.]+)[:. ].*/\1/' | sort | uniq -c \
      | while read -r n to; do echo "$(basename "$file" | cut -d. -f1) sent to $to ($n)"; done
  done
}

gaps() { # parts restarted or replaced since the watch began: their new network was not watched
  local name id at now
  while read -r name id at; do
    now="$(docker inspect --format '{{.State.StartedAt}}' "$id" 2>/dev/null || echo replaced)"
    [ "$now" = "$at" ] || echo "$name: not watched after it was restarted ($now)"
  done < "$1/started"
}

stop() {
  local out="$1"
  gaps "$out" > "$out/gaps.log"
  docker ps -q --filter "label=loupe-offline-watch=$(cat "$out/project")" | xargs -r docker stop -t 2 >/dev/null
  attempts "$out" > "$out/attempts.txt" || true
  echo "$(wc -l < "$out/services") containers watched, $(wc -l < "$out/attempts.txt") kinds of outbound attempt"; cat "$out/attempts.txt" "$out/gaps.log"
  [ ! -s "$out/attempts.txt" ] && [ ! -s "$out/gaps.log" ]
}

selftest() {
  local out; out="$(mktemp -d)"; start "$1" "$out"
  docker compose -p "$1" exec -T backend python -c "
import socket
for f in (lambda: socket.getaddrinfo('attempt.example', 443), lambda: socket.create_connection(('192.0.2.1', 443), 2)):
    try: f()
    except OSError as e: print('failed, as it should:', e)"
  sleep 2; stop "$out" && { echo "The attempt was NOT seen"; exit 1; } || echo "Both attempts were seen."
  rm -rf "$out"
}

case "${1:-}" in start) start "$2" "$3" ;; stop) stop "$2" ;; selftest) selftest "$2" ;; *) sed -n '2,14p' "$0" ;; esac
