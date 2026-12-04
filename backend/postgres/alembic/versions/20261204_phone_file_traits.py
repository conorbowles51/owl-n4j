"""What each phone file's own data says about it, for the Media page (pd-media).

``phone_file_traits`` holds one row per phone file: where on the phone it was kept (``source``: camera,
screenshot, web, system or other, read from the file's path on the device), the file's creation time on the phone,
the capture time and position its own metadata (EXIF) states, and the device path. Reading these from the report's
stored body on every page took 2.6 s and a 400 MB sort for one page of the largest live phone (3 Dec 2026), so they
are kept here. ``services.phone.media_traits.ensure`` fills a phone's rows the first time its media are read and
whenever the phone has files without a row; the report's body stays the source and is never changed.

New table only; no existing row changes. Rows go with their file (ON DELETE CASCADE).
"""
from alembic import op

revision = "20261204_phone_file_traits"
down_revision = "20261203_phone_view_zone"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
CREATE TABLE IF NOT EXISTS phone_file_traits (
  file_uid       uuid PRIMARY KEY REFERENCES phone_files(file_uid) ON DELETE CASCADE,
  extraction_id  uuid NOT NULL REFERENCES phone_extractions(id) ON DELETE CASCADE,
  source         varchar(16) NOT NULL CHECK (source IN ('camera', 'screenshot', 'web', 'system', 'other')),
  device_path    text,
  made_at        timestamptz,
  taken_text     text,
  latitude       double precision,
  longitude      double precision
);
CREATE INDEX IF NOT EXISTS ix_phone_file_traits_extraction ON phone_file_traits (extraction_id);
""")


def downgrade():
    op.execute("DROP TABLE IF EXISTS phone_file_traits")
