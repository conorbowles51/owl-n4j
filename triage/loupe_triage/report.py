"""The review report: one HTML file that opens with no network, and a CSV of every record."""
from __future__ import annotations

import base64
import csv
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import __version__, cuts, db, guard, runlog
from .filetypes import content_class
from .pipeline import Run

TEXT_SHOWN = 6000
ITEMS_SHOWN = 300
KINDS = {"file": "File on the disk", "deleted": "Deleted file, found through the file system", "carved": "Found in unused disk space", "found_text": "Found in unused disk space",
         "member": "Inside another file", "mail": "Mail", "conversation": "Conversation", "browsing": "Browsing", "calls": "Calls"}
REASONS = {"known_file": "Known system and program files", "duplicate": "Exact copies of another file", "empty": "Empty files",
           "program": "Programs not in the known-file set", "font": "Fonts", "system_data": "Windows system data",
           "fs_metadata": "The file system's own records", "old_name": "Old names of files listed elsewhere", "link": "Links",
           "opened": "Archives, mailboxes, chats and databases, opened", "db_journal": "Database journals, read with their database",
           "recycle_index": "Recycle Bin entries", "backup_index": "Phone backup indexes", "queued": "Sent to a model",
           "encrypted": "Locked with a password", "unknown_type": "Of no known type", "no_text": "Documents with no readable text",
           "damaged": "Damaged, not opened", "too_large": "Over the size limit", "too_deep": "Inside too many containers",
           "no_content": "Content could not be read"}


def picture(run: Path, sha: str, route: str, frames: list) -> str | None:
    """A small JPEG of an image or of a video's first keyframe, as a data address."""
    thumb = run / "thumbs" / f"{sha}.jpg"
    if not thumb.exists():
        thumb.parent.mkdir(exist_ok=True)
        source = run / "store" / sha[:2] / sha
        if frames and (run / frames[0]["path"]).exists():
            source = run / frames[0]["path"]
        elif route == "video":
            p = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(source), "-vf", "thumbnail=50,scale=480:-2", "-frames:v", "1", str(thumb)],
                               capture_output=True, timeout=300)
            return _data(thumb) if p.returncode == 0 and thumb.exists() else None
        elif route == "scan":
            subprocess.run(["pdftoppm", "-singlefile", "-jpeg", "-scale-to", "640", str(source), str(thumb.with_suffix(""))], capture_output=True, timeout=300)
            if thumb.exists():
                return _data(thumb)
        try:
            from PIL import Image, ImageOps
            import pillow_heif
            pillow_heif.register_heif_opener()
            with Image.open(source) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((480, 480))
                im.save(thumb, "JPEG", quality=72)
        except Exception:                                   # a damaged picture is shown without one; its record says why
            return None
    return _data(thumb)


def _data(path: Path) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()


def given_name(r) -> str:
    """The name a person knows: a phone backup or the Recycle Bin renames files, and ``alias`` holds the first name."""
    return re.split(r"[/\\]", r["alias"])[-1] if r["alias"] else r["name"]


