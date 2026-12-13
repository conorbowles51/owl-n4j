"""Each row of Day by day in words: who or what it came from, and what it says (Phones › Day by day, pd-day B).

A message reads "WhatsApp, from Nell Ashby" over its text; a call "To Nell Ashby" over "Call, 2 min 4 s, Answered";
a place "Location from Apple Maps" over the address the report gives, or its position when it gives none; a search
"Search in Chrome" over the words typed, quoted. The words come from the record's own fields as the report wrote
them (``pv_text``), never reworded and never from a model. A record type with no words of its own reads as its plain
noun ("Change on the phone") with the app the report names.
"""
from __future__ import annotations

from sqlalchemy import text

from services.phone.reading_words import NOUNS

# report fields read for the words of a row, first found wins (per record type below)
FIELDS = ("Description", "Name", "Value", "Title", "Url", "SSId", "Source", "Identifier")
WHAT_FIELDS = {
    "Location": ("Description", "Name"),
    "LocationStay": ("Description", "Name"),
    "SearchedItem": ("Value",),
    "VisitedPage": ("Title", "Url"),
    "WebBookmark": ("Title", "Url"),
    "WirelessNetwork": ("SSId",),
    "Journey": ("Description", "Name"),
    # app use names the app as the report does (its name, else its id); a phone event reads the report's own value
    # ("Display on", "Unlocked") (cf-phoneapps)
    "AppsUsageLog": ("Name", "Identifier"),
    "ApplicationUsage": ("Name", "Identifier"),
    "DeviceEvent": ("Value",),
}
SOURCE_NOUN = {
    "Location": "Location", "LocationStay": "Stay", "Journey": "Journey", "SearchedItem": "Search",
    "VisitedPage": "Web page", "WebBookmark": "Bookmark", "WirelessNetwork": "WiFi network",
    "CellTower": "Mobile mast", "AppsUsageLog": "App use", "ApplicationUsage": "App use summary",
}
QUOTED = ("SearchedItem",)


def _name(x) -> str | None:
    if not x:
        return None
    return x.get("name") or (x.get("identifier") or {}).get("display")


def comm_words(row: dict) -> tuple[str | None, str]:
    """Who and what of a message, call or email row as Conversations builds it (``streams.build_rows``)."""
    frm = _name(row.get("from"))
    to = ", ".join(n for n in (_name(x) for x in row.get("to") or []) if n) or None
    d = row.get("direction")
    if d == "outgoing":
        who = "to %s" % to if to else None
    elif d == "incoming":
        who = "from %s" % frm if frm else None
    elif frm and to:
        who = "%s to %s" % (frm, to)
    else:
        who = frm or to
    if row.get("call"):
        what = row["call"].get("words") or "Call"
        return (who[0].upper() + who[1:] if who else None), what
    app = row.get("app")
    if app and who:
        who = "%s, %s" % (app, who)
    elif app:
        who = app
    elif who:
        who = who[0].upper() + who[1:]
    return who, row.get("body") or row.get("subject") or ""


def _source(fields: dict, summary: str | None, model_type: str | None) -> str | None:
    s = (fields.get("Source") or "").strip()
    if s:
        return s
    if summary and model_type and summary.startswith(model_type + " "):
        return summary[len(model_type) + 1:].strip() or None
    return None


def other_words(model_type: str | None, kind: str, fields: dict, summary: str | None,
                where: dict | None) -> tuple[str, str]:
    """Who and what of a place, search, web page or phone event, from its own report fields."""
    src = _source(fields, summary, model_type)
    noun = SOURCE_NOUN.get(model_type or "")
    if noun is None:
        one = NOUNS.get(model_type or "", (None,))[0]
        noun = (one[0].upper() + one[1:]) if one else (model_type or "Record")
    if kind == "navigation" and model_type == "SearchedItem":
        noun = "Maps search"
    if src:
        who = "%s from %s" % (noun, src) if model_type in ("Location", "LocationStay") else "%s in %s" % (noun, src)
    else:
        who = noun
    what = ""
    for f in WHAT_FIELDS.get(model_type or "", ()):
        v = (fields.get(f) or "").strip()
        if v:
            what = "“%s”" % v if model_type in QUOTED else v
            break
    if not what and where:
        what = "Near %s" % where["text"] if where.get("text") else ""
    return who, what


def report_fields(conn, case_id, record_uids) -> dict:
    """{record_uid: {field: first value}} of the fields the words use, for the given records."""
    uids = sorted({str(u) for u in record_uids})
    out: dict = {}
    if not uids:
        return out
    for r in conn.execute(text(
            "SELECT record_uid, field_path, value FROM pv_text WHERE case_id = :c AND record_uid = ANY(CAST(:u AS "
            "uuid[])) AND field_path = ANY(CAST(:f AS text[])) AND value IS NOT NULL ORDER BY record_uid, field_path, "
            "value_index"), {"c": str(case_id), "u": uids, "f": list(FIELDS)}):
        out.setdefault(str(r.record_uid), {}).setdefault(r.field_path, r.value)
    return out
