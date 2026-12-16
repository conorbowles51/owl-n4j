#!/usr/bin/env bash
# How fast each model role works on this machine, timed on the practice drives. For preflight.sh --benchmark, after the
# install. Exit 0: every role answered with the pinned model.
#   benchmark.sh --profile cpu|rocm --out FOLDER [--seconds 60]
set -euo pipefail
profile=rocm out=. seconds=60
while [ $# -gt 0 ]; do case "$1" in
  --profile) profile=$2; shift 2 ;; --out) out=$2; shift 2 ;; --seconds) seconds=$2; shift 2 ;;
  *) echo "benchmark.sh does not know $1" >&2; exit 2 ;; esac; done
[ -r /etc/loupe.conf ] || { echo "Loupe is not installed on this machine yet." >&2; exit 1; }
. /etc/loupe.conf
runs="$LOUPE_DATA/triage-runs"
run=$(ls -td "$runs"/practice-*/ 2>/dev/null | head -1 || true)
[ -n "$run" ] || { echo "Run the practice triage first: install.sh --only test" >&2; exit 1; }
cd "$LOUPE_PREFIX"
project=$(sed -n 's/^LOUPE_PROJECT=//p' .env | tail -1); tag=$(sed -n 's/^LOUPE_VERSION=//p' .env | tail -1)
text=ollama vision=ollama
[ "$profile" = rocm ] && { text=ollama-text; vision=ollama-vision; }
mkdir -p "$out"; out=$(realpath "$out")
docker run --rm --network "${project:-loupe}_loupe" \
  -e LOUPE_TEXT_URL="http://$text:11434" -e LOUPE_VISION_URL="http://$vision:11434" -e LOUPE_SPEECH_URL="http://whisper:8080" \
  -e LOUPE_READERS_URL="http://vision:11520" -e LOUPE_MODELS=/models.yaml -e LOUPE_LICENCE_DIR=/var/lib/loupe/licence \
  -v "${project:-loupe}_licence:/var/lib/loupe/licence" -v /etc/machine-id:/run/loupe-host/machine-id:ro \
  -v "$LOUPE_PREFIX/triage-models.yaml:/models.yaml:ro" -v "$runs:/work" -v "$out:/out" \
  "loupe/triage:$tag" bench --samples "/work/$(basename "$run")" --seconds "$seconds" --report /out/benchmark.json
