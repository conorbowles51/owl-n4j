"""Client reports: the case work a person chose for a client, in their order (cf-casereport).

Revision ID: 20261213_client_reports
Revises: 20261208_user_api_tokens
"""
from alembic import op

revision = "20261213_client_reports"
down_revision = "20261208_user_api_tokens"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE client_reports (
          id                 uuid PRIMARY KEY,
          case_id            uuid NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
          title              text NOT NULL,
          client_name        text NOT NULL DEFAULT '',
          privilege_marking  varchar(32) NOT NULL DEFAULT 'unmarked'
                               CONSTRAINT ck_client_reports_marking CHECK (privilege_marking IN
                               ('unmarked', 'confidential', 'privileged_confidential')),
          sections           jsonb NOT NULL DEFAULT '[]'::jsonb,
          version            integer NOT NULL DEFAULT 1,
          created_by_user_id uuid REFERENCES users(id) ON DELETE SET NULL,
          created_by_name    varchar(300) NOT NULL DEFAULT '',
          updated_by_name    varchar(300) NOT NULL DEFAULT '',
          created_at         timestamptz NOT NULL DEFAULT now(),
          updated_at         timestamptz NOT NULL DEFAULT now(),
          deleted_at         timestamptz
        );
        CREATE INDEX ix_client_reports_case ON client_reports (case_id, updated_at);
    """)


def downgrade():
    op.execute("DROP TABLE client_reports")
