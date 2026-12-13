"""A chat's files (pd-chat C): every file the thread's messages carry, each with the message that carried it, for the
files panel beside the conversation.

The files come from the same rows the chat draws (``streams.build_rows``), so the panel and the bubbles always agree:
a file reached by several references is one file, and a reference with no file of its own is listed once, as
missing, and never beside a file that is shown (UXP-01). Taken time and place come from the picture's own metadata
as the report writes it, and only when the report has them.
"""
from __future__ import annotations

from collections import defaultdict

from sqlalchemy import text

from services.phone import streams as S
from services.phone.filters import StreamFilter

FILES_MAX = 2000
TAKEN_TIME = ("ExifEnumDateTimeOriginal", "EXIFCaptureTime", "ExifEnumDateTime")
TAKEN_PLACE = ("MetaDataLatitudeAndLongitude", "ExifEnumGPSLatitude", "ExifEnumGPSLongitude",
               "Associated Location Latitude", "Associated Location Longitude")


def _taken(conn, file_uids: list) -> dict:
    """``{file_uid: {"time", "place"}}`` from each file's own metadata, the values as the report writes them."""
    if not file_uids:
        return {}
    got = defaultdict(dict)
    for r in conn.execute(text(
            "SELECT pf.file_uid::text AS u, it -> 1 ->> 'name' AS n, it -> 3 -> 0 ->> 2 AS v FROM phone_files pf, "
            "jsonb_array_elements(CASE WHEN jsonb_typeof(pf.body -> 3) = 'array' THEN pf.body -> 3 ELSE '[]'::jsonb "
            "END) m, jsonb_array_elements(CASE WHEN jsonb_typeof(m -> 3) = 'array' THEN m -> 3 ELSE '[]'::jsonb END) "
            "it WHERE pf.file_uid = ANY(CAST(:u AS uuid[])) AND m ->> 0 = 'metadata' AND it ->> 0 = 'item' AND "
            "it -> 1 ->> 'name' = ANY(:n) AND coalesce(it -> 3 -> 0 ->> 2, '') <> ''"),
            {"u": file_uids, "n": list(TAKEN_TIME + TAKEN_PLACE)}):
        got[r.u].setdefault(r.n, r.v.strip())
    out = {}
    for u, items in got.items():
        when = next((items[k] for k in TAKEN_TIME if items.get(k)), None)
        place = items.get("MetaDataLatitudeAndLongitude")
        if not place:
            for lat, lon in (("ExifEnumGPSLatitude", "ExifEnumGPSLongitude"),
                             ("Associated Location Latitude", "Associated Location Longitude")):
                if items.get(lat) and items.get(lon):
                    place = "%s, %s" % (items[lat], items[lon])
                    break
        out[u] = {"time": when, "place": place}
    return out


def thread_files(conn, f: StreamFilter, thread_key: str, limit: int = FILES_MAX) -> dict:
    """Every attachment of the thread's messages under the filter's zone and names, oldest message first. ``items``:
    ``{event_uid, record_uid, time, from, direction, file_uid, filename, category, verification, url, size,
    taken}``. ``complete`` is false when more than ``limit`` messages carry files; the screen then says how many it
    shows."""
    g = f.model_copy(update={"threads": [thread_key], "flags": f.flags.model_copy(update={"has_attachment": True})})
    q, ctx = S._query(conn, g)
    zone = S.resolve_zone(conn, g)
    rows = conn.execute(text(
        "WITH m AS (%s) SELECT * FROM m WHERE %s ORDER BY sort_instant ASC NULLS LAST, event_uid LIMIT %d"
        % (q.matched_sql(), S._shown(g), int(limit) + 1)), q.params).fetchall()
    complete = len(rows) <= limit
    built = S.build_rows(conn, ctx, rows[:limit], zone["name"], g)
    uids = sorted({a["file_uid"] for r in built for a in r["attachments"] if a["file_uid"]})
    sizes = {str(u): s for u, s in conn.execute(text(
        "SELECT file_uid, size FROM pv_file WHERE file_uid = ANY(CAST(:u AS uuid[]))"), {"u": uids})} if uids else {}
    taken = _taken(conn, uids)
    items = []
    for r in built:
        for a in r["attachments"]:
            items.append({"event_uid": r["event_uid"], "record_uid": r["record_uid"], "time": r["time"],
                          "from": r["from"], "direction": r["direction"], "file_uid": a["file_uid"],
                          "filename": a["filename"], "category": a["category"], "verification": a["verification"],
                          "url": a.get("url"), "absence": a.get("absence"), "entry": a.get("entry"), "size": sizes.get(a["file_uid"]) if a["file_uid"] else None,
                          "taken": taken.get(a["file_uid"]) if a["file_uid"] else None})
    return {"thread_key": thread_key, "items": items, "complete": complete, "messages_shown": min(len(rows), limit),
            "zone": zone}


def place(conn, case_id, record_uid) -> dict | None:
    """Where a record sits in the conversations: its message's thread and event (pd-chat E: Media's "Show it in the
    chat" names the message's record). A record with no event of its own (an attachment record) is found through its
    parent message. None when no conversation holds it."""
    r = conn.execute(text(
        "SELECT ev.thread_key, ev.event_uid::text AS event_uid, ev.extraction_id::text AS extraction_id FROM pv_comm_event ev "
        "WHERE ev.case_id = CAST(:c AS uuid) AND ev.record_uid IN (CAST(:r AS uuid), (SELECT s.parent_record_uid FROM "
        "phone_record_summaries s WHERE s.record_uid = CAST(:r AS uuid) LIMIT 1)) "
        "ORDER BY (ev.record_uid = CAST(:r AS uuid)) DESC LIMIT 1"), {"c": str(case_id), "r": str(record_uid)}).first()
    if r is None:
        return None
    return {"thread_key": r.thread_key or (S.NO_THREAD_PREFIX + r.extraction_id), "event_uid": r.event_uid,
            "extraction_id": r.extraction_id}
