"""Why a message's attachment shows no file (the call notes of 13 Dec: a message describing a picture with no copy of
the file; "if both lack the media, the display should clearly say something like 'image deleted' rather than imply a
missing Loupe import").

Read from the report's own fields only:

1. ``deleted_on_phone``: the report marks the message, the attachment record or the file as deleted (deleted state
   Deleted or Trash) and holds no copy of the file.
2. ``not_in_report``: the report refers to a file it does not include: the file is listed but not in the production,
   the reference names no file the report lists, or the attachment record carries no file reference at all.
3. ``not_read``: the report includes the file and Loupe did not store or show it: the production's folders hold a
   file at the referenced path with other capital letters, or the file was listed and present but Loupe kept no
   copy. A reference that matched a folder entry exactly (resolution ``container_entry``) is shown from that entry. This is Loupe's fault, so it counts on the phone's completeness check.

The checks run in that order of precedence from the bottom: Loupe's fault first (a deleted flag does not excuse a
file the report includes), then deleted, then not in the report.
"""
from __future__ import annotations

from sqlalchemy import text

ABSENT_OUTCOMES = ("missing", "no_local_path")
DELETED_STATES = ("deleted", "trash")
LABELS = {
    "deleted_on_phone": "Deleted on the phone",
    "not_in_report": "Not in the report",
    "not_read": "Loupe did not read this file",
}
WORDS = {
    "deleted_on_phone": "The report marks it as deleted, and it holds no copy of the file.",
    "not_in_report": "The report refers to this file but does not include a copy of it.",
    "not_read": "The report includes this file, but Loupe did not keep or show it. This is a fault in Loupe, and the "
                "phone's completeness check counts it.",
}


def norm(path) -> str:
    """A path as the production's folders list it, lower case: back slashes as slashes, no leading slash."""
    return (path or "").replace("\\", "/").strip().lstrip("/").lower()


def is_deleted(*states) -> bool:
    return any((s or "").lower() in DELETED_STATES for s in states)


def kind(*, file_uid, verification, disk_relpath, in_folders, entry_found, deleted) -> str | None:
    """The absence of one attachment, or None when Loupe shows its file. A file not yet checked against the production
    (a phone still being read) is not called absent: the screens show it as they did."""
    held = bool(file_uid) and verification not in ABSENT_OUTCOMES
    if held and (disk_relpath or verification is None):
        return None
    if in_folders or entry_found or held:
        return "not_read"
    if deleted:
        return "deleted_on_phone"
    return "not_in_report"


def block(k: str | None) -> dict | None:
    return {"kind": k, "label": LABELS[k], "words": WORDS[k]} if k else None


def entries_found(conn, extraction_paths: dict) -> set:
    """``{(extraction_id, normalized path)}`` of the given paths the production's folders hold, compared without
    regard to capital letters. ``extraction_paths``: ``{extraction_id: {normalized path, ...}}``."""
    found = set()
    for ext, paths in extraction_paths.items():
        paths = sorted(p for p in paths if p)
        if not paths:
            continue
        for (p,) in conn.execute(text(
                "SELECT lower(relpath) FROM phone_container_entries WHERE extraction_id = CAST(:e AS uuid) AND "
                "lower(relpath) = ANY(CAST(:p AS text[]))"), {"e": str(ext), "p": paths}):
            found.add((str(ext), p))
    return found


