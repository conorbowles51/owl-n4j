"""Finds the messages with an unreadable part without reading their other parts (lx-phonespeed, 3 Dec 2026).

The conversation list marks a conversation that holds an unreadable message (services/phone/streams.py,
``UNREADABLE_SQL``): for every event it asks whether a record inside it is a ``ScrambledMessageData``. That lookup
went through ``ix_phone_record_summaries_parent`` and read each child record from the table to check its type and
generation: on the walked case's iPhone (7,106 events) 28,197 pages, 5.0 s of the list's 6.1 s (load 80, 3 Dec). This
partial index holds only those records (7,966 of 3.52 million on 3 Dec), so the check is answered from the index.

Built with CREATE INDEX CONCURRENTLY, which never blocks reads or writes of the table. Safe to run twice: an index that
exists and is valid is kept; one left invalid by an interrupted build is dropped and built again. If the build fails
(or waits more than 5 minutes for transactions already open on the table), the half-built index is dropped and the
release still succeeds and prints why: the list stays correct and only slower.

Revision ID: 20261203_phone_unreadable_child_idx
Revises: 20261202_phone_deleted_type_idx
Create Date: 2026-12-03
"""
import time

from alembic import op
import sqlalchemy as sa

revision = "20261203_phone_unreadable_child_idx"
down_revision = "20261202_phone_deleted_type_idx"
branch_labels = None
depends_on = None

INDEX = "ix_phone_record_summaries_unreadable"
# the condition must stay what services/phone/streams.py writes (UNREADABLE_SQL and the "unreadable" flag), or the
# planner cannot use the index
DDL = ("CREATE INDEX CONCURRENTLY IF NOT EXISTS %s ON phone_record_summaries (parent_record_uid, generation) "
       "WHERE model_type = 'ScrambledMessageData'" % INDEX)


LOCK_WAIT = "300s"


def _state(bind):
    """None when the index is missing, else whether it is valid."""
    return bind.execute(sa.text("SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                                "WHERE c.relname = :i"), {"i": INDEX}).scalar()


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        if _state(bind) is True:
            return
        if _state(bind) is False:
            bind.execute(sa.text("DROP INDEX CONCURRENTLY IF EXISTS %s" % INDEX))
        started = time.monotonic()
        try:
            # the build waits for transactions already running on the table; a session that stays open longer
            # than this ends the build instead of holding the release
            bind.execute(sa.text("SET lock_timeout = '%s'" % LOCK_WAIT))
            bind.execute(sa.text(DDL))
        except sa.exc.DBAPIError as error:
            bind.execute(sa.text("RESET lock_timeout"))
            bind.execute(sa.text("DROP INDEX CONCURRENTLY IF EXISTS %s" % INDEX))
            print("%s not created: %s; the conversation list stays correct, only slower"
                  % (INDEX, str(error).splitlines()[0]))
            return
        bind.execute(sa.text("RESET lock_timeout"))
        size = bind.execute(sa.text("SELECT pg_size_pretty(pg_relation_size(CAST(:i AS regclass)))"),
                            {"i": INDEX}).scalar()
        print("%s created in %.0f s, %s" % (INDEX, time.monotonic() - started, size))


def downgrade():
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS %s" % INDEX)
