#!/usr/bin/env bash
# The "loupe" command on the client's machine: loupe start | stop | status | health | logs [PART] | licence ...
#   loupe licence status            the licence, its end date, the last renewal and the offline time left
#   loupe licence activate CODE
#   loupe licence request FILE CODE, then loupe licence install FILE      for a machine with no internet
set -euo pipefail
. /etc/loupe.conf
unset LOUPE_DATA  # .env has its own line of that name, and Docker Compose would take this one first
[ "$(id -u)" = 0 ] || exec sudo -- "$0" "$@"
[ "${1:-}" = licence ] || exec "$LOUPE_PREFIX/loupe" "$@"
shift; [ $# -gt 0 ] || set -- status
cd "$LOUPE_PREFIX"
run(){ docker compose --progress quiet --env-file .env run --rm --no-deps -T "$@"; }
case "$1" in
  request) run -v "$(dirname "$(realpath "$2")"):/hand" licence-agent python -m loupe_licence request "/hand/$(basename "$2")" "${@:3}" ;;
  install) run -v "$(dirname "$(realpath "$2")"):/hand:ro" licence-agent python -m loupe_licence install "/hand/$(basename "$2")" ;;
  *) run licence-agent python -m loupe_licence "$@" ;;
esac
