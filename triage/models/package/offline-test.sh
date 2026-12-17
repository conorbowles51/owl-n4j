#!/usr/bin/env bash
# Run a model server image with no way out and an empty cache, use every reader in it, and count what it tries to send
# anywhere but to itself: every name lookup, and every packet to another address.
# On a closed Docker network alone an attempt leaves no trace, because there is no route for it to take. So all other
# addresses are routed to a dead end ("sink") inside the same network space, where the listener sees them. Before the image
# starts, the test makes three attempts of its own (a name, IPv4, IPv6) and stops if the listener misses one.
# Not counted: what Linux itself sends when a network card comes up (address lookups and group notices on the local link).
#   printf 'FROM alpine:3.22\nRUN apk add --no-cache tcpdump\n' | docker build -t loupe-nettap:dev -
#   offline-test.sh whisper IMAGE SOUND.wav        offline-test.sh vision IMAGE
set -euo pipefail
kind=$1 image=$2 sound=${3:-}
net=loupe-offline-$$ name=loupe-offline-$$ tap=loupe-nettap:dev log=$(mktemp)
trap 'docker rm -f $name-tap $name-control $name $name-net >/dev/null 2>&1; docker network rm $net >/dev/null 2>&1; rm -f $log' EXIT
listen() {
  docker run -d --name "$1" --network container:$name-net --cap-add NET_RAW $tap tcpdump -i any -nn -l 'dst host 127.0.0.11 or
    (not net 127.0.0.0/8 and not host ::1 and not arp and not icmp6 and not igmp and not dst host ff02::16)' >/dev/null
  for _ in $(seq 120); do docker logs "$1" 2>&1 | grep -q "listening on" && return; sleep 1; done
  echo "The listener did not start."; exit 2
}
docker network create --internal $net >/dev/null
docker run -d --name $name-net --network $net --cap-add NET_ADMIN $tap sh -c '
  ip link add sink type dummy; ip addr add 198.18.0.1/32 dev sink; ip -6 addr add fd00:5c::1/128 dev sink; ip link set sink up
  ip route add default dev sink; ip -6 route add default dev sink; exec sleep 86400' >/dev/null
sleep 3
listen $name-control
docker exec $name-net sh -c 'nslookup -timeout=2 example.org; nc -w 2 203.0.113.9 80; nc -w 2 2001:db8::9 443' </dev/null >/dev/null 2>&1 || true
sleep 3; docker logs $name-control >"$log" 2>/dev/null; docker rm -f $name-control >/dev/null
for seen in '> 127.0.0.11' '> 203.0.113.9.80' '> 2001:db8::9.443'; do
  grep -qF "$seen" "$log" || { echo "The listener missed the test's own attempt ($seen), so a count of 0 would prove nothing."; exit 2; }
done
echo "control: the listener saw the test's own name lookup, IPv4 and IPv6 attempts"
listen $name-tap
docker run -d --name $name --network container:$name-net --read-only --tmpfs /tmp --tmpfs /root --cpus "${CPUS:-2}" --memory 8g "$image" >/dev/null
inside() { docker exec $name "$@"; }
if [ "$kind" = whisper ]; then
  for _ in $(seq 90); do inside curl -fsS -m 5 http://127.0.0.1:8080/ >/dev/null 2>&1 && break; sleep 2; done
  docker exec -i $name sh -c 'cat > /tmp/a.wav' < "$sound"
  inside curl -fsS -F file=@/tmp/a.wav -F vad=true -F response_format=json http://127.0.0.1:8080/inference
else
  for _ in $(seq 150); do inside python3 -c "import urllib.request as u;u.urlopen('http://127.0.0.1:11520/health',timeout=5)" 2>/dev/null && break; sleep 4; done
  inside python3 -c "
import json,urllib.request as u
print(u.urlopen('http://127.0.0.1:11520/health',timeout=30).read().decode())
print(u.urlopen(u.Request('http://127.0.0.1:11520/bench?seconds=${SECONDS_EACH:-5}',data=b'',method='POST'),timeout=3600).read().decode())"
fi
echo; sleep 3; docker logs $name-tap >"$log" 2>/dev/null
[ "$(docker inspect -f '{{.State.Running}}' $name-tap)" = true ] || { echo "The listener stopped before the end."; exit 2; }
tried=$(grep -c . "$log" || true)
echo "attempts to reach anything but itself: $tried"; head -20 "$log"
[ "$tried" = 0 ]
