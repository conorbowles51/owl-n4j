#!/usr/bin/env bash
# install.sh, step "start": starts everything and waits until it is healthy.
set -euo pipefail
cd "${LOUPE_PREFIX:?}"
./loupe start
./loupe health
echo; loupe licence status
