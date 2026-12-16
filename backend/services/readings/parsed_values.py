"""Values printed in a picture or said in a recording: dates, times, number plates, phone numbers, amounts, speeds.

A value is only what is printed. A date that can be read two ways has no value and says so; a plate is recognised by the
published forms of the countries listed here; the common American forms count only when they stand alone on a line.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

_MONTHS = {m: n for n, names in enumerate(("jan january", "feb february", "mar march", "apr april", "may", "jun june",
           "jul july", "aug august", "sep sept september", "oct october", "nov november", "dec december"), 1) for m in names.split()}
_MONTH = "(?:" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + ")"
_TIME = r"(?P<h>[01]?\d|2[0-3])[:.](?P<mi>[0-5]\d)(?:[:.](?P<s>[0-5]\d))?(?:\s?(?P<ap>[AaPp])\.?[Mm]\.?)?"
_DATES = (
    re.compile(r"(?<!\d)(?P<y>(?:19|20)\d\d)[-/.:](?P<m>0?[1-9]|1[0-2])[-/.:](?P<d>0?[1-9]|[12]\d|3[01])(?!\d)"),
    re.compile(rf"(?<!\d)(?P<d>0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?[\s.-]*(?P<mon>{_MONTH})[\s.,'-]*(?P<y>(?:19|20)\d\d)(?!\d)", re.I),
    re.compile(rf"\b(?P<mon>{_MONTH})\.?\s+(?P<d>0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?,?\s+(?P<y>(?:19|20)\d\d)(?!\d)", re.I),
    re.compile(r"(?<!\d)(?P<a>0?[1-9]|[12]\d|3[01])(?P<sep>[-/.])(?P<b>0?[1-9]|[12]\d|3[01])(?P=sep)(?P<y>(?:19|20)\d\d)(?!\d)"),
)
_CLOCK = re.compile(rf"(?<![\d:.,€£$]){_TIME}(?![\d:]|[.,]\d)")
_SPEED = re.compile(r"(?<![\d.])(?P<n>\d{1,3})\s?(?P<u>km/h|kmh|kph|mph)\b", re.I)
_AMOUNT = re.compile(
    r"(?P<pre>€|£|\$|EUR|GBP|USD)\s?(?P<n1>\d{1,3}(?:[,. ]\d{3})*(?:[.,]\d{2})?|\d+(?:[.,]\d{2})?)(?![\d])"
    r"|(?<![\d.,])(?P<n2>\d{1,3}(?:[,. ]\d{3})*[.,]\d{2}|\d+[.,]\d{2})\s?(?P<post>€|£|EUR|GBP|USD)(?!\w)", re.I)
_CURRENCY = {"€": "EUR", "£": "GBP", "$": "USD"}
_PHONE = re.compile(r"(?<![\w.])(?P<p>(?:\+\d{1,3}[\s().-]{0,2}|00\d{2,3}[\s().-]{1,2})(?:\d[\s().-]{0,2}){6,12}\d|0\d{1,4}[\s.-]?\d{3}[\s.-]?\d{3,4}"
                    r"|(?:\(\d{3}\)\s?|\d{3}[-.])\d{3}[-.]\d{4})(?![\w])")
_PLATES = (
    re.compile(r"(?<![A-Z0-9])(?P<p>(?:0\d|1[0-2]|[12]\d[12])[- ](?:C|CE|CN|CW|D|DL|G|KE|KK|KY|L|LD|LH|LK|LM|LS|MH|MN|MO|OY|RN|SO|T|W|WH|WX|WW)[- ]\d{1,6})(?![A-Z0-9])"),  # Ireland
    re.compile(r"(?<![A-Z0-9])(?P<p>[A-HJ-PR-Y][A-HJ-PR-Y]\d{2}[ ]?[A-HJ-PR-Z]{3})(?![A-Z0-9])"),  # Great Britain
)
_US_PLATE = re.compile(r"^[^A-Z0-9]{0,2}(?P<p>[A-Z]{3}[- ]?\d{3,4}|\d{3}[- ]?[A-Z]{3}|\d[A-Z]{3}\d{3})[^A-Z0-9]{0,2}$")
_NOT_PLATES = {"JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC", "MON", "TUE", "WED", "THU",
               "FRI", "SAT", "SUN", "IMG", "DSC", "REC", "VID", "PIN", "REF", "TEL", "EXT", "USD", "EUR", "GBP", "MPH", "KMH", "KPH",
               "FPS", "ISO", "TAX", "VAT", "QTY", "NO.", "BAY", "BOX", "BUS", "THE", "AND", "FOR", "LOT", "ACT"}
_COORDS = (
    re.compile(r"(?<![A-Za-z0-9])(?P<ns>[NS])\s?(?P<lat>\d{1,2}\.\d{3,})\s*[, ]?\s*(?P<ew>[EW])\s?(?P<lon>\d{1,3}\.\d{3,})(?!\d)"),
    re.compile(r"(?<![\d.])(?P<lat>-?\d{1,2}\.\d{4,})\s?°?(?P<ns>[NS])?\s*,\s*(?P<lon>-?\d{1,3}\.\d{4,})\s?°?(?P<ew>[EW])?(?!\d)"),
)
# Letters a reader confuses with digits are not repaired: a plate it cannot see clearly stays as words.


def _day(y: str, m: int, d: str) -> str | None:
    try:
        return date(int(y), m, int(d)).isoformat()
    except ValueError:
        return None


def _clock(match: re.Match) -> str | None:
    hour = int(match["h"])
    if match["ap"]:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if match["ap"].lower() == "p" else 0)
    return f"{hour:02d}:{match['mi']}" + (f":{match['s']}" if match["s"] else "")


def _dates(text: str) -> list[dict[str, Any]]:
    found, taken = [], []
    for pattern in _DATES:
        for m in pattern.finditer(text):
            if any(m.start() < e and m.end() > s for s, e in taken):
                continue
            groups, one = m.groupdict(), {"type": "date", "printed": m.group(0), "_at": m.span()}
            if groups.get("a"):  # day first or month first: only the numbers can tell
                first, second = int(groups["a"]), int(groups["b"])
                if first == second or second > 12:
                    value = _day(groups["y"], first, groups["b"]) if second > 12 else _day(groups["y"], second, groups["a"])
                elif first > 12:
                    value = _day(groups["y"], second, groups["a"])
                else:
                    both = [v for v in (_day(groups["y"], first, groups["b"]), _day(groups["y"], second, groups["a"])) if v]
                    found.append({**one, "unclear": True, "could_be": both})
                    taken.append(m.span())
                    continue
            else:
                month = _MONTHS[groups["mon"].lower()] if groups.get("mon") else int(groups["m"])
                value = _day(groups["y"], month, groups["d"])
            if value:
                found.append({**one, "value": value})
                taken.append(m.span())
    return found


def parse(text: str) -> list[dict[str, Any]]:
    """Every value printed in one line, in the order it stands there."""
    found = _dates(text)
    taken = [one["_at"] for one in found]

    def add(kind: str, value: str | None, match: re.Match, group: int | str = 0) -> None:
        span = match.span(group)
        if value and not any(span[0] < e and span[1] > s for s, e in taken):
            found.append({"type": kind, "value": value, "printed": match.group(group), "_at": span})
            taken.append(span)

    for pattern in _COORDS:
        for m in pattern.finditer(text):
            lat = float(m["lat"]) * (-1 if m["ns"] == "S" else 1)
            lon = float(m["lon"]) * (-1 if m["ew"] == "W" else 1)
            add("place", f"{lat!s},{lon!s}" if abs(lat) <= 90 and abs(lon) <= 180 else None, m)
    for m in _SPEED.finditer(text):
        add("speed", f"{int(m['n'])} {'mph' if m['u'].lower() == 'mph' else 'km/h'}", m)
    for m in _AMOUNT.finditer(text):
        sign, number = m["pre"] or m["post"], (m["n1"] or m["n2"]).replace(" ", "")
        whole, cents = (number[:-3], number[-2:]) if re.search(r"[.,]\d{2}$", number) else (number, None)
        whole = re.sub(r"\D", "", whole)
        add("amount", f"{int(whole)}{'.' + cents if cents else ''} {_CURRENCY.get(sign, sign.upper())}", m)
    for pattern in _PLATES:
        for m in pattern.finditer(text):
            add("plate", re.sub(r"[ ]", "", m["p"]).upper(), m, "p")
    alone = _US_PLATE.match(text.strip())  # this form is common in other words, so only a line that is nothing else
    if alone and not _NOT_PLATES & set(re.findall(r"[A-Z]+", alone["p"])):
        at = text.index(alone["p"])
        if not any(at < e and at + len(alone["p"]) > s for s, e in taken):
            found.append({"type": "plate", "value": re.sub(r"[ -]", "", alone["p"]), "printed": alone["p"], "_at": (at, at + len(alone["p"]))})
            taken.append((at, at + len(alone["p"])))
    for m in _CLOCK.finditer(text):
        value = _clock(m)
        if value and (":" in m.group(0) or m["ap"]):
            add("time", value, m)
    for m in _PHONE.finditer(text):
        digits = re.sub(r"\D", "", m["p"])
        add("phone", ("+" + digits[2:] if m["p"].startswith("00") else "+" + digits if m["p"].startswith("+") else digits), m, "p")
    found.sort(key=lambda one: one["_at"])
    joined: list[dict[str, Any]] = []
    for one in found:  # a date with its time beside it is one moment
        last = joined[-1] if joined else None
        if (last and last["type"] == "date" and last.get("value") and one["type"] == "time"
                and re.fullmatch(r"[\s,T@|-]{0,4}(?:at\s)?", text[last["_at"][1]:one["_at"][0]])):
            span = (last["_at"][0], one["_at"][1])
            joined[-1] = {"type": "datetime", "value": f"{last['value']}T{one['value']}", "printed": text[slice(*span)], "_at": span}
        else:
            joined.append(one)
    return [{k: v for k, v in one.items() if k != "_at"} for one in joined]
