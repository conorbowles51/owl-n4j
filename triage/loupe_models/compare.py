"""Set two runs over the same evidence side by side: which readings and which places in the queue are the same."""
from __future__ import annotations

from pathlib import Path

from loupe_triage import db


def compare(one: Path, two: Path, top: int = 100) -> dict:
    """Only what both runs hold is compared. A reading is matched by its file, kind, model, prompt and settings."""
    first, second = (db.connect(folder / "run.db") for folder in (one, two))
    key = "sha256, kind, model_digest, prompt_version, stage_version"
    readings, differ = {}, []
    a, b = ({tuple(r)[:5]: (r["content"], r["segments"], r["keyframes"]) for r in
             con.execute(f"SELECT {key}, content, segments, keyframes FROM reading WHERE error IS NULL ORDER BY finished")} for con in (first, second))
    for k in sorted(a.keys() & b.keys(), key=str):
        kind = k[1] if k[1] != "judgement" else f"judgement, {k[3]}"
        tally = readings.setdefault(kind, {"both": 0, "same": 0})
        tally["both"] += 1
        tally["same"] += a[k] == b[k]
        if a[k] != b[k]:
            differ.append({"sha256": k[0], "kind": kind})
    queues = {}
    for (brief,) in first.execute("SELECT DISTINCT brief_id FROM ranking").fetchall():
        x, y = ({r[0]: r[1] for r in con.execute("SELECT record_id, grp FROM ranking WHERE brief_id = ? ORDER BY position", (brief,))}
                for con in (first, second))
        if y:
            queues[brief] = {"same_order": list(x) == list(y), f"shared_in_first_{top}": len(set(list(x)[:top]) & set(list(y)[:top])),
                             "same_group": sum(y.get(r) == g for r, g in x.items()), "files": len(x)}
    first.close()
    second.close()
    return {"readings": readings, "only_in_one": len(a.keys() ^ b.keys()), "queues": queues, "differ": differ}