def item(con, run: Path, r, rank) -> dict:
    reads, frames = [], []
    for m in con.execute("SELECT * FROM reading WHERE sha256 = ? ORDER BY started, kind", (r["sha256"],)):
        frames = frames or json.loads(m["keyframes"] or "[]")
        reads.append({"kind": m["kind"], "text": (m["content"] or "")[:TEXT_SHOWN], "cut": len(m["content"] or "") > TEXT_SHOWN, "lang": m["language"],
                      "segments": (json.loads(m["segments"] or "[]") or [])[:200], "model": m["model"], "digest": m["model_digest"],
                      "prompt": m["prompt_version"], "settings": json.loads(m["settings"] or "{}"), "error": m["error"]})
    layers, doc = [], run / "documents" / f"{r['sha256']}.json"
    if r["sha256"] and doc.exists():
        for la in (json.loads(doc.read_text(encoding="utf-8")).get("reading") or {}).get("layers", []):
            rows = []
            for x in la.get("items", [])[:ITEMS_SHOWN]:
                row = {k: x[k] for k in ("text", "label", "person", "speaker", "number", "name", "printed", "source", "overlay", "confidence") if x.get(k) is not None}
                row["at"] = {k: v for k, v in (x.get("anchor") or {}).items() if k in ("page", "start_ms", "end_ms", "frame_ms")}
                if x.get("translation"):
                    row["translation"] = x["translation"]["text"]
                rows.append(row)
            p = la.get("producer") or {}
            layers.append({"kind": la["kind"], "state": la.get("state"), "why": la.get("reason"), "notes": la.get("notes") or [], "items": rows,
                           "total": len(la.get("items", [])), "by": {"made_by": p.get("made_by"), "model": p.get("name"), "version": p.get("version"),
                                                                   "digest": p.get("digest"), "prompt": p.get("prompt_version")}})
    texts = []
    for e in con.execute("SELECT * FROM extract WHERE sha256 = ? ORDER BY kind DESC", (r["sha256"],)):
        if e["text"] or e["error"]:
            texts.append({"kind": e["kind"], "text": e["text"][:TEXT_SHOWN], "cut": len(e["text"]) > TEXT_SHOWN, "lang": e["language"],
                          "by": " ".join(x for x in (e["extractor"], e["extractor_version"]) if x), "error": e["error"]})
    up = con.execute("SELECT coalesce(path || '  (' || alias || ')', path) FROM record WHERE record_id = ?", (r["parent"],)).fetchone() if r["parent"] else None
    out = {k: r[k] for k in ("record_id", "kind", "path", "alias", "name", "partition", "fs_address", "locator", "sha256", "md5", "size", "true_type",
                             "taken_at", "internal_at", "crtime", "mtime", "atime", "ctime", "lat", "lon", "device", "disposition", "reason",
                             "priority", "priority_reason", "route", "error")}
    out.update(id=out.pop("record_id"), name=given_name(r), image=r["image_id"], deleted=bool(r["deleted"]), mismatch=bool(r["ext_mismatch"]), parent=up[0] if up else None,
               times=json.loads(r["times"] or "{}"), readings=reads, layers=layers, texts=texts,
               hits=[dict(h) for h in con.execute("SELECT term, kind, count, sample, where_found w FROM hit WHERE record_id = ? ORDER BY term", (r["record_id"],))],
               copies=[c[0] for c in con.execute("SELECT path FROM record WHERE duplicate_of = ? ORDER BY path LIMIT 50", (r["record_id"],))],
               group=rank["grp"] if rank else None, position=rank["position"] if rank else None, score=rank["score"] if rank else None,
               why=rank["reason"] if rank else None, quote=rank["quote"] if rank else None, frame=rank["frame_ms"] if rank else None,
               judge={k: rank[k] for k in ("model", "model_digest", "prompt_version")} if rank else None,
               frames=[{"ms": f.get("ms"), "src": _data(run / f["path"])} for f in frames[:6] if (run / f["path"]).exists()])
    return {k: v for k, v in out.items() if v not in (None, [], {}, "")}


def coverage(con, brief_id) -> dict:
    acc = cuts.accounting(con)
    read = con.execute("""SELECT count(*) FROM record r WHERE disposition = 'queued' AND EXISTS
                          (SELECT 1 FROM reading x WHERE x.sha256 = r.sha256 AND x.error IS NULL)""").fetchone()[0]
    ranked = dict(con.execute("SELECT grp, count(*) FROM ranking WHERE brief_id = ? GROUP BY grp", (brief_id,)).fetchall())
    return {"total": acc["total"], "read": read, "ranked": sum(ranked.values()), "groups": ranked, "kinds": [[KINDS.get(k, k), n] for k, n in acc["kinds"].items()],
            "reasons": [{"label": REASONS.get(x["reason_code"], x["reason_code"]), "n": x["n"], "bytes": x["bytes"], "disposition": x["disposition"]}
                        for x in acc["reasons"]]}


