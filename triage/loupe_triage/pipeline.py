"""The run: stages in order, each recorded, each skipped when it has finished before."""
from __future__ import annotations

import getpass
import json
import os
import shutil
import time
import uuid
from pathlib import Path

from . import __version__, carve as carving, cuts, db, expand, extract, filetypes, guard, listing, media, readers, runlog

STAGES = ["intake", "list", "read", "carve", "open", "text", "metadata", "near", "order"]


class Run:
    def __init__(self, folder: str, who: str | None = None, create: bool = False):
        self.dir = Path(folder)
        if create:
            self.dir.mkdir(parents=True, exist_ok=True)
            (self.dir / "store").mkdir(exist_ok=True)
        elif not (self.dir / "run.db").exists():
            raise SystemExit(f"{folder} holds no triage run.")
        self.con = db.connect(self.dir / "run.db")
        self.log = runlog.RunLog(self.dir / "run-log.jsonl", who or db.get(self.con, "operator") or getpass.getuser())

    def note(self, event: str, **data) -> None:
        line = self.log.add(event, **data)
        db.put_run(self.con, "log_seq", line["seq"])
        db.put_run(self.con, "log_head", line["hash"])
        self.con.commit()

    def stage(self, name: str, work, image_id: int = 0, say: str = "") -> dict:
        """Run ``work`` once. Its counts are kept and shown again on a rerun."""
        old = self.con.execute("SELECT * FROM stage WHERE name = ? AND image_id = ?", (name, image_id)).fetchone()
        if old and old["finished"]:
            print(f"{say or name}: done before", flush=True)
            return json.loads(old["counts"] or "{}")
        guard.require()
        started, t = runlog.utcnow(), time.monotonic()
        print(f"{say or name} ...", flush=True)
        self.note("stage started", stage=name, image=image_id or None)
        try:
            counts = work() or {}
        except BaseException as e:
            self.con.rollback()
            self.note("stage stopped", stage=name, image=image_id or None, error=f"{type(e).__name__}: {e}"[:500])
            raise
        seconds = round(time.monotonic() - t, 1)
        db.put(self.con, "stage", {"name": name, "image_id": image_id, "version": __version__, "started": started,
                                   "finished": runlog.utcnow(), "seconds": seconds, "counts": counts}, replace=True)
        self.note("stage finished", stage=name, image=image_id or None, seconds=seconds, counts=counts)
        print(f"{say or name}: {seconds:,.0f} s  {json.dumps(counts)[:300]}", flush=True)
        return counts

    def images(self) -> list[dict]:
        return [dict(r) for r in self.con.execute("SELECT * FROM image ORDER BY image_id")]


def progress(label: str):
    last = [0.0]

    def show(done, total):
        now = time.monotonic()
        if now - last[0] > 10 or done == total:
            last[0] = now
            print(f"  {label}: {done:,} of {total:,}", flush=True)
    return show


def intake(run: Run, number: int, path: str) -> dict:
    reader = readers.reader_for(path, number)
    name = reader.name
    got = reader.fingerprint(progress(name))
    wrong = {k: v for k, v in got["stored"].items() if k in got and got[k] != v}
    db.put(run.con, "image", {"image_id": number, "path": str(path), "name": name, "format": got["format"], "size": got["size"],
                              "sha256": got["sha256"], "md5": got["md5"], "stored_hashes": got["stored"],
                              "verified": int(bool(set(got["stored"]) & set(got)) and not wrong)}, replace=True)
    if wrong:
        run.con.commit()
        raise SystemExit(f"{name} does not match the hash stored in it when it was made: {wrong}. Do not use this copy.")
    same = run.con.execute("SELECT name FROM image WHERE sha256 = ? AND image_id <> ?", (got["sha256"], number)).fetchone()
    if same:
        raise SystemExit(f"{name} holds the same disk as {same[0]}. Give the tool one of them.")
    return {k: got[k] for k in ("sha256", "md5", "size", "format")} | {"stored": got["stored"]}


