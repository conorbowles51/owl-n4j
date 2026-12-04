"""A file's carrying messages are found by the record's place in the report, through an index, not by reading every
record of the case (postgres/alembic/versions/20261204_phone_record_position_idx.py, pd-media 4 Dec 2026). On live,
one page of the Media grid read all 1.48 million record summaries of Phone reference 1 (9.1 s of 13.3 s).
Synthetic databases only; needs the PostgreSQL template (LOUPE_TEST_PHONE_PG_TEMPLATE_URL)."""
from __future__ import annotations

import importlib.util
import os

from sqlalchemy import event, text

from tests.phone_pg import fresh_engine, needs_template
from tests.test_phone_mappings import hooks  # noqa: F401 (fixture)
from tests.test_phone_media_traits import CHAT, phone  # noqa: F401 (fixture)

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(HERE, "postgres", "alembic", "versions", "20261204_phone_record_position_idx.py")


def _migration():
    spec = importlib.util.spec_from_file_location("_phone_record_position_idx", PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


M = _migration()


def _state(engine):
    with engine.connect() as c:
        return c.execute(text("SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                              "WHERE c.relname = :i"), {"i": M.INDEX}).scalar()


def _build(engine, **kw):
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        return M.build(c, **kw)


@needs_template
def test_the_grid_finds_a_files_messages_through_the_position_index(phone):  # noqa: F811
    from services.phone import media
    engine, case, ext = phone
    with engine.begin() as c:
        # many more records on the phone, as a real phone has (copies of one record at new places)
        cols = [r[0] for r in c.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'phone_record_summaries' "
            "ORDER BY ordinal_position"))]
        picked = ", ".join("gen_random_uuid()" if k == "record_uid" else "100000 + g" if k == "ordinal" else k
                           for k in cols)
        c.execute(text("INSERT INTO phone_record_summaries (%s) SELECT %s FROM phone_record_summaries, "
                       "generate_series(1, 30000) g WHERE record_uid = (SELECT record_uid FROM "
                       "phone_record_summaries WHERE extraction_id = :e LIMIT 1)" % (", ".join(cols), picked)),
                  {"e": ext})
        c.execute(text("ANALYZE phone_record_summaries"))
    caught = []

    def keep(conn, cur, statement, params, ctx, many):
        if statement.lstrip().startswith("SELECT f.file_uid"):
            caught.append((statement, params))
    event.listen(engine, "before_cursor_execute", keep)
    try:
        with engine.connect() as c:
            items = media.window(c, case, {"phones": [ext]})["items"]
    finally:
        event.remove(engine, "before_cursor_execute", keep)
    assert any(it["file_uid"] == CHAT and it["message_count"] == 1 for it in items)
    statement, params = caught[0]
    with engine.connect() as c:
        cur = c.connection.dbapi_connection.cursor()
        cur.execute("EXPLAIN " + statement, params)
        plan = "\n".join(r[0] for r in cur.fetchall())
    assert M.INDEX in plan
    assert "Seq Scan on phone_record_summaries" not in plan


@needs_template
def test_the_index_is_built_valid_and_kept_on_a_second_run():
    with fresh_engine() as engine:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text(M.DROP))
        assert _state(engine) is None
        assert _build(engine, window=5) == "built"
        assert _state(engine) is True
        assert _build(engine, window=5) == "kept"


@needs_template
def test_a_long_open_read_makes_the_build_skip_and_leaves_no_index():
    import time
    with fresh_engine() as engine:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text(M.DROP))
        held = engine.connect()
        held.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        held.execute(text("SELECT count(*) FROM phone_record_summaries")).scalar()
        try:
            time.sleep(1.5)
            assert _build(engine, window=2, old_seconds=1, poll=0.2) == "skipped"
        finally:
            held.rollback()
            held.close()
        assert _state(engine) is None


@needs_template
def test_the_second_revision_builds_the_index_a_skipped_first_run_left_missing():
    """Live: the first revision skipped (a read open for hours); the next release's revision builds it."""
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    spec = importlib.util.spec_from_file_location("_again", PATH.replace(".py", "_again.py"))
    again = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(again)
    assert again.down_revision == M.revision
    with fresh_engine() as engine:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text(M.DROP))
        assert _state(engine) is None
        with engine.connect() as c:
            with Operations.context(MigrationContext.configure(c)):
                again.upgrade()
            c.commit()
        assert _state(engine) is True


@needs_template
def test_the_plain_revision_builds_the_index_while_an_old_read_is_open():
    """Live, 4 Dec: both bounded revisions declined, a read had been open 17 h. The plain revision waits only for
    writers, so it builds the index while that read stays open; a second run keeps it."""
    import time
    spec = importlib.util.spec_from_file_location("_plain", PATH.replace(".py", "_plain.py"))
    plain = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plain)
    with fresh_engine() as engine:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text(M.DROP))
        held = engine.connect()
        held.execute(text("SELECT count(*) FROM phone_record_summaries")).scalar()   # an open read, as pid 4039342
        try:
            time.sleep(1.5)
            assert _build(engine, window=1, old_seconds=1, poll=0.2) == "skipped"
            with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
                assert plain.build(c, old_seconds=1) == "built"
                assert plain.build(c, old_seconds=1) == "kept"
        finally:
            held.rollback()
            held.close()
        assert _state(engine) is True
