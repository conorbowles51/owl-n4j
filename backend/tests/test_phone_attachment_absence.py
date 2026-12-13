"""Why a message's attachment shows no file (the call notes of 13 Dec): deleted on the phone, not in the report, or a
file the report includes that Loupe did not read. Synthetic phones only."""
from __future__ import annotations

from sqlalchemy import text

from services.phone import attachment_absence as AB
from services.phone import facts
from services.phone import thread_files as TF
from tests.phone_pg import make_case, needs_template
from tests.phone_streams_fixture import at, phone
from tests.test_phone_streams import ANA, OWNER, F, _all_rows, db, msg  # noqa: F401  (db is a fixture)


def test_the_kind_comes_from_the_reports_own_fields_with_loupes_fault_first():
    k = AB.kind
    base = dict(file_uid=None, verification=None, disk_relpath=None, in_folders=False, entry_found=False, deleted=False)
    assert k(**dict(base, file_uid="f", verification="match", disk_relpath="files/a.jpg")) is None
    assert k(**dict(base, file_uid="f", verification=None)) is None  # not yet checked: shown as before
    assert k(**base) == "not_in_report"
    assert k(**dict(base, file_uid="f", verification="missing")) == "not_in_report"
    assert k(**dict(base, deleted=True)) == "deleted_on_phone"
    assert k(**dict(base, in_folders=True, deleted=True)) == "not_read"
    assert k(**dict(base, file_uid="f", verification="missing", entry_found=True)) == "not_read"
    assert k(**dict(base, file_uid="f", verification="match")) == "not_read"  # listed and present, no copy kept
    assert AB.block("not_read")["label"] == "Loupe did not read this file"
    assert AB.LABELS == {"deleted_on_phone": "Deleted on the phone", "not_in_report": "Not in the report",
                         "not_read": "Loupe did not read this file"}
    for words in list(AB.LABELS.values()) + list(AB.WORDS.values()):
        assert "—" not in words


def test_the_completeness_sentence_counts_each_kind():
    assert AB.completeness_words({"shown": 4, "deleted_on_phone": 0, "not_in_report": 0, "not_read": 0}) is None
    assert AB.completeness_words({"shown": 4, "deleted_on_phone": 1, "not_in_report": 2, "not_read": 3}) == (
        "Of the files messages refer to, 6 have no copy here: Loupe did not read 3 files the report includes; this is "
        "a fault in Loupe; 1 was deleted on the phone, with no copy in the report; 2 are not in the report.")


def _ref(db, ext, record_uid, n, path, resolution, *, outcome=None, disk=None):
    ordinal = db.execute(text("SELECT ordinal FROM phone_record_summaries WHERE record_uid = :r"),
                         {"r": record_uid}).scalar()
    if outcome is not None or resolution == "tagged_file":
        db.execute(text(
            "INSERT INTO phone_files (extraction_id, document_index, ordinal, file_uid, local_path, body, outcome, "
            "disk_relpath) VALUES (:e, 0, :fo, CAST(:u AS uuid), :p, '[]', :o, :d)"),
            {"e": ext, "fo": 50 + n, "u": "00000000-0000-0000-0000-0000000000f%d" % n, "p": path, "o": outcome,
             "d": disk})
    has_file = outcome is not None or resolution == "tagged_file"
    db.execute(text(
        "INSERT INTO phone_file_references (extraction_id, document_index, record_ordinal, body_path, mechanism, "
        "reference_text, resolution, file_document_index, file_ordinal, container_relpath) VALUES (:e, 0, :o, :bp, "
        ":m, :rt, :res, :fd, :fo, :cr)"),
        {"e": ext, "o": ordinal, "bp": "%d.0" % n, "rt": path, "res": resolution,
         "m": "extracted_path_value" if resolution == "container_entry" else "jumptarget",
         "fd": 0 if has_file else None, "fo": 50 + n if has_file else None,
         "cr": path if resolution == "container_entry" else None})


