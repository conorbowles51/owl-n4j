"""Client report (cf-casereport): the person's chosen items, in their order, each printed with its source file, page and
production numbers, model text marked as the model's. SQLite on the ledger fixture, so payments and files are real
rows; the graph (timeline entries and entities) is stubbed at its one read each."""
from __future__ import annotations

import html
import os
import shutil
import unittest
import uuid
from unittest import mock

from postgres.base import Base
from postgres.models.client_report import ClientReport
from postgres.models.evidence import EvidenceFile
from services import client_report as CR
from services.financial.transactions import LOCATOR_PROVENANCE_KEY
from services.workspace_entry_service import create_entry
from tests.test_financial_duplicates import DuplicateTestCase
from tests.test_theory_additions import EXTRA

PRODUCTION = [Base.metadata.tables[name] for name in (
    "production_sets", "production_assignments", "received_numbers", "production_stamped_copies")]


class ClientReportTests(DuplicateTestCase):
    def setUp(self):
        super().setUp()
        Base.metadata.create_all(self.engine, tables=EXTRA + PRODUCTION + [ClientReport.__table__])
        document = self.make_document()
        period = self.make_period(document)
        self.pay = self.add_row(period, document, amount=650_00)
        self.pay.provenance = {**(self.pay.provenance or {}), LOCATOR_PROVENANCE_KEY: {"page": 2}}
        self.statement = self.db.get(EvidenceFile, document.evidence_file_id)
        self.lease = EvidenceFile(id=uuid.uuid4(), case_id=self.case.id, original_filename="bay4-lease.pdf",
                                  stored_path="/nowhere/bay4-lease.pdf", sha256="cd" * 32, size=10,
                                  summary="## Overview\n\nA lease of bay 4 at $650 a month [bay4-lease.pdf, p.1]"
                                          "(doc://%s/1).\n\n## Source References\n\n- [bay4-lease.pdf]"
                                          "(evidence://bay4-lease.pdf)\n")
        self.lease.summary = self.lease.summary % self.lease.id
        self.db.add(self.lease)
        self.db.commit()
        from services import production_numbers as P
        number_set = P.create_set(self.db, self.case.id, name="State production", prefix="DEMO-", start=100, user=self.user)
        P.assign(self.db, self.case.id, number_set.id, [str(self.lease.id)], level="file", user=self.user)
        self.db.commit()
        self.finding = create_entry(self.db, case_id=self.case.id, current_user=self.user, entry_type="finding",
                                    title="Rent paid to bay 4", body="The lease sets $650 a month.")
        self.note = create_entry(self.db, case_id=self.case.id, current_user=self.user, entry_type="note",
                                 title="Call the landlord", body="Ask who held the padlock key.")

    def add(self, item_type, item_id, **kw):
        return CR.add_item(self.db, self.case.id, self.user, item_type=item_type, item_id=str(item_id), **kw)

    # --- the choice ------------------------------------------------------------------------------------------------

    def test_add_starts_a_report_puts_each_item_in_its_section_and_never_twice(self):
        first = self.add("entry", self.finding["id"])
        self.assertTrue(first["added"])
        self.assertEqual(first["section"], "findings")
        self.assertEqual(first["report"]["title"], "Client report")
        self.add("entry", self.note["id"])
        self.add("evidence", self.lease.id)
        again = self.add("entry", self.finding["id"])
        self.assertFalse(again["added"])
        report = again["report"]
        by_kind = {s["kind"]: [i["id"] for i in s["items"]] for s in report["sections"]}
        self.assertEqual(by_kind["findings"], [self.finding["id"]])
        self.assertEqual(by_kind["notes"], [self.note["id"]])
        self.assertEqual(by_kind["evidence"], [str(self.lease.id)])
        self.assertEqual(report["item_count"], 3)
        self.assertEqual(len(CR.list_reports(self.db, self.case.id)), 1)
        item = report["sections"][3]["items"][0]
        self.assertEqual((item["label"], item["added_by"]), ("Rent paid to bay 4", "Investigator"))

    def test_an_item_of_another_case_or_an_unknown_kind_is_refused(self):
        other = EvidenceFile(id=uuid.uuid4(), case_id=self.other_case.id, original_filename="x.pdf",
                             stored_path="/nowhere/x.pdf", sha256="ef" * 32, size=1)
        self.db.add(other)
        self.db.commit()
        with self.assertRaises(CR.ClientReportError):
            self.add("evidence", other.id)
        with self.assertRaises(CR.ClientReportError):
            self.add("payment", self.pay.id)
        self.assertEqual(CR.list_reports(self.db, self.case.id), [])

    def test_sections_and_items_reorder_and_remove_but_cannot_be_smuggled_in(self):
        report = self.add("entry", self.finding["id"])["report"]
        report = self.add("evidence", self.lease.id)["report"]
        sections = report["sections"]
        order = [sections[6], sections[3]] + [s for i, s in enumerate(sections) if i not in (3, 6)]
        updated = CR.update_report(self.db, self.case.id, uuid.UUID(report["id"]), self.user,
                                   expected_version=report["version"], title="Bay 4", client_name="Public defender",
                                   privilege_marking="confidential", sections=order)
        self.assertEqual([s["kind"] for s in updated["sections"]][:2], ["evidence", "findings"])
        self.assertEqual((updated["title"], updated["client_name"], updated["privilege_marking"]),
                         ("Bay 4", "Public defender", "confidential"))
        removed = [dict(s, items=[]) if s["kind"] == "evidence" else s for s in updated["sections"]]
        updated = CR.update_report(self.db, self.case.id, uuid.UUID(report["id"]), self.user,
                                   expected_version=updated["version"], sections=removed)
        self.assertEqual(updated["item_count"], 1)
        smuggled = [dict(s, items=[{"type": "evidence", "id": str(self.statement.id)}]) if s["kind"] == "evidence" else s
                    for s in updated["sections"]]
        with self.assertRaises(CR.ClientReportError):
            CR.update_report(self.db, self.case.id, uuid.UUID(report["id"]), self.user,
                             expected_version=updated["version"], sections=smuggled)
        with self.assertRaises(CR.ClientReportConflict):
            CR.update_report(self.db, self.case.id, uuid.UUID(report["id"]), self.user,
                             expected_version=updated["version"] - 1, title="stale")

    # --- each item's source --------------------------------------------------------------------------------------------

    def resolved(self, report):
        return {s["kind"]: s["items"] for s in CR.resolve(self.db, self.case.id, report)}

    def test_a_timeline_payment_names_its_statement_file_and_page_and_a_document_entry_is_marked_as_the_models(self):
        events = [
            {"key": "TX-1", "name": "KELL T BAY 4 RENT", "type": "FinancialTransaction", "date": "2024-04-01",
             "amount": "650.00", "direction": "credit", "summary": "KELL T BAY 4 RENT",
             "ledger_transaction_id": str(self.pay.id)},
            {"key": "ev-2", "name": "Lease signed", "type": "Document", "date": "2023-09-28",
             "summary": "Signed 28 September 2023 [bay4-lease.pdf, p.1](doc://%s/1)" % self.lease.id,
             "source_files": ["bay4-lease.pdf"]},
        ]
        with mock.patch.object(CR, "_timeline_events", return_value=events):
            self.add("timeline_event", "TX-1")
            report = self.add("timeline_event", "ev-2")["report"]
            items = self.resolved(report)["timeline"]
        pay, lease = items
        self.assertEqual(pay["sources"][0]["words"], "Bank statement statement-1.pdf, page 2")
        self.assertEqual(pay["sources"][0]["href"], f"txn://{self.pay.id}")
        self.assertIn("“KELL T BAY 4 RENT”", pay["html"])
        self.assertFalse(pay["model_written"])
        self.assertTrue(lease["model_written"])
        self.assertIn(html.escape(CR.MODEL_WORDS), lease["html"])
        self.assertEqual(lease["sources"][0]["href"], f"doc://{self.lease.id}/1")
        self.assertTrue(lease["sources"][0]["words"].startswith("bay4-lease.pdf, page 1 · Production numbers: DEMO-"))
        self.assertNotIn("doc://", lease["html"])

    def test_an_entity_prints_each_quote_as_written_with_its_file_and_page(self):
        node = {"key": "p-1", "name": "Mateo", "type": "Person", "summary": "## Background\nMateo ran **bay 4**.",
                "notes": None, "properties": {},
                "verified_facts": [{"text": "Mateo sold the goods", "quote": "Mateo took it from there, he sold it.",
                                    "page": 3, "source_doc": "bay4-lease.pdf",
                                    "source_location": {"source_document_id": str(self.lease.id)}}]}
        with mock.patch.object(CR, "_graph_node", return_value=node):
            report = self.add("graph_entity", "p-1")["report"]
            item = self.resolved(report)["entities"][0]
        self.assertIn("“Mateo took it from there, he sold it.”", item["html"])
        self.assertIn("Loupe&#x27;s reading: Mateo sold the goods", item["html"])
        self.assertTrue(item["sources"][0]["words"].startswith("bay4-lease.pdf, page 3"))
        self.assertIn("Mateo ran bay 4.", item["html"])
        self.assertNotIn("## ", item["html"])
        self.assertEqual(item["meta"], "Person")

    def test_an_evidence_summary_is_the_models_and_names_the_whole_file_with_its_numbers(self):
        report = self.add("evidence", self.lease.id)["report"]
        item = self.resolved(report)["evidence"][0]
        self.assertTrue(item["model_written"])
        self.assertIn("Loupe&#x27;s summary of the file", item["html"])
        self.assertNotIn("Source References", item["html"])
        self.assertTrue(item["sources"][0]["words"].startswith("bay4-lease.pdf, whole file · Production numbers: DEMO-"))

    def test_a_finding_says_who_wrote_it_and_a_removed_item_stays_with_a_line_saying_so(self):
        report = self.add("entry", self.finding["id"])["report"]
        report = self.add("evidence", self.lease.id)["report"]
        self.db.delete(self.db.get(EvidenceFile, self.lease.id))
        self.db.commit()
        items = self.resolved(report)
        self.assertEqual(items["findings"][0]["meta"], "Written by Investigator")
        self.assertIn("Author: Investigator", items["findings"][0]["html"])
        self.assertEqual(items["evidence"][0]["missing"], "This file is no longer in the case.")
        note = self.resolved(self.add("entry", self.note["id"])["report"])["notes"][0]
        self.assertIn("Source: none recorded in the case for this item.", note["html"])

    def test_a_findings_linked_file_names_its_file_and_page(self):
        """On the screen a linked file shows its file name and page, not only the label a person gave the link."""
        from services.workspace_entry_service import add_entry_links, get_entry
        entry = get_entry(self.db, case_id=self.case.id, entry_id=uuid.UUID(self.finding["id"]))
        add_entry_links(self.db, case_id=self.case.id, entry_id=uuid.UUID(self.finding["id"]), current_user=self.user,
                        expected_version=entry["version"], rationale="cited", links=[{
                            "target_type": "evidence", "target_id": str(self.lease.id), "target_label": "The lease",
                            "relationship": "supports", "source_anchor": {"page": 2}}])
        report = self.add("entry", self.finding["id"])["report"]
        item = self.resolved(report)["findings"][0]
        self.assertEqual(item["sources"][0]["href"], f"doc://{self.lease.id}/2")
        self.assertTrue(item["sources"][0]["words"].startswith("bay4-lease.pdf, page 2 · Production numbers: DEMO-"))
        self.assertTrue(item["sources"][0]["words"].endswith("(The lease)"))

    # --- the document --------------------------------------------------------------------------------------------------

    def test_the_document_has_a_cover_contents_and_sections_in_the_chosen_order_with_no_words_of_its_own(self):
        report = self.add("entry", self.finding["id"])["report"]
        report = self.add("evidence", self.lease.id)["report"]
        sections = report["sections"]
        report = CR.update_report(self.db, self.case.id, uuid.UUID(report["id"]), self.user,
                                  expected_version=report["version"], title="Bay 4 payments", client_name="Public defender",
                                  sections=[sections[6]] + sections[:6])
        text = CR.render_html(report, CR.resolve(self.db, self.case.id, report), case_name="Matter A",
                              prepared_by="Investigator")
        self.assertIn("Prepared for Public defender", text)
        self.assertLess(text.index("<h2>1. Evidence summaries"), text.index("<h2>2. Findings"))
        self.assertIn('<a href="#s1-1">bay4-lease.pdf</a>', text)
        self.assertNotIn("—", text)
        self.assertNotIn("Theories", text)  # an empty section is not printed
        self.assertIn('<div class="keep"><h2>1. Evidence summaries</h2><div class="item" id="s1-1">', text)

    @unittest.skipUnless(shutil.which("true"), "needs a shell")
    def test_the_pdf_prints_each_source_and_the_word_copy_goes_through_libreoffice(self):
        try:
            import fitz  # noqa: F401
            import weasyprint  # noqa: F401
        except ImportError:
            self.skipTest("needs weasyprint and PyMuPDF")
        import fitz
        report = self.add("evidence", self.lease.id)["report"]
        sections = CR.resolve(self.db, self.case.id, report)
        pdf = CR.render_pdf(report, sections, case_name="Matter A", prepared_by="Investigator")
        doc = fitz.open(stream=pdf, filetype="pdf")
        words = " ".join(page.get_text() for page in doc).replace("\n", " ")
        self.assertGreaterEqual(doc.page_count, 3)  # cover, contents, the section
        self.assertIn("bay4-lease.pdf, whole file · Production numbers: DEMO-", words)
        self.assertIn("Written by Loupe's model", words)
        calls = []

        def run(args, **kw):
            calls.append(args)
            out = args[args.index("--outdir") + 1]
            with open(os.path.join(out, "report.docx"), "wb") as handle:
                handle.write(b"PK-word")
            return mock.Mock(returncode=0)
        self.assertEqual(CR.render_docx(report, sections, run=run, case_name="Matter A", prepared_by="I"), b"PK-word")
        self.assertEqual(calls[0][0], "soffice")
        with self.assertRaises(CR.ClientReportError):
            CR.render_docx(report, sections, run=lambda *a, **k: mock.Mock(returncode=1), case_name="", prepared_by="")


def test_model_markdown_reads_as_text_and_keeps_its_citations():
    text = "## Overview\n\nSigned **28 Sept** [lease.pdf, p.1](doc://f/1).\n\n## Source References\n\n- [lease.pdf](evidence://lease.pdf)\n"
    assert CR.plain_model_text(text) == "Overview\n\nSigned 28 Sept [lease.pdf, p.1](doc://f/1)."

