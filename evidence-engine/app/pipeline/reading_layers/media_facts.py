"""The metadata layer: each time, place and device the file itself states, with its source. Nothing is merged."""
from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

from services.readings.reading_format import layer, producer

WHOLE = {"whole": True}
_ISO6709 = re.compile(r"^([+-]\d{1,3}(?:\.\d+)?)([+-]\d{1,3}(?:\.\d+)?)")
# Clocks that were never set. A container written by a program often carries one of these, not a time.
_UNSET = ("1904-01-01", "1970-01-01", "0000-00-00")


@lru_cache(maxsize=8)
def program_version(name: str) -> str | None:
    """The version a program prints first, or None."""
    for flag in ("-version", "--version"):
        try:
            done = subprocess.run([name, flag], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None
        found = re.search(r"(?:version\s+|tesseract\s+v?)(\S+)", (done.stdout or done.stderr or ""))
        if done.returncode == 0 and found:
            return found.group(1)
    return None


def probe(path: str) -> dict[str, Any]:
    """ffprobe's own answer about a recording, or {} when it has none."""
    try:
        done = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path],
                              capture_output=True, text=True, timeout=120)
        return json.loads(done.stdout or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def _utc(printed: str) -> str | None:
    """UTC when the source states its zone; None when it does not."""
    try:
        when = datetime.fromisoformat(printed.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if when.tzinfo else None


def _fact(field: str, name: str, source: str, printed: Any, **more: Any) -> dict[str, Any]:
    return {"anchor": dict(WHOLE), "field": field, "name": name, "source": source, "printed": str(printed).strip(),
            **{k: v for k, v in more.items() if v is not None}}


def container_facts(found: dict[str, Any]) -> list[dict[str, Any]]:
    """Creation time, place and device a recording's container states. The same value in the container and in its
    tracks is said once."""
    items, seen = [], set()
    tags: list[tuple[str, str]] = [(k, v) for k, v in ((found.get("format") or {}).get("tags") or {}).items()]
    for stream in found.get("streams") or []:
        tags += [(k, v) for k, v in (stream.get("tags") or {}).items()]
    for name, value in tags:
        key, value = name.lower(), str(value).strip()
        if not value or (key, value) in seen:
            continue
        seen.add((key, value))
        if key in ("creation_time", "com.apple.quicktime.creationdate", "date"):
            if not value.startswith(_UNSET):
                items.append(_fact("time", name, "container", value, utc=_utc(value)))
        elif key in ("location", "com.apple.quicktime.location.iso6709", "location-eng"):
            place = _ISO6709.match(value)
            if place:
                items.append(_fact("place", name, "container", value, lat=float(place[1]), lon=float(place[2])))
        elif key in ("make", "model", "com.apple.quicktime.make", "com.apple.quicktime.model", "com.android.manufacturer",
                     "com.android.model"):
            items.append(_fact("device", name, "container", value))
    return items


def photo_facts(record: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The EXIF time, place and camera, from ``services.photo_metadata``'s record."""
    record, items = record or {}, []
    taken = record.get("date_taken") or {}
    if isinstance(taken, str):
        taken = {"local": taken}
    if taken.get("local"):
        offset = taken.get("offset")
        printed = taken["local"] + (offset or "")
        items.append(_fact("time", taken.get("tag") or "DateTimeOriginal", "exif", printed, utc=_utc(printed) if offset else None))
    gps = record.get("gps") or {}
    lat, lon = gps.get("latitude", gps.get("lat")), gps.get("longitude", gps.get("lon"))
    if lat is not None and lon is not None:
        items.append(_fact("place", "GPS", "exif", f"{lat}, {lon}", lat=float(lat), lon=float(lon)))
    camera = record.get("camera") or {}
    name = camera if isinstance(camera, str) else " ".join(str(camera[k]) for k in ("make", "model") if camera.get(k))
    if name:
        items.append(_fact("device", "Make and Model", "exif", name))
    return items


def overlay_facts(ocr: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Times and places a camera burned into its picture, taken from the OCR layer's overlay lines."""
    items = []
    for item in (ocr or {}).get("items") or []:
        if not item.get("overlay"):
            continue
        for value in item.get("parsed") or []:
            where = {k: v for k, v in item["anchor"].items()}
            if value["type"] == "datetime" and not value.get("unclear"):
                items.append({"anchor": where, "field": "time", "name": "burned-in clock", "source": "overlay",
                              "printed": value["printed"], "read_from": item["id"]})
            elif value["type"] == "place" and value.get("value"):
                lat, lon = (float(v) for v in value["value"].split(","))
                items.append({"anchor": where, "field": "place", "name": "burned-in position", "source": "overlay",
                              "printed": value["printed"], "lat": lat, "lon": lon, "read_from": item["id"]})
    return items


def clock_offset(printed_seconds: float, frame_ms: int) -> float:
    return printed_seconds - frame_ms / 1000


def check_clocks(lines: list[dict[str, Any]], tolerance: float = 2.0) -> int:
    """A burned-in clock runs with the clip: the printed time less the frame's own time is the same on every frame.
    A line whose clock does not run with most of the others was misread (a 0 taken for an 8): its value is marked
    unclear and says so. The words stay as read. Needs three clocks, two of them agreeing. Returns how many."""
    clocks = []
    for line in lines:
        for value in line.get("parsed") or []:
            if value["type"] == "datetime" and value.get("value") and line["anchor"].get("frame_ms") is not None:
                at = datetime.fromisoformat(value["value"])
                clocks.append((line, value, (at - datetime(1970, 1, 1)).total_seconds() - line["anchor"]["frame_ms"] / 1000))
    if len(clocks) < 3:
        return 0
    agreeing = max(([c for c in clocks if abs(c[2] - base[2]) <= tolerance] for base in clocks), key=len)
    if len(agreeing) < 2 or len(agreeing) * 2 <= len(clocks):
        return 0
    offset = sorted(c[2] for c in agreeing)[len(agreeing) // 2]
    marked = 0
    for line, value, found in clocks:
        if abs(found - offset) > tolerance:
            due = datetime(1970, 1, 1) + timedelta(seconds=offset + line["anchor"]["frame_ms"] / 1000)
            value.pop("value")
            value.update(unclear=True, why=f"The clock on the other frames gives {due:%Y-%m-%d %H:%M:%S} here.")
            marked += 1
    return marked


EXIFTOOL_TAGS = ("DateTimeOriginal", "CreateDate", "ModifyDate", "Software", "CreatorTool", "ProcessingSoftware", "HistoryAction",
                 "HistorySoftwareAgent", "HistoryWhen", "DerivedFromDocumentID", "OriginalDocumentID", "Make", "Model", "SerialNumber",
                 "LensModel", "GPSDateTime", "Encoder", "CompressorName", "MediaCreateDate")


def exiftool_layer(path: str, number: int) -> dict[str, Any]:
    """What exiftool finds of when the file was made, by what, and whether it was saved again. Each tag as it is printed."""
    version = None
    try:
        version = subprocess.run(["exiftool", "-ver"], capture_output=True, text=True, timeout=60).stdout.strip()
        done = subprocess.run(["exiftool", "-json", "-G1", "-struct", *(f"-{tag}" for tag in EXIFTOOL_TAGS), path],
                              capture_output=True, text=True, timeout=300)
        found = json.loads(done.stdout or "[{}]")[0]
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as exc:
        missing = isinstance(exc, FileNotFoundError)
        return layer("metadata", number, producer("program", "exiftool", version=version), state="not_run" if missing else "failed",
                     reason="exiftool is not set up on this machine." if missing else f"exiftool could not read the file: {str(exc)[:200]}")
    items = []
    for name, value in found.items():
        if ":" not in name or value in ("", None) or str(value).startswith(("0000:00:00", "1904:01:01")):
            continue
        tag = name.split(":", 1)[1]
        field = "time" if "Date" in tag or tag == "HistoryWhen" else "device" if tag in ("Make", "Model", "SerialNumber", "LensModel") else "other"
        printed = ", ".join(map(str, value)) if isinstance(value, list) else str(value)
        items.append(_fact(field, name, "exif" if not name.startswith(("QuickTime", "Track", "Matroska")) else "container", printed[:500]))
    return layer("metadata", number, producer("program", "exiftool", version=version), items)


def metadata_layer(items: list[dict[str, Any]], made_with: str) -> dict[str, Any]:
    return layer("metadata", 1, producer("program", made_with, version=program_version(made_with)), items)


__all__ = ["check_clocks", "container_facts", "metadata_layer", "overlay_facts", "photo_facts", "probe",
           "program_version"]
