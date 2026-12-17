#!/usr/bin/env bash
# Run a model server image on a network with no way out and an empty cache, use every reader in it, and count the
# packets it tried to send anywhere but to itself. Not counted: what Linux itself sends when a network card comes up
# (address lookups, and the IPv6 group notice to ff02::16, which cannot leave the local link).
# The listener is a second container in the same network space:
#   printf 'FROM alpine:3.22\nRUN apk add --no-cache tcpdump\n' | docker build -t loupe-nettap:dev -
#   offline-test.sh whisper IMAGE SOUND.wav        offline-test.sh vision IMAGE
set -euo pipefail
kind=$1 image=$2 sound=${3:-}
net=loupe-offline-$$ name=loupe-offline-$$ log=$(mktemp)
trap 'docker rm -f $name-tap $name >/dev/null 2>&1; docker network rm $net >/dev/null 2>&1; rm -f $log' EXIT
docker network create --internal $net >/dev/null
docker create --name $name --network $net --read-only --tmpfs /tmp --tmpfs /root --cpus "${CPUS:-2}" --memory 8g "$image" >/dev/null
docker start $name >/dev/null
docker run -d --rm --name $name-tap --network container:$name --cap-add NET_RAW loupe-nettap:dev \
  tcpdump -i any -nn -l 'not host 127.0.0.1 and not arp and not icmp6 and not igmp and not dst host ff02::16' >/dev/null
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
echo; sleep 2; docker logs $name-tap >"$log" 2>/dev/null
tried=$(grep -c . "$log" || true)
echo "packets to anywhere but itself: $tried"; head -5 "$log"
[ "$tried" = 0 ]
