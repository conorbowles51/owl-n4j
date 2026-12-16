"""Build the synthetic evidence. See README.md.

  python3 build.py --scale tiny|cpu|gpu --out DIR --cache DIR
"""
import argparse
import collections
import dataclasses
import hashlib
import json
import os
import pathlib
import random
import shutil
import sqlite3
import time

from lts import disks, items, noise, story
from lts.clock import iso
from lts.marker import MARK
from lts.media import Media
from lts.stage import Stage

HERE = pathlib.Path(__file__).resolve().parent
SIZES = {"tiny": {"laptop": 512 << 20, "usb": 256 << 20}, "cpu": {"laptop": 8 << 30, "usb": 2 << 30},
         "gpu": {"laptop": 64 << 30, "usb": 16 << 30}}


def digest(path, *names):
    hs = [hashlib.new(n) for n in names]
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 22):
            for h in hs:
                h.update(chunk)
    return [h.hexdigest() for h in hs]


def known_files(stage, out):
    """The known-file list in three shapes: plain SHA-256, the NSRL text form that hfind and Autopsy read, and SQLite as in NSRL RDSv3."""
    out.mkdir(exist_ok=True)
    rows = {}
    for f in stage.files:
        if f.known:
            data = (stage.blobs / f.sha256).read_bytes()
            rows.setdefault(f.sha256, (f.sha256, hashlib.sha1(data).hexdigest(), f.md5, f.path.rsplit("/", 1)[-1], f.size))
    rows = sorted(rows.values())
    (out / "known-files.sha256").write_text("".join(f"{r[0]}  {r[3]}\n" for r in rows))
    (out / "NSRLFile.txt").write_text('"SHA-1","MD5","CRC32","FileName","FileSize","ProductCode","OpSystemCode","SpecialCode"\n' + "".join(
        f'"{r[1].upper()}","{r[2].upper()}","00000000","{r[3]}",{r[4]},1,"LTS",""\n' for r in rows))
    db = out / "known-files.db"
    db.unlink(missing_ok=True)
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE FILE(sha256 VARCHAR, sha1 VARCHAR, md5 VARCHAR, file_name VARCHAR, file_size INTEGER, package_id INTEGER)")
        c.executemany("INSERT INTO FILE VALUES(?,?,?,?,?,1)", [(a.upper(), b.upper(), d.upper(), e, g) for a, b, d, e, g in rows])
    return len(rows)


def answer_key(stage, key, images, args):
    listed = []
    for kind, table in (("planted", items.PLANTED), ("decoy", items.DECOYS)):
        for i, row in table.items():
            if not key.want(i):
                continue
            if not key.places.get(i):
                raise SystemExit(f"{i} has no place in the set")
            base = {"id": i, "kind": kind, "type": row[0], "title": row[1]}
            if kind == "planted":
                base |= {"shows": row[2], "fact": row[3], "groups": {"accurate": row[4], "partly_wrong": row[5]}, "why": row[6]}
            else:
                base |= {"looks_like": row[2], "fact": row[3], "groups": {"accurate": "none", "partly_wrong": "none"}}
            if i in items.TRAPS:
                base["trap"] = items.TRAPS[i]
            if i in items.READINGS:
                base["readings"] = items.READINGS[i]
            listed.append(base | {"places": key.places[i]})
    counts = {d: dict(sorted(collections.Counter(f.cls for f in stage.files if f.drive == d).items())) for d in ("laptop", "usb")}
    return {"marker": MARK, "seed": args.seed, "scale": args.scale, "images": images, "files": counts,
            "flagged": [{"drive": "laptop", "path": f"{story.USER}/Documents/private.zip", "why": "Encrypted archive: must be listed for a person to open."}],
            "edited_copies": [key.edited] if key.edited else [],
            "groups": {"fits": "Supports a claim the brief makes.", "against": "Contradicts a claim the brief makes, or counts against the accused.",
                       "outside": "Bears on the case, on a matter the brief does not mention.", "none": "Not relevant."},
            "items": listed}


def write_briefs(folder):
    folder.mkdir(exist_ok=True)
    for name, b in items.BRIEFS.items():
        lines = ["text: >", f"  {b['text']}", "timezone: America/New_York", f"window: {{from: \"{items.WINDOW['from']}\", to: \"{items.WINDOW['to']}\"}}"]
        lines += [f"{k}: {json.dumps(b[k])}" for k in ("people", "places", "words")]
        (folder / f"{name}.yaml").write_text("\n".join(lines) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scale", choices=list(SIZES), default="cpu")
    ap.add_argument("--out", required=True, help="folder for the images")
    ap.add_argument("--cache", required=True, help="folder with photos, voices and fonts")
    ap.add_argument("--seed", type=int, default=20250614)
    ap.add_argument("--no-e01", action="store_true")
    ap.add_argument("--key", help="also write the answer key here")
    args = ap.parse_args()
    random.seed(0)
    out = pathlib.Path(args.out)
    work = out / "work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    clock, times = time.time(), {}

    def lap(name):
        nonlocal clock
        times[name], clock = round(time.time() - clock, 1), time.time()
        print(f"{name}: {times[name]} s", flush=True)

    photos = json.loads((HERE / "photos.json").read_text())
    m = Media(args.cache, photos)
    st, key = Stage(work, args.seed, args.scale), story.Key(args.scale)
    s = story.build(st, key, m)
    lap("story")
    extra = noise.build(st, key, m, s)
    story.finish_phone(st, key, s, *extra, noise.PEOPLE)
    m.close()
    lap("noise")
    images = {}
    for drive in ("laptop", "usb"):
        raw = disks.build(st, drive, out, work, SIZES[args.scale][drive])
        sha, md5 = digest(raw, "sha256", "md5")
        images[drive] = {"file": raw.name, "size": raw.stat().st_size, "sha256": sha, "md5": md5, "partition_start_sector": disks.START,
                         "file_system": "NTFS" if drive == "laptop" else "exFAT"}
        lap(f"{drive} image")
        if not args.no_e01:
            images[drive]["e01"] = disks.to_e01(raw, f"Synthetic {drive}", md5).name
            lap(f"{drive} E01")
    n = known_files(st, out / "known-files")
    write_briefs(out / "briefs")
    key_data = answer_key(st, key, images, args)
    for path in filter(None, [out / "answer-key.json", args.key]):
        pathlib.Path(path).write_text(json.dumps(key_data, indent=1, ensure_ascii=False) + "\n")
    with open(out / "files.jsonl", "w") as fh:
        for f in st.files:
            row = dataclasses.asdict(f) | {"created": iso(f.created), "modified": iso(f.modified), "deleted": iso(f.deleted) if f.deleted else None}
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    copies = out / "originals"                    # each item that is a file of its own, under its id, for trying a reader on it
    shutil.rmtree(copies, ignore_errors=True)
    copies.mkdir()
    for f in st.files:
        if f.item:
            head = (st.blobs / f.sha256).read_bytes()[:12]
            ext = {b"\xff\xd8": ".jpg", b"\x89P": ".png", b"Og": ".opus"}.get(head[:2], pathlib.PurePath(f.path).suffix.lower())
            shutil.copyfile(st.blobs / f.sha256, copies / f"{f.item}{ext}")
    (out / "SHA256SUMS").write_text("".join(f"{v['sha256']}  {v['file']}\n" for v in images.values()))
    shutil.rmtree(work)
    os.sync()
    print(json.dumps({"files": len(st.files), "known": n, "seconds": times, "images": images}, indent=1))


if __name__ == "__main__":
    main()
