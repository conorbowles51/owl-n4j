#!/usr/bin/env bash
# install.sh, step "activate": binds the licence to this machine.
set -euo pipefail
loupe licence activate "$1" || {
  echo "The code was not accepted, or the activation server was not reached. The line above says which."
  echo "A code works once and for 7 days. Ask us for a new one if it was used or is too old."
  exit 1
}
