"""Stage 3a: text without a model, and the times, places and devices written inside files."""
from __future__ import annotations

import collections
import datetime as dt
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

from . import db, guard, messages
from .filetypes import content_class, decode_text

TIKA_PORT = 9998
TIKA_START = 900          # seconds; on a machine with much other work it has needed more than three minutes
MAX_TEXT = 20_000_000
PAGE_TEXT = 25            # fewer letters than this on a PDF page means the page is read from its picture
OCR_PAGES = 300


class Tika:
    """A Tika server of our own on the loopback address, for Office and other document formats."""

    def __enter__(self):
        jar = os.environ.get("TIKA_JAR", "/opt/tika/tika-server.jar")
        self.log = tempfile.TemporaryFile()
        self.p = subprocess.Popen(["java", "-Xmx1g", "-jar", jar, "-h", "127.0.0.1", "-p", str(TIKA_PORT)],
                                  stdout=self.log, stderr=self.log)
        until = time.monotonic() + TIKA_START
        while time.monotonic() < until:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{TIKA_PORT}/version", timeout=5) as r:
                    self.version = r.read().decode().strip()
                    return self
            except (urllib.error.URLError, OSError):
                if self.p.poll() is not None:
                    break
                time.sleep(1)
        self.log.seek(0)
        raise SystemExit("The document reader did not start: " + self.log.read().decode("utf-8", "replace")[-400:])

    def __exit__(self, *a):
        self.p.terminate()
        try:
            self.p.wait(30)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()

    def text(self, path: Path, mime: str) -> str:
        req = urllib.request.Request(f"http://127.0.0.1:{TIKA_PORT}/tika", data=path.read_bytes(), method="PUT",
                                     headers={"Accept": "text/plain; charset=UTF-8", "Content-Type": mime,
                                              "X-Tika-OCRskipOcr": "true"})
        with urllib.request.urlopen(req, timeout=600) as r:
            return r.read().decode("utf-8", "replace").strip()


def ocr(image: Path | str, langs: str) -> str:
    p = subprocess.run(["tesseract", str(image), "-", "-l", langs], capture_output=True, timeout=900,
                       env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    if p.returncode:
        raise ValueError(p.stderr.decode("utf-8", "replace").strip()[-300:] or "tesseract failed")
    return p.stdout.decode("utf-8", "replace").strip()


def _letters(s: str) -> int:
    return sum(c.isalnum() for c in s)


def _joined(pages: list[str]) -> tuple[str, list[int]]:
    starts, at = [], 0
    for p in pages:
        starts.append(at)
        at += len(p) + 2
    return "\n\n".join(pages), starts


def read_pdf(path: Path, langs: str) -> list[dict]:
    p = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=900)
    if p.returncode:
        raise ValueError(p.stderr.decode("utf-8", "replace").strip()[-300:])
    pages = [x.strip() for x in p.stdout.decode("utf-8", "replace").split("\f")]
    if pages and not pages[-1]:
        pages.pop()
    text, starts = _joined(pages)
    out = [{"kind": "text", "text": text, "pages": starts, "extractor": "pdftotext"}]
    blank = [i for i, t in enumerate(pages) if _letters(t) < PAGE_TEXT]
    if not pages:
        blank = [0]
    if blank:
        read = [""] * max(1, len(pages))
        with tempfile.TemporaryDirectory() as tmp:
            for i in blank[:OCR_PAGES]:
                subprocess.run(["pdftoppm", "-r", "200", "-f", str(i + 1), "-l", str(i + 1), "-singlefile", "-png", str(path),
                                f"{tmp}/p"], capture_output=True, timeout=600, check=True)
                read[i] = ocr(f"{tmp}/p.png", langs)
                Path(f"{tmp}/p.png").unlink()
        text, starts = _joined(read)
        err = f"Pages without a text layer were read up to the {OCR_PAGES}th; {len(blank) - OCR_PAGES} more were not." \
            if len(blank) > OCR_PAGES else None
        out.append({"kind": "ocr", "text": text, "pages": starts, "extractor": "tesseract", "error": err,
                    "scan": len(blank) * 2 >= max(1, len(pages))})
    return out


