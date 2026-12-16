"""The whole run on the small disk image of make_fixture.py: every planted item is found, with its address and reason.

Skipped when the image is absent. Runs in the tool image: see README.md."""
from __future__ import annotations

import hashlib
import json
import shutil

import pytest

from conftest import FIXTURE
from loupe_triage import __main__ as cli, db, media, runlog

pytestmark = pytest.mark.skipif(not (FIXTURE / "expected.json").exists(), reason="Needs the disk image of make_fixture.py in $TRIAGE_FIXTURE")


def run_on(tmp, image):
    cli.main(["run", "--out", str(tmp / "run"), "--image", str(FIXTURE / image), "--known", str(FIXTURE / "known"), "--brief",
              str(FIXTURE / "brief.yaml"), "--operator", "test", "--workers", "2"])
    return tmp / "run"


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    return run_on(tmp_path_factory.mktemp("raw"), "disk.raw")


@pytest.fixture(scope="module")
def con(run):
    return db.connect(run / "run.db")


WANT = json.loads((FIXTURE / "expected.json").read_text()) if (FIXTURE / "expected.json").exists() else {}


@pytest.mark.parametrize("label", sorted(WANT))
def test_every_planted_item_is_found(con, label):
    w = WANT[label]
    if w.get("found_text"):
        rows = [r[0] for r in con.execute("SELECT e.text FROM record r JOIN extract e USING (sha256) WHERE r.kind = 'found_text' AND r.partition IS NOT NULL")]
        assert all(any(line in text for text in rows) for line in w["found_text"]), rows
        assert con.execute("SELECT 1 FROM hit JOIN record USING (record_id) WHERE record.kind = 'found_text' AND term LIKE '+353%'").fetchone()
        return
    if w.get("carved"):
        r = con.execute("SELECT * FROM record WHERE kind = 'carved' AND fs_address = ?", (f"carved@{w['offset']}",)).fetchone()
    else:
        r = con.execute("SELECT * FROM record WHERE path = ? AND kind IN ('file', 'deleted')", (w["path"],)).fetchone()
    assert r, f"{label} is not listed"
    assert r["sha256"] == w["sha256"]
    for key, column in (("route", "route"), ("reason", "reason_code"), ("disposition", "disposition"), ("alias", "alias")):
        if key in w:
            assert r[column] == w[key]
    assert bool(r["deleted"]) == bool(w.get("deleted") or w.get("carved"))
    assert bool(r["ext_mismatch"]) == bool(w.get("mismatch"))
    assert bool(r["near_of"]) == bool(w.get("near"))


def test_counts_add_up_and_the_log_holds(con, run):
    total = con.execute("SELECT count(*) FROM record").fetchone()[0]
    assert sum(r[1] for r in con.execute("SELECT reason_code, count(*) FROM record GROUP BY reason_code")) == total
    assert con.execute("SELECT count(*) FROM record WHERE disposition IN ('pending', 'read') OR reason IS NULL").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM record WHERE reason_code = 'known_file'").fetchone()[0] == 40
    assert runlog.verify(run / "run-log.jsonl", db.get(con, "log_seq"), db.get(con, "log_head"))[0]
    assert con.execute("SELECT min(after_ok) FROM image").fetchone()[0] == 1


def test_every_kept_copy_matches_its_hash(run):
    blobs = [p for p in (run / "store").rglob("*") if p.is_file()]
    assert blobs and all(hashlib.sha256(p.read_bytes()).hexdigest() == p.name for p in blobs)


def test_what_was_inside_containers(con):
    def text(path):
        r = con.execute("SELECT e.text FROM record r JOIN extract e ON e.sha256 = r.sha256 WHERE r.path LIKE ?", (path,)).fetchone()
        return r and r[0]
    assert "Alarm code passed to Dana Orrin" in text("%stuff.zip!/inner.zip!/deep/note.txt")
    assert "plate 251-D-4471" in text("%Inbox!/%Your ride receipt")
    assert "how long are alarm logs kept" in text("%History!/Browsing/2025-06-15")
    assert "Meet Dana Orrin at Harwick yard" in text("%letter.docx")
    assert "70.45" in text("%scan.pdf") or "70.45" in con.execute("SELECT text FROM extract WHERE kind = 'ocr' AND text LIKE '%70.45%'").fetchone()[0]
    gone = con.execute("SELECT * FROM record WHERE path LIKE '%msgstore.db!/Recovered from deleted space/undated'").fetchone()
    assert gone["deleted"] == 1 and "Harwick yard gate" in text("%msgstore.db!/Recovered from deleted space/undated")
    assert con.execute("SELECT count(*) FROM record WHERE path LIKE '%scan.pdf!%'").fetchone()[0] == 0      # its page is the picture
    for pattern in ("%Inbox!/%!/party.jpg", "%letter.docx!/word/media/image1.jpeg", "%flyer.pdf!/page 1/picture 1.jpg", "%locked.zip!/secret.txt"):
        assert con.execute("SELECT count(*) FROM record WHERE path LIKE ?", (pattern,)).fetchone()[0] == 1, pattern


