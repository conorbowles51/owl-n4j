"""A phone's counts under Cellebrite Reader's own category names, with Loupe's count beside each (lx-phonecheck).

A person checks a phone's reading against Cellebrite Reader: Reader shows each category with the number of items
in it, deleted items in red beside it (Reader 7.45 user guide, pages 26-27 and 39). For each record type in the
report this gives:

- ``report``: the number of records of that type the report holds, counted by the reconciliation counter straight
  from the report's text (``phone_extraction_documents.source_counts``, every depth), independent of the capture;
- ``kept``: the records Loupe captured of that type (``phone_records``), and ``deleted`` among them;
- ``shown``: for messages, calls and emails, how many are in Conversations (``pv_comm_event``);
- ``reason``: a plain sentence for any difference, and ``link``: the screen that opens these records.

A reading that stopped part way counts only the part it read: the report column then says so, and the table is not
whole until the report is read again. Files are compared in total (the report's ``taggedFiles``) and listed by the
category the report gives each file. Names: where the Reader guide names a category, the name is the guide's; other
types carry Cellebrite's record type name and say so (``name_from``), so no name is presented as Reader's that the
guide does not give.
"""
from __future__ import annotations

from sqlalchemy import text

GUIDE = "Reader 7.45 user guide, page %s"
# record type -> (Reader category, section of Reader's list, guide page or None when the guide does not name it)
READER = {
    "Contact": ("Contacts", "Personal information", 26), "CalendarEntry": ("Calendar", "Personal information", 26),
    "Note": ("Notes", "Personal information", 26), "Call": ("Call log", "Personal information", 26),
    "DictionaryWord": ("User dictionaries", "Personal information", 26),
    "UserAccount": ("User accounts", "Personal information", 26),
    "SMS": ("SMS", "Messaging items", 26), "MMS": ("MMS", "Messaging items", 26),
    "Email": ("Email", "Messaging items", 26), "InstantMessage": ("Instant messages", "Messaging items", 26),
    "Chat": ("Chat", "Messaging items", 26),
    "WebBookmark": ("Bookmarks", "Web browser items", 26), "VisitedPage": ("History", "Web browser items", 26),
    "Cookie": ("Cookies", "Web browser items", 26),
    "Location": ("Locations", "GPS information", 26), "Journey": ("Journeys", "GPS information", 26),
    "BluetoothDevice": ("Bluetooth pairings", "Device information", 27),
    "WirelessNetwork": ("Wireless networks", "Device information", 27),
    "ApplicationUsage": ("Application usage", "Device information", 27),
    "CellTower": ("Cellular locations", "Device information", 27),
}
COMM_TYPES = ("SMS", "MMS", "InstantMessage", "Call", "Email", "Voicemail")
# the report's file categories, by the Reader name of their category (page 27; media items page 26)
FILE_READER = {"Image": ("Images", 26), "Audio": ("Audio", 26), "Video": ("Videos", 26),
               "Application": ("Applications", 27), "Archives": ("Archives", 27),
               "Configuration": ("Configurations", 27), "Database": ("Databases", 27),
               "Document": ("Documents", 27), "Shortcut": ("Shortcuts", 27), "Text": ("Text", 27)}

_REPORT = """
SELECT substring(k from 'model\\[([^]]+)\\]$') AS typ, sum((v->>'elements')::bigint) AS num
  FROM phone_extraction_documents d, jsonb_each(d.source_counts->'paths') AS x(k, v)
 WHERE d.extraction_id = CAST(:e AS uuid) AND k ~ 'model\\[[^]]+\\]$' GROUP BY 1"""
_KEPT = """
SELECT model_type AS typ, count(*) AS num, count(*) FILTER (WHERE deleted_state = 'Deleted') AS deleted
  FROM phone_records WHERE extraction_id = CAST(:e AS uuid) GROUP BY 1"""
_SHOWN = """
SELECT model_type AS typ, count(*) AS num FROM pv_comm_event WHERE extraction_id = CAST(:e AS uuid) GROUP BY 1"""


def _n(x) -> str:
    return format(int(x or 0), ",")


def _words(t: str) -> str:
    out = ""
    for i, ch in enumerate(t):
        out += (" " + ch.lower()) if ch.isupper() and i and not t[i - 1].isupper() else ch
    return out


def _reason(row, partly: bool, comm_open: bool) -> str:
    rep, kept, shown = row["report"], row["kept"], row["shown"]
    if rep != kept:
        gap = rep - kept
        return ("The report holds %s; Loupe kept %s, %s %s. This is a fault: tell support." % (
            _n(rep), _n(kept), _n(abs(gap)), "fewer" if gap > 0 else "more"))
    head = "Same count%s." % (" in the part of the report that was read" if partly else "")
    if row["model_type"] == "Chat":
        return head + " A chat holds its messages; they are counted under Instant messages."
    if shown is None:
        return head + " Each one opens from the link."
    if shown == kept:
        return head + " Each one is in Conversations."
    if shown == 0 and not comm_open:
        return (head + " Each one is kept and opens from the link, but none is in Conversations yet: Loupe has no "
                "rule yet that reads this record type as messages or calls.")
    return (head + " %s of them are in Conversations; the other %s are kept and open from the link (a record a "
            "conversation is built from, such as a chat, is not itself a message)." % (_n(shown), _n(kept - shown)))


