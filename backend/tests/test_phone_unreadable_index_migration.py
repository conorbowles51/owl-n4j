"""The unread-part index is built only when the build can finish, and no wait in its migration is unbounded
(postgres/alembic/versions/20261203_phone_unreadable_idx_bounded.py, lx-phonespeed 3 Dec 2026). On 3 Dec the first
attempt met four reads left running for 95 to 128 minutes; its build gave up and its clean-up drop, which had no
limit, held the release with uploads paused. Synthetic databases only."""
from __future__ import annotations

import importlib.util
import os
import time

import pytest
from sqlalchemy import text

from tests.phone_pg import fresh_engine, needs_template

pytestmark = needs_template
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSIONS = os.path.join(HERE, "postgres", "alembic", "versions")


def _migration(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(VERSIONS, name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


M = _migration("20261203_phone_unreadable_idx_bounded")


def _state(engine):
    with engine.connect() as c:
        return c.execute(text("SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                              "WHERE c.relname = :i"), {"i": M.INDEX}).scalar()


def _build(engine, **kw):
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        return M.build(c, **kw)


def _drop(engine):
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        c.execute(text(M.DROP))


class _OpenRead:
    """A read transaction left open, as a web process that exited left the old image count."""

    def __init__(self, engine):
        self.conn = engine.connect()
        self.conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        self.conn.execute(text("SELECT count(*) FROM phone_record_summaries")).scalar()

    def close(self):
        self.conn.rollback()
        self.conn.close()


def test_a_long_open_read_makes_the_build_skip_within_its_window_and_leaves_no_index():
    with fresh_engine() as engine:
        _drop(engine)
        held = _OpenRead(engine)
        try:
            time.sleep(1.5)
            t0 = time.monotonic()
            done = _build(engine, window=2, old_seconds=1, poll=0.2)
            took = time.monotonic() - t0
        finally:
            held.close()
        assert done == "skipped"
        assert took < 10
        assert _state(engine) is None


def test_with_nothing_old_open_the_index_is_built_valid_and_kept_on_a_second_run():
    with fresh_engine() as engine:
        _drop(engine)
        assert _build(engine, window=5) == "built"
        assert _state(engine) is True
        assert _build(engine, window=5) == "kept"


def test_an_invalid_index_is_dropped_and_built_again():
    with fresh_engine() as engine:
        _drop(engine)
        with engine.begin() as c:  # what an interrupted CONCURRENTLY build leaves
            c.execute(text("CREATE INDEX %s ON phone_record_summaries (parent_record_uid, generation) "
                           "WHERE model_type = 'ScrambledMessageData'" % M.INDEX))
            c.execute(text("UPDATE pg_index SET indisvalid = false WHERE indexrelid = CAST(:i AS regclass)"),
                      {"i": M.INDEX})
        assert _state(engine) is False
        assert _build(engine, window=5) == "built"
        assert _state(engine) is True


def test_a_build_that_starts_and_then_meets_an_old_read_gives_up_and_drops_its_half_built_index(monkeypatch):
    """The read opens after the check for old transactions and before the build: the build waits for it, gives up
    at the lock limit, and the drop that follows is itself bounded, so the release goes on."""
    monkeypatch.setattr(M, "LOCK_WAIT", "2s")
    with fresh_engine() as engine:
        _drop(engine)
        held = _OpenRead(engine)
        try:
            t0 = time.monotonic()
            done = _build(engine, window=1, old_seconds=3600)  # the open read is too young to be seen
            took = time.monotonic() - t0
        finally:
            held.close()
        assert done == "failed"
        assert took < 20
        assert _state(engine) in (None, False)


def test_the_first_attempt_now_does_nothing():
    first = _migration("20261203_phone_unreadable_child_idx")
    assert first.upgrade() is None and first.downgrade() is None
    assert M.down_revision == first.revision


def test_the_second_revision_replaces_a_half_built_index_with_a_valid_one():
    """Live after the bounded revision: the first attempt's half-built index was left in place, unused."""
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    again = _migration("20261203_phone_unreadable_idx_again")
    assert again.down_revision == M.revision
    with fresh_engine() as engine:
        with engine.begin() as c:
            c.execute(text("UPDATE pg_index SET indisvalid = false WHERE indexrelid = CAST(:i AS regclass)"),
                      {"i": M.INDEX})
        assert _state(engine) is False
        with engine.connect() as c:
            with Operations.context(MigrationContext.configure(c)):
                again.upgrade()
            c.commit()
        assert _state(engine) is True
