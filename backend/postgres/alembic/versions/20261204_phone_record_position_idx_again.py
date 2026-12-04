"""Builds the record position index again on the next release (pd-media, 4 Dec 2026).

20261204_phone_record_position_idx ran on the live database while one read had been open for almost nine hours, so
it declined to build, as it is meant to, and printed why. This revision runs the same bounded build again: it keeps
a valid index, drops a half-built one and builds it without blocking reads or writes when no transaction of the
database has been open for more than a minute, and otherwise goes on and prints why. Every answer is the same with or
without the index, only slower without.

Revision ID: 20261204_phone_record_position_idx_again
Revises: 20261204_phone_record_position_idx
Create Date: 2026-12-04
"""
import importlib.util
import os

from alembic import op

revision = "20261204_phone_record_position_idx_again"
down_revision = "20261204_phone_record_position_idx"
branch_labels = None
depends_on = None


def _bounded():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "20261204_phone_record_position_idx.py")
    spec = importlib.util.spec_from_file_location("_phone_record_position_idx", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        _bounded().build(bind)


def downgrade():
    pass  # the index belongs to 20261204_phone_record_position_idx, whose downgrade drops it
