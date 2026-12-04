"""Builds the record position index even while an old read is open (followups, 4 Dec 2026).

20261204_phone_record_position_idx and its second revision both declined on live: a phone timeline read (pid 4039342
and its two workers) had been open for more than 17 hours, and CREATE INDEX CONCURRENTLY waits for every transaction
open when it starts. Without the index each Media page on Phone reference 1's largest phone reads all 1.48 million
record summaries (9.1 s of a 13.3 s page).

A plain CREATE INDEX does not wait for reads; it waits only for writers of phone_record_summaries and holds their
writes while it builds. A release has paused the work that writes them, so this revision builds it that way when an
old transaction would stop the concurrent build, with LOCK_WAIT for the lock and BUILD_LIMIT for the build, as
20261204_phone_no_time_idx_again did (built live in 6 s). A valid index is kept; when no transaction is old the
bounded concurrent build of the first revision runs as before. Whatever happens, the release goes on and prints what
was done.

Revision ID: 20261204_phone_record_position_idx_plain
Revises: 20261204_phone_no_time_idx_again
Create Date: 2026-12-04
"""
import importlib.util
import os
import time

import sqlalchemy as sa
from alembic import op

revision = "20261204_phone_record_position_idx_plain"
down_revision = "20261204_phone_no_time_idx_again"
branch_labels = None
depends_on = None

LOCK_WAIT = "30s"
BUILD_LIMIT = "900s"


def _first():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "20261204_phone_record_position_idx.py")
    spec = importlib.util.spec_from_file_location("_phone_record_position_idx_first", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build(bind, old_seconds=None) -> str:
    first = _first()
    state = first._state(bind)
    if state is True:
        print("%s kept" % first.INDEX)
        return "kept"
    if state is False and not first._drop_invalid(bind, "not built again"):
        return "failed"
    old_seconds = first.OLD_SECONDS if old_seconds is None else old_seconds
    if not bind.execute(first.OLD_OPEN, {"s": old_seconds}).scalar():
        return first.build(bind, old_seconds=old_seconds)
    started = time.monotonic()
    bind.execute(sa.text("SET lock_timeout = '%s'" % LOCK_WAIT))
    bind.execute(sa.text("SET statement_timeout = '%s'" % BUILD_LIMIT))
    try:
        bind.execute(sa.text(first.DDL.replace(" CONCURRENTLY", "")))
    except sa.exc.DBAPIError as error:
        why = str(error.orig if getattr(error, "orig", None) is not None else error).splitlines()[0]
        print("%s not created: %s; %s" % (first.INDEX, why, first.WITHOUT))
        return "failed"
    finally:
        bind.execute(sa.text("RESET lock_timeout"))
        bind.execute(sa.text("RESET statement_timeout"))
    size = bind.execute(sa.text("SELECT pg_size_pretty(pg_relation_size(CAST(:i AS regclass)))"),
                        {"i": first.INDEX}).scalar()
    print("%s created in %.0f s without CONCURRENTLY (an old read was open), %s" % (
        first.INDEX, time.monotonic() - started, size))
    return "built"


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        build(bind)


def downgrade():
    pass  # the index belongs to 20261204_phone_record_position_idx, whose downgrade drops it
