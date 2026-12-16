#!/usr/bin/env bash
# install.sh, step "activate": exits 0 when this machine already holds a valid licence.
exec loupe licence status
