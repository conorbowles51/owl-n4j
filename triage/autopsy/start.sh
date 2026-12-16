#!/bin/bash
# Starts Autopsy. The settings are copied once, so a change made in Autopsy stays.
# Off from the start: the modules that run only on Windows, which would otherwise stop every ingest on Linux.
set -e
[ "$(id -u)" != 0 ] || { echo "Autopsy's word search does not start for the root user. Start it as an ordinary user."; exit 2; }
home=${AUTOPSY_HOME:-/cases/.autopsy}
mkdir -p "$home/config"
[ -e "$home/config/ModuleConfig" ] || cp -r /opt/autopsy-settings/. "$home/config/"
exec /opt/autopsy/bin/autopsy -J-Duser.home="$HOME" --nosplash --userdir "$home" "$@"
