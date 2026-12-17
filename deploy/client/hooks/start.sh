#!/usr/bin/env bash
# install.sh, step "start": starts everything and waits until it is healthy.
set -euo pipefail
cd "${LOUPE_PREFIX:?}"
unset LOUPE_DATA  # Docker Compose would take it before the line of the same name in .env, and find no maps
./loupe start
if grep -q '^COMPOSE_PROFILES=.*rocm' .env; then
  echo "Loading each model onto its card and asking it one question. The first time takes some minutes."
  ./loupe health --ask  # also says when a model does not fit on its card
else ./loupe health; fi
echo; loupe licence status
