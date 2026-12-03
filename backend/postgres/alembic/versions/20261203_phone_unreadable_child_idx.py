"""First attempt at the unread-part index; does nothing now (lx-phonespeed, 3 Dec 2026).

Its build waited for every open transaction of the database and its clean-up drop had no time limit, so on 3 Dec a
release waited on four reads left running by web processes that had exited. The index is built by
20261203_phone_unreadable_idx_bounded, which bounds every wait. This revision stays so the history is unbroken;
upgrading through it changes nothing.

Revision ID: 20261203_phone_unreadable_child_idx
Revises: 20261202_phone_deleted_type_idx
Create Date: 2026-12-03
"""

revision = "20261203_phone_unreadable_child_idx"
down_revision = "20261202_phone_deleted_type_idx"
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
