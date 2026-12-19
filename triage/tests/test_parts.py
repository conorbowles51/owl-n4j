"""Small parts with no disk image: the log, the known set, types, chats, deleted rows, the brief and its hits."""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile
from zoneinfo import ZoneInfo
from pathlib import Path

import pytest

from loupe_triage import cuts, db, filetypes, messages, runlog
from loupe_triage.known import KnownSet

DUBLIN = ZoneInfo("Europe/Dublin")


def test_the_log_catches_a_changed_a_removed_and_a_cut_off_line(tmp_path):
    log = runlog.RunLog(tmp_path / "l.jsonl", "me")
    last = [log.add("step", n=i) for i in range(5)][-1]
    lines = log.path.read_text().splitlines()
    assert runlog.verify(log.path, 5, last["hash"])[0]
    for broken in (lines[:2] + [lines[2].replace('"n": 2', '"n": 9')] + lines[3:], lines[:1] + lines[2:], lines[:4]):
        log.path.write_text("\n".join(broken) + "\n")
        assert not runlog.verify(log.path, 5, last["hash"])[0]


def test_known_set_reads_sorted_binary_and_refuses_unsorted_or_md5(tmp_path):
    import hashlib
    hashes = sorted(hashlib.sha256(bytes([i])).digest() for i in range(100))
    (tmp_path / "a.sha256.bin").write_bytes(b"".join(hashes))
    k = KnownSet(str(tmp_path))
    assert all(h.hex() in k for h in hashes) and "00" * 32 not in k and "ff" * 32 not in k and len(k) == 100
    (tmp_path / "a.sha256.bin").write_bytes(b"".join(hashes[::-1]))
    with pytest.raises(SystemExit, match="not sorted"):
        KnownSet(str(tmp_path))
    (tmp_path / "a.sha256.bin").unlink()
    (tmp_path / "m.txt").write_text("d41d8cd98f00b204e9800998ecf8427e\n")
    with pytest.raises(SystemExit, match="no SHA-256"):
        KnownSet(str(tmp_path))
    (tmp_path / "list.sha256").write_text("AB" * 32 + "  C:/Windows/a.dll\n")
    assert "ab" * 32 in KnownSet(str(tmp_path))


@pytest.mark.parametrize("text,first,sender", [
    ("14/06/2025, 19:02 - Tom: hi\n15/06/2025, 10:00 - Sam: yes\n", "2025-06-14T18:02:00Z", "Tom"),
    ("[6/14/25, 9:15:01 PM] Dana: hi\n[6/14/25, 9:16:30 PM] Tom: what\n", "2025-06-14T20:15:01Z", "Dana"),
    ("2025-06-14, 19:02 - Tom: hi\n2025-06-15, 10:00 - Sam: yes\n", "2025-06-14T18:02:00Z", "Tom"),
    ("14.06.25, 19:02 - Tom: hallo\n15.06.25, 10:00 - Sam: ja\n", "2025-06-14T18:02:00Z", "Tom"),
])
def test_chat_dates_in_each_format(text, first, sender):
    rows, note = messages.read_whatsapp(text, DUBLIN)
    assert (rows[0]["sent_at"], rows[0]["sender"], note) == (first, sender, None)


def test_a_chat_whose_date_order_cannot_be_known_says_so():
    rows, note = messages.read_whatsapp("05/06/2025, 19:02 - Tom: hi\n05/06/2025, 19:05 - Sam: yes\n", DUBLIN)
    assert rows[0]["sent_at"] == "2025-06-05T18:02:00Z" and "day first" in note


