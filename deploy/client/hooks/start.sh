#!/usr/bin/env bash
# install.sh, step "start": starts everything and waits until it is healthy.
set -euo pipefail
cd "${LOUPE_PREFIX:?}"
unset LOUPE_DATA  # Docker Compose would take it before the line of the same name in .env, and find no maps
./loupe start
./loupe health
echo; loupe licence status
