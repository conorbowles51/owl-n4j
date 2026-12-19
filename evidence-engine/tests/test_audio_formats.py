"""A voice note in a format the cloud transcription service refuses is converted first, never sent as it is.

18 Dec, synthetic case 83554f38: three WhatsApp voice notes (.opus) failed with 400 "Unsupported file format opus"."""
import pytest

import app.pipeline.extract_text as module


class Stop(Exception):
    pass


@pytest.fixture
def audio(monkeypatch, tmp_path):
    seen = {"split": [], "sent": []}
    monkeypatch.setattr(module.local_models, "enabled", lambda: False)
    monkeypatch.setattr(module, "_probe_media_duration_seconds", lambda path: 12.0)

    def split(path, folder, seconds):
        seen["split"].append(path)
        raise Stop()

    async def transcribe(path, **kwargs):
        seen["sent"].append(path)
        raise Stop()

    monkeypatch.setattr(module, "_split_audio_segments", split)
    monkeypatch.setattr(module, "transcribe_audio", transcribe)
    return seen


async def run(path):
    try:
        await module._extract_audio(str(path))
    except Stop:
        pass


async def test_an_opus_voice_note_is_converted_before_it_is_sent(audio, tmp_path):
    note = tmp_path / "PTT-20231127-WA0012.opus"
    note.write_bytes(b"OggS" + b"\0" * 100)
    await run(note)
    assert audio["split"] == [str(note)] and str(note) not in audio["sent"]


async def test_a_format_the_service_reads_is_sent_as_it_is(audio, tmp_path):
    note = tmp_path / "memo.m4a"
    note.write_bytes(b"\0" * 100)
    await run(note)
    assert audio["sent"] == [str(note)] and audio["split"] == []
