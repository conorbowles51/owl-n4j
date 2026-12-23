"""Tests for the demo case at a real case's size (lx-realcase): every answer-key carrier is in the realistic build,
no phrase repeats across conversations, values are invented, statements add up, and the sizes are those of a real case."""
from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from xml.sax.saxutils import escape

try:
    from . import demo_case as dc
    from . import realcase_bank as rb
    from . import realcase_main as rm
    from . import realcase_text as rt
    from .test_demo_case import _text, check_table_files_open_with_their_header
except ImportError:  # pragma: no cover
    import demo_case as dc
    import realcase_bank as rb
    import realcase_main as rm
    import realcase_text as rt
    from test_demo_case import _text, check_table_files_open_with_their_header

try:
    import fitz  # PyMuPDF: the scans and drawn documents need a real PDF reader
except ImportError:  # pragma: no cover
    fitz = None

HERE = Path(__file__).resolve().parent


def _pages(path: Path) -> list[str]:
    with fitz.open(path) as doc:
        return [p.get_text() for p in doc]


def _read(path: Path) -> str:
    if path.suffix == ".pdf" and fitz is not None:
        return " ".join(" ".join(_pages(path)).split())
    return _text(path)
KEY = json.loads((HERE / "planted-truths.json").read_text())


@unittest.skipIf(fitz is None, "the realistic build draws scans with PyMuPDF")
class RealCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="lx-realcase-")
        cls.out = Path(cls.tmp.name) / "a"
        cls.manifest = rm.build_realcase(cls.out, voice=False)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_answer_key_carrier_is_in_the_realistic_build(self):
        for e in KEY["entries"]:
            if e.get("needs") == "voice":
                continue
            for c in e.get("carriers", []):
                if "demo-real" not in c.get("builds", ["demo-real"]):
                    continue
                with self.subTest(entry=e["id"], file=c["file"]):
                    path = self.out / c["file"]
                    body = _text(path)
                    self.assertIn(escape(c["text"]) if path.suffix == ".xml" else c["text"], body)
            for c in e.get("absent", []):
                with self.subTest(entry=e["id"], absent=c["text"]):
                    path = self.out / c["file"]
                    self.assertNotIn(escape(c["text"]) if path.suffix == ".xml" else c["text"], _text(path))

    def test_no_six_word_phrase_is_shared_by_two_conversations(self):
        case, _, _ = rm.realcase_case()
        seen = {}
        for spec in case.phones:
            for chat in spec.script.chats:
                if len(chat.lines) < 2:  # one-line texts from unknown numbers: spam campaigns repeat, as they do
                    continue
                seen.setdefault((frozenset(set(chat.members) | {spec.owner}), chat.name), [l[2] or "" for l in chat.lines])
        owner = {}
        for key, lines in seen.items():
            for line in lines:
                for g in rt.six_grams(line):
                    self.assertEqual(owner.setdefault(g, key), key, f"{g!r} is in two conversations")
        self.assertGreater(len(seen), 60)

    def test_sizes_are_those_of_a_real_case(self):
        records = {p["label"]: p["top_level_total"] + p["facts"].get("messages", 0) for p in self.manifest["phones"]}
        for label, n in records.items():
            if label == "PH3":
                self.assertTrue(100 <= n <= 600, (label, n))  # the prepaid phone stays sparse
            else:
                self.assertTrue(3000 <= n <= 15000, (label, n))
        self.assertGreaterEqual(self.manifest["production"]["bates_last"], 400)
        self.assertGreaterEqual(self.manifest["mailbox"]["emails"], 1500)
        for key in ("kell", "mateo", "marsh", "brianna", "okafor"):
            self.assertGreaterEqual(self.manifest["ledgers"][key]["rows"] / len(rb.MONTHS), 60, key)
        self.assertGreaterEqual(self.manifest["ledgers"]["shop"]["rows"] / len(rb.MONTHS), 120)
        self.assertGreaterEqual(len(rb.ACCOUNTS), 6)
        self.assertGreaterEqual(self.manifest["interviews"]["marsh"], 12)
        self.assertGreaterEqual(self.manifest["interviews"]["okafor"], 10)
        self.assertGreaterEqual(self.manifest["interviews"]["vint"], 8)
        self.assertGreaterEqual(self.manifest["interviews"]["proffer_words"], 8000)

    def test_the_guards_tow_truck_comes_out_only_under_questioning(self):
        text = _read(self.out / "documents" / "marsh-police-interview-2024-06-12.pdf")
        first_answer = text.split("A: ", 1)[1][:200]
        self.assertNotIn("RUIZ", first_answer)
        self.assertGreater(text.index("It said RUIZ on the door"), len(text) // 4)
        self.assertIn("Nobody pays me except the guard company.", text)

    def test_statements_carry_every_row_and_the_planted_traps(self):
        for key, acc in rb.ACCOUNTS.items():
            info = self.manifest["ledgers"][key]
            rows = acc["rows"]()
            self.assertEqual(info["rows"], len(rows), key)
            closing = round(acc["opening"] + sum(r["amount"] for r in rows), 2)
            self.assertAlmostEqual(info["closing"], closing, places=2, msg=key)
            for y, m in rb.MONTHS:
                self.assertTrue(dc._month_rows(rows, y, m), (key, y, m))
            bal, low = acc["opening"], acc["opening"]
            for r in sorted(rows, key=lambda r: r["date"]):
                bal = round(bal + r["amount"], 2)
                low = min(low, bal)
            self.assertGreaterEqual(low, -500, key)  # an account may dip, never run away negative
        march = _read(self.out / "statements/kell/kell-2024-03.pdf")
        self.assertNotIn(dc.MISREAD_AMOUNT, march)
        may = _read(self.out / "statements/kell/kell-2024-05.pdf")
        self.assertIn("Page 1 of 5", may)
        self.assertNotIn("Page 2 of 5", may)
        self.assertGreaterEqual(sum(self.manifest["ledgers"][k]["scans"] for k in rb.ACCOUNTS), 1)

    def test_values_are_invented(self):
        phone = re.compile(r"\+1\d{3}5550[01]\d\d")
        for path in self.out.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in (".pdf", ".docx", ".xml", ".csv", ".eml"):
                continue
            body = _read(path)
            with self.subTest(file=str(path.relative_to(self.out))):
                for n in re.findall(r"\+1\d{10}", body):
                    self.assertRegex(n, phone)
                for n in re.findall(r"\b\d{3}-\d{3}-\d{4}\b", body):
                    self.assertRegex(n, r"\b\d{3}-555-01\d\d\b")
                for mail in re.findall(r"[\w.+-]+@[\w.-]+\.\w+", body):
                    self.assertRegex(mail, r"(@([\w-]+\.)?example\.(com|org|net)|@s\.whatsapp\.net)$")

    def test_every_page_carries_the_banner(self):
        for top in ("documents", "statements", "business", "mailbox"):
            for path in (self.out / top).rglob("*"):
                if path.suffix == ".pdf":
                    for i, page in enumerate(_pages(path)):
                        self.assertIn(dc.BANNER, " ".join(page.split()), f"{path.name} page {i + 1}")
                elif path.suffix in (".csv", ".eml", ".docx"):
                    self.assertIn(dc.BANNER, _text(path), path.name)

    def test_every_table_file_opens_with_its_header(self):
        check_table_files_open_with_their_header(self, self.out)

    def test_noise_never_uses_a_planted_number(self):
        planted = {n for p in dc.PEOPLE for n in p.numbers}
        case, _, people = rm.realcase_case()
        for p in people.all:
            self.assertFalse(set(p.numbers) & planted, p.key)
        ph1 = (self.out / "phones" / "PH1" / "Report.xml").read_text()
        for n in dc.PEOPLE_BY_KEY["dee"].numbers:
            self.assertNotIn(n, ph1)


class Names(unittest.TestCase):
    def test_every_new_name_was_checked_and_had_no_hit(self):
        check = json.loads((HERE / "realcase-name-check.json").read_text())
        checked = {row["name"]: row for row in check["names"]}
        self.assertEqual(set(rm.REALCASE_NAMES) - set(checked), set(), "names added since the live check: re-run it")
        for name in rm.REALCASE_NAMES:
            self.assertEqual((checked[name]["live_case_hits"], checked[name]["map_hits"]), (0, 0), name)

    def test_names_of_real_businesses_stay_out(self):
        source = "".join((HERE / f).read_text() for f in ("realcase_main.py", "realcase_bank.py", "realcase_docs.py",
                                                            "realcase_text.py"))
        for gone in ("Cruz Azul", "Taco Loco", "Weather Now", "Bible Daily", "LITTLE STEPS", "KIDS WEAR DEPOT", "DOLLAR DEN",
                     "Bayside LTL", "Tolland Express", "Halvo "):
            self.assertNotIn(gone, source)


class Deterministic(unittest.TestCase):
    def test_the_bank_records_are_the_same_for_the_same_seed(self):
        a = [(r["date"], r["desc"], r["amount"]) for r in rb.kell_rows_real()]
        b = [(r["date"], r["desc"], r["amount"]) for r in rb.kell_rows_real()]
        self.assertEqual(a, b)
        c1, _, _ = rm.realcase_case()
        c2, _, _ = rm.realcase_case()
        self.assertEqual([[l[2] for l in ch.lines] for ch in c1.phones[0].script.chats],
                         [[l[2] for l in ch.lines] for ch in c2.phones[0].script.chats])


if __name__ == "__main__":
    unittest.main()