def mark_stream_attachments(conn, rows, atts: dict, children: dict) -> None:
    """Add ``absence`` to each attachment of the stream rows that shows no file (``streams.build_rows``). Each item
    carries ``_rec`` (the record that refers to the file) and ``_npath``; both are removed."""
    by_uid = {r.record_uid: r for r in rows}
    files = sorted({a["file_uid"] for items in atts.values() for a in items if a.get("file_uid")})
    file_rows = {str(f.file_uid): f for f in conn.execute(text(
        "SELECT file_uid, disk_relpath, deleted_state FROM pv_file WHERE file_uid = ANY(CAST(:u AS uuid[]))"),
        {"u": files})} if files else {}
    wanted: dict = {}
    for msg, items in atts.items():
        r = by_uid.get(msg)
        ext = str(r.extraction_id) if r is not None else None
        for a in items:
            f = file_rows.get(a.get("file_uid") or "")
            if f is not None and a.get("verification") not in ABSENT_OUTCOMES and (f.disk_relpath or a.get("verification") is None):
                continue
            if ext and a.get("_npath"):
                wanted.setdefault(ext, set()).add(a["_npath"])
    found = entries_found(conn, wanted)
    for msg, items in atts.items():
        r = by_uid.get(msg)
        ext = str(r.extraction_id) if r is not None else None
        for a in items:
            rec, npath = a.pop("_rec", None), a.pop("_npath", "")
            if a.get("entry"):
                # shown from the production's folders (streams: the reference's folder entry), so not absent
                a["absence"] = None
                continue
            f = file_rows.get(a.get("file_uid") or "")
            child = children.get(rec)
            k = kind(file_uid=a.get("file_uid"), verification=a.get("verification"),
                     disk_relpath=f.disk_relpath if f is not None else None,
                     in_folders=a.get("verification") == "in_folders",
                     entry_found=bool(npath) and (ext, npath) in found,
                     deleted=is_deleted(getattr(r, "deleted_state", None), getattr(child, "deleted_state", None),
                                        f.deleted_state if f is not None else None))
            a["absence"] = block(k)


# One row per attachment of a message: the attachment record when the reference sits on one, else the message's own
# reference, keyed by the file's name so that the same file reached by several references counts once (as
# ``streams.distinct_attachments`` shows it once).
COUNT_SQL = """
WITH links AS (
  -- the base tables of pv_attachment_link, pv_comm_event and pv_file, one phone at a time: through the views a large
  -- phone took 61 to 135 s (694,406 records, 13 Dec, load 30)
  SELECT s.record_uid, s.model_type, s.parent_record_uid, s.deleted_state AS rec_del, r.resolution, r.container_relpath,
         CASE WHEN r.mechanism = 'extracted_path_value' THEN r.reference_text END AS extracted_path, r.reference_text,
         f.file_uid, f.outcome AS verification, f.disk_relpath, f.local_path, (f.body -> 1) ->> 'deleted' AS file_del
  FROM phone_file_references r
  JOIN phone_record_summaries s ON s.extraction_id = r.extraction_id AND s.document_index = r.document_index
       AND s.ordinal = r.record_ordinal
  JOIN phone_interpretation_state st ON st.extraction_id = s.extraction_id AND st.generation = s.generation
  LEFT JOIN phone_files f ON f.extraction_id = r.extraction_id AND f.document_index = r.file_document_index
       AND f.ordinal = r.file_ordinal
  WHERE r.extraction_id = CAST(:e AS uuid) AND r.resolution <> 'model'
), msgs AS (
  SELECT ev.record_uid, ev.deleted_state FROM phone_comm_events ev
  JOIN phone_interpretation_state st ON st.extraction_id = ev.extraction_id AND st.generation = ev.generation
  WHERE ev.case_id = CAST(:c AS uuid) AND ev.extraction_id = CAST(:e AS uuid) AND ev.kind = 'message'
), ents AS (
  -- the production's folders, lower case, for one hash join (a lookup per reference took minutes on large phones)
  SELECT DISTINCT lower(ce.relpath) AS lp FROM phone_container_entries ce WHERE ce.extraction_id = CAST(:e AS uuid)
), keyed AS (
  SELECT m.record_uid AS msg, m.deleted_state AS msg_del, l.rec_del, l.file_uid, l.resolution, l.container_relpath, l.verification,
         l.disk_relpath, l.file_del,
         lower(ltrim(replace(coalesce(l.local_path, l.extracted_path, l.reference_text, ''), E'\\\\', '/'), '/')) AS npath,
         CASE WHEN l.model_type = 'Attachment' THEN l.record_uid END AS att
  FROM links l JOIN msgs m ON m.record_uid = CASE WHEN l.model_type = 'Attachment' THEN l.parent_record_uid
                                                  ELSE l.record_uid END
), units AS (
  SELECT k.msg, coalesce(nullif(regexp_replace(k.npath, '^.*/', ''), ''), k.att::text, k.msg::text) AS unit,
         -- a path found in the production's folders shows from its folder entry (streams sets ``entry``)
         bool_or(k.resolution = 'container_entry' AND k.container_relpath IS NOT NULL OR k.file_uid IS NOT NULL AND (k.verification IS NULL OR
                 (k.verification NOT IN ('missing', 'no_local_path') AND k.disk_relpath IS NOT NULL))) AS shown,
         bool_or(k.resolution = 'container_entry' OR e.lp IS NOT NULL OR (k.file_uid IS NOT NULL AND
                 coalesce(k.verification, '') NOT IN ('missing', 'no_local_path'))) AS loupe,
         bool_or(lower(coalesce(k.msg_del, '')) IN ('deleted', 'trash') OR lower(coalesce(k.rec_del, '')) IN
                 ('deleted', 'trash') OR lower(coalesce(k.file_del, '')) IN ('deleted', 'trash')) AS deleted
  FROM keyed k LEFT JOIN ents e ON e.lp = k.npath AND k.npath <> ''
  GROUP BY 1, 2
), linked AS (
  SELECT DISTINCT record_uid FROM links
), bare AS (
  -- an attachment record with no file reference at all (a picture known by its name and address, a sticker)
  SELECT false AS shown, false AS loupe,
         lower(coalesce(m.deleted_state, '')) IN ('deleted', 'trash') OR lower(coalesce(s.deleted_state, '')) IN
         ('deleted', 'trash') AS deleted
  FROM phone_record_summaries s
  JOIN phone_interpretation_state st ON st.extraction_id = s.extraction_id AND st.generation = s.generation
  JOIN msgs m ON m.record_uid = s.parent_record_uid
  WHERE s.extraction_id = CAST(:e AS uuid) AND s.model_type = 'Attachment'
    AND s.record_uid NOT IN (SELECT record_uid FROM linked)
)
SELECT count(*) FILTER (WHERE shown) AS shown,
       count(*) FILTER (WHERE NOT shown AND loupe) AS not_read,
       count(*) FILTER (WHERE NOT shown AND NOT loupe AND deleted) AS deleted_on_phone,
       count(*) FILTER (WHERE NOT shown AND NOT loupe AND NOT deleted) AS not_in_report
FROM (SELECT shown, loupe, deleted FROM units UNION ALL SELECT * FROM bare) x
"""


