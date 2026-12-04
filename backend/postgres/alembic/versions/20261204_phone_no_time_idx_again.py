"""Builds the index of a phone's records with no time even while an old read is open (followups, 4 Dec 2026).

20261204_phone_no_time_idx ran in the release of 12:28 on 4 Dec and declined: a phone timeline read had been open
for 12 h 59 min (pid 4039342 and its two workers), and CREATE INDEX CONCURRENTLY waits for every transaction open
when it starts. Without the index Day by day is right but slower on the largest phone (17.5 s against 10.9 s).

A plain CREATE INDEX does not wait for reads; it waits only for writers of phone_record_summaries and holds their
writes while it builds. A release has paused the work that writes them, so this revision builds it that way when an
old transaction would stop the concurrent build, with LOCK_WAIT for the lock and BUILD_LIMIT for the build. A valid
index is kept; when no transaction is old the concurrent build of 20261204_phone_no_time_idx runs as before. Whatever
happens, the release goes on and prints what was done.

Revision ID: 20261204_phone_no_time_idx_again
Revises: 20261204_phone_no_time_idx
Create Date: 2026-12-04
"""
import importlib.util
import os
import time

import sqlalchemy as sa
from alembic import op

revision = "20261204_phone_no_time_idx_again"
down_revision = "20261204_phone_no_time_idx"
branch_labels = None
depends_on = None

LOCK_WAIT = "30s"
BUILD_LIMIT = "600s"


def _first():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "20261204_phone_no_time_idx.py")
    spec = importlib.util.spec_from_file_location("_phone_no_time_idx_first", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build(bind, old_seconds=None) -> str:
    first = _first()
    b = first._bounded()
    state = b._state(bind)
    if state is True:
        print("%s kept" % first.INDEX)
        return "kept"
    if state is False and not b._drop_invalid(bind, "not built again"):
        return "failed"
    old_seconds = b.OLD_SECONDS if old_seconds is None else old_seconds
    if not bind.execute(b.OLD_OPEN, {"s": old_seconds}).scalar():
        return b.build(bind, old_seconds=old_seconds)
    started = time.monotonic()
    bind.execute(sa.text("SET lock_timeout = '%s'" % LOCK_WAIT))
    bind.execute(sa.text("SET statement_timeout = '%s'" % BUILD_LIMIT))
    try:
        bind.execute(sa.text(first.DDL.replace(" CONCURRENTLY", "")))
    except sa.exc.DBAPIError as error:
        why = str(error.orig if getattr(error, "orig", None) is not None else error).splitlines()[0]
        print("%s not created: %s; %s" % (first.INDEX, why, b.WITHOUT))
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
    pass  # the index belongs to 20261204_phone_no_time_idx, whose downgrade drops it
