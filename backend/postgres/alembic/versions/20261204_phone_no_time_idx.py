"""Finds a phone's records with no time recorded at once, so Day by day can count and list them (followups, 4 Dec
2026).

Day by day counts and lists a phone's top-level records that have no time (``chronology._timeless``): before, it
left them out, so it said 'Web and searches 19' where the phone page said 22. No index held them: on the largest
phone (338,715 top-level records, 9,821 of them pages and searches with no time) finding them read every record
summary of the case from disk, 7 to 8 s of the 17.5 s count (load 16 to 20, 4 Dec). This partial index holds only
the records with no time, about 132,000 of 2.36 million on live.

The build is 20261204_phone_record_position_idx's bounded build with this index: it never blocks reads or writes,
starts only when no transaction has been open over a minute, and the release goes on whatever happens. Without the
index every answer is the same, only slower.

Revision ID: 20261204_phone_no_time_idx
Revises: 20261204_phone_record_position_idx_again
Create Date: 2026-12-04
"""
import importlib.util
import os

from alembic import op

revision = "20261204_phone_no_time_idx"
down_revision = "20261204_phone_record_position_idx_again"
branch_labels = None
depends_on = None

INDEX = "ix_phone_record_summaries_no_time"
DDL = ("CREATE INDEX CONCURRENTLY IF NOT EXISTS %s ON phone_record_summaries (extraction_id, generation) "
       "WHERE is_top_level AND NOT has_time" % INDEX)


def _bounded():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "20261204_phone_record_position_idx.py")
    spec = importlib.util.spec_from_file_location("_phone_no_time_idx_build", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.INDEX, module.DDL = INDEX, DDL
    module.DROP = "DROP INDEX CONCURRENTLY IF EXISTS %s" % INDEX
    module.WITHOUT = "Day by day stays correct, only slower"
    return module


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        _bounded().build(bind)


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        _bounded()._drop_invalid(bind, "not dropped")
