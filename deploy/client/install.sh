#!/usr/bin/env bash
# Installs Loupe and the triage tool on this machine from the folder it sits in. Ubuntu 24.04.
#
#   sudo bash install.sh [--profile rocm|cpu] [--data FOLDER] [--code ACTIVATION-CODE] [--from STEP] [--only STEP]
#                        [--go-anyway] [--no-internet]
#
#   --profile      rocm (the two AMD cards, the default) or cpu
#   --data         where databases, case files, models and drive copies live (default /var/lib/loupe)
#   --code         the activation code we give you; asked for when it is needed
#   --from/--only  start at, or run, one step: files check packages cards drives images models known loupe autopsy
#                  activate start test
#   --go-anyway    continue although the readiness check says STOP
#   --no-internet  take everything from this folder; stop when something is not in it
#
# Safe to run again: every step first looks at what is already there and does only what is missing. It never opens,
# mounts or writes to an evidence drive. Exit 0: done. Exit 3: restart the machine, then run the same command again.
# Anything else: the last lines say what stopped it. The whole output is kept in /var/log/loupe-install.log.
set -Eeuo pipefail

KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX=/opt/loupe; DATA=/var/lib/loupe; PROFILE=rocm; CODE=""; FROM=""; ONLY=""; ANYWAY=0; NET=1
LOG="${LOUPE_INSTALL_LOG:-/var/log/loupe-install.log}"
STEPS=(files check packages cards drives images models known loupe autopsy activate start test)

usage(){ sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }
need(){ [ $# -ge 2 ] && [ -n "$2" ] || { echo "$1 needs a value" >&2; exit 2; }; }
ORIGINAL=("$@")
while [ $# -gt 0 ]; do
  case "$1" in
    --profile) need "$@"; PROFILE=$2; shift 2 ;;
    --data) need "$@"; DATA=$2; shift 2 ;;
    --code) need "$@"; CODE=$2; shift 2 ;;
    --from) need "$@"; FROM=$2; shift 2 ;;
    --only) need "$@"; ONLY=$2; shift 2 ;;
    --go-anyway) ANYWAY=1; shift ;;
    --no-internet) NET=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done
case "$PROFILE" in rocm|cpu) ;; *) echo "--profile is rocm or cpu" >&2; exit 2 ;; esac
case "$DATA" in /*) ;; *) echo "--data is a full path, starting with /" >&2; exit 2 ;; esac
for s in "$FROM" "$ONLY"; do
  [ -z "$s" ] || printf '%s\n' "${STEPS[@]}" | grep -qx -- "$s" || { echo "No step is called $s" >&2; exit 2; }
done
[ "$(id -u)" = 0 ] || { echo "Run this with sudo." >&2; exit 2; }

touch "$LOG"; chmod 600 "$LOG"; # The one-time password goes to the screen, never to the log.
exec > >(tee >(sed -uE 's/^( *Password: ).*/\1(shown once on the screen; not kept here)/' >> "$LOG")) 2>&1
NOW=start
say(){ printf '%s\n' "$*"; }
stop(){ trap - ERR; say ""; say "STOPPED at step '$NOW': $*"; say "Fix that, then run the same command again. Finished steps are not repeated."; sleep 0.2; exit 1; }
restart(){ trap - ERR; say ""; say "RESTART this machine now, then run the same command again: sudo bash $KIT/install.sh ${ORIGINAL[*]:-}"; sleep 0.2; exit 3; }
trap 'stop "a command failed ($BASH_COMMAND). The lines above say why."' ERR
have(){ command -v "$1" >/dev/null 2>&1; }
online(){ [ "$NET" = 1 ] || stop "$1 is not in the install folder, and the install was told to use no internet."; }
wait_for(){ # wait_for <seconds> <what> <command...>
  local limit=$1 what=$2 began=$SECONDS; shift 2
  until "$@" >/dev/null 2>&1; do
    [ $((SECONDS - began)) -lt "$limit" ] || stop "$what did not start within $((limit / 60)) minutes."
    sleep 3
  done
}

