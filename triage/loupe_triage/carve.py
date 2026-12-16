"""Stage 1b: files left in space no file uses, found by their content with PhotoRec, and the mail addresses, phone numbers and
web addresses that lie there, found with bulk_extractor.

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
from .listing import keep, record_id, settle
from .media import open_media, tool_versions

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


FEATURES = {"email.txt": "Mail address", "telephone.txt": "Phone number", "url.txt": "Web address"}


def _around(f, at: int, value: str) -> str:
    """The readable text on both sides of a value, as it lies on the disk."""
    raw = value.encode("utf-8", "replace")
    f.seek(at)
    wide = f.read(len(raw)) != raw                                  # each letter takes two bytes
    back = min(at, 120 if wide else 60)
    f.seek(at - back)
    data = f.read(back + len(raw) * (2 if wide else 1) + (120 if wide else 60))
    text = data.decode("utf-16-le" if wide else "utf-8", "replace")
    i = text.find(value)
    if i < 0:
        return ""
    ok = lambda c: c.isprintable() and c != "\ufffd"                                                  # noqa: E731
    a, b = i, i + len(value)
    while a and ok(text[a - 1]):
        a -= 1
    while b < len(text) and ok(text[b]):
        b += 1
    return " ".join(text[a:b].split())


def _features(free: Path, tmp: Path, origin, found: dict, workers: int) -> None:
    """Mail addresses, phone numbers and web addresses with bulk_extractor. ``found`` keeps every place each one was seen."""
    out = tmp / "features"
    p = subprocess.run(["bulk_extractor", "-q", "-j", str(workers), "-E", "email", "-e", "accts", "-o", str(out), str(free)],
                       capture_output=True, timeout=48 * 3600, stdin=subprocess.DEVNULL)
    if p.returncode or not (out / "email.txt").exists():
        raise OSError("bulk_extractor stopped: " + (p.stderr or p.stdout).decode("utf-8", "replace")[-300:])
    with open(free, "rb") as f:
        for name, kind in FEATURES.items():
            with open(out / name, encoding="utf-8", errors="replace") as lines:
                for line in lines:
                    cols = line.rstrip("\n").split("\t")
                    if line.startswith("#") or len(cols) < 2 or not cols[0].isdigit():
                        continue
                    at, value = int(cols[0]), cols[1]
                    places = found.setdefault((kind, value), [set(), ""])
                    places[0].add(origin(at))
                    places[1] = places[1] or _around(f, at, value)


def _keep_features(con, image: dict, partition, found: dict, run: Path) -> int:
    """One record for the partition: each value, how often it was seen, and the byte of the image where it is first seen."""
    if not found:
        return 0
    rows = sorted(((kind, value, sorted(places), text) for (kind, value), (places, text) in found.items()),
                  key=lambda r: (list(FEATURES.values()).index(r[0]), r[1].lower(), r[1]))
    lines = ["Found in unused disk space. The text beside each one is what lies next to it on the disk."]
    for kind, value, places, text in rows:
        seen = "once, at byte" if len(places) == 1 else f"{len(places):,} times, first at byte"
        lines.append(f"{kind}: {value} ({seen} {places[0]})" + (f". Beside it: {text}" if text and text != value else ""))
    data = "\n".join(lines).encode("utf-8", "replace")
    sha, name = hashlib.sha256(data).hexdigest(), "addresses-and-numbers.txt"
    address, path = f"found@{rows[0][2][0]}", f"/$Unallocated/{name}"
    keep(run / "store", sha, io.BytesIO(data))
    db.put(con, "record", {"record_id": record_id(image["sha256"], partition, address, path), "kind": "found_text", "image_id": image["image_id"],
                           "image_hash": image["sha256"], "partition": partition, "fs_address": address, "path": path, "name": name,
                           "deleted": 1, "sha256": sha, "md5": hashlib.md5(data).hexdigest(), "size": len(data), "true_type": "text/plain",
                           "disposition": "read", "expanded": 1})
    db.put(con, "extract", {"sha256": sha, "kind": "text", "text": data.decode("utf-8"), "extractor": "bulk_extractor",
                            "extractor_version": tool_versions().get("bulk_extractor", "")}, replace=True)
    return len(rows)


def carve(con, image: dict, run: Path, known_dir, workers: int = 2) -> dict:
    con.execute("DELETE FROM record WHERE kind IN ('carved', 'found_text') AND image_id = ?", (image["image_id"],))
    media, known, counts = open_media(image["path"]), KnownSet(known_dir), collections.Counter()
    work = run / "tmp"
    work.mkdir(exist_ok=True)
    parts = [r[0] for r in con.execute("SELECT DISTINCT partition FROM unallocated WHERE image_id = ? ORDER BY partition",
                                       (image["image_id"],))]
    for partition in parts:
        ranges = [tuple(r) for r in con.execute("SELECT byte_start, byte_len FROM unallocated WHERE image_id = ? AND partition = ? "
                                                "AND byte_len > 0 ORDER BY seq", (image["image_id"], partition))]
        loose: dict = {}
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
                starts, at = [], 0
                for _, n in part:
                    starts.append(at)
                    at += n

                def origin_of(where):
                    i = bisect.bisect_right(starts, where) - 1
                    return part[i][0] + where - starts[i]
                _features(tmp / "free.img", tmp, origin_of, loose, workers)
                p = subprocess.run(["photorec", "/debug", "/log", "/logname", str(tmp / "photorec.log"), "/d", str(tmp / "out"), "/cmd",
                                    str(tmp / "free.img"), "partition_none,options,paranoid,keep_corrupted_file_no,fileopt,everything,enable,"
                                    "search"], capture_output=True, cwd=tmp, timeout=48 * 3600, stdin=subprocess.DEVNULL,
                                   env={**os.environ, "TERM": "xterm"})
                reports = list(tmp.glob("out.*/report.xml"))
                if p.returncode or not reports:
                    raise OSError("PhotoRec stopped: " + (p.stderr or p.stdout).decode("utf-8", "replace")[-300:])
                for report in reports:
                    for f in ET.parse(report).getroot().iter("fileobject"):
                        name, size = f.findtext("filename"), int(f.findtext("filesize") or 0)
                        runs = [(int(b.get("img_offset")), int(b.get("len"))) for b in f.iter("byte_run")]
                        found = next((d / name for d in tmp.glob("out.*") if (d / name).exists()), None)
                        if not found or not runs or not size:
                            continue
                        origin = origin_of(runs[0][0])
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
        counts["addresses_and_numbers"] += _keep_features(con, image, partition, loose, run)
    con.commit()
    return dict(counts)
