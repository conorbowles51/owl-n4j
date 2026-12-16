"""Checks on the key, the scorer and the writers. Run from triage/scenario: python3 -m pytest tests"""
import io
import json
import pathlib
import re
import sqlite3
import subprocess
import sys
import zipfile

import pytest

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import perfect  # noqa: E402
import score  # noqa: E402
from lts import docs, items, marker, phone  # noqa: E402
from lts.clock import et  # noqa: E402

KEY = json.loads((HERE / "answer-key.json").read_text())


@pytest.fixture
def made_set(tmp_path):
    """The committed key with a file list holding one row for each file it names."""
    files, seen = [], set()
    for item in KEY["items"]:
        for p in item["places"]:
            if (p["drive"], p["path"]) not in seen:
                seen.add((p["drive"], p["path"]))
                inside = p["kind"] != "file" or p.get("member")
                files.append({"drive": p["drive"], "path": p["path"], "sha256": f"{len(files):064x}" if inside else p["sha256"], "size": 1, "cls": item["kind"], "known": False,
                              "deleted": "2025-06-29T00:00:00Z" if p["deleted"] and not inside else None})
    files.append({"drive": "laptop", "path": KEY["flagged"][0]["path"], "sha256": "f" * 64, "size": 1, "cls": "trap", "known": False, "deleted": None})
    (tmp_path / "answer-key.json").write_text(json.dumps(KEY))
    (tmp_path / "files.jsonl").write_text("".join(json.dumps(f) + "\n" for f in files))
    return tmp_path


def run_score(folder, *flags):
    subprocess.run([sys.executable, HERE / "perfect.py", "--set", folder, "--out", folder / "run.db", *flags], check=True)
    run = score.Run(folder / "run.db")
    return score.score(run, KEY, score.find_briefs(run))


def test_a_faultless_run_scores_100_percent(made_set):
    s = run_score(made_set)
    assert s["cuts"]["planted_surviving"] == s["cuts"]["planted"] == 47 and s["cuts"]["counts_add_up"] and not s["problems"]
    assert s["flagged"][0]["listed_for_a_person"]
    assert set(s["briefs"]) == {"accurate", "partly_wrong"}
    for b in s["briefs"].values():
        assert b["group_accuracy"] == 1 and b["recall"][50] == 1 and not b["wrong_group"] and not b["decoys_called_relevant"]


def test_a_spoiled_run_is_caught(made_set):
    s = run_score(made_set, "--spoil")
    assert s["cuts"]["lost"] == ["P01"]
    for b in s["briefs"].values():
        assert {w["id"] for w in b["wrong_group"]} == {"P01", "P02"}
        assert b["decoys_in_top_50"][0] == "D01" and b["decoys_called_relevant"] == ["D01"]


def test_the_key_matches_the_item_list():
    assert {i["id"] for i in KEY["items"]} == set(items.PLANTED) | set(items.DECOYS)
    assert all(i["places"] for i in KEY["items"])
    kinds = {i["type"] for i in KEY["items"] if i["kind"] == "planted"}
    assert kinds >= {"photo", "screenshot", "scanned page", "PDF", "Office document", "email", "chat", "voice note", "call recording", "video", "dashcam clip", "browser record",
                     "deleted file", "file in an archive", "file with a false extension"}


def test_no_two_items_share_a_record():
    """Two items in one mailbox, chat day or history day must be told apart by their quoted words."""
    inside = [(i["id"], p) for i in KEY["items"] for p in i["places"] if p["kind"] != "file"]
    for a, p in inside:
        for b, q in inside:
            if a != b and (p["path"], p.get("member"), p["kind"], p.get("day")) == (q["path"], q.get("member"), q["kind"], q.get("day")):
                assert score.squash(p["quote"]) not in score.squash(q["quote"]), f"{a} and {b}"


def test_the_markers_leave_files_readable():
    data = marker.apply("a.docx", docs.docx("T", ["hello"], et("2025-06-01 10:00")))
    assert marker.MARK.encode() in data and zipfile.ZipFile(io.BytesIO(data)).testzip() is None
    assert marker.apply("a.docx", data) == data
    with pytest.raises(ValueError):
        marker.apply("x.db", b"SQLite format 3\0" + bytes(100))


def test_office_files_and_archives_repeat_exactly():
    def make():
        when = et("2025-06-01 10:00")
        return (docs.docx("T", ["x", [["a", "b"]]], when), docs.xlsx({"S": [["a", 1]]}, when), docs.pdf("T", ["x", [["a"]]], when),
                docs.archive([("a.txt", b"hello" * 50, when)], password="pw"))
    assert make() == make()


def test_the_protected_archive_opens_only_with_its_password(tmp_path):
    (tmp_path / "a.zip").write_bytes(docs.archive([("a.txt", b"hello" * 50, et("2025-06-01 10:00"))], password="pw"))
    ok = subprocess.run(["7z", "t", "-ppw", tmp_path / "a.zip"], capture_output=True)
    bad = subprocess.run(["7z", "t", "-pno", tmp_path / "a.zip"], capture_output=True)
    assert ok.returncode == 0 and bad.returncode != 0


def test_a_deleted_text_sits_in_the_recoverable_table():
    when, gone = et("2025-06-11 21:14"), et("2025-06-16 08:30")
    db = sqlite3.connect(":memory:")
    db.deserialize(phone.sms_db([{"number": "+13045550117", "messages": [(when, True, "gone", gone), (when, True, "kept", None)]}]))
    q = "SELECT text FROM message m JOIN {} j ON j.message_id=m.ROWID"
    assert db.execute(q.format("chat_recoverable_message_join")).fetchall() == [("gone",)]
    assert db.execute(q.format("chat_message_join")).fetchall() == [("kept",)]


def test_only_reserved_numbers_and_addresses_are_used():
    text = "".join(p.read_text() for p in [*HERE.glob("lts/*.py"), *HERE.glob("briefs/*")])
    assert all(n[3:].startswith("55501") for n in re.findall(r"\+1(\d{10})", text))
    hosts = re.findall(r"(?:https?://|[\w}]@)([a-z0-9-]+(?:\.[a-z0-9-]+)+)", text)
    assert {h.rsplit(".", 1)[-1] for h in hosts} <= {"example", "net", "us"}, "only .example, and WhatsApp's own id suffixes"
