"""The Loupe import bundle: chosen originals, every place each was found, its times and its readings.

Format: BUNDLE.md. Choosing works from the run database, so going back for more never reads the disk's file list again."""
from __future__ import annotations

import collections
import hashlib
import json
import math
import os
import re
import shutil
from pathlib import Path

from . import __version__, cuts, db, guard, listing, readers, runlog
from .pipeline import Run
from .report import given_name

DERIVED = ("conversation", "browsing", "calls")
VERSION = 1
# Every time a file carries, by where it came from. They are never merged into one date.
DISK_TIMES = {"mtime": "file system: content changed", "atime": "file system: last opened", "ctime": "file system: record changed",
              "crtime": "file system: created"}


def wanted(run: Run, args) -> tuple[list[str], dict]:
    """(record ids in order, what was asked for)."""
    con, brief_id = run.con, db.get(run.con, "brief_id")
    if args.pick:
        data = json.loads(Path(args.pick).read_text(encoding="utf-8"))
        if data.get("run_id") != db.get(con, "run_id"):
            raise SystemExit("This selection was saved from another run's report.")
        ids = list(dict.fromkeys(data["records"]))
        missing = [i for i in ids if not con.execute("SELECT 1 FROM record WHERE record_id = ?", (i,)).fetchone()]
        if missing:
            raise SystemExit(f"{len(missing)} of the selected items are not in this run.")
        return ids, {"selection": len(ids)}
    if args.top:
        ids = []
        for grp in ("fits", "against", "outside"):
            ids += con.execute("SELECT record_id, position FROM ranking WHERE grp = ? AND brief_id = ? ORDER BY position LIMIT ?",
                               (grp, brief_id, args.top)).fetchall()
        if not ids:
            raise SystemExit("No model has ranked this run yet. Choose items in the report and pass the saved selection with --pick.")
        return [r[0] for r in sorted(ids, key=lambda r: r[1])], {"top": args.top}
    where, params, asked = ["r.disposition NOT IN ('duplicate', 'known')"], [], {}
    if args.folder:
        asked["folder"] = folder = args.folder.rstrip("/") or "/"
        where.append("(substr(r.path, 1, ?) IN (?, ?) OR substr(coalesce(r.alias, ''), 1, ?) = ?)")
        params += [len(folder) + 1, folder + "/", folder + "!", len(folder), folder]
    if args.name:
        asked["name"] = args.name
        where.append("(lower(r.name) GLOB lower(?))")
        params.append(args.name if re.search(r"[*?\[]", args.name) else f"*{args.name}*")
    if args.device:
        asked["device"] = args.device
        where.append("lower(r.device) LIKE '%' || lower(?) || '%'")
        params.append(args.device)
    for side, value in (("from", args.since), ("to", args.until)):
        if value:
            asked[side] = instant(value, db.get(con, "timezone"), end=side == "to")
    if args.since or args.until:
        # One of the file's own times must lie in the whole range, whichever source it came from.
        lo, hi = asked.get("from", "0000"), asked.get("to", "9999")
        cols = ("taken_at", "internal_at", "mtime", "crtime")
        where.append("(" + " OR ".join(f"r.{c} BETWEEN ? AND ?" for c in cols) + ")")
        params += [lo, hi] * len(cols)
    if len(where) == 1 and not args.like:
        raise SystemExit("Say what to send: --pick, --top, --folder, --name, --device, --from, --to or --like.")
    rows = con.execute(f"""SELECT r.record_id FROM record r LEFT JOIN ranking k ON k.record_id = r.record_id AND k.brief_id = ?
                           WHERE {' AND '.join(where)} ORDER BY k.position IS NULL, k.position, r.priority IS NULL, r.priority, r.path""",
                       (brief_id, *params)).fetchall()
    ids = [r[0] for r in rows]
    if args.like:
        asked["like"] = args.like
        ids = similar(con, args.like, set(ids), args.most)
    return ids, asked


