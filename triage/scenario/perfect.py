"""Write the run database a faultless triage would produce, from the answer key and the file list.

  python3 perfect.py --set DIR --out run.db [--spoil]

It proves the scorer: this run must score 100%. --spoil loses one planted item, calls another one by the wrong
group and lifts a decoy to the top, and the scorer must report all three.
"""
import argparse
import hashlib
import json
import pathlib
import sqlite3

import score

SCHEMA = """
CREATE TABLE image(image_id INTEGER, name TEXT, sha256 TEXT, after_ok INTEGER);
CREATE TABLE record(record_id TEXT PRIMARY KEY, kind TEXT, image_id INTEGER, path TEXT, name TEXT, deleted INTEGER, parent TEXT, sha256 TEXT, size INTEGER,
 disposition TEXT, reason TEXT, duplicate_of TEXT, route TEXT);
CREATE TABLE entry(record_id TEXT, text TEXT, url TEXT, sender TEXT, thread TEXT);
CREATE TABLE extract(sha256 TEXT, kind TEXT, text TEXT);
CREATE TABLE brief(brief_id TEXT, text TEXT);
CREATE TABLE ranking(brief_id TEXT, record_id TEXT, position INTEGER, grp TEXT);
CREATE TABLE stage(name TEXT, image_id INTEGER, started TEXT, seconds REAL);
"""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--spoil", action="store_true")
    a = ap.parse_args()
    root = pathlib.Path(a.set)
    key = json.loads((root / "answer-key.json").read_text())
    files = [json.loads(l) for l in open(root / "files.jsonl")]
    pathlib.Path(a.out).unlink(missing_ok=True)
    db = sqlite3.connect(a.out)
    db.executescript(SCHEMA)
    ids = {d: n for n, d in enumerate(key["images"], 1)}
    db.executemany("INSERT INTO image VALUES(?,?,?,1)", [(n, f"{d}.E01", key["images"][d]["sha256"]) for d, n in ids.items()])
    rows, first, belongs = {}, {}, {}

    def record(drive, path, kind, sha, size, disposition, reason, deleted=0, parent=None, dup=None):
        rid = hashlib.sha256(f"{drive}{path}{kind}{sha}".encode()).hexdigest()[:20]
        rows[rid] = (rid, kind, ids[drive], path, path.rsplit("/", 1)[-1], deleted, parent, sha, size, disposition, reason, dup, None)
        return rid

    containers = {(p["drive"], p["path"]) for i in key["items"] for p in i["places"] if p["kind"] != "file" or p.get("member")}
    for f in files:
        where, disposition, reason, dup = (f["drive"], f["path"]), "queued", "", None
        if f["known"]:
            disposition, reason = "known", "Known system file"
        elif where in containers:
            disposition, reason = "container", "Opened"
        elif f["path"].endswith("private.zip"):
            disposition, reason = "flagged", "Encrypted"
        elif f["cls"] == "system":
            disposition, reason = "set_aside", "Program file"
        elif f["sha256"] in first:
            disposition, reason, dup = "duplicate", "Same content", first[f["sha256"]]
        rid = record(*where, "deleted" if f["deleted"] else "file", f["sha256"], f["size"], disposition, reason, int(bool(f["deleted"])), dup=dup)
        first.setdefault(f["sha256"], rid)
    byplace = {(d, r[3]): rid for rid, r in rows.items() for d in ids if ids[d] == r[2]}
    for item in key["items"]:
        for p in item["places"]:
            path = p["path"] + (f"!/{p['member']}" if p.get("member") else "")
            parent = byplace.get((p["drive"], p["path"]))
            if p["kind"] != "file":
                rid = record(p["drive"], path + "#" + p.get("day", "") + item["id"], p["kind"], hashlib.sha256(p["quote"].encode()).hexdigest(), 1, "queued", "", parent=parent)
                db.execute("INSERT INTO entry VALUES(?,?,'','','')", (rid, p["quote"]))
            elif p.get("member"):
                rid = record(p["drive"], path, "member", p["sha256"], 1, "queued", "", parent=parent)
            else:
                rid = parent if rows[parent][9] == "queued" else rows[parent][11]
            belongs.setdefault(item["id"], rid)
    planted = [i for i in key["items"] if i["kind"] == "planted"]
    if a.spoil:
        rid = belongs[planted[0]["id"]]
        rows[rid] = (*rows[rid][:9], "set_aside", "Spoiled on purpose", *rows[rid][11:])
    db.executemany(f"INSERT INTO record VALUES({','.join('?' * 13)})", rows.values())
    for brief in key["items"][0]["groups"]:
        text = next(t for t in (score.HERE / "briefs" / f"{brief}.yaml").read_text().splitlines()[1:2]).strip()
        db.execute("INSERT INTO brief VALUES(?,?)", (brief, text))
        good = {belongs[i["id"]]: i["groups"][brief] for i in planted}
        if a.spoil:
            good[belongs[planted[1]["id"]]] = "outside" if planted[1]["groups"][brief] != "outside" else "fits"
            decoy = next(i for i in key["items"] if i["kind"] == "decoy")
            good = {belongs[decoy["id"]]: "fits", **good}
        rest = [r for r, row in rows.items() if row[9] == "queued" and r not in good]
        order = [(r, g) for r, g in good.items() if rows[r][9] == "queued"] + [(r, "none") for r in rest]
        db.executemany("INSERT INTO ranking VALUES(?,?,?,?)", [(brief, r, n, g) for n, (r, g) in enumerate(order, 1)])
    db.execute("INSERT INTO stage VALUES('intake',1,'2025-07-06T00:00:00Z',0)")
    db.commit()


if __name__ == "__main__":
    main()