def check_after(run: Run) -> None:
    """Hash every image again. A difference stops the run loudly: the evidence, or the disk it is on, changed."""
    bad = []
    for im in run.images():
        got = readers.reader_for(im["path"], im["image_id"]).fingerprint(progress(f"{im['name']}, second hash"))
        ok = got["sha256"] == im["sha256"]
        run.con.execute("UPDATE image SET after_sha256 = ?, after_ok = ? WHERE image_id = ?", (got["sha256"], int(ok), im["image_id"]))
        run.note("image hashed again", image=im["name"], sha256=got["sha256"], unchanged=ok)
        if not ok:
            bad.append(im["name"])
    if bad:
        raise SystemExit(f"THE EVIDENCE CHANGED DURING THE RUN: {', '.join(bad)}. Do not rely on this run.")
    ok, why = runlog.verify(run.dir / "run-log.jsonl", db.get(run.con, "log_seq"), db.get(run.con, "log_head"))
    if not ok:
        raise SystemExit(f"The run log is damaged: {why}.")


def set_brief(run: Run, path: str) -> dict:
    brief = cuts.load_brief(path)
    db.put(run.con, "brief", {"brief_id": brief["brief_id"], "text": brief["text"], "structured": brief, "created": runlog.utcnow()})
    db.put_run(run.con, "brief_id", brief["brief_id"])
    run.note("brief", brief_id=brief["brief_id"], sha256=brief["sha256"], window=brief["window"], terms=len(brief["terms"]))
    return brief


def order(run: Run, brief: dict) -> dict:
    hits = cuts.find_hits(run.con, brief)
    routes = cuts.finish(run.con, brief)
    total = cuts.accounting(run.con)
    return {"hits": hits, "routes": routes, "records": total["total"]}


def export_records(run: Run) -> None:
    """One JSON line per record, in the shape of SCHEMA.md."""
    tmp = run.dir / "records.jsonl.part"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in run.con.execute("SELECT * FROM record ORDER BY image_id, path, record_id"):
            row = dict(r)
            row["times"] = json.loads(row["times"]) if row["times"] else {}
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp, run.dir / "records.jsonl")


def reading_list(run: Run) -> int:
    """What Loupe's reader still has to read, in the order of the queue: ``python -m app.read_file --list <run>/documents/to-read.jsonl``."""
    folder = run.dir / "documents"
    folder.mkdir(exist_ok=True)
    seen, rows = set(), run.con.execute("""SELECT sha256, name, alias, route, kind, true_type, ext_mismatch FROM record WHERE disposition = 'queued' AND sha256 IS NOT NULL
                                           ORDER BY priority, image_id, path, record_id""").fetchall()
    with open(folder / "to-read.jsonl.part", "w", encoding="utf-8") as f:
        for r in rows:
            out = folder / f"{r['sha256']}.json"
            if r["sha256"] in seen or out.exists():
                continue
            seen.add(r["sha256"])
            f.write(json.dumps({"path": str((run.dir / "store" / r["sha256"][:2] / r["sha256"]).absolute()), "out": str(out.absolute()),
                                "name": filetypes.reading_name(db.given_name(r), r["true_type"] or "", r["kind"], bool(r["ext_mismatch"])), "route": r["route"], "sha256": r["sha256"]}, ensure_ascii=False) + "\n")
    os.replace(folder / "to-read.jsonl.part", folder / "to-read.jsonl")
    return len(seen)