def instant(text: str, zone: str, end: bool) -> str:
    import datetime as dt
    from zoneinfo import ZoneInfo
    try:
        when = dt.datetime.fromisoformat(text)
    except ValueError:
        raise SystemExit(f"{text} is not a date. Write 2025-06-14 or 2025-06-14T22:30.")
    if end and len(text) == 10:
        when += dt.timedelta(days=1, seconds=-1)
    when = when if when.tzinfo else when.replace(tzinfo=ZoneInfo(zone))
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def similar(con, ref: str, allowed: set, most: int) -> list[str]:
    """Records most like one record (its id, SHA-256 or path): pictures by how they look, the rest by the words they share."""
    r = con.execute("SELECT * FROM record WHERE record_id = ? OR sha256 = ? OR path = ? ORDER BY disposition = 'duplicate'", (ref, ref, ref)).fetchone()
    if not r:
        raise SystemExit(f"This run has no file {ref}.")
    if r["disposition"] == "duplicate":
        r = con.execute("SELECT * FROM record WHERE record_id = ?", (r["duplicate_of"],)).fetchone()
    if r["phash"]:
        mine = int(r["phash"], 16)
        scored = [((int(h, 16) ^ mine).bit_count(), i) for i, h in con.execute("SELECT record_id, phash FROM record WHERE phash IS NOT NULL")
                  if i in allowed]
        return [i for d, i in sorted(scored) if d <= 20][:most]
    words = lambda t: set(re.findall(r"\w{4,}", cuts.fold(t or "")))                                  # noqa: E731
    texts = {row[0]: words(row[1]) for row in con.execute("SELECT r.record_id, e.text FROM record r JOIN extract e ON e.sha256 = r.sha256")
             if row[0] in allowed or row[0] == r["record_id"]}
    mine = texts.get(r["record_id"])
    if not mine:
        raise SystemExit(f"{r['path']} is no picture and has no text, so nothing can be compared with it.")
    freq = collections.Counter(w for t in texts.values() for w in t)
    weight = {w: math.log(len(texts) / n) + 0.1 for w, n in freq.items()}
    norm = lambda t: math.sqrt(sum(weight[w] ** 2 for w in t)) or 1                                   # noqa: E731
    scored = [(sum(weight[w] ** 2 for w in mine & t) / norm(mine) / norm(t), i) for i, t in texts.items()]
    return [i for s, i in sorted(scored, key=lambda x: (-x[0], x[1])) if s >= 0.15 and i in allowed][:most]


def readings(con, r, tmp: Path, run: Path, assets: dict) -> list[dict]:
    """Text without a model, then each model reading, with what made it."""
    out = []
    for e in con.execute("SELECT * FROM extract WHERE sha256 = ? AND text <> '' ORDER BY kind DESC", (r["sha256"],)):
        out.append({"kind": e["kind"], "text": e["text"], "pages": json.loads(e["pages"] or "null"), "language": e["language"],
                    "made_by": "program", "model": None, "extractor": e["extractor"], "extractor_version": e["extractor_version"], "error": e["error"]})
    for m in con.execute("SELECT * FROM reading WHERE sha256 = ? AND error IS NULL ORDER BY started, kind", (r["sha256"],)):
        frames = []
        for f in json.loads(m["keyframes"] or "[]"):
            source = run / f["path"]
            if source.exists():
                data = source.read_bytes()
                sha = hashlib.sha256(data).hexdigest()
                (tmp / "keyframes").mkdir(exist_ok=True)
                (tmp / "keyframes" / f"{sha}.jpg").write_bytes(data)
                assets[f"keyframes/{sha}.jpg"] = sha
                frames.append({**f, "path": f"keyframes/{sha}.jpg", "sha256": sha})
        out.append({"kind": m["kind"], "text": m["content"], "data": json.loads(m["data"] or "null"), "segments": json.loads(m["segments"] or "null"),
                    "keyframes": frames or None, "language": m["language"], "made_by": "model", "model": m["model"], "model_digest": m["model_digest"],
                    "prompt_version": m["prompt_version"], "settings": json.loads(m["settings"] or "{}"), "stage_version": m["stage_version"],
                    "finished": m["finished"]})
    return out


