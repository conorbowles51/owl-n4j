"""Deleted records of a phone counted by type without reading the records (lx-phonecheck, 2 Dec 2026).

The check against Cellebrite Reader (services/phone/cellebrite_check.py) shows, per record type, how many records
are deleted, as Reader does. Counting them read every record of the phone: 14.5 s on a phone of 694,406 records,
against 0.3 s for the count by type alone (``ix_phone_records_type``). This partial index holds only deleted records
(71,254 of 3.39 million on 2 Dec 2026), so the count is read from the index.
"""
from alembic import op

revision = "20261202_phone_deleted_type_idx"
down_revision = "20261201_translation_views"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_phone_records_deleted_type", "phone_records", ["extraction_id", "model_type"],
                    postgresql_where="deleted_state = 'Deleted'")


def downgrade() -> None:
    op.drop_index("ix_phone_records_deleted_type", table_name="phone_records")