def triage(args) -> None:
    guard.require()
    run = Run(args.out, args.operator, create=True)
    con = run.con
    paths = [os.path.abspath(p) for p in args.image]
    before = db.get(con, "images")
    if before and before != paths:
        raise SystemExit("This run folder belongs to other images. Start a new folder.")
    for p in paths:
        if not os.path.exists(p):
            raise SystemExit(f"{p} does not exist.")
        if os.path.commonpath([os.path.abspath(args.out), p]) == os.path.abspath(args.out):
            raise SystemExit("The evidence must not lie inside the run folder.")
    brief_now = cuts.load_brief(args.brief)
    zone = args.timezone or db.get(con, "timezone") or brief_now["timezone"]
    if not db.get(con, "run_id"):
        db.put_run(con, "run_id", uuid.uuid4().hex)
    versions = media.tool_versions()
    settings = {"workers": args.workers, "carve": not args.no_carve, "ocr_images": not args.no_image_ocr, "languages": args.languages,
                "known": args.known, "timezone": zone, "max_file_gb": args.max_file_gb}
    for key, value in (("images", paths), ("operator", run.log.who), ("tool_version", __version__), ("versions", versions),
                       ("settings", settings), ("timezone", zone)):
        db.put_run(con, key, value)
    known = listing.KnownSet(args.known, say=True)
    run.note("run started", tool=__version__, versions=versions, settings=settings, images=paths, known_set=known.sources)
    db.put_run(con, "known_set", known.sources)
    if not len(known):
        print("No known-file set was given, so no file is set aside as a known system file.", flush=True)
    work = run.dir / "tmp"
    for i, p in enumerate(paths, 1):
        run.stage("intake", lambda: intake(run, i, p), i, f"Hashing {Path(p).name}")
        im = dict(con.execute("SELECT * FROM image WHERE image_id = ?", (i,)).fetchone())
        reader = readers.reader_for(p, i)
        run.stage("list", lambda: listing.list_source(con, reader, im, run.dir, zone), i, f"Listing the files on {im['name']}")
        need = con.execute("""SELECT coalesce(sum(size), 0) FROM record WHERE image_id = ? AND disposition = 'pending'""", (i,)).fetchone()[0]
        free = shutil.disk_usage(run.dir).free
        if need > free and not args.force:
            raise SystemExit(f"{im['name']} lists {need / 1e9:,.0f} GB of files and the run folder has {free / 1e9:,.0f} GB free. Known system "
                             "files are not copied, so less may do. Free some space, or add --force to go on.")
        run.stage("read", lambda: listing.read_all(con, reader, im, run.dir / "store", args.known, args.workers, args.max_file_gb << 30,
                                                   progress("files read")), i, f"Reading the files on {im['name']}")
        if not args.no_carve and con.execute("SELECT 1 FROM unallocated WHERE image_id = ?", (i,)).fetchone():
            run.stage("carve", lambda: carving.carve(con, im, run.dir, args.known, args.workers), i, f"Looking in the unused space of {im['name']}")
    run.stage("open", lambda: expand.Opener(con, run.dir, args.known, zone).run_all(), say="Opening archives, mail, chats and databases")
    run.stage("text", lambda: extract.run_text(con, run.dir, versions, args.workers, args.languages, not args.no_image_ocr, progress("files")),
              say="Reading text")
    run.stage("metadata", lambda: extract.run_metadata(con, run.dir, zone, args.workers), say="Reading times, places and devices")
    run.stage("near", lambda: cuts.near_copies(con, run.dir, args.workers), say="Grouping near copies of pictures")
    if db.get(con, "brief_id") != brief_now["brief_id"]:
        con.execute("DELETE FROM stage WHERE name = 'order'")
        cuts.reorder(con)
        set_brief(run, args.brief)
    run.stage("order", lambda: order(run, brief_now), say="Ordering the queue by the brief")
    shutil.rmtree(work, ignore_errors=True)
    export_records(run)
    reading_list(run)
    check_after(run)
    run.note("run finished", records=cuts.accounting(con)["total"])
    total = cuts.accounting(con)
    print(f"\n{total['total']:,} records")
    for r in total["reasons"]:
        print(f"  {r['n']:>9,}  {r['disposition']}: {r['reason_code']}")


def reorder(args) -> None:
    """Order the same run by another brief."""
    guard.require()
    run = Run(args.out, args.operator)
    if run.con.execute("SELECT 1 FROM stage WHERE name = 'near' AND finished IS NOT NULL").fetchone() is None:
        raise SystemExit("This run has not finished. Start it again with the same folder first.")
    run.con.execute("DELETE FROM stage WHERE name = 'order'")
    cuts.reorder(run.con)
    brief = set_brief(run, args.brief)
    run.stage("order", lambda: order(run, brief), say="Ordering the queue by the brief")
    export_records(run)
    reading_list(run)


def verify(args) -> None:
    guard.require()
    run = Run(args.out, args.operator)
    check_after(run)
    cuts.accounting(run.con)
    print("The images match their first hashes, the log is unbroken and the counts add up.")