def test_text_of_a_deleted_row_is_recovered_and_live_text_is_not_repeated(tmp_path):
    p = tmp_path / "a.db"
    con = sqlite3.connect(p)
    con.execute("PRAGMA secure_delete = OFF")
    con.execute("CREATE TABLE m (id INTEGER PRIMARY KEY, body TEXT)")
    con.executemany("INSERT INTO m VALUES (?, ?)", [(i, f"An ordinary message number {i} about lunch") for i in range(80)])
    con.execute("INSERT INTO m VALUES (99, 'Nobody must see this line about the gate')")
    con.commit()
    con.execute("DELETE FROM m WHERE id = 99")
    con.commit()
    con.close()
    found = messages.recover_deleted(p)
    assert any("about the gate" in f["text"] for f in found)
    assert not any("ordinary message number 5 " in f["text"] for f in found)


def test_types_come_from_content():
    jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\0" * 400
    mime, _ = filetypes.identify(jpg, io.BytesIO(jpg), len(jpg))
    assert mime == "image/jpeg" and filetypes.mismatch("a.dll", mime) and not filetypes.mismatch("a.jpg", mime)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("[Content_Types].xml", "<x/>")
        z.writestr("xl/workbook.xml", "<x/>")
    assert filetypes.identify(b.getvalue(), b, 100)[0].endswith("spreadsheetml.sheet")


def test_hits_find_accents_phones_plates_and_amounts():
    terms = [{"term": t, "kind": k, "auto": False} for t, k in (("Séan Roe", "name"), ("+353 85 000 0002", "phone"), ("251 D 4471", "plate"),
                                                              ("€1,250.00", "amount"), ("yard", "place"))]
    text = "sean  roe rang 085-000 0002 from 251-D-4471 and paid 1250 at the yard, not the backyard"
    got = {t["term"]: (n, text[a:a + ln]) for t, n, a, ln in cuts.Finder(terms).find(text)}
    assert got == {"Séan Roe": (1, "sean  roe"), "+353 85 000 0002": (1, "085-000 0002"), "251 D 4471": (1, "251-D-4471"),
                   "€1,250.00": (1, "1250"), "yard": (1, "yard")}


def test_brief_finds_its_own_terms_and_refuses_a_bad_one(tmp_path):
    p = tmp_path / "b.yaml"
    p.write_text("text: On Saturday Tom met Dana Orrin, who rang 085 000 0002 about €70.45.\ntimezone: Europe/Dublin\n"
                 "window: {from: 2025-06-14T18:00, to: '2025-06-15T06:00'}\n")
    b = cuts.load_brief(str(p))
    assert b["window"] == ["2025-06-14T17:00:00Z", "2025-06-15T05:00:00Z"]
    assert {(t["term"], t["kind"]) for t in b["terms"]} >= {("Dana Orrin", "word"), ("085 000 0002", "phone"), ("€70.45", "amount")}
    p.write_text("text: hello\nplace: [x]\n")
    with pytest.raises(SystemExit, match="place"):
        cuts.load_brief(str(p))


def test_camera_clock_is_compared_with_gps_and_both_stay():
    from loupe_triage.extract import metadata_row
    row = metadata_row({"EXIF:DateTimeOriginal": "2025:06:14 23:41:07", "EXIF:GPSDateStamp": "2025:06:14", "Composite:GPSDateTime":
                        "2025:06:14 21:41:07Z", "EXIF:GPSLatitude": 52.2, "EXIF:GPSLongitude": 7.1, "Composite:GPSLatitude": 52.2,
                        "Composite:GPSLongitude": -7.1}, "image", DUBLIN)
    assert row["taken_at"] == "2025-06-14T22:41:07Z" and "60 minutes ahead" in row["times"]["clock"]
    assert row["times"]["gps_utc"] == "2025-06-14T21:41:07Z" and (row["lat"], row["lon"]) == (52.2, -7.1)


