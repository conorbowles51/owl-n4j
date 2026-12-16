"""Where two readers disagree about the same thing, or a file's own dates do. Each is said for a person to look at.
Nothing here decides which is right, and no reading is changed."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from services.readings.reading_format import layer, producer

FURTHEST_ZONE_S = 14 * 3600
CLOCK_SLACK_S = 120
MOST = 40


def _letters(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


# words for one kind of thing, so that a "vehicle" in the description is no difference from a van the object reader found
KINDS = [{"vehicle", "car", "van", "truck", "lorry", "suv", "pickup", "pickup truck", "bus", "motorcycle", "sedan"},
         {"paper", "document", "receipt", "letter", "note", "ticket", "invoice", "bill", "form", "papers"},
         {"phone", "mobile phone", "cell phone", "smartphone", "cellphone"},
         {"gun", "handgun", "pistol", "rifle", "shotgun", "firearm", "revolver", "weapon"},
         {"number plate", "license plate", "licence plate", "registration plate", "plate"},
         {"money", "cash", "banknote", "bank note", "note", "dollar bill", "bill"},
         {"screen", "monitor", "television", "tv", "laptop", "computer", "tablet"}]


def _one_of(thing: str) -> str:
    thing = thing.lower()
    return thing[:-1] if thing.endswith("s") and not thing.endswith("ss") and len(thing) > 3 else thing


def _same_thing(a: str, b: str) -> bool:
    a, b = _one_of(a), _one_of(b)
    first, second = set(a.split()), set(b.split())
    return first <= second or second <= first or any((a in kind or first & kind) and (b in kind or second & kind) for kind in KINDS)


def things_not_found(named: list[tuple[str, dict[str, Any], set[str]]]) -> list[dict[str, Any]]:
    """``named``: (a thing the image model names, the description item, the things the object reader found there)."""
    missing: dict[str, list[dict[str, Any]]] = {}
    for thing, item, found in named:
        if not any(_same_thing(thing, one) for one in found):
            missing.setdefault(thing, []).append(item)
    together: dict[tuple[str, ...], list[str]] = {}
    for thing, at in missing.items():
        together.setdefault(tuple(item["id"] for item in at), []).append(thing)
    items = []
    for ids, things in together.items():
        at = missing[things[0]]
        names = " and ".join(filter(None, [", ".join(f'"{t}"' for t in things[:-1]), f'"{things[-1]}"']))
        often = f" in {len(at)} of the pictures" if len(at) > 1 else ""
        items.append({"anchor": dict(at[0]["anchor"]), "text": f"The image model names {names}{often}; the object reader does not find {'one' if len(things) == 1 else 'them'}.",
                      "rests_on": list(ids)})
    return items


def lines_read_twice(pairs: list[tuple[dict[str, Any], dict[str, Any]]]) -> list[dict[str, Any]]:
    """``pairs``: (the text reader's item, the image model's item) for the same line."""
    return [{"anchor": dict(first["anchor"]), "text": f"One line is read two ways: \"{first['text']}\" and \"{second['text']}\".",
             "rests_on": [first["id"], second["id"]]} for first, second in pairs if _letters(first["text"]) != _letters(second["text"])]


def _seconds(value: str) -> float | None:
    try:
        return (datetime.fromisoformat(value[:19]) - datetime(1970, 1, 1)).total_seconds()
    except ValueError:
        return None


def clocks_apart(ocr: list[dict[str, Any]], facts: list[dict[str, Any]], duration_ms: int = 0) -> list[dict[str, Any]]:
    """The clock a camera printed in the picture against the time the file states. Zones are not known, so a difference
    of whole quarter hours up to 14 is no disagreement. One per file time: the first printed clock."""
    printed = next(((item, value) for item in ocr for value in item.get("parsed") or []
                    if item.get("overlay") and value["type"] == "datetime" and value.get("value")), None)
    if printed is None:
        return []
    item, value = printed
    shown = _seconds(value["value"])
    if shown is None:
        return []
    shown -= item["anchor"].get("frame_ms", 0) / 1000
    items = []
    for fact in facts:
        stated = _seconds(fact.get("utc") or fact["printed"].replace(" ", "T")) if fact["field"] == "time" and fact["source"] in ("exif", "container") else None
        if stated is None:
            continue
        # a container states when recording began or when it ended
        apart = min((abs(shown + off - stated) for off in (0, duration_ms / 1000)))
        rest = min(apart % 900, 900 - apart % 900)
        if apart > FURTHEST_ZONE_S + CLOCK_SLACK_S or rest > CLOCK_SLACK_S:
            items.append({"anchor": dict(item["anchor"]), "text": f"The clock in the picture reads {value['printed']}; the file states {fact['printed']} ({fact['name']}).",
                          "rests_on": [item["id"], fact["id"]]})
            break
    return items


def edited(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A file that states it was saved again after it was made, or that a picture editor wrote it."""
    by = {}
    for fact in facts:
        by.setdefault(fact["name"].split(":")[-1].casefold(), fact)
    items = []
    made, saved = by.get("datetimeoriginal") or by.get("createdate"), by.get("modifydate")
    if made and saved:
        first, second = _seconds(_iso(made["printed"])), _seconds(_iso(saved["printed"]))
        if first is not None and second is not None and second - first > CLOCK_SLACK_S:
            items.append({"anchor": {"whole": True}, "text": f"The file states it was made {made['printed']} and saved again {saved['printed']}.",
                          "rests_on": [made["id"], saved["id"]]})
    for name in ("software", "creatortool", "historysoftwareagent", "processingsoftware"):
        fact = by.get(name)
        if fact and re.search(r"photoshop|lightroom|gimp|snapseed|picsart|facetune|canva|pixelmator|affinity|paint|premiere|final cut|capcut|lavf|handbrake|imovie|davinci",
                              fact["printed"], re.I):
            items.append({"anchor": {"whole": True}, "text": f"The file states it was written by {fact['printed']}, a program that edits or re-saves files.",
                          "rests_on": [fact["id"]]})
            break
    return items


def _iso(printed: str) -> str:
    """EXIF writes its dates with colons."""
    return re.sub(r"^(\d{4}):(\d{2}):(\d{2})[ T]", r"\1-\2-\3T", printed.strip())


def checks_layer(*found: list[dict[str, Any]]) -> dict[str, Any]:
    items = [item for group in found for item in group]
    notes = [f"{len(items)} differences were found; the first {MOST} are listed."] if len(items) > MOST else None
    return layer("checks", 1, producer("program", "Loupe cross-checks", settings={"clock_slack_seconds": CLOCK_SLACK_S}), items[:MOST], notes=notes)
