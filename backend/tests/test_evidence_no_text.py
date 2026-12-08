"""The Evidence list's 'No readable text' mark (task walk 8 Dec): a processed file whose stored text holds no
character but spaces and page breaks. Set FINANCIAL_VIEW_CACHE_TEST_DATABASE_URL to a local test PostgreSQL."""
import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from services.evidence_page_text import no_text_ids

URL = os.environ.get('FINANCIAL_VIEW_CACHE_TEST_DATABASE_URL')
pytestmark = pytest.mark.skipif(not URL, reason='Requires an explicit local PostgreSQL test connection')


@pytest.fixture
def db():
    admin = create_engine(URL)
    schema = 'no_text_test_' + uuid.uuid4().hex
    with admin.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(URL, connect_args={'options': f'-csearch_path={schema}'})
    with engine.begin() as c:
        c.execute(text('CREATE TABLE evidence_document_texts (evidence_file_id uuid PRIMARY KEY, content text NOT NULL, '
                       'character_count bigint NOT NULL)'))
        # read by the soft-delete filter on every session query
        c.execute(text('CREATE TABLE cases (id uuid PRIMARY KEY, deleted_at timestamptz)'))
        c.execute(text('CREATE TABLE evidence_files (id uuid PRIMARY KEY, deleted_at timestamptz)'))
    try:
        with Session(engine) as s:
            yield s
    finally:
        engine.dispose()
        with admin.begin() as c:
            c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def test_a_scan_stored_as_page_breaks_has_no_readable_text_and_a_read_page_has(db):
    empty, breaks, read, missing = (uuid.uuid4() for _ in range(4))
    for i, content in ((empty, ''), (breaks, '\n\n'), (read, 'Statement period 1 Jan to 31 Jan')):
        db.execute(text('INSERT INTO evidence_document_texts VALUES (:i, :c, :n)'), dict(i=i, c=content, n=len(content)))
    db.commit()
    # a 3-page scan OCR could not read is stored as two line breaks (live: scan-page-3-broken.pdf)
    assert no_text_ids(db, [empty, breaks, read, missing]) == {str(empty), str(breaks)}
    assert no_text_ids(db, []) == set()