def test_mail_attachments_and_from_lines_survive(tmp_path):
    box = tmp_path / "Inbox"
    box.write_bytes(b"From a@b.example Sat Jun 14 21:00:00 2025\nFrom: A <a@b.example>\nTo: c@d.example\nSubject: One\n"
                    b"Date: Sat, 14 Jun 2025 22:00:00 +0100\n\nHello\n\n>From here on\n\n"
                    b"From a@b.example Sat Jun 14 21:00:00 2025\nSubject: Two\n\nBye\n")
    mails = [messages.read_mail(raw) for _, raw in messages.split_mbox(box)]
    assert [m["subject"] for m in mails] == ["One", "Two"]
    assert mails[0]["body"] == "Hello\n\nFrom here on" and mails[0]["sent_at"] == "2025-06-14T21:00:00Z"
    assert json.dumps(mails[0]["to"]) == '["c@d.example"]'


def test_contacts_name_a_number_and_a_number_under_two_names_names_nobody(tmp_path):
    p = tmp_path / "AddressBook.sqlitedb"
    con = sqlite3.connect(p)
    con.executescript("""CREATE TABLE ABPerson(ROWID INTEGER PRIMARY KEY, First TEXT, Last TEXT, Organization TEXT);
        CREATE TABLE ABMultiValue(UID INTEGER PRIMARY KEY, record_id INTEGER, value TEXT);
        INSERT INTO ABPerson VALUES (1,'Sam','Roe',NULL),(2,'Ann',NULL,NULL),(3,'Bob',NULL,NULL);
        INSERT INTO ABMultiValue VALUES (1,1,'+353 (85) 000-0001'),(2,1,'sam@mail.example'),(3,2,'085 000 0009'),(4,3,'0850000009');""")
    con.commit()
    con.close()
    names = messages.read_contacts(p)
    assert names == {"850000001": "Sam Roe"}
    assert names[messages.number_key("085-000 0001")] == "Sam Roe" and messages.number_key("73355") is None


def test_two_receipts_of_one_layout_are_not_copies(tmp_path):
    """The pictures are the same to the eye of a hash; the dates and amounts printed on them differ."""
    from PIL import Image, ImageDraw

    con, window = db.connect(tmp_path / "run.db"), ["2025-06-14T18:00:00Z", "2025-06-15T06:00:00Z"]

    def picture(rid, quality, text, **cols):
        im = Image.new("RGB", (600, 800), "white")
        d = ImageDraw.Draw(im)
        for i in range(14):
            d.rectangle((40, 40 + i * 50, 200 + 23 * i, 60 + i * 50), fill="black")
        im.save(tmp_path / "x.jpg", quality=quality)
        data = (tmp_path / "x.jpg").read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        (tmp_path / "store" / sha[:2]).mkdir(parents=True, exist_ok=True)
        (tmp_path / "store" / sha[:2] / sha).write_bytes(data)
        db.put(con, "record", {"record_id": rid, "kind": "file", "image_id": 1, "path": "/" + rid, "name": rid, "sha256": sha, "size": len(data),
                               "true_type": "image/jpeg", "disposition": "read", "times": {}, **cols})
        db.put(con, "extract", {"sha256": sha, "kind": "ocr", "text": text})

    picture("a", 95, "06/22/2025 06:51 8.115 118830")
    picture("b", 85, "06/15/2025 12:21 9.482 204417", taken_at="2025-06-15T04:21:00Z")
    picture("c", 70, "06/22/2025 06:51 8.115 118830", taken_at="2025-06-15T04:21:00Z")
    picture("d", 60, "06/22/2025 06:51 8.115 118830")
    assert cuts.near_copies(con, tmp_path, 1)["alike_with_other_numbers"] == 1
    cuts.finish(con, {"window": window, "terms": []})
    got = {r["record_id"]: (r["near_of"], r["priority"]) for r in con.execute("SELECT * FROM record")}
    assert got["b"] == (None, 5)            # its own receipt, dated in the window
    assert got["c"] == ("a", 5)             # a copy dated in the window is not put behind one that is not
    assert got["d"] == ("a", 30)


