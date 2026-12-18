"""The money case at a real case's size (lx-realcase): the field test's money answers stay what they were, the 2025
ledger is the old scenario's, the statements add up, every page carries the banner and every new name was checked."""
from __future__ import annotations

import collections
import json
import tempfile
import unittest
from pathlib import Path

try:
    import fitz
except ImportError:  # pragma: no cover
    fitz = None

try:
    from . import demo_case as dc
    from . import moneycase as mc
    from . import realcase_text as rt
except ImportError:  # pragma: no cover
    import demo_case as dc
    import moneycase as mc
    import realcase_text as rt

HERE = Path(__file__).resolve().parent


class Ledger(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lg, cls.stmts = mc.build_ledger()
        cls.entries = cls.lg.key_entries()

    def total(self, pred):
        hit = [e for e in self.entries if pred(e)]
        return -sum(e["amount_cents"] for e in hit), len(hit)

    def test_the_field_test_answers_are_unchanged(self):
        direct = lambda e: e["account"] == "ECHK" and e["family"] in ("P1", "Q1", "Q2", "Q10")
        self.assertEqual(self.total(direct), (28_200_00, 21))  # a24
        self.assertEqual(self.total(lambda e: direct(e) and e["date"] < mc.POA.isoformat()), (600_00, 2))
        self.assertEqual(self.total(lambda e: e["family"] == "P5move" and e["account"] == "ESAV"), (40_000_00, 1))  # a25
        self.assertEqual(self.total(lambda e: e["family"] == "P2"), (10_800_00, 28))  # a26
        joint = [s for s in self.stmts if s["account"] == "JOINT"]
        self.assertEqual((len(joint), joint[-1]["closing_cents"]), (6, 1_820_00))

    def test_2024_adds_no_transfer_to_dale_no_hadley_cash_and_no_joint_move(self):
        for acct, rows in self.lg.rows.items():
            for r in rows:
                if r["date"] >= "2025-01-01":
                    continue
                if acct in ("ECHK", "ESAV"):
                    self.assertNotIn("PRENTISS", r["description"])
                    self.assertNotIn("8812", r["description"])
                self.assertNotIn("E VARGA", r["description"])
                self.assertFalse("HADLEY" in r["description"] and acct == "ECHK", r)
                self.assertNotIn("8840", r["description"])
                self.assertNotEqual(r["description"], "CASH DEPOSIT HADLEY BRANCH")

    def test_the_2025_rows_of_the_scenario_are_all_there(self):
        fresh = mc.Ledger()
        mc.plant_2025(fresh)
        got = collections.Counter((a, r["date"], r["description"], r["amount_cents"]) for a, rs in self.lg.rows.items() for r in rs)
        for a, rs in fresh.rows.items():
            for r in rs:
                self.assertGreater(got[(a, r["date"], r["description"], r["amount_cents"])], 0, r)
        self.assertEqual(sum(len(v) for v in fresh.rows.values()), 451)

    def test_balances_add_up_and_2024_closes_on_the_scenario_opening(self):
        for s in self.stmts:
            self.assertEqual(s["opening_cents"] + sum(r["amount_cents"] for r in s["rows"]), s["closing_cents"])
        for acct, opening in mc.OPENING_2025.items():
            jan = [s for s in self.stmts if s["account"] == acct and (s["year"], s["month"]) == (2025, 1)]
            if jan:
                self.assertEqual(jan[0]["opening_cents"], opening, acct)
        nov = sorted(self.lg.rows["ECHK"], key=lambda r: (r["date"], -r["amount_cents"]))
        self.assertLess([r for r in nov if r["date"] <= "2025-11-05"][-1]["balance_cents"], 6_850_00)  # the fee still bounces

    def test_every_account_has_24_months_except_the_joint_one(self):
        months = collections.Counter(s["account"] for s in self.stmts)
        self.assertEqual(months, {"ECHK": 24, "ESAV": 24, "DALE": 24, "DSAV": 24, "DVISA": 24, "JOINT": 6})
        self.assertGreaterEqual(len(self.lg.rows["DALE"]) / 24, 60)
        self.assertGreaterEqual(len(self.lg.rows["ECHK"]) / 24, 25)


@unittest.skipIf(fitz is None, "the money case's statements are laid out with PyMuPDF")
class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="lx-moneycase-")
        cls.out = Path(cls.tmp.name)
        cls.manifest = mc.build_moneycase(cls.out)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_planted_sentences_stay_on_their_pages(self):
        checks = [("legal/varga-power-of-attorney.pdf", 1, "Signed and effective 14 March 2025"),
                  ("legal/varga-power-of-attorney.pdf", 2, "The agent may make no gift to himself."),
                  ("legal/varga-care-agreement.pdf", 2, "Edith Varga will pay Dale Prentiss $400.00 a month for care visits and errands, from April 2025."),
                  ("legal/varga-care-agreement.pdf", 2, "No other payment to him is agreed."),
                  ("care-home/varga-care-home-admission.pdf", 1, "Admitted: 1 June 2025"),
                  ("care-home/willowmere-letter-to-attorney-in-fact.pdf", 2, "Residents do not keep bank cards or checkbooks in the residence."),
                  ("interviews/willowmere-manager-interview-note.pdf", 1, "Mrs Varga told me she had never heard of a joint account with Dale."),
                  ("property/hadley-motors-bill-of-sale.pdf", 1, "Title to be issued in the name of the buyer only: Dale Prentiss.")]
        for rel, page, text in checks:
            with fitz.open(self.out / "documents" / rel) as doc:
                self.assertIn(text, " ".join(doc[page - 1].get_text().split()), rel)

    def test_every_page_carries_the_banner(self):
        for path in self.out.rglob("*.pdf"):
            with fitz.open(path) as doc:
                for i, page in enumerate(doc):
                    self.assertIn(dc.BANNER, " ".join(page.get_text().split()), f"{path.name} page {i + 1}")

    def test_the_phone_is_a_real_size_and_keeps_its_planted_lines(self):
        ph = self.manifest["phone"]["phones"][0]
        self.assertGreaterEqual(ph["top_level_total"] + ph["facts"].get("messages", 0), 6000)
        report = (self.out / "phones" / mc.PHONE_LABEL / "Report.xml").read_text()
        for line in mc.THREAD:
            self.assertTrue(line[2] in report or line[2].replace("'", "&apos;") in report, line[2])
        for alert in mc.ALERTS:
            self.assertIn(alert[3], report)

    def test_transcripts_are_full_sessions(self):
        self.assertGreaterEqual(self.manifest["interviews"]["ellery"], 8)
        self.assertGreaterEqual(self.manifest["interviews"]["dale"], 8)

    def test_answer_key_written(self):
        key = json.loads((self.out / "money-answer-key.json").read_text())
        self.assertEqual(key["answers"]["a24"], {"amount": 28200.0, "count": 21, "before_power_of_attorney": 600.0})
        self.assertEqual(key["answers"]["a26"], {"amount": 10800.0, "count": 28})


class Phrases(unittest.TestCase):
    def test_no_six_word_phrase_is_shared_by_two_conversations(self):
        import realcase_main as rm
        rt.reset_registry()
        spec = mc.dale_phone(rm.People())
        owner = {}
        convs = 0
        for chat in spec.script.chats:
            if len(chat.lines) < 2:
                continue
            convs += 1
            key = (tuple(chat.members), chat.name)
            for line in chat.lines:
                for g in rt.six_grams(line[2] or ""):
                    self.assertEqual(owner.setdefault(g, key), key, g)
        self.assertGreaterEqual(convs, 6)


class Names(unittest.TestCase):
    def test_every_new_name_was_checked_and_had_no_hit(self):
        check = json.loads((HERE / "realcase-name-check.json").read_text())
        checked = {row["name"]: row for row in check["money_names"]}
        self.assertEqual(set(mc.MONEY_NAMES) - set(checked), set())
        for n in mc.MONEY_NAMES:
            self.assertEqual((checked[n]["live_case_hits"], checked[n]["map_hits"]), (0, 0), n)


if __name__ == "__main__":
    unittest.main()