def _entry(db, ext, relpath):
    db.execute(text("INSERT INTO phone_container_entries (extraction_id, relpath, size_bytes) VALUES (:e, :p, 10)"),
               {"e": ext, "p": relpath})


@needs_template
def test_each_message_says_why_its_file_is_not_shown_and_the_phone_counts_each_kind(db):
    case = make_case(db)
    ext, evs = phone(db, case, events=[
        msg(at(2024, 1, 5, 1), ANA, [OWNER], body="shown", thread="ana"),
        msg(at(2024, 1, 5, 2), ANA, [OWNER], body="in the folders only", thread="ana"),
        msg(at(2024, 1, 5, 3), ANA, [OWNER], body="deleted", thread="ana", deleted_state="Deleted"),
        msg(at(2024, 1, 5, 4), ANA, [OWNER], body="listed, not produced", thread="ana"),
        msg(at(2024, 1, 5, 5), ANA, [OWNER], body="listed, path differs in case", thread="ana"),
    ])
    _ref(db, ext, evs[0]["record_uid"], 1, "files/Image/a.jpg", "tagged_file", outcome="match", disk="files/Image/a.jpg")
    _ref(db, ext, evs[1]["record_uid"], 2, "Media/Sent/b.jpg", "container_entry")
    _entry(db, ext, "Media/Sent/b.jpg")
    _ref(db, ext, evs[2]["record_uid"], 3, "files/Image/c.jpg", "unresolved")
    _ref(db, ext, evs[3]["record_uid"], 4, "files/Image/d.jpg", "tagged_file", outcome="missing")
    _ref(db, ext, evs[4]["record_uid"], 5, "files/Image/E.jpg", "tagged_file", outcome="missing")
    _entry(db, ext, "files/image/e.jpg")
    _, rows = _all_rows(db, F(case))
    by_body = {r["body"]: r["attachments"] for r in rows}
    kinds = {b: [(a["absence"] or {}).get("kind") for a in atts] for b, atts in by_body.items()}
    # a path found exactly in the production's folders shows from its folder entry (cf-phonefix 13 Dec), so it is
    # not absent; a path that differs in capital letters is still Loupe's fault
    assert kinds == {"shown": [None], "in the folders only": [None], "deleted": ["deleted_on_phone"],
                     "listed, not produced": ["not_in_report"], "listed, path differs in case": ["not_read"]}
    assert by_body["deleted"][0]["absence"]["label"] == "Deleted on the phone"
    assert all("_rec" not in a and "_npath" not in a for atts in by_body.values() for a in atts)
    # the chat's files panel carries the same answer
    files = TF.thread_files(db, F(case), evs[0]["thread_key"])["items"]
    assert [(i["absence"] or {}).get("kind") for i in files] == [None, None, "deleted_on_phone", "not_in_report",
                                                                 "not_read"]
    assert files[1]["entry"] == {"extraction_id": str(ext), "relpath": "Media/Sent/b.jpg"}
    assert AB.phone_counts(db, case, ext) == {"shown": 2, "deleted_on_phone": 1, "not_in_report": 1, "not_read": 1}
    got = facts.section(db, case, ext, "attachments")
    assert (got["not_read"], got["complete"]) == (1, False)
    assert got["words"].startswith("Of the files messages refer to, 3 have no copy here: Loupe did not read 1 file")


@needs_template
def test_a_phone_whose_files_all_show_is_complete_on_files(db):
    case = make_case(db)
    ext, evs = phone(db, case, events=[msg(at(2024, 1, 5), ANA, [OWNER], body="shown", thread="ana")])
    _ref(db, ext, evs[0]["record_uid"], 1, "files/Image/a.jpg", "tagged_file", outcome="match", disk="files/Image/a.jpg")
    got = facts.section(db, case, ext, "attachments")
    assert (got["shown"], got["not_read"], got["complete"], got["words"]) == (1, 0, True, None)
