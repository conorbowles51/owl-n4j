#!/usr/bin/env bash
# Fetch the vision readers' model files named in weights.lock and check each one. Run where the install package is made;
# the installed machine never downloads anything.   get-weights.sh <folder>
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd); to=${1:?where to put the weights}
while read -r sha path url; do
  [[ -z $sha || $sha == \#* ]] && continue
  mkdir -p "$(dirname "$to/$path")"
  if [[ -f $to/$path ]] && echo "$sha  $to/$path" | sha256sum --check --status; then echo "have $path"; continue; fi
  curl --fail --location --silent --show-error --retry 5 --retry-all-errors --continue-at - --output "$to/$path.part" "$url"
  echo "$sha  $to/$path.part" | sha256sum --check --status || { echo "$path is not the file weights.lock names" >&2; rm -f "$to/$path.part"; exit 1; }
  mv "$to/$path.part" "$to/$path"; echo "got $path"
done < "$here/weights.lock"
