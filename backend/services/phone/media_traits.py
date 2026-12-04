"""Where a phone file came from, and when and where it was taken, from the file's own data (pd-media).

The report gives each file its path on the device (``body[1].path``), the file system's creation time
(``accessInfo`` ``CreationTime``) and, for many pictures, EXIF metadata: the capture time as the camera wrote it
(no zone) and a GPS position. These are read once per file into ``phone_file_traits`` (see the migration
``20261204_phone_file_traits``); the report's body is never changed.

``source`` is read from the device path. Measured on the live phones (3 Dec 2026): most picture files on a large
phone are the phone's or an app's own artwork (66,436 under one iPhone's app containers, 12,272 icons in
another's app bundles), the camera roll is under ``DCIM``, screenshots are named or foldered as such, and files
saved from the web sit in a Download folder or a browser's own folder. A file a message carried is "Sent or
received in chats" whatever its path: that is read at query time from the message links (``media.SOURCE_SQL``),
because the links change when a phone is read again and the path does not.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime

from sqlalchemy import text

log = logging.getLogger(__name__)

SOURCES = ("camera", "chats", "screenshot", "web", "system", "other")
SOURCE_WORDS = {
    "camera": "Taken with the camera",
    "chats": "Sent or received in chats",
    "screenshot": "Screenshots",
    "web": "Saved from the web",
    "system": "Part of the phone or an app",
    "other": "Elsewhere on the phone",
}
# one line for the chosen file's panel: where it came from, said of one file
SOURCE_ONE = {
    "camera": "Taken with this phone's camera",
    "chats": "Sent or received in a chat",
    "screenshot": "A screenshot",
    "web": "Saved from the web",
    "system": "Part of the phone's system or an app's own pictures and sounds",
    "other": "Kept elsewhere on the phone",
}

_SHOT = re.compile(r"(^|/)(screenshots?|screen ?shots?|screen_shots?|screen ?recordings?|screenrecorder)(/|$)"
                   r"|/(screenshot|screen shot|screen_shot|screen recording|screenrecord|screen_recording|"
                   r"capture d.?écran|captura de pantalla)[^/]*$")
_SYSTEM = re.compile(r"^/system/|^/applications/|/containers/bundle/|^/root/app/|\.apk/|^/root/fonts/|^/root/system/"
                     r"|\.framework/|^/private/var/mobileasset/|^/vendor/|^/product/")
_CAMERA = re.compile(r"/dcim/")
_THUMBS = re.compile(r"/\.thumbnails/|/\.thumbs/")
_WEB = re.compile(r"/downloads?/|/(safari|com\.android\.chrome|com\.google\.chrome\.ios|com\.sec\.android\.app\.sbrowser|"
                  r"org\.mozilla\.[a-z0-9_.]+|com\.opera\.[a-z0-9_.]+|com\.microsoft\.emmx|com\.brave\.browser|"
                  r"com\.duckduckgo\.mobile\.android)/")


def source_of(path: str | None) -> str:
    """The kept-where class of a device path. A screenshot in the camera roll is a screenshot; a camera roll
    thumbnail cache is not the camera's picture."""
    p = (path or "").replace("\\", "/").lower()
    if not p:
        return "other"
    if _SHOT.search(p):
        return "screenshot"
    if _SYSTEM.search(p):
        return "system"
    if _CAMERA.search(p) and not _THUMBS.search(p):
        return "camera"
    if _WEB.search(p):
        return "web"
    return "other"


_DMS = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*$")
_NUM = re.compile(r"^\s*-?\d+(?:\.\d+)?\s*$")


def _degrees(value, ref) -> float | None:
    """EXIF degrees as the report writes them: "38, 56, 59.81" (degrees, minutes, seconds) or a decimal, with the
    hemisphere in its own field (N/S, E/W)."""
    if value is None:
        return None
    s = str(value)
    m = _DMS.match(s)
    if m:
        d, mi, se = (float(x) for x in m.groups())
        v = abs(d) + mi / 60 + se / 3600
        v = -v if d < 0 else v
    elif _NUM.match(s):
        v = float(s)
    else:
        return None
    if str(ref or "").strip().upper()[:1] in ("S", "W"):
        v = -abs(v)
    return v