def _extract(job) -> tuple[str, list[dict]]:
    sha, mime, path, tika, langs, ocr_images = job
    cls = content_class(mime)
    try:
        if cls == "image":
            if not ocr_images:
                return sha, []
            source = path
            with tempfile.TemporaryDirectory() as tmp:
                from PIL import Image, ImageOps
                import pillow_heif
                pillow_heif.register_heif_opener()
                with Image.open(path) as im:
                    if min(im.size) < 100:
                        return sha, []
                    im = ImageOps.exif_transpose(im).convert("L")
                    if max(im.size) > 3000:
                        im.thumbnail((3000, 3000))
                    elif max(im.size) < 1500:
                        im = im.resize((im.width * 2, im.height * 2))
                    source = Path(tmp, "i.png")
                    im.save(source)
                return sha, [{"kind": "ocr", "text": ocr(source, langs), "extractor": "tesseract"}]
        if mime == "application/pdf":
            return sha, read_pdf(path, langs)
        if mime == "text/html":
            return sha, [{"kind": "text", "text": messages.html_text(decode_text(path.read_bytes()[:MAX_TEXT])), "extractor": "loupe-triage"}]
        if mime == "application/x-bplist":
            import plistlib
            return sha, [{"kind": "text", "text": str(plistlib.loads(path.read_bytes()))[:MAX_TEXT], "extractor": "plistlib"}]
        if cls == "db":
            text, cut = messages.dump_db(path)
            gone = messages.recover_deleted(path)
            if gone:
                text += "\n\nText recovered from deleted space\n" + "\n".join(g["text"] for g in gone)
            return sha, [{"kind": "text", "text": text, "extractor": "sqlite", "error": "Only the first 2 million characters were read." if cut else None}]
        if cls == "lnk":
            p = subprocess.run(["exiftool", "-s", "-G0", str(path)], capture_output=True, timeout=120)
            keep = [x for x in p.stdout.decode("utf-8", "replace").splitlines() if x.startswith("[LNK]")]
            return sha, [{"kind": "text", "text": "\n".join(keep), "extractor": "exiftool"}]
        if cls in ("text", "code", "chat"):
            size = path.stat().st_size
            with open(path, "rb") as f:
                text = decode_text(f.read(MAX_TEXT))
            return sha, [{"kind": "text", "text": text, "extractor": "loupe-triage",
                          "error": f"Only the first {MAX_TEXT:,} of {size:,} bytes were read." if size > MAX_TEXT else None}]
        if cls in ("document", "mail"):
            return sha, [{"kind": "text", "text": tika.text(path, mime)[:MAX_TEXT], "extractor": "tika"}]
    except (OSError, ValueError, subprocess.SubprocessError, urllib.error.URLError, RuntimeError, SyntaxError,
            OverflowError, AttributeError, TypeError, IndexError, KeyError) as e:
        return sha, [{"kind": "ocr" if cls == "image" else "text", "text": "", "extractor": "none",
                      "error": f"{type(e).__name__}: {e}"[:400]}]
    return sha, []


