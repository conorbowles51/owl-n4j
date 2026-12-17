#!/usr/bin/env bash
# install.sh, step "test": triages two small invented drives, imports the result into a case called Practice and counts
# the planted items found. Uses the same commands a person uses. Exit 0: every planted item was found.
set -uo pipefail
. /etc/loupe.conf
from="${LOUPE_KIT:?}/practice"; name="practice-$(date -u +%Y%m%d-%H%M%S)"; report="/var/log/loupe-$name.txt"; bad=0
part(){ echo; echo "-- $1"; }
{
  part "Triage of the practice drives"
  began=$SECONDS
  LOUPE_TRIAGE_IMAGES="$from" loupe-triage run "$name" --brief "$from/briefs/accurate.yaml" laptop usb || bad=1
  echo "Triage took $((SECONDS - began)) s."
  part "Planted items after triage"
  image="loupe/triage:$(sed -n 's/^LOUPE_VERSION=//p' "$LOUPE_PREFIX/.env" | tail -1)"
  docker run --rm --network none -v "$LOUPE_DATA/triage-runs:/work" -v "$from:/practice:ro" --entrypoint python3 \
    "$image" /practice/score.py "/work/$name/run.db" --key /practice/answer-key.json || bad=1
  part "Import into Loupe"
  before=$(ls "$LOUPE_DATA/imports")
  docker run --rm --network none -v "$LOUPE_DATA/triage-runs:/work" -v "$from:/practice:ro" -v "$LOUPE_KIT/hooks/practice_pick.py:/practice_pick.py:ro" \
    --entrypoint python3 "$image" /practice_pick.py "/work/$name" /practice &&
    LOUPE_TRIAGE_IMAGES="$from" loupe-triage send "$name" --pick "$LOUPE_DATA/triage-runs/$name/practice-selection.json" || bad=1
  bundle=$(comm -13 <(echo "$before" | sort) <(ls "$LOUPE_DATA/imports" | sort) | head -1)
  if [ -n "$bundle" ]; then
    (cd "$LOUPE_PREFIX" && docker compose --env-file .env exec -T backend python - "$bundle" "$(cat "$from/answer-key.json")" "${LOUPE_PRACTICE_MINUTES:-120}" \
      < "$LOUPE_KIT/hooks/practice_import.py" | grep -vE '^(\[[A-Z][a-z]+\]|python-magic) ') || bad=1
  else echo "No bundle was made."; bad=1; fi
  part "Speed of each model on this machine"; loupe-triage speed "$LOUPE_DATA/triage-runs/$name" || bad=1
  echo
  [ "$bad" = 0 ] && echo "PASSED" || echo "NOT PASSED. Do not start on real drives. Send us this report: $report. It holds practice data only."
} > >(tee "$report") 2>&1
wait
[ "$(tail -1 "$report")" = PASSED ]
