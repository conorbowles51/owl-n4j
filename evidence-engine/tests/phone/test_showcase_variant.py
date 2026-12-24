"""Tests for the showcase variant (lx-showcase A1 to A4): the realistic build is not changed by it, the planted windows
hold only what the variant plants, every answer-key carrier is in the variant's files, and the money is consistent."""
from __future__ import annotations

import copy
import csv
import datetime as dt
import re
import tempfile
import unittest
from pathlib import Path

try:
    from . import demo_case as dc
    from . import realcase_main as rm
    from . import showcase_variant as sv
except ImportError:  # pragma: no cover
    import demo_case as dc
    import realcase_main as rm
    import showcase_variant as sv

try:
    import fitz
except ImportError:  # pragma: no cover
    fitz = None


def _read(path: Path) -> str:
    if path.suffix == ".pdf":
        with fitz.open(path) as doc:
            return " ".join(" ".join(p.get_text() for p in doc).split())
    return path.read_text(encoding="utf-8")


def _times(spec):
    s = spec.script
    out = [(c[0], "call") for c in s.calls] + [(t[0], "track") for t in s.tracks] + [(n[0], "note") for n in s.notifications]
    out += [(e[0], "email") for e in s.emails] + [(f.time, "file") for f in s.files]
    out += [(ln[0], "line") for c in s.chats for ln in c.lines]
    return out


class Variant(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case, _made, _people = rm.realcase_case(None)
        cls.before = copy.deepcopy(cls.case.phones)
        cls.after = sv.showcase_specs(cls.case.phones)

    def test_the_realistic_specs_are_left_as_they_were(self):
        self.assertEqual(self.case.phones, self.before)
        self.assertEqual(self.after[0], self.before[0])  # PH1 is not touched

    def test_the_planted_windows_hold_only_the_planted_records(self):
        windows = sv.quiet_windows()
        by_label = {s.label: s for s in self.after}
        for label, ws in windows.items():
            inside = [(t, k) for t, k in _times(by_label[label]) if any(a <= t < b for a, b in ws)]
            self.assertTrue(all(k == "track" for _t, k in inside), (label, inside[:5]))
        meetings = sum(len(p) for _d, p in sv.MEETINGS) * len(sv.MEET_FIXES)
        lot = [t for s in self.after for t in s.script.tracks if abs(t[1] - sv.LOT[0]) < 1e-3 and abs(t[2] - sv.LOT[1]) < 1e-3]
        self.assertEqual(len(lot), meetings)
        none_before = [t for s in self.before for t in s.script.tracks
                       if abs(t[1] - sv.LOT[0]) < 2e-3 and abs(t[2] - sv.LOT[1]) < 2e-3]
        self.assertEqual(none_before, [], "the lot must be a place the phones never visit on ordinary days")

    def test_only_the_planted_records_change_outside_the_windows(self):
        windows = sv.quiet_windows()
        for old, new in zip(self.before, self.after):
            ws = windows.get(old.label, [])
            kept = [x for x in _times(old) if not any(a <= x[0] < b for a, b in ws)]
            planted = sum(1 for r in sv.RELAY if r[1] == old.label)
            planted += 2 if old.label == "PH5" else 0
            outside = [x for x in _times(new) if not any(a <= x[0] < b for a, b in ws)]
            self.assertEqual(len(outside), len(kept) + planted, old.label)

    def test_meetings_come_before_a_theft_night_and_the_join_day_is_the_eve_of_n4(self):
        nights = [d for _l, d in dc.NIGHTS]
        for day, phones in sv.MEETINGS:
            self.assertTrue(3 <= len(phones) <= 4)
            self.assertTrue(any(0 < (n - day).days <= 3 for n in nights), day)
        self.assertEqual(sv.JOIN_DAY + dt.timedelta(days=1), dict(dc.NIGHTS)["N4"])

    def test_the_money_moves_through_four_holders_without_one_to_one_amounts(self):
        llc, sav = sv.llc_rows(), sv.savings_rows()
        out_llc = sorted(-r["amount"] for r in llc if r["desc"].startswith("XFER TO B COLE"))
        in_sav = sorted(r["amount"] for r in sav if r["desc"].startswith("XFER FROM PENHOLLOW"))
        self.assertEqual(out_llc, in_sav)
        cash = [r for r in sav if r["desc"].startswith("COUNTER WITHDRAWAL")]
        for label, night in dc.NIGHTS:
            dep_day, dep, _branch = dc.DEPOSITS[label]
            drawn = sum(-r["amount"] for r in cash if night < r["date"] <= dep_day)
            self.assertNotEqual(round(drawn, 2), dep, label)
            self.assertLess(abs(drawn - dep), 800, label)
            self.assertEqual(len({r["desc"] for r in cash if night < r["date"] <= dep_day}), 3, label)
        for r in llc + sav:
            self.assertLessEqual(len(r["desc"]), 40, r["desc"])  # the statement prints 40 characters

    def test_every_statement_month_is_one_the_reader_can_read(self):
        # Loupe's general statement reader held every amount of a month with credits only, and of a month whose
        # balance reached 100,000 (scratch check, 24 Dec); each month has a debit and stays under 100,000
        for rows, opening in ((sv.llc_rows(), 14200.00), (sv.savings_rows(), 860.00)):
            balance = opening
            for y, m in sv.MONTHS:
                month = [r for r in rows if (r["date"].year, r["date"].month) == (y, m)]
                self.assertTrue(any(r["amount"] < 0 for r in month), (y, m))
                for r in month:
                    balance = round(balance + r["amount"], 2)
                    self.assertLess(balance, 100_000, (y, m, r["desc"]))

    @unittest.skipIf(fitz is None, "reading the statements needs PyMuPDF")
    def test_every_carrier_is_in_its_file(self):
        with tempfile.TemporaryDirectory(prefix="lx-showcase-") as tmp:
            out = Path(tmp)
            money = sv.write_money(out)
            log = sv.write_pass_log(out)
            key = sv.truths(money, log)
            for entry in key["entries"]:
                for c in entry["carriers"]:
                    if c["file"].startswith("phones/"):
                        continue  # the phone carriers are checked on the specs below
                    self.assertIn(c["text"], _read(out / c["file"]), (entry["id"], c))
            with open(out / log, newline="") as fh:
                rows = list(csv.reader(fh))
            self.assertEqual([r for r in rows if "V-0388" in r and r[5]], [], "pass V-0388 is issued to nobody")
        texts = {s.label: " ".join(ln[2] or "" for c in s.script.chats for ln in c.lines) for s in self.after}
        for entry in key["entries"]:
            for c in entry["carriers"]:
                if c["file"].startswith("phones/"):
                    label = c["file"].split("/")[1]
                    spec = next(s for s in self.after if s.label == label)
                    coords = " ".join(f"{t[1]:.6f}" for t in spec.script.tracks)
                    self.assertTrue(c["text"] in texts[label] or c["text"] in coords, (entry["id"], c))

    def test_new_names_are_invented(self):
        names = ["Varrowpay", "Penhollow Resale", "Ashgrove Harbor Bank", "Quillmere Federal Savings"]
        source = Path(sv.__file__).read_text()
        for n in names:
            self.assertIn(n, source)
        self.assertFalse(re.search(r"\b(Chase|Wells Fargo|PayPal|Square|Stripe|Venmo|Zelle)\b", source))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
