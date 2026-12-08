"""Casework report: findings first with linked evidence, sections in the chosen order (FEAT-003, FEAT-009)."""
import io

import pytest

from services import casework_report as cr


def _entries():
    return {
        "findings": [
            {"title": "Low one", "significance": "low", "body": "minor", "links": []},
            {"title": "Key payment", "significance": "high", "lifecycle_state": "active", "body": "7,540 to third parties",
             "author_name": "A. Investigator",
             "links": [{"relationship": "supports", "target_type": "evidence", "target_label": "BBVA Nov 2022.pdf"}]},
            {"title": "Withdrawn deleted", "significance": "high", "deleted_at": "2026-11-01", "links": []},
        ],
        "theories": [{"title": "Layering", "lifecycle_state": "investigating", "body": "t", "links": []}],
        "notes": [{"title": None, "body": "call back Tuesday", "links": []}],
    }


def test_findings_lead_and_carry_their_linked_evidence():
    html = cr.render_casework_report_html(_entries(), sections=["findings", "theories", "notes"], case_name="Case A",
                                          generated_by="Jobs")
    assert html.index("Findings (2)") < html.index("Theories (1)") < html.index("Notes (1)")
    assert html.index("Key payment") < html.index("Low one")  # high significance first
    assert "Supports</strong> · Evidence file: BBVA Nov 2022.pdf" in html
    assert "Withdrawn deleted" not in html  # deleted entries never print
    assert "Untitled note" in html


def test_sections_follow_the_chosen_order_and_can_be_left_out():
    html = cr.render_casework_report_html(_entries(), sections=["notes", "findings"], case_name="", generated_by="")
    assert html.index("Notes (1)") < html.index("Findings (2)")
    assert "Theories (" not in html
    with pytest.raises(cr.CaseworkReportError):
        cr.normalise_sections(["audit_log"])
    with pytest.raises(cr.CaseworkReportError):
        cr.normalise_sections([])


def test_no_audit_log_or_timeline_and_marking_on_cover_and_footer():
    html = cr.render_casework_report_html(_entries(), sections=["findings"], case_name="", generated_by="",
                                          privilege_marking="privileged_confidential")
    assert "audit" not in html.lower() and "timeline" not in html.lower()
    assert html.count("Privileged and confidential") >= 2


def test_collect_entries_reads_every_page():
    pages = {0: {"entries": [{"i": n} for n in range(200)], "total": 250}, 200: {"entries": [{"i": n} for n in range(50)], "total": 250}}
    calls = []
    out = cr.collect_entries(lambda t, limit, offset: calls.append(offset) or pages[offset], "finding")
    assert len(out) == 250 and calls == [0, 200]


def test_pdf_renders():
    pytest.importorskip("weasyprint")
    pypdf = pytest.importorskip("pypdf")
    pdf = cr.render_casework_report_pdf(_entries(), sections=["findings"], case_name="Case A", generated_by="Jobs",
                                        privilege_marking="confidential")
    text = "".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    assert "Key payment" in text and "Confidential" in text


def test_links_saved_without_a_label_print_the_current_name_never_a_bare_id():
    from services import casework_report as cr

    entries = {"findings": [{"title": "F", "links": [
        {"target_type": "evidence", "target_id": "e-1", "target_label": None, "relationship": "context"},
        {"target_type": "graph_entity", "target_id": "k-1", "target_label": "", "relationship": "supports"},
        {"target_type": "graph_entity", "target_id": "k-gone", "target_label": None},
        {"target_type": "evidence", "target_id": "e-2", "target_label": "Saved name.pdf"},
    ]}]}
    asked = {}

    def lookup(target_type, ids):
        asked[target_type] = set(ids)
        return {"e-1": "BBVA Nov 2022.pdf", "k-1": "Jane Roe"}

    cr.fill_missing_link_labels(entries, lookup)
    labels = [link["target_label"] for link in entries["findings"][0]["links"]]
    assert labels == ["BBVA Nov 2022.pdf", "Jane Roe", "no name on record", "Saved name.pdf"]
    assert asked == {"evidence": {"e-1"}, "graph_entity": {"k-1", "k-gone"}}  # saved labels are not looked up
    html = cr.render_casework_report_html(entries, sections=["findings"], case_name="C", generated_by="J")
    assert "BBVA Nov 2022.pdf" in html and "Jane Roe" in html


def test_an_unreachable_store_keeps_every_link_with_its_id():
    from services import casework_report as cr

    entries = {"notes": [{"title": "N", "links": [{"target_type": "graph_entity", "target_id": "k-1"}]}]}

    def broken(target_type, ids):
        raise RuntimeError("graph store unreachable")

    cr.fill_missing_link_labels(entries, broken)
    assert entries["notes"][0]["links"][0]["target_label"] == "no name on record"


def test_a_linked_file_prints_its_file_name_and_a_phone_message_its_phone_time_and_text():
    # task walk 8 Dec: "Evidence file: Kell's proffer" with no file name; a phone message with no text or time
    entries = {"findings": [{"title": "F", "significance": "high", "body": "b", "_report": {"sources": {
        "l1": "File: kell-proffer-2024-05-10.pdf",
        "l2": "PH2 · May 3, 2024, 9:14 PM (America/New_York) · “Dee → Owner: bay 4 is clear”"}},
        "links": [{"id": "l1", "relationship": "supports", "target_type": "evidence", "target_label": "Kell's proffer"},
                  {"id": "l2", "relationship": "supports", "target_type": "phone_record", "target_label": "Dee"}]}]}
    html = cr.render_casework_report_html(entries, sections=["findings"], case_name="Case A", generated_by="Jobs")
    assert "File: kell-proffer-2024-05-10.pdf" in html
    assert "May 3, 2024, 9:14 PM (America/New_York) · “Dee → Owner: bay 4 is clear”" in html


def test_sources_name_a_file_whose_label_differs_and_read_a_phone_record(monkeypatch):
    from services import casework_report_facts as F
    monkeypatch.setattr(F, "link_names", lambda db, case, t, ids: {"11111111-1111-1111-1111-111111111111": "kell-proffer.pdf",
                                                                   "22222222-2222-2222-2222-222222222222": "same.pdf"})
    monkeypatch.setattr(F, "_phone_record_words", lambda conn, case, rid: "PH2 · “ok”")

    class Db:
        def connection(self):
            return None

        def rollback(self):
            pass
    entry = {"links": [
        {"id": "a", "target_type": "evidence", "target_id": "11111111-1111-1111-1111-111111111111", "target_label": "Kell's proffer"},
        {"id": "b", "target_type": "evidence", "target_id": "22222222-2222-2222-2222-222222222222", "target_label": "same.pdf"},
        {"id": "c", "target_type": "phone_record", "target_id": "33333333-3333-3333-3333-333333333333", "target_label": "Dee"}]}
    F._sources(Db(), "case", [entry])
    assert entry["_report"]["sources"] == {"a": "File: kell-proffer.pdf", "c": "PH2 · “ok”"}
