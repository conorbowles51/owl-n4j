"""Phone facts kept on disk and built ahead by the sweep (followups m120321330022861): a saved section is served only
for the stamp and code it was built for, the route's builder reads it instead of building again, the sweep's warm
step builds every section of each large phone once per change, and the sweep's process can import the phone view
zone module (it could not: a circular import through the routers). Synthetic data only."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from services.phone import facts, facts_memo, profile

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def memo(tmp_path, monkeypatch):
    monkeypatch.setenv("PHONE_FACTS_MEMO_DIR", str(tmp_path))
    monkeypatch.setitem(facts_memo._last_warm, "at", 0.0)
    return tmp_path


def test_view_zone_imports_without_the_routers_loaded_first():
    code = ("import sys; from services.phone import view_zone; assert 'routers' not in sys.modules; "
            "assert view_zone.active_own_zone(None, 'c') is None; from services.phone import streams; "
            "from services.phone.view_zone import viewer_scope; import routers.phones as p; "
            "assert p.viewer_scope is view_zone.viewer_scope; print('ok')")
    run = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, timeout=600,
                         env=dict(os.environ, PYTHONPATH=str(BACKEND)))
    assert run.returncode == 0 and "ok" in run.stdout, run.stderr[-2000:]


def test_a_saved_section_is_served_only_for_its_stamp_and_code(memo, monkeypatch):
    body = {"tiles": [{"key": "messages", "count": 3}], "day": "2023-03-01"}
    assert facts_memo.save("c1", "e1", "counts", "s1", body)
    assert facts_memo.load("c1", "e1", "counts", "s1") == body
    assert facts_memo.load("c1", "e1", "counts", "s2") is None
    assert facts_memo.load("c1", "e1", "shape", "s1") is None
    monkeypatch.setattr(facts_memo, "CODE", "another release")
    assert facts_memo.load("c1", "e1", "counts", "s1") is None
    assert not [p for p in memo.rglob("*") if p.name.endswith(".tmp")]


def test_an_empty_folder_setting_turns_the_disk_copies_off(monkeypatch):
    monkeypatch.setenv("PHONE_FACTS_MEMO_DIR", "")
    assert not facts_memo.save("c1", "e1", "counts", "s1", {"a": 1})
    assert facts_memo.load("c1", "e1", "counts", "s1") is None


def test_the_route_builder_reads_the_saved_copy_instead_of_building_again(memo, monkeypatch):
    calls = []

    def section(conn, case_id, ext, name):
        calls.append(name)
        return {"built": len(calls)}
    monkeypatch.setattr(facts, "section", section)
    assert facts_memo.build(None, "c1", "e1", "people", stamp="s1") == {"built": 1}
    assert facts_memo.build(None, "c1", "e1", "people", stamp="s1") == {"built": 1}
    assert facts_memo.build(None, "c1", "e1", "people", stamp="s2") == {"built": 2}
    assert calls == ["people", "people"]


def test_the_route_serves_the_saved_copy_in_a_fresh_worker(memo, monkeypatch):
    """The route's memory cache is per worker and empty after a restart; the disk copy answers there."""
    from routers import phones as R
    facts_memo.save("c1", "e1", "counts", "s1|UTC", {"from": "disk"})
    monkeypatch.setattr(R, "_FACTS_CACHE", {})
    monkeypatch.setattr(R, "authorize_case", lambda *a, **k: None)
    monkeypatch.setattr(facts_memo, "stamp", lambda conn, c, e: "s1|UTC")
    monkeypatch.setattr(facts, "section", lambda *a: pytest.fail("built again"))

    class Db:
        def connection(self):
            return None
    assert R.phone_facts("e1", "counts", case_id="c1", db=Db(), user=None) == {"from": "disk"}


# ---- the sweep's warm step on a synthetic phone (needs the scratch template) ----

from tests.phone_pg import fresh_engine, make_case, needs_template  # noqa: E402


@needs_template
def test_warm_builds_each_large_phone_once_per_change(memo, monkeypatch):
    from tests.phone_streams_fixture import at, phone
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, events=[dict(kind="message", instant=at(2023, 3, 1, 9), body="hello",
                                                 direction="incoming", thread=None, app="WhatsApp",
                                                 parties=[("phone:+12025550201", "sender", False, None, None),
                                                          ("phone:+12025550100", "recipient", True, None, None)])])
            c.execute(text("UPDATE phone_extractions SET record_count = 5 WHERE id = :e"), {"e": ext})
        monkeypatch.setenv("PHONE_FACTS_WARM_MIN_RECORDS", "6")
        assert facts_memo.warm(engine, now=1000.0) == {}  # smaller than the threshold
        monkeypatch.setenv("PHONE_FACTS_WARM_MIN_RECORDS", "5")
        monkeypatch.setitem(facts_memo._last_warm, "at", 0.0)
        assert facts_memo.warm(engine, now=1000.0) == {str(ext): list(facts.SECTIONS)}
        with engine.connect() as c:
            stamp = facts_memo.stamp(c, case, ext)
            assert stamp.startswith(profile.change_stamp(c, case, ext) + "|")
            for name in facts.SECTIONS:
                fresh = json.loads(json.dumps(facts.section(c, case, ext, name), default=str))
                assert facts_memo.load(case, ext, name, stamp) == fresh
        assert facts_memo.warm(engine, now=1000.0 + facts_memo.WARM_EVERY_SECONDS - 1) == {}  # too soon
        assert facts_memo.warm(engine, now=1000.0 + facts_memo.WARM_EVERY_SECONDS) == {}  # nothing changed
        with engine.begin() as c:
            c.execute(text("UPDATE phone_interpretation_state SET updated_at = now() + interval '1 minute' "
                           "WHERE extraction_id = :e"), {"e": ext})
        assert facts_memo.warm(engine, now=2000.0) == {str(ext): list(facts.SECTIONS)}
        assert uuid.UUID(str(ext))


def test_the_sweep_starts_one_thread_that_builds_ahead(memo, monkeypatch):
    import threading
    from services.phone import sweep
    seen = threading.Event()
    stop = threading.Event()
    monkeypatch.setitem(sweep._STOP, "event", stop)
    monkeypatch.setitem(facts_memo._worker, "thread", None)
    monkeypatch.setattr(facts_memo, "warm", lambda engine: seen.set())
    try:
        facts_memo.start_worker("engine")
        first = facts_memo._worker["thread"]
        facts_memo.start_worker("engine")
        assert facts_memo._worker["thread"] is first and first.name == "phone-facts-ahead"
        assert seen.wait(30)
    finally:
        stop.set()
        first.join(30)
    assert not first.is_alive()
