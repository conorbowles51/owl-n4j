#!/usr/bin/env bash
# Builds the triage image.
#   LICENCE_VALUES=values.json RELEASE_KEY=release.key triage/build.sh loupe/triage:VERSION     the image that ships
#   LICENCE=off triage/build.sh loupe-triage:dev                                                for our own tests
# values.json comes from licence/tools/values.py. The key is read as a build secret: it is in no layer and no log.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
tag=${1:?name the image}; LICENCE=${LICENCE:-on}; label=off; secrets=()
if [ "$LICENCE" = on ]; then
  [ -z "$(git status --porcelain --untracked-files=no -- triage backend/loupe_licence licence)" ] || { echo "Commit first: an image names the commit it was made from." >&2; exit 1; }
  secrets=(--secret "id=licence_values,src=${LICENCE_VALUES:?}" --secret "id=release_key,src=${RELEASE_KEY:?}"); label=checked
fi
docker build --provenance=false -f triage/Dockerfile --build-arg LICENCE="$LICENCE" "${secrets[@]}" \
  --label loupe.licence="$label" --label loupe.commit="$(git rev-parse HEAD)" -t "$tag" .
