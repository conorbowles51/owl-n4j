"""The showcase case shows the investigator's work without the demo seed's label or tag (lx-showcase: the first film
showed "Seed entry for the demo case" and #demo-seed on dossiers, theories and findings)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import showcase_seed as S  # noqa: E402

L = " Seed entry for the demo case."


class ShowcaseClean(unittest.TestCase):
    def test_every_label_and_seed_tag_goes_through_the_item_routes(self):
        dossiers = [{"id": "d1", "display_name": "Gary Penn", "summary": "Owner of the shop." + L},
                    {"id": "d2", "display_name": "Clean", "summary": "Nothing to do."}]
        details = {"d1": {"interviews": [{"id": "i1", "working_notes": "Proffer." + L}],
                          "assessments": [{"id": "a1", "category": "Role", "content": "Paid by check." + L,
                                           "assessment_date": "2024-07-01",
                                           "supporting_links": [{"id": "x", "target_type": "evidence",
                                                                 "target_id": "f1", "label": "lease.pdf",
                                                                 "source_anchor": {}}]}]}}
        tasks = [{"id": "t1", "title": "Subpoena", "description": "Gate log." + L}]
        notes = [{"id": "n1", "title": "Bay 4", "body": "Rent." + L, "tags": ["demo-seed", "rent"]}]
        entries = [{"id": "n1", "entry_type": "note", "title": "Bay 4", "body": "Rent." + L, "version": 2},
                   {"id": "e1", "entry_type": "finding", "title": "Rent", "version": 3, "body": "Lease." + L,
                    "tags": ["demo-seed"]},
                   {"id": "e2", "entry_type": "note", "title": "Key date", "version": 1, "body": "Fifth theft.",
                    "tags": ["key date"]}]
        mandate = {"objective": "Defence." + L + " Every person is invented.", "key_questions": ["Where?"],
                   "out_of_scope": None}
        plan = S.clean_plan(dossiers, details, tasks, notes, entries, mandate)
        self.assertEqual([(m, p) for _, m, p, _ in plan], [
            ("PATCH", "/api/dossiers/d1"), ("PATCH", "/api/dossiers/d1/interviews/i1"),
            ("POST", "/api/dossiers/d1/assessments"), ("DELETE", "/api/dossiers/d1/assessments/a1"),
            ("PATCH", f"/api/workspace/{S.C}/tasks/t1"), ("PATCH", f"/api/notebook/{S.C}/notes/n1"),
            ("PATCH", f"/api/workspace/{S.C}/entries/e1"), ("POST", f"/api/workspace/{S.C}/context/mandates")])
        self.assertEqual(plan[2][3], {"category": "Role", "content": "Paid by check.", "assessment_date": "2024-07-01",
                                      "supporting_links": [{"target_type": "evidence", "target_id": "f1",
                                                            "label": "lease.pdf", "source_anchor": {}}]})
        self.assertEqual(plan[5][3], {"body": "Rent.", "tags": ["rent"]})
        self.assertEqual(plan[6][3], {"body": "Lease.", "tags": [], "expected_version": 3})
        self.assertEqual(plan[-1][3]["objective"], "Defence. Every person is invented.")
        for _, _, _, body in plan:
            self.assertNotIn("Seed entry", str(body))
            self.assertNotIn("demo-seed", str(body))

    def test_a_clean_case_plans_nothing(self):
        self.assertEqual(S.clean_plan([{"id": "d", "summary": "Fine."}], {}, [], [{"id": "n", "body": "x", "tags": []}],
                                      [], {"objective": "Defence."}), [])


if __name__ == "__main__":
    unittest.main()
