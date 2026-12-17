#!/usr/bin/env bash
# Triage on this machine. The drive copies are only read; nothing here has a way out to the internet.
#
#   sudo loupe-triage run NAME --brief FILE DRIVE [DRIVE ...]    read the copies and order the files; DRIVE is the
#                                                               name the copy was given, for example: laptop
#   sudo loupe-triage report NAME                               write the report again and show its address
#   sudo loupe-triage send NAME --top 200                       put chosen files where Loupe can import them; or
#                                                               --pick FILE, the selection saved from the report
#   sudo loupe-triage verify NAME                               hash the copies again and check the record of the run
#
#   sudo loupe-triage order NAME --brief FILE                   order the files by another brief; no drive is read again
#   sudo loupe-triage speed FOLDER                              time each model on sample files, for a forecast
#
# A run that was stopped goes on from where it was when the same command is given again.
set -euo pipefail
. /etc/loupe.conf
say(){ sed -n '4,15p' "$0" | sed 's/^# \{0,1\}//'; }
die(){ echo "Not done: $*" >&2; exit 1; }
[ $# -ge 2 ] || { say; exit 2; }
[ "$(id -u)" = 0 ] || die "run this with sudo."
what=$1; name=$2; shift 2
[ "$what" = speed ] || [[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || die "use letters, numbers, dots and dashes in the name of the run."
images="${LOUPE_TRIAGE_IMAGES:-$LOUPE_DATA/evidence-images}"; runs="$LOUPE_DATA/triage-runs"
here=$PWD; full(){ case "$1" in /*) echo "$1" ;; *) echo "$here/$1" ;; esac; }
cd "$LOUPE_PREFIX"
port=${LOUPE_REPORT_PORT:-8090}
project=$(sed -n 's/^LOUPE_PROJECT=//p' .env | tail -1); tag=$(sed -n 's/^LOUPE_VERSION=//p' .env | tail -1)
text=ollama; vision=ollama
grep -q '^COMPOSE_PROFILES=.*rocm' .env && { text=ollama-text; vision=ollama-vision; }
box="loupe-triage-$(basename "$name")"
free(){ # a run whose window was closed may still be going
  [ -z "$(docker ps -q --filter "name=^$box(-reader)?$")" ] || die "this run is still going. Watch it: sudo docker logs -f $(docker ps --filter "name=^$box(-reader)?$" --format '{{.Names}}')"
  docker rm "$box" "$box-reader" >/dev/null 2>&1 || true  # left behind when the machine lost power; one that runs is not removed
}
tool(){
  free
  docker run --rm --name "$box" --network "${project:-loupe}_loupe" \
    -e LOUPE_TEXT_URL="http://$text:11434" -e LOUPE_VISION_URL="http://$vision:11434" -e LOUPE_SPEECH_URL="http://whisper:8080" -e LOUPE_READERS_URL="http://vision:11520" \
    -e LOUPE_MODELS=/etc/loupe-triage-models.yaml -v "$LOUPE_PREFIX/triage-models.yaml:/etc/loupe-triage-models.yaml:ro" \
    -e TRIAGE_OPERATOR="${SUDO_USER:-root}" -e LOUPE_LICENCE_DIR=/var/lib/loupe/licence -v "${project:-loupe}_licence:/var/lib/loupe/licence" \
    -v /etc/machine-id:/run/loupe-host/machine-id:ro \
    -v "$images:/evidence:ro" -v "$LOUPE_DATA/known:/known:ro" -v "$runs:/work" "${extra[@]}" "loupe/triage:$tag" "$@"
}
extra=(); reports=/var/log
engine(){ # Loupe's own reader, in its own image with its own settings and models
  free
  (unset LOUPE_DATA; docker compose --progress quiet --env-file .env run --rm --no-deps -T --name "$box-reader" -v "$runs:/work" engine "$@")
}
models(){ # what the models do after the drives are read; each part goes on where it stopped
  tool list --out "/work/$name"
  echo "Reading with Loupe's own reader: $(wc -l < "$runs/$name/documents/list.jsonl") files"
  engine python -m app.read_file --list "/work/$name/documents/list.jsonl"
  tool read --out "/work/$name"
  tool rank --out "/work/$name"
}
show(){ # the report, for browsers on this machine only: the browser that comes with Ubuntu cannot open files outside the home folder
  docker rm -f loupe-triage-report >/dev/null 2>&1 || true
  docker run -d --name loupe-triage-report --restart unless-stopped --network "${project:-loupe}_entry" -p "127.0.0.1:$port:8090" \
    --read-only --cap-drop ALL --security-opt no-new-privileges:true -v "$runs/$name:/run-folder:ro" --user 0 --entrypoint python3 \
    "loupe/triage:$tag" -m http.server 8090 --directory /run-folder >/dev/null
  echo "The report is at http://127.0.0.1:$port/report/review.html in a browser on this machine."
}
brief_file(){ brief=$(full "$1"); [ -r "$brief" ] || die "the brief $1 cannot be read."; extra=(-v "$brief:/brief.yaml:ro"); }
case "$what" in
  run)
    brief=""; list=()
    while [ $# -gt 0 ]; do
      case "$1" in
        --brief) [ $# -ge 2 ] || die "--brief needs a file"; brief_file "$2"; shift 2 ;;
        *) f=$(ls "$images/$1.E01" "$images/$1" "$images/$1.raw" 2>/dev/null | head -1 || true)
           [ -n "$f" ] || die "there is no copy called $1 in $images."
           list+=(--image "/evidence/$(basename "$f")"); shift ;;
      esac
    done
    [ -n "$brief" ] || die "name the brief: --brief FILE"
    [ ${#list[@]} -gt 0 ] || die "name at least one drive copy."
    tool run --out "/work/$name" "${list[@]}" --known /known --brief /brief.yaml
    models
    tool report --out "/work/$name"
    show ;;
  send)
    before=$(ls "$LOUPE_DATA/imports")
    extra=(-v "$LOUPE_DATA/imports:/imports"); args=()
    while [ $# -gt 0 ]; do
      if [ "$1" = --pick ]; then
        [ $# -ge 2 ] && [ -r "$(full "$2")" ] || die "--pick needs the selection file saved from the report"
        extra+=(-v "$(full "$2"):/selection.json:ro"); args+=(--pick /selection.json); shift 2
      else args+=("$1"); shift; fi
    done
    tool send --out "/work/$name" --into "/imports/$name-$(date -u +%Y%m%d-%H%M)" "${args[@]}"
    [ "$(ls "$LOUPE_DATA/imports")" != "$before" ] || die "no bundle was made."
    echo "In Loupe, open the case, then Evidence, Upload, From triage." ;;
  speed)
    name=$(full "$name"); [ -d "$name" ] || die "there is no folder $name."
    mode=ro; [ ! -f "$name/run.db" ] || mode=rw  # the database of a run needs its two side files beside it
    extra=(-v "$name:/samples:$mode" -v "$reports:/reports")
    tool bench --samples /samples --report "/reports/loupe-speed-$(date -u +%Y%m%d-%H%M).json" ;;
  order)
    [ "${1:-}" = --brief ] && [ $# = 2 ] || die "name the brief: --brief FILE"
    brief_file "$2"
    tool order --out "/work/$name" --brief /brief.yaml
    tool rank --out "/work/$name"; tool report --out "/work/$name"; show ;;
  report) tool report --out "/work/$name" "$@"; show ;;
  verify) tool verify --out "/work/$name" "$@" ;;
  *) say; exit 2 ;;
esac
