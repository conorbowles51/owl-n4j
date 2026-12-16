#!/usr/bin/env bash
# install.sh, step "loupe": puts Loupe's start files in LOUPE_PREFIX and writes its settings. An earlier install keeps
# its secrets: without them the data already there cannot be read.
set -euo pipefail
: "${LOUPE_KIT:?}" "${LOUPE_PREFIX:?}" "${LOUPE_DATA:?}" "${LOUPE_PROFILE:?}" "${LOUPE_MODELS:?}"
cp -r "$LOUPE_KIT/loupe/." "$LOUPE_PREFIX/"
chmod 755 "$LOUPE_PREFIX/loupe"
cp "$LOUPE_KIT/models/models.$LOUPE_PROFILE.yaml" "$LOUPE_PREFIX/triage-models.yaml"
install -d -m 755 "$LOUPE_DATA/imports" "$LOUPE_DATA/reference"
# Maps, place names, translation and picture search. On the same disk the files are shared, not stored twice.
if [ -d "$LOUPE_KIT/reference" ]; then
  cp -rl --update=none "$LOUPE_KIT/reference/." "$LOUPE_DATA/reference/" 2>/dev/null || cp -r --update=none "$LOUPE_KIT/reference/." "$LOUPE_DATA/reference/"
fi
(cd "$LOUPE_PREFIX" && ./loupe setup)

set_to(){ # set_to <name> <value>: one line in .env
  local file="$LOUPE_PREFIX/.env" new; new=$(mktemp "$LOUPE_PREFIX/.env.XXXXXX")
  awk -v n="$1" -v v="$2" 'index($0, n "=") == 1 {print n "=" v; done=1; next} {print} END {if (!done) print n "=" v}' "$file" > "$new"
  chmod 600 "$new"; mv "$new" "$file"
}
set_to COMPOSE_PROFILES "$LOUPE_PROFILE,licence"
set_to LOUPE_MODELS_FILE "./models.$LOUPE_PROFILE.json"
set_to LOUPE_OLLAMA_STORE "$LOUPE_MODELS"
set_to LOUPE_IMPORT "$LOUPE_DATA/imports"
set_to LOUPE_DATA "$LOUPE_DATA/reference"
set_to LOUPE_VERSION "$(cat "$LOUPE_KIT/loupe/IMAGE-TAG")"
install -m 755 "$LOUPE_KIT/hooks/loupe-command.sh" /usr/local/bin/loupe
install -m 755 "$LOUPE_KIT/hooks/loupe-triage.sh" /usr/local/bin/loupe-triage
printf 'LOUPE_PREFIX=%q\nLOUPE_DATA=%q\n' "$LOUPE_PREFIX" "$LOUPE_DATA" > /etc/loupe.conf
