"""A phone report can be read again by a newer reader, beside the earlier reading (lx-phonecheck, 1 Dec 2026).

Until now a case held one reading per report (``uq_phone_extraction_report``: case and report digest). A reading
the reader stopped short on (two real reports stopped at a character XML forbids) could not be read again without
deleting it. The key becomes case, report digest and reader version (``capture_code_version``): a newer reader makes
a second reading of the same report, the earlier one is retired through the case decision ledger and kept.
An upload of a report already in the case still finds its reading (``runner._reading_row``).
"""
from alembic import op

revision = "20261201_phone_read_again"
down_revision = "20261130_phone_media_auto"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("uq_phone_extraction_report", "phone_extractions", type_="unique")
    op.create_unique_constraint("uq_phone_extraction_reading", "phone_extractions",
                                ["case_id", "report_set_sha256", "capture_code_version"])


def downgrade() -> None:
    # refuses while a report has two readings, which is right: one of them would have to be deleted
    op.drop_constraint("uq_phone_extraction_reading", "phone_extractions", type_="unique")
    op.create_unique_constraint("uq_phone_extraction_report", "phone_extractions", ["case_id", "report_set_sha256"])
