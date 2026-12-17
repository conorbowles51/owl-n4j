"""Which files the practice test sends to Loupe: every planted item, and the first twenty in triage's order.

  python3 practice_pick.py RUN-FOLDER PRACTICE-FOLDER

Writes RUN-FOLDER/practice-selection.json in the form the report saves. The planted items are named by the answer key, so a model
that puts one in the wrong group shows in the score above and not as a file missing from Loupe."""
import json
import sys
from pathlib import Path

run_folder, practice = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(practice))
from score import Run  # noqa: E402

run, key = Run(run_folder / 'run.db'), json.loads((practice / 'answer-key.json').read_text())
said = {k: json.loads(v) for k, v in run.db.execute("SELECT key, value FROM run WHERE key IN ('run_id', 'brief_id')")}
place = {r['record_id']: r['position'] for r in run.db.execute('SELECT record_id, position FROM ranking WHERE brief_id = ?', (said['brief_id'],))}
chosen = set(sorted(place, key=place.get)[:20])
for item in key['items']:
    if item['kind'] == 'planted':
        holds = set().union(*(run.queued(r) for p in item['places'] for r in run.find(p)))
        if holds:
            chosen.add(min(holds, key=lambda r: (place.get(r, 1e9), r)))
records = sorted(chosen, key=lambda r: (place.get(r, 1e9), r))
(run_folder / 'practice-selection.json').write_text(json.dumps({'run_id': said['run_id'], 'records': records}))
print(f'{len(records)} files chosen: every planted item, and the first {min(20, len(place))} in order.')
