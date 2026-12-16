"""Stage 1b: files left in space no file uses, found by their content with PhotoRec.

The unallocated ranges come from The Sleuth Kit's list. They are copied, in order, into a work file whose empty stretches
take no disk space, so every carved file traces back to the byte of the image where it starts."""
from __future__ import annotations

import bisect
import collections
import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from . import db, guard
from .known import KnownSet
from .listing import record_id, settle
from .media import open_media

SLICE = 32 << 30             # work files of at most 32 GB, each overlapping the next
OVERLAP = 64 << 20
BLOCK = 4096


def _slices(ranges):
    """Group (image offset, length) ranges into slices; a slice starts again a little before the last one ended."""
    part, size = [], 0
    for start, length in ranges:
        while length:
            take = min(length, SLICE - size)
            part.append((start, take))
            start, length, size = start + take, length - take, size + take
            if size >= SLICE:
                yield part
                back, tail = [], OVERLAP
                for s, n in reversed(part):
                    use = min(n, tail)
                    back.append((s + n - use, use))
                    tail -= use
                    if not tail:
                        break
                part, size = back[::-1], sum(n for _, n in back)
    if part and size > (OVERLAP if size == OVERLAP else 0):
        yield part


def _write(media, part, path: Path) -> int:
    """Copy the ranges, skipping empty blocks. Returns the bytes that hold data."""
    at = used = 0
    with open(path, "wb") as out:
        for start, length in part:
            done = 0
            while done < length:
                data = media.read(start + done, min(4 << 20, length - done))
                if not data:
                    raise OSError(f"The image ended early at byte {start + done}")
                if data.count(0) != len(data):
                    for i in range(0, len(data), BLOCK):
                        block = data[i:i + BLOCK]
                        if block.count(0) != len(block):
                            out.seek(at + done + i)
                            out.write(block)
                            used += len(block)
                done += len(data)
            at += length
        out.truncate(at)
    return used


def carve(con, image: dict, run: Path, known_dir) -> dict:
    con.execute("DELETE FROM record WHERE kind = 'carved' AND image_id = ?", (image["image_id"],))
    media, known, counts = open_media(image["path"]), KnownSet(known_dir), collections.Counter()
    work = run / "tmp"
    work.mkdir(exist_ok=True)
    parts = [r[0] for r in con.execute("SELECT DISTINCT partition FROM unallocated WHERE image_id = ? ORDER BY partition",
                                       (image["image_id"],))]
    for partition in parts:
        ranges = [tuple(r) for r in con.execute("SELECT byte_start, byte_len FROM unallocated WHERE image_id = ? AND partition = ? "
                                                "AND byte_len > 0 ORDER BY seq", (image["image_id"], partition))]
        for part in _slices(ranges):
            guard.require()
            total = sum(n for _, n in part)
            tmp = Path(tempfile.mkdtemp(dir=work))
            try:
                used = _write(media, part, tmp / "free.img")
                counts["bytes_searched"] += total
                counts["bytes_with_data"] += used
                if not used:
                    continue
                if shutil.disk_usage(run).free < 3 * used:
                    raise SystemExit(f"Not enough free disk space to recover files from {used / 1e9:,.1f} GB of unused space.")
                p = subprocess.run(["photorec", "/debug", "/log", "/logname", str(tmp / "photorec.log"), "/d", str(tmp / "out"), "/cmd",
                                    str(tmp / "free.img"), "partition_none,options,paranoid,keep_corrupted_file_no,fileopt,everything,enable,"
                                    "search"], capture_output=True, cwd=tmp, timeout=48 * 3600, stdin=subprocess.DEVNULL,
                                   env={**os.environ, "TERM": "xterm"})
                reports = list(tmp.glob("out.*/report.xml"))
                if p.returncode or not reports:
                    raise OSError("PhotoRec stopped: " + (p.stderr or p.stdout).decode("utf-8", "replace")[-300:])
                starts, at = [], 0
                for _, n in part:
                    starts.append(at)
                    at += n
                for report in reports:
                    for f in ET.parse(report).getroot().iter("fileobject"):
                        name, size = f.findtext("filename"), int(f.findtext("filesize") or 0)
                        runs = [(int(b.get("img_offset")), int(b.get("len"))) for b in f.iter("byte_run")]
                        found = next((d / name for d in tmp.glob("out.*") if (d / name).exists()), None)
                        if not found or not runs or not size:
                            continue
                        i = bisect.bisect_right(starts, runs[0][0]) - 1
                        origin = part[i][0] + runs[0][0] - starts[i]
                        data = io.BytesIO(found.read_bytes())
                        sha, md5 = (hashlib.new(a, data.getvalue()).hexdigest() for a in ("sha256", "md5"))
                        address, shown = f"carved@{origin}", f"carved-{origin}{Path(name).suffix}"
                        path = f"/$Unallocated/{shown}"
                        out = settle(shown, data, size, sha, md5, known, run / "store")
                        db.put(con, "record", {"record_id": record_id(image["sha256"], partition, address, path), "kind": "carved",
                                               "image_id": image["image_id"], "image_hash": image["sha256"], "partition": partition,
                                               "fs_address": address, "path": path, "name": shown, "deleted": 1,
                                               "times": {"carved:runs": len(runs)}, **out})
                        counts["carved"] += 1
                con.commit()
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
    con.commit()
    return dict(counts)
