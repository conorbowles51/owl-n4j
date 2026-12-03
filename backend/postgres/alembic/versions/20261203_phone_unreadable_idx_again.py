"""Builds the unread-part index again, now that nothing old holds the database open (lx-phonespeed, 3 Dec 2026).

20261203_phone_unreadable_idx_bounded ran on the live database while reads left by exited web processes had been
open for hours, so it declined to build and left the half-built index of the first attempt in place, unused. This
revision runs the same bounded build again: it drops a half-built index, builds the index without blocking reads or
writes when no transaction of the database has been open for more than a minute, and otherwise goes on and prints
why. The conversation list is the same with or without it, only slower without.

Revision ID: 20261203_phone_unreadable_idx_again
Revises: 20261203_phone_unreadable_idx_bounded
Create Date: 2026-12-03
"""
import importlib.util
import os

from alembic import op

revision = "20261203_phone_unreadable_idx_again"
down_revision = "20261203_phone_unreadable_idx_bounded"
branch_labels = None
depends_on = None


def _bounded():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "20261203_phone_unreadable_idx_bounded.py")
    spec = importlib.util.spec_from_file_location("_phone_unreadable_idx_bounded", path)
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
    pass  # the index belongs to 20261203_phone_unreadable_idx_bounded, whose downgrade drops it
