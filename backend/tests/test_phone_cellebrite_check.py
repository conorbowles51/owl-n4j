"""A phone's counts under Cellebrite Reader's category names, Loupe's beside each (services/phone/cellebrite_check.py).

Synthetic data only. The report's own counts are the reconciliation counter's (``source_counts``); the table must
show a difference, name what is kept but not in Conversations, and say when only part of a report was read.
"""
import json
import uuid

from sqlalchemy import text

from tests.phone_pg import fld, fresh_engine, make_case, make_extraction, model, needs_template


def _counts(conn, ext, per_type, files, nested=0):
    paths = {"project/decodedData/modelType[%s]/model[%s]" % (t, t): {"elements": n} for t, n in per_type.items()}
    paths["project/taggedFiles/file"] = {"elements": files}
    if nested:
        paths["project/taggedFiles/file/RelatedNodes/file"] = {"elements": nested}
    conn.execute(text("UPDATE phone_extraction_documents SET source_counts = CAST(:s AS jsonb) WHERE extraction_id = "
                      ":e"), {"e": ext, "s": json.dumps({"paths": paths})})


def _file(conn, ext, ordinal, tags, held=True):
    conn.execute(text(
        "INSERT INTO phone_files (extraction_id, document_index, ordinal, file_uid, local_path, tags, outcome, body, "
        "disk_relpath) VALUES (:e, 0, :o, :f, :lp, :t, 'no_hash', '{}'::jsonb, :d)"),
        {"e": ext, "o": ordinal, "f": uuid.uuid4(), "lp": "files/%s/f%d" % (tags, ordinal), "t": tags,
         "d": "f%d" % ordinal if held else None})


def _records():
    sms = [(i, None, i, model("SMS", [fld("Body", ("String", "hello %d" % i))])) for i in (1, 2, 3)]
    gone = [(4, None, 4, model("Contact", [fld("Name", ("String", "A"))], deleted_state="Deleted"))]
    other = [(5, None, 5, model("SomethingNew", []))]
    return sms + gone + other


@needs_template
def test_each_record_type_has_the_reader_name_the_report_count_and_loupes_with_a_reason(monkeypatch):
    from services.phone import cellebrite_check as C
    monkeypatch.setattr(C, "_queued", lambda conn, e: False)
    with fresh_engine() as engine, engine.begin() as conn:
        case = make_case(conn)
        ext = make_extraction(conn, case, _records())
        _counts(conn, ext, {"SMS": 3, "Contact": 1, "SomethingNew": 1}, 3)
        for i, t in enumerate(["Image", "Image", "Audio"]):
            _file(conn, ext, 100 + i, t, held=i != 2)
        out = C.table(conn, case, ext)
        rows = {r["model_type"]: r for r in out["rows"]}
        assert rows["SMS"]["reader_name"] == "SMS" and rows["SMS"]["section"] == "Messaging items"
        assert rows["SMS"]["name_from"] == "Reader 7.45 user guide, page 26"
        assert (rows["SMS"]["report"], rows["SMS"]["kept"], rows["SMS"]["shown"]) == (3, 3, 0)
        assert "none is in Conversations yet" in rows["SMS"]["reason"]
        assert rows["Contact"]["deleted"] == 1 and rows["Contact"]["shown"] is None
        assert rows["SomethingNew"]["reader_name"] == "Something new"
        assert "the guide does not list it" in rows["SomethingNew"]["name_from"]
        assert rows["SMS"]["link"] == "/cases/%s/phones/%s/records/SMS" % (case, ext)
        assert out["files"] == {"report": 3, "kept": 3, "same": True, "link": "/cases/%s/phones/%s/records/media"
                                % (case, ext), "rows": [
            {"category": "Image", "reader_name": "Images", "name_from": "Reader 7.45 user guide, page 26",
             "kept": 2, "held": 2, "link": "/cases/%s/phones/%s/records/media" % (case, ext)},
            {"category": "Audio", "reader_name": "Audio", "name_from": "Reader 7.45 user guide, page 26",
             "kept": 1, "held": 0, "link": "/cases/%s/phones/%s/records/media" % (case, ext)}]}
        assert out["line"].startswith("Every record (5) and every file (3) the report holds is in Loupe")
        assert "3 of 3 SMS" in out["line"]


