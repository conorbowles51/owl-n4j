#!/usr/bin/env bash
# Triage on this machine. The drive copies are only read; nothing here has a way out to the internet.
#
#   sudo loupe-triage run NAME --brief FILE DRIVE [DRIVE ...]    read the copies and order the files; DRIVE is the
#                                                               name the copy was given, for example: laptop
#   sudo loupe-triage report NAME                               write the report again
#   sudo loupe-triage send NAME --top 200                       put chosen files where Loupe can import them
#   sudo loupe-triage verify NAME                               hash the copies again and check the record of the run
#
#   sudo loupe-triage speed FOLDER                              time each model on sample files, for a forecast
#
# A run that was stopped goes on from where it was when the same command is given again.
set -euo pipefail
. /etc/loupe.conf
say(){ sed -n '4,13p' "$0" | sed 's/^# \{0,1\}//'; }
die(){ echo "Not done: $*" >&2; exit 1; }
[ $# -ge 2 ] || { say; exit 2; }
[ "$(id -u)" = 0 ] || die "run this with sudo."
what=$1; name=$2; shift 2
[ "$what" = speed ] || [[ "$name" =~ ^[A-Za-z0-9._-]+$ ]] || die "use letters, numbers, dots and dashes in the name of the run."
images="${LOUPE_TRIAGE_IMAGES:-$LOUPE_DATA/evidence-images}"; runs="$LOUPE_DATA/triage-runs"
cd "$LOUPE_PREFIX"
project=$(sed -n 's/^LOUPE_PROJECT=//p' .env | tail -1); tag=$(sed -n 's/^LOUPE_VERSION=//p' .env | tail -1)
text=ollama; vision=ollama
grep -q '^COMPOSE_PROFILES=.*rocm' .env && { text=ollama-text; vision=ollama-vision; }
tool(){
  docker run --rm --name "loupe-triage-$(basename "$name")" --network "${project:-loupe}_loupe" \
    -e LOUPE_TEXT_URL="http://$text:11434" -e LOUPE_VISION_URL="http://$vision:11434" -e LOUPE_SPEECH_URL="http://whisper:8080" \
    -e LOUPE_MODELS=/etc/loupe-triage-models.yaml -v "$LOUPE_PREFIX/triage-models.yaml:/etc/loupe-triage-models.yaml:ro" \
    -e LOUPE_LICENCE_DIR=/var/lib/loupe/licence -v "${project:-loupe}_licence:/var/lib/loupe/licence" \
    -v /etc/machine-id:/run/loupe-host/machine-id:ro \
    -v "$images:/evidence:ro" -v "$LOUPE_DATA/known:/known:ro" -v "$runs:/work" "${extra[@]}" "loupe/triage:$tag" "$@"
}
extra=(); reports=/var/log
case "$what" in
  run)
    brief=""; list=()
    while [ $# -gt 0 ]; do
      case "$1" in
        --brief) [ $# -ge 2 ] || die "--brief needs a file"; brief=$(realpath "$2"); shift 2 ;;
        *) f=$(ls "$images/$1.E01" "$images/$1" "$images/$1.raw" 2>/dev/null | head -1 || true)
           [ -n "$f" ] || die "there is no copy called $1 in $images."
           list+=(--image "/evidence/$(basename "$f")"); shift ;;
      esac
    done
    [ -r "$brief" ] || die "name the brief: --brief FILE"
    [ ${#list[@]} -gt 0 ] || die "name at least one drive copy."
    extra=(-v "$brief:/brief.yaml:ro")
    tool run --out "/work/$name" "${list[@]}" --known /known --brief /brief.yaml
    tool read --out "/work/$name"
    tool rank --out "/work/$name"
    tool report --out "/work/$name"
    echo "Report: $runs/$name/report/review.html" ;;
  send)
    before=$(ls "$LOUPE_DATA/imports")
    extra=(-v "$LOUPE_DATA/imports:/imports")
    tool send --out "/work/$name" --into "/imports/$name-$(date -u +%Y%m%d-%H%M)" "$@"
    [ "$(ls "$LOUPE_DATA/imports")" != "$before" ] || die "no bundle was made."
    echo "In Loupe, open the case, then Evidence, Upload, From triage." ;;
  speed)
    [ -d "$name" ] || die "there is no folder $name."
    extra=(-v "$(realpath "$name"):/samples:ro" -v "$reports:/reports" --entrypoint python3)
    tool -m loupe_models bench --samples /samples --report "/reports/loupe-speed-$(date -u +%Y%m%d-%H%M).json" ;;
  report|verify|order) tool "$what" --out "/work/$name" "$@" ;;
  *) say; exit 2 ;;
esac
