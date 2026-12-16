"""A tiny folder reader goes through the whole pipeline, so a new kind of collection needs a reader and nothing else."""
from __future__ import annotations

import hashlib
import json
import os

import pytest

from loupe_triage import __main__ as cli, db, readers


class Folder(readers.Reader):
    kind = "folder"

    @classmethod
    def accepts(cls, path):
        return os.path.isdir(path)

    def _files(self):
        return sorted(os.path.relpath(os.path.join(root, f), self.path) for root, _, files in os.walk(self.path) for f in files)

    def fingerprint(self, progress=None):
        lines, size = [], 0
        for rel in self._files():
            data = open(os.path.join(self.path, rel), "rb").read()
            size += len(data)
            lines.append(f"{rel}\t{len(data)}\t{hashlib.sha256(data).hexdigest()}")
        body = "\n".join(lines).encode()
        return {"sha256": hashlib.sha256(body).hexdigest(), "md5": hashlib.md5(body).hexdigest(), "size": size, "format": "folder", "stored": {}}

    def rows(self, work, zone):
        self.volumes.append({"partition": "p0@0", "start": 0, "length": None, "description": "Folder", "fs_type": None, "block_size": None, "error": None})
        for rel in self._files():
            row = {"path": "/" + rel, "size": os.path.getsize(os.path.join(self.path, rel))}
            if rel.startswith("call-"):
                row["entries"] = [{"kind": "call", "sender": "353850000001", "text": "Session 7, line sheet", "sent_at": "2025-06-14T21:00:00Z"}]
                row["times"] = {"linesheet:start": "14/06/2025 22:00"}
            yield row

    def read(self, row):
        with open(os.path.join(self.path, row["path"][1:]), "rb") as f:
            while data := f.read(1 << 20):
                yield data


@pytest.fixture
def folder_reader():
    readers.register(Folder)
    yield
    readers._extra.remove(Folder)


def test_a_folder_reader_runs_through_the_whole_pipeline(tmp_path, folder_reader):
    source = tmp_path / "calls"
    source.mkdir()
    (source / "call-7.txt").write_text("Meet at the old mill at nine, bring the keys")
    (source / "copy.txt").write_text("Meet at the old mill at nine, bring the keys")
    (source / "empty.txt").write_text("")
    brief = tmp_path / "brief.yaml"
    brief.write_text("text: A meeting at the old mill.\nplaces: [old mill]\n")
    out = tmp_path / "run"
    cli.main(["run", "--out", str(out), "--image", str(source), "--brief", str(brief), "--operator", "test", "--workers", "1"])
    con = db.connect(out / "run.db")
    rows = {r["path"]: dict(r) for r in con.execute("SELECT * FROM record")}
    assert rows["/call-7.txt"]["disposition"] == "queued"
    assert rows["/copy.txt"]["duplicate_of"] == rows["/call-7.txt"]["record_id"]
    assert rows["/empty.txt"]["reason_code"] == "empty"
    assert json.loads(rows["/call-7.txt"]["times"]) == {"linesheet:start": "14/06/2025 22:00"}
    assert con.execute("SELECT text FROM entry WHERE record_id = ?", (rows["/call-7.txt"]["record_id"],)).fetchone()[0] == "Session 7, line sheet"
    assert con.execute("SELECT term FROM hit").fetchone()[0] == "old mill"
    cli.main(["send", "--out", str(out), "--name", "call-7", "--into", str(tmp_path / "b"), "--operator", "test"])
    files = json.loads((tmp_path / "b/loupe-triage-bundle.json").read_text())["files"]
    assert [p["path"] for p in files[0]["places"]] == ["/call-7.txt", "/copy.txt"]


def test_a_source_that_changes_during_the_run_stops_it(tmp_path, folder_reader, monkeypatch):
    source = tmp_path / "s"
    source.mkdir()
    (source / "a.txt").write_text("one two three four five six seven")
    brief = tmp_path / "brief.yaml"
    brief.write_text("text: Anything.\n")
    from loupe_triage import pipeline
    real = pipeline.export_records

    def meddle(run):
        real(run)
        (source / "a.txt").write_text("changed")
    monkeypatch.setattr(pipeline, "export_records", meddle)
    with pytest.raises(SystemExit, match="THE EVIDENCE CHANGED"):
        cli.main(["run", "--out", str(tmp_path / "run"), "--image", str(source), "--brief", str(brief), "--operator", "t", "--workers", "1"])