def test_chat_times_and_attachment(con):
    us = con.execute("SELECT e.* FROM entry e JOIN record r ON r.record_id = e.record_id WHERE r.path LIKE '%chat-us.txt!%' ORDER BY seq").fetchall()
    assert us[0]["sent_at"] == "2025-06-14T20:15:01Z" and us[0]["sender"] == "Dana Orrin"
    e = con.execute("SELECT r.path FROM entry e JOIN record r ON r.record_id = e.attachment_id").fetchall()
    assert [x[0].rsplit("/", 1)[1] for x in e] == ["IMG-0001.jpg"]


def test_times_place_and_order(con):
    r = con.execute("SELECT * FROM record WHERE path LIKE '%Pictures/party.jpg'").fetchone()
    assert r["taken_at"] == "2025-06-14T22:41:07Z" and "60 minutes ahead" in json.loads(r["times"])["clock"]
    assert round(r["lat"], 3) == 52.259 and round(r["lon"], 3) == -7.11 and r["device"] == "Invented Cam 1"
    v = con.execute("SELECT * FROM record WHERE path LIKE '%clip.mp4'").fetchone()
    assert v["internal_at"] == "2025-06-14T21:15:00Z" and v["priority"] == 5      # its file date is five weeks later
    old = con.execute("SELECT priority FROM record WHERE path LIKE '%old.png'").fetchone()[0]
    assert old == 20
    assert con.execute("SELECT priority FROM record WHERE path LIKE '%Your ride receipt'").fetchone()[0] == 0


def test_every_address_leads_back_to_the_same_bytes(con):
    """Read each file again from its recorded address, with none of the pipeline's own state."""
    from loupe_triage import listing, readers
    reader = readers.reader_for(str(FIXTURE / "disk.raw"), 1).fresh(con)
    rows = con.execute("SELECT * FROM record WHERE kind IN ('file', 'deleted') AND sha256 IS NOT NULL").fetchall()
    assert len(rows) > 60
    for r in rows:
        assert listing.spool(reader.read(dict(r)), r["size"], "/tmp")[2] == r["sha256"], r["path"]
    r = con.execute("SELECT * FROM record WHERE kind = 'carved' AND true_type = 'image/jpeg'").fetchone()
    data = media.open_media(str(FIXTURE / "disk.raw")).read(int(r["fs_address"].split("@")[1]), r["size"])
    assert hashlib.sha256(data).hexdigest() == r["sha256"]


def test_an_e01_of_the_same_disk_gives_the_same_records(tmp_path, con):
    out = run_on(tmp_path, "disk.E01")
    other = db.connect(out / "run.db")
    assert other.execute("SELECT format, verified FROM image").fetchone()[:] == ("ewf", 1)
    q = "SELECT record_id, sha256, disposition, priority, route FROM record ORDER BY record_id"
    assert [tuple(r) for r in other.execute(q)] == [tuple(r) for r in con.execute(q)]


def test_report_opens_alone_and_the_csv_holds_every_record(run, con):
    import csv
    import re
    cli.main(["report", "--out", str(run), "--operator", "test"])
    html = (run / "report/review.html").read_text()
    assert not re.search(r"""(?:src|href)=["']https?://|@import|url\(""", html.split("const D = ")[0])
    with open(run / "report/files.csv", encoding="utf-8-sig", newline="") as f:
        assert len(list(csv.DictReader(f))) == con.execute("SELECT count(*) FROM record").fetchone()[0]


