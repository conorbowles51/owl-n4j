"""Stage 1: list every item of a source, then read each one. The source's reader knows how; this module does not.

Reading hashes each file, recognises its type and keeps a copy of what a model may need. It continues where it stopped."""
from __future__ import annotations

import collections
import hashlib
import io
import os
import tempfile
from concurrent.futures import ProcessPoolExecutor, FIRST_COMPLETED, wait
from pathlib import Path

from . import db, guard
from .filetypes import content_class, identify, mismatch
from .known import KnownSet

MEMORY = 64 << 20          # a file up to this size is held in memory while it is read; a larger one is spooled to disk
HEAD = 256 << 10


def record_id(image_hash: str, partition: str, address: str, path: str, locator: str = "") -> str:
    key = "|".join((image_hash, partition, address, path, locator or ""))
    return hashlib.sha256(key.encode("utf-8", "surrogatepass")).hexdigest()[:20]


# --- reading --------------------------------------------------------------------------------------------------------

_w: dict = {}


def list_source(con, reader, image: dict, work: Path, zone: str) -> dict:
    """Write every row of the reader as a ``pending`` record."""
    n = image["image_id"]
    for table in ("record", "volume", "unallocated"):
        con.execute(f"DELETE FROM {table} WHERE image_id = ?", (n,))
    files = collections.Counter()
    for row in reader.rows(work, zone):
        entries = row.pop("entries", [])
        row = {"kind": "file", "partition": "p0@0", "fs_address": row["path"], "disposition": "pending", **row}
        row["name"] = row.get("name") or row["path"].rsplit("/", 1)[-1]
        rid = record_id(image["sha256"], row["partition"], row["fs_address"], row["path"], row.get("locator"))
        before = con.total_changes
        db.put(con, "record", {"record_id": rid, "image_id": n, "image_hash": image["sha256"], **row})
        if con.total_changes == before:
            raise SystemExit(f"The source lists {row['path']} twice at the same address.")
        for i, e in enumerate(entries):
            db.put(con, "entry", {"entry_id": f"{rid}-{i}", "record_id": rid, "container_id": rid, "seq": i, **e})
        files[row["partition"]] += 1
    for v in reader.volumes:
        db.put(con, "volume", {"image_id": n, "files": files[v["partition"]], **v})
    for i, (partition, start, length) in enumerate(reader.unused):
        db.put(con, "unallocated", {"image_id": n, "partition": partition, "seq": i, "byte_start": start, "byte_len": length})
    con.commit()
    return {"files": sum(files.values()), **reader.counts}


def _worker(reader, store, known_dir):
    _w.update(reader=reader, store=Path(store), known=KnownSet(known_dir))


def keep(store: Path, sha: str, source) -> None:
    """Put a file's bytes in the store under its SHA-256, checking the hash of what was written."""
    target = store / sha[:2] / sha
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".part-")
    h = hashlib.sha256()
    try:
        with os.fdopen(fd, "wb") as out:
            source.seek(0)
            while chunk := source.read(4 << 20):
                h.update(chunk)
                out.write(chunk)
        with open(tmp, "rb") as back:
            if h.hexdigest() != sha or hashlib.file_digest(back, "sha256").hexdigest() != sha:
                raise OSError("The copy does not match its hash")
        os.chmod(tmp, 0o444)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


# Classes whose bytes no later stage reads.
NOT_KEPT = {"program", "font", "system", "empty"}