@needs_template
def test_a_difference_from_the_report_is_shown_and_never_called_complete():
    from services.phone import cellebrite_check as C
    with fresh_engine() as engine, engine.begin() as conn:
        case = make_case(conn)
        ext = make_extraction(conn, case, _records())
        _counts(conn, ext, {"SMS": 4, "Contact": 1, "SomethingNew": 1}, 0)
        out = C.table(conn, case, ext)
        sms = [r for r in out["rows"] if r["model_type"] == "SMS"][0]
        assert not sms["same"] and "The report holds 4; Loupe kept 3, 1 fewer" in sms["reason"]
        assert out["differences"] == 1 and out["line"].startswith("Not complete")


@needs_template
def test_a_reading_that_stopped_part_way_says_so_with_the_line():
    from services.phone import cellebrite_check as C
    with fresh_engine() as engine, engine.begin() as conn:
        case = make_case(conn)
        ext = make_extraction(conn, case, _records(), capture_state="captured_incomplete")
        conn.execute(text("UPDATE phone_extractions SET flags = '{\"incomplete_source\": {\"line\": 1553474}}' "
                          "WHERE id = :e"), {"e": ext})
        _counts(conn, ext, {"SMS": 3, "Contact": 1, "SomethingNew": 1}, 0)
        out = C.table(conn, case, ext)
        assert out["whole"] is False
        assert out["line"].startswith("Not complete: the report was read only part way at line 1,553,474.")
        assert all("in the part of the report that was read" in r["reason"] for r in out["rows"])
        assert C.table(conn, make_case(conn), ext) is None  # another case's reading is not shown


@needs_template
def test_files_a_file_holds_are_counted_with_the_report_s_files():
    # A real reference phone: 234,377 files in taggedFiles and 337 more inside them (RelatedNodes); Loupe holds all
    # 234,714, and the table called it a difference.
    from services.phone import cellebrite_check as C
    with fresh_engine() as engine, engine.begin() as conn:
        case = make_case(conn)
        ext = make_extraction(conn, case, _records())
        _counts(conn, ext, {"SMS": 3, "Contact": 1, "SomethingNew": 1}, 2, nested=1)
        for i, t in enumerate(["Image", "Image", "Audio"]):
            _file(conn, ext, 100 + i, t)
        out = C.table(conn, case, ext)
        assert (out["files"]["report"], out["files"]["kept"], out["files"]["same"]) == (3, 3, True)
        assert out["differences"] == 0


@needs_template
def test_a_phone_waiting_for_the_current_rules_says_so_instead_of_no_rule(monkeypatch):
    from services.phone import cellebrite_check as C
    monkeypatch.setattr(C, "_queued", lambda conn, e: True)
    with fresh_engine() as engine, engine.begin() as conn:
        case = make_case(conn)
        ext = make_extraction(conn, case, _records())
        _counts(conn, ext, {"SMS": 3, "Contact": 1, "SomethingNew": 1}, 0)
        out = C.table(conn, case, ext)
        sms = [r for r in out["rows"] if r["model_type"] == "SMS"][0]
        assert "waiting to be read again under the current rules" in sms["reason"]
        assert "no rule yet" not in sms["reason"]
        assert "This phone is waiting to be read again under the current rules." in out["line"]
        _counts(conn, ext, {"SMS": 4, "Contact": 2, "SomethingNew": 1}, 0)
        assert C.table(conn, case, ext)["line"].startswith("Not complete: 2 record types differ from the report.")
        _counts(conn, ext, {"SMS": 4, "Contact": 1, "SomethingNew": 1}, 5)
        assert C.table(conn, case, ext)["line"].startswith("Not complete: 1 record type and the files differ")