def test_send_selects_without_reading_the_list_again(run, con, tmp_path):
    def send(*how):
        out = tmp_path / str(len(list(tmp_path.iterdir())))
        cli.main(["send", "--out", str(run), "--operator", "test", "--into", str(out), *how])
        body = (out / "loupe-triage-bundle.json").read_bytes()
        assert (out / "loupe-triage-bundle.json.sha256").read_text().split()[0] == hashlib.sha256(body).hexdigest()
        data = json.loads(body)
        for f in data["files"]:
            assert hashlib.sha256((out / f["file"]).read_bytes()).hexdigest() == f["sha256"]
        return {p["path"].rsplit("/", 1)[1]: f for f in data["files"] for p in f["places"]}
    got = send("--name", "party.jpg")
    assert {"party.jpg", "party copy.jpg"} <= set(got) and len(got["party copy.jpg"]["places"]) == 2
    sources = {t["source"] for t in got["party copy.jpg"]["places"][0]["times"]}
    assert {"camera (EXIF)", "file system: content changed"} <= sources
    assert "oddtool.exe" in send("--name", "oddtool.exe")                       # a program is not kept, so it is read again
    chat = send("--folder", "/Users/tom/Phone backup")
    assert "msgstore.db" in chat and any(f["derived"] for f in chat.values())
    assert "clip.mp4" in send("--from", "2025-06-14T22:00", "--to", "2025-06-14T22:30")
    assert "party small.jpg" in send("--like", "/Users/tom/Pictures/party.jpg")
    assert set(send("--device", "Cam 1")) == {"party.jpg", "party copy.jpg"}


def test_a_damaged_bundle_source_stops_the_bundle(run, con, tmp_path):
    copy = tmp_path / "run"
    shutil.copytree(run, copy)
    r = con.execute("SELECT * FROM record WHERE path LIKE '%kept.jpg'").fetchone()
    blob = copy / "store" / r["sha256"][:2] / r["sha256"]
    blob.chmod(0o600)
    blob.write_bytes(b"changed")
    with pytest.raises(SystemExit, match="does not match its hash"):
        cli.main(["send", "--out", str(copy), "--operator", "test", "--name", "kept.jpg", "--into", str(tmp_path / "b")])


def test_an_e01_that_fails_its_stored_hash_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(media.Ewf, "stored_hashes", lambda self: {"md5": "0" * 32})
    with pytest.raises(SystemExit, match="does not match the hash stored in it"):
        run_on(tmp_path, "disk.E01")


def test_the_readers_document_travels_unchanged_and_a_wrong_one_is_refused(run, con, tmp_path):
    sha = con.execute("SELECT sha256 FROM record WHERE path LIKE '%clip.mp4'").fetchone()[0]
    folder = run / "documents"
    folder.mkdir(exist_ok=True)
    frame = b"a picture"
    (run / "keyframes" / sha).mkdir(parents=True, exist_ok=True)
    (run / "keyframes" / sha / "0.jpg").write_bytes(frame)
    scene = {"id": "scenes-1:1", "number": 1, "anchor": {"start_ms": 0, "end_ms": 2000, "frame_ms": 0},
             "thumbnail": {"path": f"keyframes/{sha}/0.jpg", "sha256": hashlib.sha256(frame).hexdigest()}}
    body = json.dumps({"format": "loupe-extracted-document", "version": 1, "source": {"sha256": sha}, "text": "a test card", "reading": {
        "format": "loupe-reading", "version": 1, "layers": [{"id": "scenes-1", "kind": "scenes", "state": "read", "items": [scene],
                                                             "producer": {"made_by": "program", "name": "ffmpeg", "version": "7"}}]}}).encode()
    (folder / f"{sha}.json").write_bytes(body)
    cli.main(["send", "--out", str(run), "--operator", "test", "--name", "clip.mp4", "--into", str(tmp_path / "a")])
    f = json.loads((tmp_path / "a/loupe-triage-bundle.json").read_text())["files"][0]
    assert (tmp_path / "a" / f["document"]["file"]).read_bytes() == body
    assert f["document"]["sha256"] == hashlib.sha256(body).hexdigest()
    assert (tmp_path / "a/keyframes" / sha / "0.jpg").read_bytes() == frame
    cli.main(["report", "--out", str(run), "--operator", "test"])
    assert '"kind":"scenes"' in (run / "report/review.html").read_text()
    (folder / f"{sha}.json").write_bytes(body.replace(sha.encode(), b"0" * 64))
    with pytest.raises(SystemExit, match="made from another file"):
        cli.main(["send", "--out", str(run), "--operator", "test", "--name", "clip.mp4", "--into", str(tmp_path / "b")])
    (folder / f"{sha}.json").unlink()