def counts(conn, case_id, extraction_id=None) -> dict:
    """``{extraction_id: {"shown", "deleted_on_phone", "not_in_report", "not_read"}}``: the attachments of each phone's
    messages by whether Loupe shows the file and, when not, why. One phone at a time, each from its own links; a
    replaced reading of a report is left out, as the screens leave it out."""
    exts = [str(extraction_id)] if extraction_id else [str(e) for (e,) in conn.execute(text(
        "SELECT id FROM phone_extractions WHERE case_id = CAST(:c AS uuid) AND standing = 'active' ORDER BY created_at, "
        "id"), {"c": str(case_id)})]
    out = {}
    for ext in exts:
        r = conn.execute(text(COUNT_SQL), {"c": str(case_id), "e": ext}).one()
        out[ext] = {"shown": int(r.shown), "deleted_on_phone": int(r.deleted_on_phone),
                    "not_in_report": int(r.not_in_report), "not_read": int(r.not_read)}
    return out


def phone_counts(conn, case_id, extraction_id) -> dict:
    """One phone's counts, zeros when its messages carry no attachment."""
    return counts(conn, case_id, extraction_id)[str(extraction_id)]


def completeness_words(c: dict) -> str | None:
    """The completeness check's sentence on attachments with no file, or None when every attachment shows."""
    n = lambda v: format(int(v), ",")  # noqa: E731
    parts = []
    if c["not_read"]:
        parts.append("Loupe did not read %s %s the report includes; this is a fault in Loupe" % (
            n(c["not_read"]), "file" if c["not_read"] == 1 else "files"))
    if c["deleted_on_phone"]:
        parts.append("%s %s deleted on the phone, with no copy in the report" % (
            n(c["deleted_on_phone"]), "was" if c["deleted_on_phone"] == 1 else "were"))
    if c["not_in_report"]:
        parts.append("%s %s not in the report" % (n(c["not_in_report"]), "is" if c["not_in_report"] == 1 else "are"))
    if not parts:
        return None
    total = c["not_read"] + c["deleted_on_phone"] + c["not_in_report"]
    return "Of the files messages refer to, %s %s no copy here: %s." % (
        n(total), "has" if total == 1 else "have", "; ".join(parts))