def test_old_copies_of_rows_that_still_exist_are_not_called_deleted(tmp_path):
    """SQLite splits a full page and leaves the moved rows' old bytes behind. Nothing was deleted here, then one row is."""
    import random
    rnd, p = random.Random(3), tmp_path / "calls.db"
    con = sqlite3.connect(p)
    con.execute("PRAGMA secure_delete = OFF")           # some builds wipe freed space; the programs on a phone do not
    con.execute("CREATE TABLE call (id INTEGER PRIMARY KEY, guid TEXT, number TEXT, country TEXT, name TEXT, note TEXT)")
    ids = list(range(1, 400))
    rnd.shuffle(ids)
    for i in ids:
        guid = "-".join("%0*X" % (n, rnd.getrandbits(4 * n)) for n in (8, 4, 4, 4, 12))
        con.execute("INSERT INTO call VALUES (?, ?, ?, 'us', ?, ?)", (i, guid, f"+1304555{i:04d}", rnd.choice(["Mum", "Pia Marsh", "Theo Banks"]),
                                                                      f"Running {i} minutes late"))
    con.commit()
    con.close()
    assert messages.recover_deleted(p) == []
    con = sqlite3.connect(p)
    con.execute("PRAGMA secure_delete = OFF")
    con.execute("UPDATE call SET note = 'The camera on the back gate is off' WHERE id = 200")
    con.commit()
    con.execute("DELETE FROM call WHERE id = 200")
    con.commit()
    con.close()
    found = [e["text"] for e in messages.recover_deleted(p)]
    assert any("The camera on the back gate is off" in t for t in found), found
    assert len(found) <= 2, found


def test_a_name_on_everything_does_not_raise_everything(tmp_path):
    con = db.connect(tmp_path / "run.db")
    for i in range(100):
        sha = hashlib.sha256(str(i).encode()).hexdigest()
        db.put(con, "record", {"record_id": f"r{i}", "kind": "file", "image_id": 1, "path": f"/{i}", "name": str(i), "sha256": sha, "size": 10,
                               "true_type": "text/plain", "disposition": "read", "times": {}})
        db.put(con, "extract", {"sha256": sha, "kind": "text", "text": "To: Tom Vale" + (". Dana Orrin was there." if i == 7 else "")})
    brief = {"window": None, "terms": [{"term": "Tom Vale", "kind": "name", "auto": False}, {"term": "Dana Orrin", "kind": "name", "auto": False}]}
    cuts.find_hits(con, brief)
    cuts.finish(con, brief)
    assert [r[0] for r in con.execute("SELECT record_id FROM record WHERE priority = 5")] == ["r7"]
    assert con.execute("SELECT count(*) FROM hit WHERE term = 'Tom Vale'").fetchone()[0] == 100        # still shown on every file


def test_report_shows_a_models_bold_without_marks_and_never_touches_printed_asterisks():
    import re
    page = (Path(__file__).parents[1] / "loupe_triage/report.html").read_text()
    # A padded box that also clamps its lines shows half of the fourth line in its padding (1440 wide, 17 Dec).
    assert not re.search(r'class: "[^"]*\bmodel\b[^"]*\bclamp\b|class: "[^"]*\bclamp\b[^"]*\bmodel\b', page)
    pattern = re.search(r"const md = \(t\) => String\(t \?\? \"\"\)\.split\(/(.+?)/\)", page).group(1)
    split = lambda t: re.split(pattern, t)
    assert split("A **red car** at **12:21**.") == ["A ", "red car", " at ", "12:21", "."]
    for printed in ("VISTACARD ****4417", "x ** y ** z", "***xx4417 and ***xx4418"):
        assert split(printed) == [printed]
    # Text read from the evidence (printed text, speech) is never passed through it.
    assert 'OWN_WORDS.has(l.kind) ? md(' in page and not re.search(r'OWN_WORDS = new Set\(\[[^\]]*"(ocr|text|speech)"', page)