def settle(name: str, source, size: int, sha: str, md5: str, known: KnownSet, store: Path) -> dict:
    """Type, first disposition and the kept copy of one file, the same for a file on the disk and an archive member."""
    source.seek(0)
    head = source.read(HEAD)
    path = getattr(source, "name", None)
    mime, locked = identify(head, path if isinstance(path, str) else io.BytesIO(source.getvalue()), size)
    out = {"sha256": sha, "md5": md5, "size": size, "true_type": mime, "encrypted": int(locked),
           "ext_mismatch": int(mismatch(name, mime)), "disposition": "read", "reason_code": None, "reason": None}
    cls = content_class(mime)
    if size and sha in known:
        out.update(disposition="known", reason_code="known_file", reason="Known system or program file: its hash is in the known-file set.")
    elif cls == "empty":
        out.update(disposition="set_aside", reason_code="empty", reason="Empty file.")
    elif cls == "program":
        out.update(disposition="set_aside", reason_code="program", reason="A program, not in the known-file set.")
    elif cls == "font":
        out.update(disposition="set_aside", reason_code="font", reason="A font.")
    elif cls == "system":
        out.update(disposition="set_aside", reason_code="system_data",
                   reason="Windows system data. No model reads it; Autopsy opens it.")
    if out["disposition"] == "read":
        keep(store, sha, source)
    return out


def spool(chunks, size: int, folder):
    """(open file, bytes, SHA-256, MD5, read error) of a stream; a large one goes to disk."""
    out = io.BytesIO() if size <= MEMORY else tempfile.NamedTemporaryFile(dir=folder, prefix=".spool-")
    sha, md5, done, short = hashlib.sha256(), hashlib.md5(), 0, None
    try:
        for data in chunks:
            sha.update(data)
            md5.update(data)
            out.write(data)
            done += len(data)
    except OSError as e:                                                       # a bad sector: keep what came before it
        short = str(e).strip()[:300] or "read error"
    out.flush()
    return out, done, sha.hexdigest(), md5.hexdigest(), short


def _read_one(row):
    rid, size = row["record_id"], row["size"] or 0
    lost = {"disposition": "unreadable", "reason_code": "no_content", "reason": "Listed, but its content could not be read."}
    try:
        source, done, sha, md5, short = spool(_w["reader"].read(row), size, _w["store"])
        with source:
            if size and not done:
                return rid, {**lost, "error": short or "no data"}
            out = settle(row["name"] or "", source, done, sha, md5, _w["known"], _w["store"])
        if done < size:
            out.update(error=f"Only {done:,} of {size:,} bytes could be read. {short or ''}".strip(), size=size)
        return rid, out
    except Exception as e:                                                     # one bad file never stops the run
        return rid, {**lost, "error": f"{type(e).__name__}: {e}"[:500]}


def read_all(con, reader, image, store: Path, known_dir: str | None, workers: int, max_file: int, progress=None) -> dict:
    """Read every pending file of one source. Results are committed as they come, so a stopped run continues."""
    rows = [dict(r) for r in con.execute("SELECT record_id, partition, fs_address, path, locator, name, size FROM record "
                                         "WHERE image_id = ? AND disposition = 'pending'", (image["image_id"],))]
    for r in [r for r in rows if (r["size"] or 0) > max_file]:
        db.update(con, r["record_id"], disposition="flagged", reason_code="too_large",
                  reason=f"Larger than the {max_file >> 30} GB limit for one file. Open it in Autopsy.")
    address = lambda r: [int(x) if x.isdigit() else 0 for x in r["fs_address"].split("-")[:1]]   # noqa: E731
    jobs = sorted((r for r in rows if (r["size"] or 0) <= max_file), key=lambda r: (r["partition"], address(r), r["path"]))
    reader = reader.fresh(con)
    counts, done = collections.Counter(), 0
    for old in store.glob(".spool-*"):
        old.unlink()
    with ProcessPoolExecutor(workers, initializer=_worker,
                             initargs=(reader, str(store), known_dir)) as pool:
        waiting, feed = set(), iter(jobs)
        try:
            while True:
                while len(waiting) < workers * 8 and (job := next(feed, None)) is not None:
                    waiting.add(pool.submit(_read_one, job))
                if not waiting:
                    break
                finished, waiting = wait(waiting, return_when=FIRST_COMPLETED)
                for f in finished:
                    rid, out = f.result()
                    db.update(con, rid, **out)
                    counts[out["disposition"]] += 1
                    done += 1
                con.commit()
                guard.require(every=30)
                if progress:
                    progress(done, len(jobs))
        except BaseException:
            pool.shutdown(cancel_futures=True)
            raise
    con.commit()
    return dict(counts)
