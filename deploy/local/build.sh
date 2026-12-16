#!/usr/bin/env bash
# Builds Loupe's images for a client's machine and saves them to files. Nothing is pushed to any registry.
#
#   deploy/local/build.sh images            build and save every image into $OUT/images
#   deploy/local/build.sh images backend    only those named: backend engine web postgres neo4j redis chromadb clamav
#                                           ollama whisper whisper-vulkan vision
#   deploy/local/build.sh manifest          $OUT/MANIFEST.sha256 over every file there, signed ($OUT/MANIFEST.sha256.sig)
#
# Settings (environment):
#   OUT              where the files go (never in the repository)
#   LOUPE_VERSION    the images' tag; default: the commit's first 12 characters
#   BUILDER          the buildx builder; a limited one keeps this server responsive
#   LICENCE          on (default) or off, for our own tests only
#   LICENCE_VALUES   public values file, RELEASE_KEY the private key that signs shipped files and the manifest.
#                    The key is read by the build as a secret: it is in no image, log or file this script writes.
#   PROFILE          cpu or rocm: which Ollama image is saved
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/../.."
OUT="${OUT:?set OUT to a folder outside the repository}"
BUILDER="${BUILDER:-default}"
LICENCE="${LICENCE:-on}"
PROFILE="${PROFILE:-cpu}"
SHA="$(git rev-parse HEAD)"
VERSION="${LOUPE_VERSION:-${SHA:0:12}}"
case "$OUT" in "$PWD"|"$PWD"/*) echo "OUT must be outside the repository" >&2; exit 1 ;; esac
mkdir -p "$OUT/images"

if [ -n "$(git status --porcelain --untracked-files=no -- backend evidence-engine frontend_v2 shared licence deploy/local)" ]; then
  [ "$LICENCE" = off ] || { echo "Commit first: an image names the commit it was made from." >&2; exit 1; }
fi

save() { # save <image>: one file per image; its layers are already compressed, and "docker load" needs no other tool
  local file="$OUT/images/$(basename "$1").tar"
  docker save "loupe/$1:$VERSION" -o "$file.part" && mv "$file.part" "$file"
  echo "$1: $(du -h "$file" | cut -f1)"
}

ours() { # ours <target>
  local secrets=()
  if [ "$LICENCE" = on ]; then
    secrets=(--secret "id=licence_values,src=${LICENCE_VALUES:?}" --secret "id=release_key,src=${RELEASE_KEY:?}")
  fi
  docker buildx build --builder "$BUILDER" --provenance=false -f deploy/local/loupe.Dockerfile --target "$1" \
    --build-arg LICENCE="$LICENCE" --build-arg LOUPE_SHA="$SHA" --build-arg NATIVE_JOBS="${NATIVE_JOBS:-2}" \
    "${secrets[@]}" -t "loupe/$1:$VERSION" --load .
}

support() { # support <target> [arguments]
  local target="$1"; shift
  docker build --provenance=false -f deploy/local/support.Dockerfile --target "$target" "$@" deploy/local
}

same() { docker image inspect "$2" >/dev/null 2>&1 || docker pull -q "$2"; docker tag "$2" "loupe/$1:$VERSION"; }

made() { # made <name> <image another script built here>
  docker image inspect "$2" >/dev/null 2>&1 || { echo "$2 is not built yet (triage/models/package)" >&2; exit 1; }
  docker tag "$2" "loupe/$1:$VERSION"
}

image() {
  case "$1" in
    backend|engine|web) ours "$1" ;;
    postgres) same postgres postgres:16 ;;
    redis) same redis redis:7-alpine ;;
    chromadb) same chromadb chromadb/chroma:1.4.0 ;;
    neo4j) support neo4j -t "loupe/neo4j:$VERSION" ;;
    clamav) support clamav --no-cache -t "loupe/clamav:$VERSION" ;;  # no cache: today's definitions
    ollama) [ "$PROFILE" = rocm ] && same ollama ollama/ollama:0.40.22-rocm || same ollama ollama/ollama:0.40.22 ;;
    # Speech and picture readers with their model files inside: triage/models/package makes them.
    whisper) made whisper loupe-whisper:cpu-full ;;
    whisper-vulkan) made whisper-vulkan loupe-whisper:vulkan-full ;;
    vision) made vision "loupe-vision:${VISION_BUILD:-cpu}-full" ;;
    *) echo "unknown image $1" >&2; exit 1 ;;
  esac
}

manifest() {
  ( cd "$OUT" && find . -type f ! -name 'MANIFEST.sha256*' ! -name '*.part' -printf '%P\0' | sort -z | xargs -0 sha256sum > MANIFEST.sha256 )
  openssl pkeyutl -sign -rawin -inkey "${RELEASE_KEY:?}" -in "$OUT/MANIFEST.sha256" -out "$OUT/MANIFEST.sha256.sig"
  openssl pkey -in "$RELEASE_KEY" -pubout -out "$OUT/signing.pub"
  openssl pkeyutl -verify -rawin -pubin -inkey "$OUT/signing.pub" -in "$OUT/MANIFEST.sha256" -sigfile "$OUT/MANIFEST.sha256.sig"
}

case "${1:-}" in
  images)
    shift
    speech=whisper; [ "$PROFILE" = rocm ] && speech=whisper-vulkan
    [ $# -gt 0 ] || set -- postgres redis chromadb neo4j clamav "$speech" vision ollama web engine backend
    for name in "$@"; do image "$name"; [ "${SAVE:-1}" = 0 ] || save "$name"; done ;;
  manifest) manifest ;;
  *) sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//' ;;
esac
