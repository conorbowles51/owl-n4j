"""Finds a phone record by its place in the report, so a file's carrying messages are found without reading every
record of the case (pd-media, 4 Dec 2026).

``pv_attachment_link`` joins each file reference to the record that makes it by the record's place in the report
(phone, document, ordinal). No index covered that place: ``ix_phone_record_summaries_list_report`` puts the record's
type between the phone and the place. So every page of the Media grid, which orders files by the time of the first
message that carried them, read all of the case's record summaries: on Phone reference 1's largest phone (17,014
pictures, video and audio; 1,282 references) 1.48 million rows and 173,622 pages from disk, 9.1 s of a 13.3 s page
(load 30 to 50, 4 Dec). This index holds that place, so each reference is one index lookup. The thread attachment
counts, a file's messages and the conversation filters read the same view.

The build follows 20261203_phone_unreadable_idx_bounded: CREATE INDEX CONCURRENTLY never blocks reads or writes, but
it waits for every transaction of the database open when it starts, so

- it starts only when no other transaction has been open for more than OLD_SECONDS, looking for up to WINDOW_SECONDS;
- the build and every drop wait at most LOCK_WAIT for a lock;
- whatever happens, the release goes on and prints what was done. Without the index every answer is the same, only
  slower. A half-built index that cannot be dropped in time is named, with the command that drops it.

Safe to run twice: a valid index is kept; an invalid one is dropped and built again.

Revision ID: 20261204_phone_record_position_idx
Revises: 20261203_translation_fixes
Create Date: 2026-12-04
"""
import time

from alembic import op
import sqlalchemy as sa

revision = "20261204_phone_record_position_idx"
down_revision = "20261203_translation_fixes"
branch_labels = None
depends_on = None

INDEX = "ix_phone_record_summaries_position"
# the columns pv_attachment_link joins on, then the reading, which the view's join to phone_interpretation_state picks
DDL = ("CREATE INDEX CONCURRENTLY IF NOT EXISTS %s ON phone_record_summaries "
       "(extraction_id, document_index, ordinal, generation)" % INDEX)
DROP = "DROP INDEX CONCURRENTLY IF EXISTS %s" % INDEX
OLD_SECONDS = 60
WINDOW_SECONDS = 300
POLL_SECONDS = 5
LOCK_WAIT = "300s"
WITHOUT = "the Media grid and the attachment lists stay correct, only slower"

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
        print("%s %s; the half-built index is still there (%s): drop it with %s" % (INDEX, why, failed, DROP))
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
                  "(%d at the end); %s" % (INDEX, window, old_seconds, old, WITHOUT))
            return "skipped"
        time.sleep(poll)
    started = time.monotonic()
    failed = _bounded(bind, DDL)
    if failed:
        if _drop_invalid(bind, "not created"):
            print("%s not created: %s; %s" % (INDEX, failed, WITHOUT))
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