def table(conn, case_id, extraction_id) -> dict | None:
    """The comparison for one phone reading, or None when it is not a reading of this case."""
    e = conn.execute(text(
        "SELECT id, case_id, capture_state::text AS state, standing::text AS standing, flags FROM phone_extractions "
        "WHERE id = CAST(:e AS uuid) AND case_id = CAST(:c AS uuid)"), {"e": str(extraction_id), "c": str(case_id)}
    ).mappings().first()
    if e is None:
        return None
    p = {"e": str(extraction_id)}
    report = {r.typ: int(r.num) for r in conn.execute(text(_REPORT), p)}
    kept = {r.typ: (int(r.num), int(r.deleted)) for r in conn.execute(text(_KEPT), p)}
    shown = {r.typ: int(r.num) for r in conn.execute(text(_SHOWN), p)}
    partly = e["state"] == "captured_incomplete"
    stop = ((e["flags"] or {}).get("incomplete_source") or {}).get("line")
    base = "/cases/%s/phones/%s" % (case_id, extraction_id)
    rows = []
    for t in sorted(set(report) | set(kept)):
        name, section, page = READER.get(t, (_words(t), None, None))
        row = {"model_type": t, "reader_name": name, "section": section or "Other record types",
               "name_from": GUIDE % page if page else "Cellebrite's record type name; the guide does not list it",
               "report": report.get(t, 0), "kept": kept.get(t, (0, 0))[0], "deleted": kept.get(t, (0, 0))[1],
               "shown": shown.get(t, 0) if t in COMM_TYPES else None,
               "link": "%s/records/%s" % (base, t)}
        row["reason"] = _reason(row, partly, bool(shown.get(t)))
        row["same"] = row["report"] == row["kept"]
        rows.append(row)
    order = ["Personal information", "Messaging items", "Web browser items", "GPS information", "Device information",
             "Other record types"]
    rows.sort(key=lambda r: (order.index(r["section"]), r["reader_name"].lower()))
    files = conn.execute(text(
        "SELECT coalesce(sum((v->>'elements')::bigint), 0) FROM phone_extraction_documents d, "
        "jsonb_each(d.source_counts->'paths') AS x(k, v) WHERE d.extraction_id = CAST(:e AS uuid) AND "
        "k = 'project/taggedFiles/file'"), p).scalar()
    by_tag = conn.execute(text(
        "SELECT tags, count(*) AS num, count(*) FILTER (WHERE disk_relpath IS NOT NULL) AS held FROM phone_files "
        "WHERE extraction_id = CAST(:e AS uuid) GROUP BY 1 ORDER BY 2 DESC"), p).fetchall()
    kept_files = sum(int(r.num) for r in by_tag)
    file_rows = []
    for r in by_tag:
        name, page = FILE_READER.get(r.tags or "", (r.tags or "Uncategorized", None))
        file_rows.append({"category": r.tags, "reader_name": name,
                          "name_from": GUIDE % page if page else "The report's own category name",
                          "kept": int(r.num), "held": int(r.held),
                          "link": "%s/records/media" % base})
    out = {"case_id": str(case_id), "extraction_id": str(extraction_id), "whole": not partly,
           "stopped_at_line": stop, "rows": rows,
           "files": {"report": int(files or 0), "kept": kept_files, "same": int(files or 0) == kept_files,
                     "rows": file_rows, "link": "%s/records/media" % base},
           "records_report": sum(report.values()), "records_kept": sum(v[0] for v in kept.values()),
           "differences": sum(1 for r in rows if not r["same"]) + (0 if int(files or 0) == kept_files else 1)}
    out["line"] = summary_line(out)
    return out


def summary_line(t: dict) -> str:
    """One plain sentence: is this phone's reading complete against its report."""
    if not t["whole"]:
        where = (" at line %s" % _n(t["stopped_at_line"])) if t.get("stopped_at_line") else ""
        return ("Not complete: the report was read only part way%s. In the part read, Loupe kept %s of %s records "
                "and %s of %s files; the rest of the report is not in Loupe until it is read again." % (
                    where, _n(t["records_kept"]), _n(t["records_report"]), _n(t["files"]["kept"]),
                    _n(t["files"]["report"])))
    outside = [r for r in t["rows"] if r["shown"] is not None and r["shown"] < r["kept"]]
    if outside and t["whole"] and not t["differences"]:
        return ("Every record (%s) and every file (%s) the report holds is in Loupe, type by type, but not all are in "
                "Conversations yet: %s. Each row below says why." % (
                    _n(t["records_kept"]), _n(t["files"]["kept"]), "; ".join(
                        "%s of %s %s" % (_n(r["kept"] - r["shown"]), _n(r["kept"]), r["reader_name"])
                        for r in outside)))
    if t["differences"]:
        return ("Not complete: %s record types or the files differ from the report. Each difference is listed below."
                % _n(t["differences"]))
    return ("Complete: Loupe kept every record (%s) and every file (%s) the report holds, type by type." % (
        _n(t["records_kept"]), _n(t["files"]["kept"])))
