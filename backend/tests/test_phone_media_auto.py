"""lx-mediaauto: every voice note and video transcribed by itself, in the background, oldest case first after the
synthetic cases and the newest real case; resumable; never while a release holds; one model load for many voice
notes; a file with no sound track is counted apart, not as a failure.

Synthetic files only. The model child is replaced by a stand-in, except in the last test, which runs the real Whisper
child on two invented voice notes when ``LOUPE_WHISPER_MODEL_PATH`` names a model and ffmpeg has the flite voice.
Needs the PostgreSQL phone template.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import text

from tests.phone_pg import needs_template
from tests.test_phone_derive_batch import _files
from tests.test_phone_media import world  # noqa: F401 (fixture)
from tests.test_phone_mappings import hooks  # noqa: F401 (fixture)

pytestmark = needs_template


def _rows(engine, case):
    with engine.connect() as c:
        return c.execute(text("SELECT file_uid::text AS f, state, batch_id, created_at FROM phone_derived_texts WHERE "
                              "case_id = :c AND kind = 'transcript' ORDER BY created_at"), {"c": case}).fetchall()


def test_every_readable_voice_note_and_video_is_queued_once_voice_notes_first(world):
    from services.phone import derive, media_auto
    engine, case, _other, ext = world
    video, a, b, missing, empty, image, failed = _files(engine, ext, [
        ("Video", "match"), ("Audio", "match"), ("Audio", "no_hash"), ("Audio", "missing"),
        ("Audio", "empty_placeholder"), ("Image", "match"), ("Audio", "match")])
    with engine.begin() as c:
        derive.request(c, case, failed, "transcript")
        c.execute(text("UPDATE phone_derived_texts SET state = 'failed' WHERE file_uid = :f"), {"f": failed})
    with engine.begin() as c:
        assert media_auto.enqueue_case(c, str(case), limit=2) == 2
    with engine.begin() as c:
        assert media_auto.enqueue_case(c, str(case)) == 1
        assert media_auto.enqueue_case(c, str(case)) == 0  # queued once
    rows = [r for r in _rows(engine, case) if r.f != failed]
    assert [r.f for r in rows] == [a, b, video]  # voice notes before videos, in the report's order
    assert len({r.batch_id for r in rows}) == 1
    with engine.connect() as c:
        batch = c.execute(text("SELECT total, scope, scope_words FROM phone_derive_batches WHERE id = :b"),
                          {"b": rows[0].batch_id}).one()
        p = media_auto.transcription_progress(c, case)
    assert batch.total == 3 and batch.scope == {"automatic": True} and "by itself" in batch.scope_words
    # a file already read and failed is not queued again by the automatic pass; a person can still ask
    assert (p["files"], p["waiting"], p["failed"], p["done"]) == (4, 3, 1, 0)


def test_a_person_cancelling_the_automatic_batch_stops_it_for_that_case(world):
    from services.phone import derive_batch, media_auto
    engine, case, _other, ext = world
    _files(engine, ext, [("Audio", "match"), ("Audio", "match")])
    with engine.begin() as c:
        media_auto.enqueue_case(c, str(case), limit=1)
        [b] = derive_batch.status(c, case)
        derive_batch.cancel(c, case, b["id"])
    with engine.begin() as c:
        assert media_auto.enqueue_case(c, str(case)) == 0
        assert media_auto.transcription_progress(c, case)["stopped_by_person"]


def test_cases_are_read_synthetic_first_then_the_newest_real_case_then_oldest_first(world):
    from services.phone import media_auto
    engine, case, other, ext = world
    with engine.begin() as c:
        c.execute(text("UPDATE cases SET title = 'Older real case', created_at = now() - interval '9 days' WHERE id = "
                       ":c"), {"c": case})
        order = media_auto.case_order(c)
    assert order[0] == str(case)  # the only case with a phone here is also the newest real one
    with engine.begin() as c:
        c.execute(text("UPDATE cases SET title = 'Phone reference 9 (restricted)' WHERE id = :c"), {"c": case})
        assert media_auto.case_order(c) == [str(case)]  # still read, never as "the newest real case"
        c.execute(text("UPDATE cases SET title = 'Demo (synthetic)' WHERE id = :c"), {"c": case})
        assert media_auto.is_check_case("Demo (synthetic)") and media_auto.case_order(c) == [str(case)]


def test_nothing_is_queued_while_a_release_holds_or_with_the_switch_off(world, monkeypatch):
    from services.phone import media_auto
    engine, case, _other, ext = world
    _files(engine, ext, [("Audio", "match")])
    monkeypatch.setattr(media_auto, "held", lambda: True)
    assert media_auto.enqueue_step(engine, force=True) == 0
    monkeypatch.setattr(media_auto, "held", lambda: False)
    monkeypatch.setenv(media_auto.SWITCH, "0")
    assert media_auto.enqueue_step(engine, force=True) == 0
    monkeypatch.setenv(media_auto.SWITCH, "1")
    assert media_auto.enqueue_step(engine, force=True) >= 1
    assert media_auto.enqueue_step(engine) == 0  # at most once a minute


def _stub_reading(monkeypatch, answers):
    """fetch writes a stand-in file; the model child answers from ``answers`` (a list per call)."""
    from services.phone import derive
    calls = []

    def fetch(conn, case_id, file_uid, kind, folder):
        p = Path(folder) / "file.opus"
        p.write_bytes(b"synthetic")
        return p, {"input_sha256": "0" * 64, "sniffed_container": "ogg"}

    def many(paths, timeout=None):
        calls.append(list(paths))
        got = answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got(paths)
    monkeypatch.setattr(derive, "fetch", fetch)
    monkeypatch.setattr(derive, "_transcribe_many", many)
    monkeypatch.setattr(derive, "_duration", lambda p: 5.0)
    return calls


def _result(words):
    return {"text": words, "segments": [], "language": "en", "model": "Whisper", "version": "base 20250625",
            "model_id": "whisper-base", "weights_sha256": "0" * 64, "provider": "local", "parameters": {}}


def test_automatic_voice_notes_share_one_model_child_and_each_failure_names_its_file(world, monkeypatch):
    from services.phone import derive, media_auto
    engine, case, _other, ext = world
    uids = _files(engine, ext, [("Audio", "match")] * 3)
    with engine.begin() as c:
        media_auto.enqueue_case(c, str(case))
    calls = _stub_reading(monkeypatch, [
        lambda ps: [_result("SYNTHETIC ONE"), derive.DeriveError(derive.COULD_NOT), derive.NoSoundTrack(derive.NO_SOUND)]])
    derive.run_pending(engine)
    assert len(calls) == 1 and len(calls[0]) == 3  # one child, one model load, three files
    with engine.connect() as c:
        got = {r.file_uid: r for r in c.execute(text(
            "SELECT file_uid::text, state, text, error, parameters FROM phone_derived_texts WHERE case_id = :c"),
            {"c": case})}
        p = media_auto.transcription_progress(c, case)
    states = sorted((r.state, r.error or r.text) for r in got.values())
    assert states == sorted([("done", "SYNTHETIC ONE"), ("failed", derive.COULD_NOT), ("failed", derive.NO_SOUND)])
    assert (p["done"], p["no_sound_track"], p["failed"], p["left"]) == (1, 1, 1, 0) and set(got) == set(uids)


def test_a_shared_draw_that_stops_is_drawn_again_one_file_at_a_time(world, monkeypatch):
    from services.phone import derive, media_auto
    engine, case, _other, ext = world
    _files(engine, ext, [("Audio", "match")] * 2)
    with engine.begin() as c:
        media_auto.enqueue_case(c, str(case))
    calls = _stub_reading(monkeypatch, [subprocess.TimeoutExpired("whisper", 1)])
    derive.run_pending(engine)
    with engine.connect() as c:
        rows = c.execute(text("SELECT state, solo, attempts FROM phone_derived_texts WHERE case_id = :c"),
                         {"c": case}).fetchall()
    assert [tuple(r) for r in rows] == [("queued", True, 0)] * 2
    monkeypatch.setattr(derive, "read_file", lambda *a: dict(_result("ALONE"), input_sha256="0" * 64))
    derive.run_pending(engine, limit=2)
    assert len(calls) == 1  # each drawn alone (read_file), never in a shared draw again
    with engine.connect() as c:
        assert {r[0] for r in c.execute(text("SELECT state FROM phone_derived_texts WHERE case_id = :c"),
                                        {"c": case})} == {"done"}


def test_a_file_with_no_sound_track_is_refused_before_the_model_runs(monkeypatch, tmp_path):
    from services.phone import derive
    model = tmp_path / "base.pt"
    model.write_bytes(b"synthetic")
    monkeypatch.setenv("LOUPE_WHISPER_MODEL_PATH", str(model))
    monkeypatch.setattr(derive, "_streams", lambda p: ["video"])
    ran = []
    monkeypatch.setattr(derive.subprocess, "run", lambda *a, **k: ran.append(a))
    [got] = derive._transcribe_many([tmp_path / "v.mp4"])
    assert isinstance(got, derive.NoSoundTrack) and not ran


def _flite_note(path, words):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                        "flite=text='%s':voice=slt" % words, "-c:a", "libopus", "-b:a", "24k", str(path)],
                       capture_output=True)
    return r.returncode == 0 and path.exists()


@pytest.mark.skipif(not (os.environ.get("LOUPE_WHISPER_MODEL_PATH") and shutil.which("ffmpeg")),
                    reason="needs LOUPE_WHISPER_MODEL_PATH (a Whisper model on disk) and ffmpeg")
def test_the_real_child_reads_two_voice_notes_with_one_model_load(tmp_path):
    from services.phone import derive
    a, b = tmp_path / "a.opus", tmp_path / "b.opus"
    if not (_flite_note(a, "Call me when you get this") and _flite_note(b, "The car is parked behind the church")):
        pytest.skip("ffmpeg has no flite voice")
    got = derive._transcribe_many([a, b])
    assert all(isinstance(g, dict) for g in got), got
    assert "call me" in got[0]["text"].lower() and "church" in got[1]["text"].lower()
    assert got[0]["parameters"]["files_in_this_run"] == 2


def test_the_phone_media_module_is_handed_out_only_once_it_has_loaded(monkeypatch):
    """Two requests at once (30 Nov, a conversation window beside a translation list) were handed the phone media
    module while it was still loading, without PROVIDER_WORDS, and the window failed with a server error."""
    import importlib.util
    import sys
    import threading
    from services.phone import derive
    monkeypatch.setattr(derive, "_PHONE_MEDIA_LOADED", {})
    monkeypatch.delitem(sys.modules, "loupe_phone_media", raising=False)
    real, seen = importlib.util.spec_from_file_location, []

    def spec_from(name, path):
        spec = real(name, path)
        load = spec.loader.exec_module

        def exec_module(m):  # a second request arrives while the module loads
            other = threading.Thread(target=lambda: seen.append(hasattr(derive.phone_media(), "PROVIDER_WORDS")))
            other.start()
            other.join(0.5)
            load(m)
            spec.loader.exec_module = load
        spec.loader.exec_module = exec_module
        return spec
    monkeypatch.setattr(importlib.util, "spec_from_file_location", spec_from)
    assert hasattr(derive.phone_media(), "PROVIDER_WORDS")
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.daemon is False and t.name.startswith("Thread-"):
            t.join(5)
    assert seen == [True]