def document(run: Path, tmp: Path, sha: str, assets: dict) -> dict | None:
    """The reader's own document for a file (READING-FORMAT.md), copied as it stands, or None when no model has read it."""
    source = run / "documents" / f"{sha}.json"
    if not source.exists():
        return None
    body = source.read_bytes()
    doc = json.loads(body)
    if doc["source"]["sha256"] != sha:
        raise SystemExit(f"The reading kept for {sha} was made from another file. The bundle was not finished.")
    for layer in (doc.get("reading") or {}).get("layers", []):
        for item in layer.get("items", []):
            thumb = item.get("thumbnail")
            if not thumb:
                continue
            path = (run / thumb["path"]).resolve()
            if not path.is_relative_to(run.resolve()) or not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != thumb["sha256"]:
                raise SystemExit(f"A picture that the reading of {sha} names is missing or changed: {thumb['path']}. The bundle was not finished.")
            (tmp / thumb["path"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, tmp / thumb["path"])
            assets[thumb["path"]] = thumb["sha256"]
    (tmp / "documents").mkdir(exist_ok=True)
    (tmp / "documents" / f"{sha}.json").write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    assets[f"documents/{sha}.json"] = digest
    return {"file": f"documents/{sha}.json", "sha256": digest}


def content(run: Run, r, opened: dict):
    """The kept copy, or a fresh read from the image at the record's address (programs and known files are not kept)."""
    blob = run.dir / "store" / r["sha256"][:2] / r["sha256"]
    if blob.exists():
        return open(blob, "rb")
    if r["depth"] or r["kind"] in ("carved", "found_text"):
        return None
    if r["image_id"] not in opened:
        path = run.con.execute("SELECT path FROM image WHERE image_id = ?", (r["image_id"],)).fetchone()[0]
        opened[r["image_id"]] = readers.reader_for(path, r["image_id"]).fresh(run.con)
    return listing.spool(opened[r["image_id"]].read(dict(r)), r["size"] or 0, run.dir / "store")[0]


def make(args) -> None:
    guard.require()
    run = Run(args.out, args.operator)
    con, brief_id = run.con, db.get(run.con, "brief_id")
    ids, asked = wanted(run, args)
    if not ids:
        raise SystemExit("Nothing in this run fits that choice.")
    stamp = runlog.utcnow().replace(":", "").replace("-", "")
    target = Path(args.to) if args.to else run.dir / "bundles" / stamp
    if target.exists() and any(target.iterdir()):
        raise SystemExit(f"{target} is not empty. Give another folder with --to.")
    images = {r["image_id"]: dict(r) for r in con.execute("SELECT * FROM image")}
    changed = [i["name"] for i in images.values() if i["after_ok"] != 1]
    if changed:
        raise SystemExit(f"The second hash of {', '.join(changed)} is missing or differs. Run 'verify' first.")
    tmp = target.with_name(target.name + ".part")
    shutil.rmtree(tmp, ignore_errors=True)
    (tmp / "files").mkdir(parents=True)
    ranks = {r["record_id"]: r for r in con.execute("SELECT * FROM ranking WHERE brief_id = ?", (brief_id,))}
    files, left_out, assets, done, opened, seen, queue = [], [], {}, {}, {}, set(), collections.deque(ids)
    while queue:
        guard.require(every=30)
        rid = queue.popleft()
        if rid in seen:
            continue
        seen.add(rid)
        r = con.execute("SELECT * FROM record WHERE record_id = ?", (rid,)).fetchone()
        if r["disposition"] == "duplicate":
            queue.appendleft(r["duplicate_of"])
            continue
        source = content(run, r, opened) if r["sha256"] else None
        if source is None:
            left_out.append({"record_id": rid, "path": r["path"], "reason": r["reason"] or "No copy of its content was kept."})
            continue
        sha = r["sha256"]
        if sha not in done:
            with source, open(tmp / "files" / sha, "wb") as out:
                source.seek(0)
                shutil.copyfileobj(source, out, 4 << 20)
            with open(tmp / "files" / sha, "rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != sha:
                    raise SystemExit(f"The copy of {r['path']} does not match its hash. The bundle was not finished.")
            done[sha] = readings(con, r, tmp, run.dir, assets)
        source.close()
        rank = ranks.get(rid)
        judged = {"rank": rank["position"], "group": rank["grp"], "score": rank["score"], "reason": rank["reason"], "quote": rank["quote"],
                  "frame_ms": rank["frame_ms"], "model": rank["model"], "model_digest": rank["model_digest"],
                  "prompt_version": rank["prompt_version"], "settings": json.loads(rank["settings"] or "{}"), "finished": rank["created"]} if rank else None
        places = [r, *con.execute("SELECT * FROM record WHERE duplicate_of = ? ORDER BY path, record_id", (rid,)).fetchall()]
        files.append({
            "file": f"files/{sha}", "sha256": sha, "md5": r["md5"], "size": (tmp / "files" / sha).stat().st_size, "record_id": rid,
            "name": shown_name(r), "kind": r["kind"], "true_type": r["true_type"], "derived": r["kind"] in DERIVED, "error": r["error"],
            "lat": r["lat"], "lon": r["lon"], "place_source": "metadata in the file" if r["lat"] is not None else None, "device": r["device"],
            "triage": judged, "chosen_by": "with the conversation read from it" if rid not in ids else "selection",
            "places": [place(con, p, images) for p in places], "document": document(run.dir, tmp, sha, assets),
            "readings": done[sha]})
        if r["kind"] in DERIVED and r["parent"]:
            queue.append(r["parent"])                  # the file the conversation was read from travels with it
    if not files:
        raise SystemExit("None of the chosen items has content to send.")
    shutil.copyfile(run.dir / "run-log.jsonl", tmp / "run-log.jsonl")
    assets["run-log.jsonl"] = hashlib.sha256((tmp / "run-log.jsonl").read_bytes()).hexdigest()
    brief = con.execute("SELECT structured FROM brief WHERE brief_id = ?", (brief_id,)).fetchone()
    body = json.dumps({"format": "loupe-triage-bundle", "version": VERSION, "run_id": db.get(con, "run_id"), "made_at": runlog.utcnow(),
                       "tool_version": __version__, "timezone": db.get(con, "timezone"), "brief_id": brief_id,
                       "brief_sha256": json.loads(brief[0])["sha256"] if brief else None, "asked_for": asked,
                       "images": [{k: i[k] for k in ("name", "format", "sha256", "md5", "size")} for i in images.values()],
                       "other_files": assets, "left_out": left_out, "files": files}, ensure_ascii=False, indent=1).encode("utf-8", "replace")
    digest = hashlib.sha256(body).hexdigest()
    (tmp / "loupe-triage-bundle.json").write_bytes(body)
    (tmp / "loupe-triage-bundle.json.sha256").write_text(f"{digest}  loupe-triage-bundle.json\n")
    if target.exists():
        target.rmdir()
    os.replace(tmp, target)
    run.note("bundle made", folder=str(target), asked_for=asked, files=len(files), places=sum(len(f["places"]) for f in files),
             left_out=len(left_out), sha256=digest)
    print(f"{len(files):,} files are in {target}. Its hash is {digest}.")
    for x in left_out:
        print(f"Left out: {x['path']}. {x['reason']}")


def shown_name(r) -> str:
    """A name Loupe can show, with the extension the content calls for when the record has none."""
    name = re.sub(r"[\x00-\x1f/\\]", "_", given_name(r) or "").strip() or r["sha256"][:12]
    want = {"mail": ".eml", "conversation": ".txt", "browsing": ".txt", "calls": ".txt"}.get(r["kind"], "")
    return name if not want or name.lower().endswith(want) else name + want


def place(con, p, images) -> dict:
    up = con.execute("SELECT record_id, path, sha256 FROM record WHERE record_id = ?", (p["parent"],)).fetchone() if p["parent"] else None
    times = [{"source": DISK_TIMES[k], "field": k, "utc": p[k], "printed": None} for k in DISK_TIMES if p[k]]
    if p["taken_at"]:
        times.append({"source": "camera (EXIF)", "field": "taken_at", "utc": p["taken_at"], "printed": None})
    if p["internal_at"]:
        times.append({"source": "inside the file", "field": "internal_at", "utc": p["internal_at"], "printed": None})
    times += [{"source": k, "field": k, "utc": None, "printed": v} for k, v in json.loads(p["times"] or "{}").items() if v]
    return {"record_id": p["record_id"], "image_name": images[p["image_id"]]["name"], "image_sha256": p["image_hash"], "partition": p["partition"],
            "fs_address": p["fs_address"], "path": p["path"], "original_path": p["alias"], "locator": p["locator"], "kind": p["kind"],
            "deleted": bool(p["deleted"]), "parent": {"path": up["path"], "sha256": up["sha256"]} if up else None, "times": times}