def position_of(meta: dict) -> tuple[float, float] | None:
    """(latitude, longitude) from a file's metadata, or None. Out-of-range or (0, 0) values are not a place."""
    lat = _degrees(meta.get("ExifEnumGPSLatitude"), meta.get("ExifEnumGPSLatitudeRef"))
    lon = _degrees(meta.get("ExifEnumGPSLongitude"), meta.get("ExifEnumGPSLongitudeRef"))
    if lat is None or lon is None:
        both = str(meta.get("MetaDataLatitudeAndLongitude") or "")
        if "/" in both:
            a, b = both.split("/", 1)
            lat, lon = _degrees(a, None), _degrees(b, None)
    if lat is None or lon is None:
        lat = _degrees(meta.get("Associated Location Latitude"), None)
        lon = _degrees(meta.get("Associated Location Longitude"), None)
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    return lat, lon


def taken_of(meta: dict) -> str | None:
    """The capture time as the picture's own data writes it (EXIF DateTimeOriginal, else the report's capture
    time), as text: it carries no zone, so it is never turned into an instant."""
    for name in ("ExifEnumDateTimeOriginal", "EXIFCaptureTime", "ExifEnumDateTimeDigitized"):
        v = str(meta.get(name) or "").strip()
        if v and not v.startswith("0000"):
            return v[:64]
    return None


_EXIF_STAMP = re.compile(r"^(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?")


def taken_words(taken: str | None) -> str | None:
    """"Fri 7 Oct 2022, 8:03 PM" for an EXIF stamp; any other form is shown as written."""
    if not taken:
        return None
    m = _EXIF_STAMP.match(taken)
    if not m:
        return taken
    try:
        d = datetime(*(int(x) for x in m.groups()[:5]))
    except ValueError:
        return taken
    hour = d.hour % 12 or 12
    return "%s %d %s %d, %d:%02d %s" % (d.strftime("%a"), d.day, d.strftime("%b"), d.year, hour, d.minute,
                                        "AM" if d.hour < 12 else "PM")


META_NAMES = ("ExifEnumGPSLatitude", "ExifEnumGPSLatitudeRef", "ExifEnumGPSLongitude", "ExifEnumGPSLongitudeRef",
              "MetaDataLatitudeAndLongitude", "Associated Location Latitude", "Associated Location Longitude",
              "ExifEnumDateTimeOriginal", "EXIFCaptureTime", "ExifEnumDateTimeDigitized")
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")

# strict paths: in lax mode a filter on an array of arrays unwraps one level too far and matches the wrong items;
# silent (the last argument) so a body of another shape gives nothing instead of an error
_READ = text(
    "SELECT pf.file_uid, pf.body -> 1 ->> 'path' AS path, "
    "jsonb_path_query_first(pf.body, 'strict $[3][*] ? (@[0] == \"accessInfo\")[3][*] ? (@[1].name == \"CreationTime\")[2]', "
    "'{}', true) "
    "#>> '{}' AS created, "
    "(SELECT jsonb_object_agg(it -> 1 ->> 'name', it ->> 2) FROM jsonb_path_query(pf.body, "
    "'strict $[3][*] ? (@[0] == \"metadata\")[3][*] ? (@[0] == \"item\")', '{}', true) it WHERE it -> 1 ->> 'name' = ANY(:names) "
    "AND coalesce(it ->> 2, '') <> '') AS meta "
    "FROM (SELECT * FROM phone_files pf0 WHERE pf0.extraction_id = CAST(:e AS uuid) AND (pf0.document_index, pf0.ordinal) "
    "> (:d, :o) ORDER BY pf0.document_index, pf0.ordinal LIMIT :n) pf WHERE NOT EXISTS (SELECT 1 FROM phone_file_traits t "
    "WHERE t.file_uid = pf.file_uid) ORDER BY pf.document_index, pf.ordinal")
