"""Finds the messages with an unreadable part without reading their other parts, built only when it can finish
(lx-phonespeed, 3 Dec 2026).

The conversation list marks a conversation that holds an unreadable message (services/phone/streams.py,
``UNREADABLE_SQL``): for every event it asks whether a record inside it is a ``ScrambledMessageData``. That lookup
went through ``ix_phone_record_summaries_parent`` and read each child record from the table to check its type and
generation: on the walked case's iPhone (7,106 events) 28,197 pages, 5.0 s of the list's 6.1 s (load 80, 3 Dec). This
partial index holds only those records (7,966 of 3.52 million on 3 Dec), so the check is answered from the index.

CREATE INDEX CONCURRENTLY never blocks reads or writes of the table, but it waits for every transaction of the
database that was open when it started, whatever table that transaction reads. On 3 Dec the first attempt
(20261203_phone_unreadable_child_idx) met four reads left running for 95 to 128 minutes by web processes that had
exited; the build gave up after 5 minutes and its clean-up drop, which had no limit, held the release with uploads
paused. So here every wait is bounded:

- the build starts only when no other transaction of the database has been open for more than OLD_SECONDS; it looks
  for such a moment for up to WINDOW_SECONDS;
- the build and every drop wait at most LOCK_WAIT for a lock;
- whatever happens, the release goes on and prints what was done. Without the index the list is the same, only slower.
  A half-built index that cannot be dropped in time is named in the printed line, with the command that drops it.

Safe to run twice: a valid index is kept; an invalid one is dropped and built again.

Revision ID: 20261203_phone_unreadable_idx_bounded
Revises: 20261203_phone_unreadable_child_idx
Create Date: 2026-12-03
"""
import time

from alembic import op
import sqlalchemy as sa

revision = "20261203_phone_unreadable_idx_bounded"
down_revision = "20261203_phone_unreadable_child_idx"
branch_labels = None
depends_on = None

INDEX = "ix_phone_record_summaries_unreadable"
# the condition must stay what services/phone/streams.py writes (UNREADABLE_SQL and the "unreadable" flag), or the
# planner cannot use the index
DDL = ("CREATE INDEX CONCURRENTLY IF NOT EXISTS %s ON phone_record_summaries (parent_record_uid, generation) "
       "WHERE model_type = 'ScrambledMessageData'" % INDEX)
DROP = "DROP INDEX CONCURRENTLY IF EXISTS %s" % INDEX
OLD_SECONDS = 60
WINDOW_SECONDS = 300
POLL_SECONDS = 5
LOCK_WAIT = "300s"

OLD_OPEN = sa.text(
    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid() "
    "AND xact_start < now() - make_interval(secs => :s)")


def _state(bind):
    """None when the index is missing, else whether it is valid."""
    return bind.execute(sa.text("SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                                "WHERE c.relname = :i"), {"i": INDEX}).scalar()


def _bounded(bind, sql):
    """Runs ``sql`` waiting at most LOCK_WAIT for a lock; returns None, or the first line of the error."""
    bind.execute(sa.text("SET lock_timeout = '%s'" % LOCK_WAIT))
    try:
        bind.execute(sa.text(sql))
        return None
    except sa.exc.DBAPIError as error:
        return str(error.orig if getattr(error, "orig", None) is not None else error).splitlines()[0]
    finally:
        bind.execute(sa.text("RESET lock_timeout"))


def _drop_invalid(bind, why):
    failed = _bounded(bind, DROP)
    if failed:
        print("%s %s; the half-built index is still there (%s): drop it with %s"
              % (INDEX, why, failed, DROP))
        return False
    return True


def build(bind, window=None, old_seconds=None, poll=None):
    """Builds the index when it can; returns what was done ("kept", "built", "skipped", "failed")."""
    window = WINDOW_SECONDS if window is None else window
    old_seconds = OLD_SECONDS if old_seconds is None else old_seconds
    poll = POLL_SECONDS if poll is None else poll
    state = _state(bind)
    if state is True:
        return "kept"
    if state is False and not _drop_invalid(bind, "not built again"):
        return "failed"
    deadline = time.monotonic() + window
    while True:
        old = bind.execute(OLD_OPEN, {"s": old_seconds}).scalar()
        if not old:
            break
        if time.monotonic() >= deadline:
            print("%s not created: for %d s at least one transaction of the database had been open more than %d s "
                  "(%d at the end); the conversation list stays correct, only slower" % (INDEX, window, old_seconds, old))
            return "skipped"
        time.sleep(poll)
    started = time.monotonic()
    failed = _bounded(bind, DDL)
    if failed:
        if _drop_invalid(bind, "not created"):
            print("%s not created: %s; the conversation list stays correct, only slower" % (INDEX, failed))
        return "failed"
    size = bind.execute(sa.text("SELECT pg_size_pretty(pg_relation_size(CAST(:i AS regclass)))"),
                        {"i": INDEX}).scalar()
    print("%s created in %.0f s, %s" % (INDEX, time.monotonic() - started, size))
    return "built"


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        build(bind)


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        _drop_invalid(bind, "not dropped")