def run_text(con, run: Path, versions: dict, workers: int, langs: str, ocr_images: bool, progress=None) -> dict:
    from py3langid.langid import LanguageIdentifier, MODEL_FILE
    lang = LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)
    counts = collections.Counter()
    rows = con.execute("""SELECT DISTINCT r.sha256, r.true_type FROM record r LEFT JOIN extract e ON e.sha256 = r.sha256
                          WHERE r.disposition = 'read' AND r.encrypted = 0 AND e.sha256 IS NULL ORDER BY r.sha256""").fetchall()
    with Tika() as tika, ThreadPoolExecutor(workers) as pool:
        versions = {**versions, "tika": tika.version}
        jobs = [(r[0], r[1], run / "store" / r[0][:2] / r[0], tika, langs, ocr_images) for r in rows]
        for start in range(0, len(jobs), 64):
            for sha, parts in pool.map(_extract, jobs[start:start + 64]):
                for part in parts:
                    code = None
                    if _letters(part["text"]) >= 20:
                        code, sure = lang.classify(part["text"][:5000])
                        code = code if sure > 0.5 else None
                    db.put(con, "extract", {"sha256": sha, "kind": part["kind"], "text": part["text"], "language": code,
                                            "extractor": part["extractor"], "extractor_version": versions.get(part["extractor"]),
                                            "pages": part.get("pages"), "error": part.get("error")}, replace=True)
                    counts[part["kind"]] += 1
                    counts["errors"] += bool(part.get("error"))
                    if part.get("scan"):
                        con.execute("UPDATE record SET route = 'scan' WHERE sha256 = ?", (sha,))
            con.commit()
            guard.require(every=30)
            if progress:
                progress(min(start + 64, len(jobs)), len(jobs))
    for sha, text in con.execute("SELECT sha256, text FROM extract WHERE language IS NULL AND extractor IN ('loupe-triage', 'python-email')").fetchall():
        if _letters(text) >= 20:
            code, sure = lang.classify(text[:5000])
            if sure > 0.5:
                con.execute("UPDATE extract SET language = ? WHERE sha256 = ? AND kind = 'text'", (code, sha))
    con.commit()
    return dict(counts)


# --- EXIF and other metadata ----------------------------------------------------------------------------------------

TAGS = ["DateTimeOriginal", "CreateDate", "ModifyDate", "OffsetTimeOriginal", "OffsetTime", "SubSecTimeOriginal", "GPSLatitude",
        "GPSLongitude", "GPSDateTime", "GPSDateStamp", "GPSTimeStamp", "GPSCoordinates", "Make", "Model", "SerialNumber", "Software",
        "ImageWidth", "ImageHeight", "Duration", "MediaCreateDate", "TrackCreateDate", "CreationDate", "Title", "Author", "Creator",
        "LastModifiedBy", "Producer", "Comment", "UserComment", "Orientation", "AndroidVersion", "ContentCreateDate", "DateTime",
        "CreationTime", "Encoder"]
_STAMP = re.compile(r"(\d{4})[:-](\d\d)[:-](\d\d)[ T](\d\d):(\d\d)(?::(\d\d))?(?:\.\d+)?\s*(Z|[+-]\d\d:?\d\d)?")


def parse_stamp(text, offset, zone) -> dt.datetime | None:
    """A printed time with its own zone, else ``offset`` (a string such as +01:00), else ``zone``."""
    m = _STAMP.match(str(text or ""))
    if not m or m.group(1) == "0000":
        return None
    try:
        when = dt.datetime(*(int(x) for x in m.groups()[:5]), int(m.group(6) or 0))
    except ValueError:
        return None
    tz = m.group(7) or offset
    if tz == "Z":
        return when.replace(tzinfo=messages.UTC)
    if tz and re.match(r"[+-]\d\d:?\d\d$", tz):
        return dt.datetime.fromisoformat(when.isoformat() + tz)
    return when.replace(tzinfo=zone) if zone else None