# the key of the last file of each batch, so the next batch starts after it (one pass over the phone's files)
_LAST = text(
    "SELECT document_index, ordinal FROM (SELECT document_index, ordinal FROM phone_files WHERE extraction_id = "
    "CAST(:e AS uuid) AND (document_index, ordinal) > (:d, :o) ORDER BY document_index, ordinal LIMIT :n) k "
    "ORDER BY document_index DESC, ordinal DESC LIMIT 1")
_WRITE = text(
    "INSERT INTO phone_file_traits (file_uid, extraction_id, source, device_path, made_at, taken_text, latitude, "
    "longitude) VALUES (CAST(:u AS uuid), CAST(:e AS uuid), :s, :p, CAST(:m AS timestamptz), :t, :la, :lo) "
    "ON CONFLICT (file_uid) DO NOTHING")
BATCH = 5000
_checked: dict[str, tuple[int, float]] = {}
_lock = threading.Lock()
RECHECK_SECONDS = 60


def traits_row(file_uid, extraction_id, path, created, meta) -> dict:
    meta = meta or {}
    pos = position_of(meta)
    return {"u": str(file_uid), "e": str(extraction_id), "s": source_of(path), "p": path,
            "m": created if created and _STAMP.match(str(created)) else None, "t": taken_of(meta),
            "la": pos[0] if pos else None, "lo": pos[1] if pos else None}


def fill(conn, extraction_id) -> int:
    """Write the rows a phone's files lack, in batches; returns how many were written. Serialised per phone by an
    advisory lock, so two readers never read the same bodies twice."""
    ext = str(extraction_id)
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('phone_file_traits:' || :e))"), {"e": ext})
    written, d, o = 0, -32768, -2147483648
    while True:
        q = {"e": ext, "names": list(META_NAMES), "n": BATCH, "d": d, "o": o}
        last = conn.execute(_LAST, q).first()
        if last is None:
            return written
        rows = conn.execute(_READ, q).fetchall()
        if rows:
            conn.execute(_WRITE, [traits_row(r.file_uid, ext, r.path, r.created, r.meta) for r in rows])
            written += len(rows)
        d, o = last.document_index, last.ordinal


def _lacking(conn, ext) -> int:
    return int(conn.execute(text(
        "SELECT (SELECT count(*) FROM phone_files WHERE extraction_id = CAST(:e AS uuid)) - "
        "(SELECT count(*) FROM phone_file_traits WHERE extraction_id = CAST(:e AS uuid))"), {"e": ext}).scalar() or 0)


def ensure(conn, case_id, phones=None) -> None:
    """Make sure every file of these phones (every active phone of the case when none are named) has its row.
    The check is two counts, kept for ``RECHECK_SECONDS`` per phone; the fill runs on its own connection and
    commits, so a read-only request still sees the rows straight after."""
    if phones:
        exts = [str(p) for p in phones]
    else:
        exts = [str(r[0]) for r in conn.execute(text(
            "SELECT id FROM phone_extractions WHERE case_id = CAST(:c AS uuid) AND standing = 'active'"),
            {"c": str(case_id)})]
    now = time.monotonic()
    for ext in exts:
        with _lock:
            seen = _checked.get(ext)
        if seen and now - seen[1] < RECHECK_SECONDS:
            continue
        if _lacking(conn, ext) > 0:
            started = time.monotonic()
            with conn.engine.begin() as own:
                n = fill(own, ext)
            log.info("phone_file_traits: %s rows written for phone %s in %.1f s", n, ext, time.monotonic() - started)
        with _lock:
            _checked[ext] = (0, time.monotonic())


def forget() -> None:
    """Drop the kept checks (tests, and after a phone is read again)."""
    with _lock:
        _checked.clear()