def write_csv(con, path: Path, brief_id) -> int:
    """Every record. A cell a spreadsheet would run as a formula gets an apostrophe in front."""
    cols = ["record_id", "image", "partition", "fs_address", "path", "original_path", "name", "kind", "deleted", "parent", "locator", "size", "true_type",
            "ext_mismatch", "encrypted", "mtime", "atime", "ctime", "crtime", "taken_at", "internal_at", "lat", "lon", "device", "disposition",
            "reason_code", "reason", "duplicate_of", "near_of", "priority", "priority_reason", "route", "group", "position", "score", "why", "quote",
            "model", "model_digest", "sha256", "md5", "error"]
    n = 0
    with open(path, "w", newline="", encoding="utf-8-sig", errors="replace") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in con.execute("""SELECT r.*, i.name AS image, r.alias AS original_path, k.grp AS "group", k.position, k.score, k.reason AS why, k.quote,
                                k.model, k.model_digest FROM record r JOIN image i ON i.image_id = r.image_id
                                LEFT JOIN ranking k ON k.record_id = r.record_id AND k.brief_id = ?
                                ORDER BY k.position IS NULL, k.position, r.image_id, r.path, r.record_id""", (brief_id,)):
            w.writerow([("'" + v if isinstance(v := r[c], str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v) for c in cols])
            n += 1
    return n


def make(args) -> None:
    guard.require()
    run = Run(args.out, args.operator)
    con, brief_id = run.con, db.get(run.con, "brief_id")
    brief = json.loads(con.execute("SELECT structured FROM brief WHERE brief_id = ?", (brief_id,)).fetchone()[0])
    out = run.dir / "report"
    out.mkdir(exist_ok=True)
    cover = coverage(con, brief_id)
    ranks = {r["record_id"]: r for r in con.execute("SELECT * FROM ranking WHERE brief_id = ?", (brief_id,))}
    # The three groups share the limit equally, then the rest of the queue by its order.
    chosen, left = [], args.limit
    per = max(1, args.limit // 4)
    for grp in ("fits", "against", "outside"):
        ids = [r["record_id"] for r in sorted((x for x in ranks.values() if x["grp"] == grp), key=lambda x: x["position"])][:per]
        chosen += ids
        left -= len(ids)
    have = set(chosen)
    for r in con.execute("SELECT record_id FROM model_queue ORDER BY priority, record_id"):
        rank = ranks.get(r[0])
        if r[0] not in have and not (rank and rank["grp"] in ("fits", "against", "outside")) and left > 0:
            chosen.append(r[0])
            left -= 1
    flagged = [r[0] for r in con.execute("SELECT record_id FROM record WHERE disposition IN ('flagged', 'unreadable') ORDER BY path LIMIT ?", (args.limit,))]
    rows = [con.execute("SELECT * FROM record WHERE record_id = ?", (i,)).fetchone() for i in chosen + flagged]
    items = []
    for r in rows:
        items.append(item(con, run.dir, r, ranks.get(r["record_id"])))
        guard.require(every=30)
    frames = dict(con.execute("SELECT sha256, keyframes FROM reading WHERE keyframes IS NOT NULL").fetchall())

    def thumb(r):
        if not r["sha256"] or r["disposition"] != "queued" or r["route"] not in ("image", "video", "scan"):
            return None
        how = "image" if content_class(r["true_type"]) == "image" else r["route"]
        try:
            return picture(run.dir, r["sha256"], how, json.loads(frames.get(r["sha256"]) or "[]"))
        except (OSError, subprocess.TimeoutExpired):
            return None

    with ThreadPoolExecutor(4) as pool:
        for it, src in zip(items, pool.map(thumb, rows)):
            if src:
                it["thumb"] = src
    volumes = [dict(v) for v in con.execute("SELECT image_id, partition, description, fs_type, length, files, error FROM volume ORDER BY image_id, start")]
    data = {"run_id": db.get(con, "run_id"), "made": runlog.utcnow(), "tool": __version__, "operator": db.get(con, "operator"),
            "timezone": db.get(con, "timezone"), "brief": {k: brief[k] for k in ("text", "window", "terms", "timezone")}, "coverage": cover,
            "images": [dict(r) for r in con.execute("SELECT image_id, name, size, sha256, md5, verified, after_ok FROM image")],
            "volumes": volumes, "known": db.get(con, "known_set"), "versions": db.get(con, "versions"),
            "stages": [dict(r) for r in con.execute("SELECT name, image_id, seconds FROM stage ORDER BY started")],
            "queue_total": con.execute("SELECT count(*) FROM model_queue").fetchone()[0],
            "flagged_total": con.execute("SELECT count(*) FROM record WHERE disposition IN ('flagged', 'unreadable')").fetchone()[0],
            "shown": len(chosen), "items": items}
    rows_csv = write_csv(con, out / "files.csv", brief_id)
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    page = (Path(__file__).parent / "report.html").read_text(encoding="utf-8").split("/*DATA*/null")
    html = body.join(page)
    (out / "review.html").write_bytes(html.encode("utf-8", "replace"))
    run.note("report made", items=len(items), csv_rows=rows_csv)
    print(f"{out / 'review.html'}: {len(items):,} items. {out / 'files.csv'}: {rows_csv:,} rows.")