# --- the steps --------------------------------------------------------------------------------------------------
step_files(){
  [ -r "$KIT/MANIFEST.sha256" ] && [ -r "$KIT/MANIFEST.sha256.sig" ] && [ -r "$KIT/signing.pub" ] \
    || stop "the install folder is not complete: its signed file list is missing."
  have openssl || stop "openssl is missing. Run: sudo apt install openssl"
  openssl pkeyutl -verify -pubin -inkey "$KIT/signing.pub" -rawin -in "$KIT/MANIFEST.sha256" \
    -sigfile "$KIT/MANIFEST.sha256.sig" >/dev/null 2>&1 || stop "the file list was not signed by us. Do not use this folder."
  say "Signed with key $(openssl pkey -pubin -in "$KIT/signing.pub" -outform DER | sha256sum | cut -c1-16). Compare it with the one in the runbook."
  local n; n=$(wc -l < "$KIT/MANIFEST.sha256")
  say "Checking $n files. This takes a few minutes."
  (cd "$KIT" && sha256sum --check --strict --quiet MANIFEST.sha256) || stop "a file in the install folder is damaged or missing. Run the download command again: it fetches only the files that are not right."
  local extra; extra=$(cd "$KIT" && find . -type f ! -name 'MANIFEST.sha256*' -printf '%P\n' | sort | comm -23 - <(cut -c67- MANIFEST.sha256 | sort))
  [ -z "$extra" ] || stop "the install folder holds files that are not ours: $(echo "$extra" | head -3 | tr '\n' ' ')"
  say "All $n files are as we made them."
}

step_check(){
  local args=(--profile "$PROFILE" --data "$DATA" --out "/var/log/loupe-preflight-$(date -u +%Y%m%d-%H%M%S)")
  [ "$NET" = 1 ] || args+=(--offline)
  [ ! -r "$KIT/activation-host" ] || args+=(--activation-host "$(cat "$KIT/activation-host")")
  if bash "$KIT/preflight.sh" "${args[@]}"; then return; fi
  [ "$ANYWAY" = 1 ] && { say "Continuing because of --go-anyway."; return; }
  stop "the readiness check found something to fix first. It is marked STOP above."
}

