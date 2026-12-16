"""People seen on separate frames, joined into numbered tracks by what they wear and where they stand.

No face is compared and nobody is named. Two sightings are joined only between neighbouring frames and only when one
pairing is clearly the best; otherwise they stay two numbers, and the layer says that one person may have two.
"""
from __future__ import annotations

import re
from typing import Any

from services.readings.reading_format import extent

NOTE = ("People are numbered by what they wear and where they stand. Nobody is identified, and one person may have more "
        "than one number.")
JOIN_AT = 0.5
_WORDS = re.compile(r"[a-z]+")
_PLAIN = {"a", "an", "the", "and", "in", "on", "of", "with", "is", "are", "to", "at", "person", "wearing", "standing", "sitting",
          "left", "right", "side", "center", "centre", "middle", "front", "back", "picture", "image", "frame", "who", "has", "their",
          "his", "her", "man", "woman", "near", "next"}


def _looks(text: str) -> set[str]:
    return {w for w in _WORDS.findall(text.lower()) if len(w) > 2} - _PLAIN


def _overlap(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b:
        return 0.0
    across, down = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if across <= 0 or down <= 0:
        return 0.0
    both = across * down
    return both / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - both)


def likeness(a: dict[str, Any], b: dict[str, Any]) -> float:
    """0 to 1. Clothes count twice as much as place. With no clothes described, place alone is never enough."""
    first, second = _looks(a["text"]), _looks(b["text"])
    if not first or not second:
        return 0.0
    clothes = len(first & second) / min(len(first), len(second))
    return (2 * clothes + _overlap(a.get("box"), b.get("box"))) / 3


def tracks(frames: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> list[dict[str, Any]]:
    """``frames``: (the frame's anchor without a box, the people seen on it), in time order. Returns people items."""
    found: list[dict[str, Any]] = []
    before: list[dict[str, Any]] = []
    for where, seen in frames:
        pairs = sorted(((likeness(track["last"], person), t, p) for t, track in enumerate(before) for p, person in enumerate(seen)),
                       reverse=True)
        joined_t, joined_p, now = set(), set(), []
        for score, t, p in pairs:
            if score < JOIN_AT or t in joined_t or p in joined_p:
                continue
            rival = any(abs(score - other) < 0.1 and (ot == t) != (op == p) and ot not in joined_t and op not in joined_p
                        for other, ot, op in pairs)
            if rival:  # two people dressed alike: which is which cannot be told
                continue
            joined_t.add(t)
            joined_p.add(p)
            before[t]["last"] = seen[p]
            before[t]["sightings"].append(_sighting(where, seen[p]))
            now.append(before[t])
        for p, person in enumerate(seen):
            if p not in joined_p:
                track = {"last": person, "text": person["text"], "sightings": [_sighting(where, person)]}
                found.append(track)
                now.append(track)
        before = now
    items = []
    for number, track in enumerate(found, 1):
        places = [s["anchor"] for s in track["sightings"]]
        whole = {k: v for k, v in extent(places).items() if k != "page_end"}
        items.append({"anchor": whole or {"whole": True}, "person": f"person {number}", "text": track["text"],
                      "sightings": track["sightings"]})
    return items


def _sighting(where: dict[str, Any], person: dict[str, Any]) -> dict[str, Any]:
    box = person.get("box")
    return {"anchor": {**{k: v for k, v in where.items() if k != "whole"}, **({"box": box} if box else {})} or {"whole": True}}
