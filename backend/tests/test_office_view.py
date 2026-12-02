"""Office documents open in the viewer as a PDF copy made on this server (services/office_view.py).

The original is never touched and the page routes read the copy. On the old code a .docx page request answered
400 "File is not a PDF" and the viewer had nothing to show, so opening a Word file downloaded it. LibreOffice is
replaced by a stand-in script, except in the one test that runs the real one where it is installed."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from services import office_view


@pytest.fixture()
def copies(tmp_path, monkeypatch):
    monkeypatch.setenv("LOUPE_OFFICE_VIEW_DIR", str(tmp_path / "copies"))
    return tmp_path / "copies"


def _stand_in(tmp_path, monkeypatch, *, works=True):
    """A soffice that writes <outdir>/original.pdf (or nothing) and records what it was asked to read."""
    script = tmp_path / "soffice"
    body = 'for a; do last="$a"; prev2="$prev"; prev="$a"; done\n'
    body += 'echo "$last" > "' + str(tmp_path / "asked") + '"\n'
    body += 'out=$(dirname "$last")\n'
    body += ('printf "%%PDF-1.4 stand-in" > "$out/original.pdf"\n' if works else 'exit 1\n')
    script.write_text("#!/bin/sh\n" + body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(office_view, "_soffice", lambda: str(script))
    return tmp_path / "asked"


def _original(tmp_path, name="Statement of facts.docx", data=b"PK\x03\x04 word bytes"):
    path = tmp_path / "evidence" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path, hashlib.sha256(data).hexdigest()


def test_the_copy_is_made_from_a_private_copy_and_the_original_is_untouched(tmp_path, monkeypatch, copies):
    asked = _stand_in(tmp_path, monkeypatch)
    original, sha = _original(tmp_path)
    before = (original.read_bytes(), original.stat().st_mtime_ns, sorted(os.listdir(original.parent)))
    made = office_view.convert(original, sha, original.name)
    assert made == copies / f"{sha}.pdf" and made.read_bytes().startswith(b"%PDF")
    assert (original.read_bytes(), original.stat().st_mtime_ns, sorted(os.listdir(original.parent))) == before
    assert Path(asked.read_text().strip()).name == "original.docx"
    assert Path(asked.read_text().strip()).parent != original.parent
    assert office_view.state(sha)["state"] == "ready"
    assert not [p for p in copies.iterdir() if p.name.startswith(".work-")]


def test_a_failed_copy_is_recorded_in_plain_words_and_not_retried_at_once(tmp_path, monkeypatch, copies):
    _stand_in(tmp_path, monkeypatch, works=False)
    original, sha = _original(tmp_path)
    assert office_view.ensure(original, sha, original.name, background=False)["state"] == "failed"
    now = office_view.state(sha)
    assert now["detail"] == "This file could not be turned into a copy for viewing."
    assert office_view.ensure(original, sha, original.name, background=False)["state"] == "failed"


def test_which_files_are_office_documents():
    for name in ("a.docx", "B.DOCX", "c.doc", "d.odt", "e.rtf", "f.xlsx", "g.xls", "h.ods", "i.pptx", "j.ppt", "k.odp"):
        assert office_view.is_office(name), name
    for name in ("a.pdf", "b.txt", "c.csv", "d.png", "", None):
        assert not office_view.is_office(name), name


def test_page_routes_read_the_copy_of_an_office_file_and_wait_for_it(tmp_path, monkeypatch, copies):
    from routers import evidence as router
    _stand_in(tmp_path, monkeypatch)
    original, sha = _original(tmp_path)
    record = SimpleNamespace(stored_path=str(original), sha256=sha, original_filename=original.name)
    monkeypatch.setattr(router, "_evidence_record_for_id", lambda db, evidence_id: record)
    monkeypatch.setattr(router, "_resolve_stored_path", lambda stored: Path(stored))
    with pytest.raises(HTTPException) as e:  # 400 "File is not a PDF" on the old code
        router._page_image_source(None, "e1")
    assert e.value.status_code == 409 and "still being made" in e.value.detail
    assert router.get_view_copy_state("e1", user={}, db=None)["state"] == "preparing"
    office_view.convert(original, sha, original.name)
    path, key = router._page_image_source(None, "e1")
    assert path == copies / f"{sha}.pdf" and key == sha
    assert router.get_view_copy_state("e1", user={}, db=None) == {"state": "ready", "detail": None}


def test_a_pdf_still_reads_itself_and_other_files_are_still_refused(tmp_path, monkeypatch, copies):
    from routers import evidence as router
    for name, expected in (("s.pdf", "self"), ("n.txt", 400)):
        path, sha = _original(tmp_path, name, b"x" + name.encode())
        record = SimpleNamespace(stored_path=str(path), sha256=sha, original_filename=name)
        monkeypatch.setattr(router, "_evidence_record_for_id", lambda db, evidence_id, r=record: r)
        monkeypatch.setattr(router, "_resolve_stored_path", lambda stored: Path(stored))
        if expected == "self":
            assert router._page_image_source(None, "e")[0] == path
        else:
            with pytest.raises(HTTPException) as e:
                router._page_image_source(None, "e")
            assert e.value.status_code == 400


@pytest.mark.skipif(not (shutil.which("soffice") and os.environ.get("LOUPE_TEST_REAL_SOFFICE")),
                    reason="runs the real LibreOffice only when LOUPE_TEST_REAL_SOFFICE is set")
def test_real_libreoffice_makes_a_pdf_of_a_word_file(tmp_path, copies):
    docx = pytest.importorskip("docx")
    document = docx.Document()
    document.add_paragraph("Synthetic page one.")
    path = tmp_path / "synthetic.docx"
    document.save(path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    made = office_view.convert(path, sha, path.name)
    fitz = pytest.importorskip("fitz")
    with fitz.open(made) as pdf:
        assert pdf.page_count == 1
        assert "Synthetic page one." in pdf[0].get_text()