# With --data on another disk, the databases and case files Docker keeps go there too. Only before Docker holds anything.
docker_on_data_disk(){
  [ "$DATA" != /var/lib/loupe ] && [ ! -e /etc/docker/daemon.json ] || return 0
  if docker info >/dev/null 2>&1 && [ -n "$(docker images -q; docker ps -aq; docker volume ls -q)" ]; then
    say "Docker already holds data, so it stays on its present disk: $(docker info --format '{{.DockerRootDir}}')"; return 0
  fi
  systemctl stop docker.socket docker containerd
  install -d -m 711 "$DATA/docker" "$DATA/containerd" /etc/docker
  printf '{"data-root": "%s"}\n' "$DATA/docker" > /etc/docker/daemon.json
  sed -i '/^#\{0,1\}root *=/d' /etc/containerd/config.toml 2>/dev/null || true
  { printf 'root = "%s"\n' "$DATA/containerd"; cat /etc/containerd/config.toml 2>/dev/null || true; } > /etc/containerd/config.toml.new
  mv /etc/containerd/config.toml.new /etc/containerd/config.toml
  systemctl start containerd
  say "Docker keeps its data in $DATA."
}
debs(){ ls "$KIT"/packages/"$1"/*.deb >/dev/null 2>&1; }
step_packages(){
  export DEBIAN_FRONTEND=noninteractive
  local tools=(ca-certificates curl gnupg openssl ewf-tools tmux) missing=() p
  for p in "${tools[@]}"; do dpkg -s "$p" >/dev/null 2>&1 || missing+=("$p"); done
  if [ ${#missing[@]} -gt 0 ]; then
    if debs tools; then apt-get install -y --no-install-recommends "$KIT"/packages/tools/*.deb
    else online "A tool (${missing[*]})"; apt-get update; apt-get install -y --no-install-recommends "${missing[@]}"; fi
  fi
  if ! have docker || ! docker compose version >/dev/null 2>&1; then
    if have docker && command -v docker | grep -q /snap/; then stop "Docker came from snap. Run: sudo snap remove docker"; fi
    if debs docker; then apt-get install -y "$KIT"/packages/docker/*.deb
    else
      online "Docker"
      install -m 0755 -d /etc/apt/keyrings
      curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
      gpg --show-keys --with-colons /etc/apt/keyrings/docker.asc | grep -q '^fpr:.*:9DC858229FC7DD38854AE2D88D81803C0EBFCD88:' \
        || stop "Docker's signing key is not the one Docker publishes."
      echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable" > /etc/apt/sources.list.d/docker.list
      apt-get update
      apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    fi
  fi
  docker_on_data_disk
  systemctl enable --now docker
  wait_for 120 Docker docker info
  say "Docker $(docker version --format '{{.Server.Version}}') is running."
}

step_cards(){
  [ "$PROFILE" = rocm ] || { say "No cards are used in this profile."; return; }
  local rocminfo=/opt/rocm/bin/rocminfo
  if [ ! -x "$rocminfo" ] && ! have rocminfo; then
    if debs rocm; then apt-get install -y "$KIT"/packages/rocm/*.deb
    else
      # AMD's published steps for Ubuntu 24.04, ROCm 7.2.4 (read 16 Dec 2026).
      online "AMD ROCm"
      local deb; deb=$(mktemp --suffix=.deb)
      curl -fsSL https://repo.radeon.com/amdgpu-install/7.2.4/ubuntu/noble/amdgpu-install_7.2.4.70204-1_all.deb -o "$deb"
      apt-get install -y "$deb"; rm -f "$deb"; apt-get update
      apt-get install -y python3-setuptools python3-wheel rocm
    fi
  fi
  if [ ! -e /dev/kfd ]; then
    if ! dpkg -s amdgpu-dkms >/dev/null 2>&1; then
      apt-get install -y "linux-headers-$(uname -r)" amdgpu-dkms || stop "AMD's driver could not be installed for kernel $(uname -r)."
      restart
    fi
    stop "AMD's driver is installed but the cards do not answer. If the machine was not restarted since, restart it. Otherwise see 'A card is missing' in the runbook."
  fi
  [ -x "$rocminfo" ] || rocminfo=$(command -v rocminfo)
  local n; n=$("$rocminfo" | grep -cE '^ *Name: +gfx1201 *$' || true)
  [ "$n" -ge 2 ] || stop "ROCm sees $n of the 2 cards. See 'A card is missing' in the runbook."
  say "ROCm sees $n cards."
}

step_drives(){
  # A desktop that mounts a drive as it is plugged in writes to it. This turns that off for every user. A drive can
  # still be mounted by hand.
  cat > /etc/udev/rules.d/99-loupe-no-automount.rules <<'R'
# Loupe: never mount a drive by itself. Mounting an evidence drive changes it. Remove this file to undo.
SUBSYSTEM=="block", ENV{UDISKS_AUTO}="0"
R
  udevadm control --reload 2>/dev/null || true
  if have dconf; then
    install -d /etc/dconf/profile /etc/dconf/db/local.d/locks
    grep -qs 'system-db:local' /etc/dconf/profile/user || printf 'user-db:user\nsystem-db:local\n' > /etc/dconf/profile/user
    printf '[org/gnome/desktop/media-handling]\nautomount=false\nautomount-open=false\n' > /etc/dconf/db/local.d/50-loupe-no-automount
    printf '/org/gnome/desktop/media-handling/automount\n/org/gnome/desktop/media-handling/automount-open\n' > /etc/dconf/db/local.d/locks/50-loupe-no-automount
    dconf update
  fi
  say "Plugged-in drives are no longer mounted by themselves."
}

step_images(){
  # images/images.tsv: file, image name with tag, what it is made of (image-id.sh)
  local file name id loaded=0 at=0 all
  [ -r "$KIT/images/images.tsv" ] || stop "images/images.tsv is missing from the install folder."
  . "$KIT/image-id.sh"
  all=$(grep -vcE '^(#|$)' "$KIT/images/images.tsv")
  while IFS=$'\t' read -r file name id; do
    case "$file" in ''|'#'*) continue ;; esac
    at=$((at + 1))
    if [ "$(image_id "$name")" = "$id" ]; then continue; fi
    say "Loading $at of $all: $name ($(du -h "$KIT/images/$file" | cut -f1))"
    docker load -q -i "$KIT/images/$file" >/dev/null
    [ "$(image_id "$name")" = "$id" ] || stop "$name did not load as we made it."
    loaded=$((loaded + 1))
  done < "$KIT/images/images.tsv"
  say "Program images are in place ($loaded loaded now)."
}

model_ok(){ # model_ok <store> <name> <digest>: it is the version we tested and every part is there in full
  [ -r "$(model_file "$1" "$2")" ] && [ "$(model_digest "$1" "$2")" = "$3" ] && model_complete "$1" "$2"
}
model_store(){ # the folder the models are in: where they were pulled, or our own
  local d
  for d in "${OLLAMA_MODELS:-}" /usr/share/ollama/.ollama/models "$DATA/ollama/models"; do
    [ -n "$d" ] && [ -d "$d/manifests" ] && { echo "$d"; return; }
  done
  echo "$DATA/ollama/models"
}
step_models(){
  local store lock name digest needed gb; store=$(model_store); lock="$KIT/models.$PROFILE.lock"
  . "$KIT/model-files.sh"
  install -d "$store"
  if [ -d "$KIT/models/ollama" ]; then
    say "Copying the models from the install folder to $store"
    cp -rn --no-preserve=ownership "$KIT/models/ollama/." "$store/"
  fi
  while IFS=$'\t' read -r name digest needed gb; do
    case "$name" in ''|'#'*) continue ;; esac
    model_ok "$store" "$name" "$digest" && { say "$name is in place."; continue; }
    if [ "$needed" != yes ]; then say "$name is not here. It is optional, and nothing waits for it."; continue; fi
    online "The model $name"
    have ollama || stop "the model $name is missing. Install Ollama, run: ollama pull $name"
    systemctl start ollama 2>/dev/null || true
    say "Pulling $name, $gb GB"
    ollama pull "$name"
    store=$(model_store)
    model_ok "$store" "$name" "$digest" && continue
    if [ -r "$(model_file "$store" "$name")" ]; then
      stop "the library now holds another version of $name than the one we tested. Tell us before you go on."
    fi
    stop "$name was pulled but is not in $store."
  done < "$lock"
  install -d -m 755 "$DATA/whisper"
  if ls "$KIT"/models/whisper/*.bin >/dev/null 2>&1; then cp -n "$KIT"/models/whisper/*.bin "$DATA/whisper/"; fi
  # The card servers that come with Loupe read these models and hold one card each. The machine's own Ollama would load
  # the same models a second time, and two copies do not fit.
  if systemctl is-active --quiet ollama 2>/dev/null; then
    systemctl disable --now ollama
    say "Stopped the machine's own Ollama service. To put it back: sudo systemctl enable --now ollama"
  fi
}

step_known(){
  install -d -m 755 "$DATA/known"
  local f
  for f in "$KIT"/known/*; do
    [ -e "$f" ] || { say "No known-file list is in the install folder. Every system file will go to the models."; return; }
    [ ! -e "$DATA/known/$(basename "$f")" ] || continue
    cp "$f" "$DATA/known/.part"; mv "$DATA/known/.part" "$DATA/known/$(basename "$f")"
  done
  say "Known-file lists: $(ls "$DATA/known" | tr '\n' ' ')"
}

step_autopsy(){
  if [ ! -r "$KIT/autopsy/install-autopsy.sh" ]; then say "Autopsy is not in the install folder; skipped."; return; fi
  bash "$KIT/autopsy/install-autopsy.sh"
}

# The steps that differ with the version of Loupe are scripts in the install folder.
hook(){ # hook <folder/script> <args...>
  [ -r "$KIT/$1" ] || stop "$1 is missing from the install folder."
  local f=$1; shift
  LOUPE_PREFIX="$PREFIX" LOUPE_DATA="$DATA" LOUPE_PROFILE="$PROFILE" LOUPE_KIT="$KIT" LOUPE_MODELS="$(model_store)" bash "$KIT/$f" "$@"
}
step_loupe(){ install -d -m 755 "$PREFIX" "$DATA" "$DATA/imports" "$DATA/evidence-images" "$DATA/triage-runs"; hook hooks/setup.sh; }
step_activate(){
  if hook hooks/check-licence.sh >/dev/null 2>&1; then say "This machine is already activated."; return; fi
  if [ -z "$CODE" ]; then
    [ -t 0 ] || stop "an activation code is needed. Run again with --code."
    read -r -p "Activation code: " CODE
  fi
  hook hooks/activate.sh "$CODE"
}
step_start(){ hook hooks/start.sh; }
step_test(){ hook hooks/practice.sh; }

# --- run them ---------------------------------------------------------------------------------------------------
say ""; say "Install started $(date -u '+%Y-%m-%d %H:%M') UTC, profile $PROFILE, data in $DATA"
on=0; [ -n "$FROM" ] || on=1
for s in "${STEPS[@]}"; do
  [ "$s" = "$FROM" ] && on=1
  if [ -n "$ONLY" ]; then [ "$s" = "$ONLY" ] || continue; elif [ "$on" = 0 ]; then continue; fi
  NOW=$s; began=$SECONDS
  say ""; say "== $s"
  "step_$s"
  say "-- $s done in $((SECONDS - began)) s"
done
say ""; say "FINISHED. The whole output is in $LOG"; sleep 0.2