def metadata_row(tags: dict, cls: str, zone: ZoneInfo) -> dict:
    """The record columns one file's metadata fills."""
    flat = {}
    # The Composite group joins a coordinate with its N, S, E or W; the bare EXIF number has lost its sign.
    for key, value in sorted(tags.items(), key=lambda t: not t[0].startswith("Composite:")):
        group, _, name = key.rpartition(":")
        flat.setdefault(name, (group, value))
    get = lambda n: flat.get(n, (None, None))[1]                                             # noqa: E731
    times = {f"{flat[n][0]}:{n}": flat[n][1] for n in ("DateTimeOriginal", "CreateDate", "ModifyDate", "OffsetTimeOriginal", "GPSDateTime",
                                                       "MediaCreateDate", "TrackCreateDate", "CreationDate", "CreationTime",
                                                       "ContentCreateDate", "DateTime", "Title", "Author", "Creator",
                                                       "LastModifiedBy", "Software", "Comment", "UserComment")
             if n in flat and flat[n][1] not in ("", None, "0000:00:00 00:00:00")}
    out = {}
    offset = get("OffsetTimeOriginal") or get("OffsetTime")
    if cls == "image":
        when = parse_stamp(get("DateTimeOriginal"), offset, zone) or parse_stamp(get("CreateDate"), offset, zone)
        out["taken_at"] = messages.z(when)
        gps = parse_stamp(get("GPSDateTime"), "Z", None)
        if when and gps and abs((when - gps).total_seconds()) > 300:
            mins = round((when - gps).total_seconds() / 60)
            times["clock"] = f"The camera clock reads {abs(mins)} minutes {'ahead of' if mins > 0 else 'behind'} the GPS time."
            times["gps_utc"] = messages.z(gps)
    elif cls in ("video", "audio"):
        # QuickTime stores UTC; CreationDate carries its own zone when the phone wrote one.
        when = parse_stamp(get("CreationDate"), None, zone) or parse_stamp(get("CreateDate"), "Z", None) or \
            parse_stamp(get("MediaCreateDate"), "Z", None) or parse_stamp(get("DateTimeOriginal"), offset, zone) or \
            parse_stamp(get("CreationTime"), "Z", None)
        out["internal_at"] = messages.z(when)
    else:
        when = parse_stamp(get("CreateDate"), None, zone) or parse_stamp(get("ModifyDate"), None, zone)
        out["internal_at"] = messages.z(when)
    lat, lon = get("GPSLatitude"), get("GPSLongitude")
    if lat in (None, "") and get("GPSCoordinates"):
        bits = re.findall(r"-?\d+\.\d+", str(get("GPSCoordinates")))
        lat, lon = (bits + [None, None])[:2]
    try:
        if lat not in (None, "") and lon not in (None, "") and (float(lat), float(lon)) != (0.0, 0.0):
            out["lat"], out["lon"] = float(lat), float(lon)
    except (TypeError, ValueError):
        pass
    device = " ".join(str(x).strip() for x in (get("Make"), get("Model")) if x)
    out["device"] = device or None
    for col, tag in (("width", "ImageWidth"), ("height", "ImageHeight")):
        try:
            out[col] = int(get(tag))
        except (TypeError, ValueError):
            pass
    try:
        out["duration_ms"] = round(float(get("Duration")) * 1000)
    except (TypeError, ValueError):
        pass
    return {**{k: v for k, v in out.items() if v is not None}, "times": times}


def run_metadata(con, run: Path, zone: str, workers: int) -> dict:
    rows = con.execute("""SELECT sha256, true_type FROM record WHERE disposition = 'read' AND sha256 IS NOT NULL AND kind NOT IN
                          ('mail', 'conversation', 'browsing', 'calls') GROUP BY sha256""").fetchall()
    rows = [r for r in rows if content_class(r[1]) in ("image", "video", "audio", "document")]
    types, zone = dict(tuple(r) for r in rows), ZoneInfo(zone)
    shas = list(types)

    def batch(part):
        with tempfile.NamedTemporaryFile("w", suffix=".args") as f:
            f.write("\n".join(str(run / "store" / s[:2] / s) for s in part) + "\n")
            f.flush()
            p = subprocess.run(["exiftool", "-j", "-n", "-G0", "-api", "largefilesupport=1", *[f"-{t}" for t in TAGS], "-@", f.name],
                               capture_output=True, timeout=7200)
        return json.loads(p.stdout or b"[]")

    n = collections.Counter()
    with ThreadPoolExecutor(workers) as pool:
        for found in pool.map(batch, [shas[i:i + 200] for i in range(0, len(shas), 200)]):
            for tags in found:
                sha = Path(tags.pop("SourceFile")).name
                cols = metadata_row(tags, content_class(types[sha]), zone)
                printed = cols.pop("times")
                for r in con.execute("SELECT record_id, times FROM record WHERE sha256 = ?", (sha,)).fetchall():
                    db.update(con, r["record_id"], times={**json.loads(r["times"] or "{}"), **printed} or None, **cols)
                n["read"] += 1
                n["with_time"] += bool(cols.get("taken_at") or cols.get("internal_at"))
                n["with_place"] += "lat" in cols
            con.commit()
    return dict(n)
