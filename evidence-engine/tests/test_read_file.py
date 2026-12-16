"""app/read_file.py: the reader outside the job pipeline gives what an upload gives."""
import json

import pytest

from app import read_file
from app.pipeline.extract_text import extract_text


async def test_the_same_text_as_an_upload_and_back_again(tmp_path):
    source = tmp_path / "Notes.txt"
    source.write_text("The grey van left at 12:40.\nNobody was in it.\n")
    before = read_file.sha256_of(source)
    found = await read_file.read(source)
    direct = await extract_text(str(source), "Notes.txt")
    assert (found["state"], found["reason"]) == ("read", None)
    assert (found["text"], found["metadata"], found["tables"]) == (direct.text, direct.metadata, direct.tables)
    back = read_file.load(json.loads(json.dumps(found)), source)
    assert back == direct
    assert read_file.sha256_of(source) == before == found["source"]["sha256"]


async def test_a_file_it_cannot_read_stays_in_the_list_with_the_reason(tmp_path, capsys):
    source = tmp_path / "thing.qqq"
    source.write_bytes(b"\x00\x01\x02")
    out = tmp_path / "out" / "thing.json"
    await read_file._run([{"path": str(source), "out": str(out)}])
    found = json.loads(out.read_text())
    assert found["state"] == "refused" and "Unsupported file type" in found["reason"]
    assert json.loads(capsys.readouterr().out)["state"] == "refused"
    with pytest.raises(ValueError, match="Unsupported file type"):
        read_file.load(found)


async def test_a_reading_of_another_file_is_refused(tmp_path):
    one, two = tmp_path / "a.txt", tmp_path / "b.txt"
    one.write_text("one")
    two.write_text("two")
    with pytest.raises(ValueError, match="different file"):
        read_file.load(await read_file.read(one), two)


async def test_a_model_server_that_does_not_answer_is_not_the_files_fault(tmp_path, monkeypatch):
    source = tmp_path / "a.txt"
    source.write_text("one")

    async def down(*_a, **_k):
        raise read_file.local_models.LocalModelUnavailable("The model server on this machine could not be reached")

    monkeypatch.setattr(read_file, "extract_text", down)
    with pytest.raises(ConnectionError):
        await read_file.read(source)


async def test_the_layered_reading_travels_at_the_top_and_goes_back(tmp_path, monkeypatch):
    source = tmp_path / "a.txt"
    source.write_text("one")
    layers = {"format": "loupe-reading", "version": 1, "layers": []}

    async def layered(*_a, **_k):
        return read_file.ExtractedDocument(text="one", metadata={"file_type": "text", "reading": layers})

    monkeypatch.setattr(read_file, "extract_text", layered)
    found = await read_file.read(source)
    assert found["reading"] == layers and "reading" not in found["metadata"]
    assert read_file.load(found, source).metadata == {"file_type": "text", "reading": layers}
