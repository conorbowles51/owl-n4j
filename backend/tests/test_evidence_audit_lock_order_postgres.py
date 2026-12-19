"""Opt-in real PostgreSQL: writers of evidence files take the case audit lock before the file's row.

19 Dec: Process pressed about 10 s after an upload answered 500 'deadlock detected'. Sending files for processing
takes the case audit lock and then locks the files' rows; the statement check of a new PDF held the file's row while
it read the file and then wrote its mark, whose audit trigger waited for the same lock. A stand-in trigger here takes
the real trigger's lock (20260910_audit_state_changes) so the two orders meet as they do on the site.
"""

import os
import time
from threading import Event, Thread
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from postgres.base import Base
from postgres.models.evidence import EvidenceFile, EvidenceFolder, IngestionLog
from services.financial import auto_read, statement_detection
from services.financial.audit_chain import lock_case_audit_chain

pytestmark = pytest.mark.skipif(os.getenv("LOUPE_TEST_LOCAL_POSTGRES") != "1",
                                reason="Requires isolated local PostgreSQL")

AUDIT_TRIGGER = """
CREATE FUNCTION audit_lock_stand_in() RETURNS trigger AS $$
BEGIN
  PERFORM pg_advisory_xact_lock(hashtextextended('loupe.financial.audit:' || NEW.case_id::text, 0));
  RETURN NEW;
END $$ LANGUAGE plpgsql;
CREATE TRIGGER capture_financial_audit AFTER INSERT OR UPDATE ON evidence_files
  FOR EACH ROW EXECUTE FUNCTION audit_lock_stand_in();
"""


@pytest.fixture()
def Session():
    url = make_url(os.environ["LOUPE_TEST_LOCAL_POSTGRES_URL"])
    assert url.host in {"127.0.0.1", "localhost"}, "local PostgreSQL only"
    engine = create_engine(url, future=True)
    schema = f"audit_order_{uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine.dispose()
    engine = create_engine(url, future=True, connect_args={"options": f"-csearch_path={schema}"})
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE cases (id uuid PRIMARY KEY, deleted_at timestamptz)"))
        conn.execute(text("CREATE TABLE users (id uuid PRIMARY KEY)"))
    Base.metadata.create_all(engine, tables=[EvidenceFolder.__table__, EvidenceFile.__table__,
                                             IngestionLog.__table__])
    with engine.begin() as conn:
        conn.execute(text(AUDIT_TRIGGER))
    yield sessionmaker(bind=engine, future=True)
    engine.dispose()
    with create_engine(url, future=True).begin() as conn:
        conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))


def _new_pdf(Session):
    case_id, file_id = uuid4(), uuid4()
    with Session() as db:
        db.execute(text("INSERT INTO cases (id) VALUES (:id)"), dict(id=case_id))
        db.add(EvidenceFile(id=file_id, case_id=case_id, original_filename="panel events.pdf",
                            stored_path="/tmp/panel-events.pdf", size=2048, sha256="a" * 64, status="unprocessed",
                            metadata_={auto_read.MARK: dict(state="pending")}))
        db.commit()
    return case_id, file_id


def _send(Session, case_id, file_id, errors, ready=None):
    """The send's order (services.evidence_processing_service._prepare_files): audit lock, then the rows."""
    try:
        with Session() as db:
            db.execute(text("SET LOCAL lock_timeout = '20s'"))
            lock_case_audit_chain(db, case_id)
            if ready is not None:
                ready()
            file = db.scalars(select(EvidenceFile).where(EvidenceFile.id == file_id).with_for_update()).one()
            file.status = "processing"
            db.commit()
    except Exception as error:  # the deadlock lands in one of the two transactions
        errors.append(error)


def test_statement_check_and_a_send_of_the_new_file_do_not_deadlock(Session, monkeypatch):
    case_id, file_id = _new_pdf(Session)
    reading, send_holds_lock = Event(), Event()

    def slow_detect(path):
        reading.set()
        send_holds_lock.wait(10)
        time.sleep(1.5)  # the send now waits for the row if the check holds it (deadlock_timeout is 1 s)
        return dict(statement=False)

    monkeypatch.setattr(statement_detection, "detect", slow_detect)
    errors = []

    def check():
        try:
            with Session() as db:
                auto_read._detect_pending(db, lambda path: path, time.monotonic() + 30)
        except Exception as error:
            errors.append(error)

    checker = Thread(target=check)
    checker.start()
    assert reading.wait(20)
    _send(Session, case_id, file_id, errors, ready=send_holds_lock.set)
    checker.join(30)
    assert not checker.is_alive()
    assert errors == []
    with Session() as db:
        file = db.get(EvidenceFile, file_id)
        # The send won; the check saw the file was being processed and left its mark for a later round.
        assert file.status == "processing"
        assert file.metadata_[auto_read.MARK]["state"] == "pending"


def test_statement_check_marks_a_file_nobody_else_is_writing(Session, monkeypatch):
    _, file_id = _new_pdf(Session)
    monkeypatch.setattr(statement_detection, "detect", lambda path: dict(statement=False))
    with Session() as db:
        assert auto_read._detect_pending(db, lambda path: path, time.monotonic() + 30) == 1
    with Session() as db:
        assert db.get(EvidenceFile, file_id).metadata_[auto_read.MARK]["state"] == "not_statement"


def test_a_file_write_takes_the_audit_lock_before_the_row(Session):
    case_id, file_id = _new_pdf(Session)
    errors, written = [], Event()

    def write_caption():
        try:
            with Session() as db:
                db.get(EvidenceFile, file_id).metadata_ = {"caption": "panel"}
                written.set()
                db.commit()
        except Exception as error:
            errors.append(error)

    def start_writer():
        writer.start()
        assert written.wait(10)
        time.sleep(1.5)  # the writer's flush is now waiting: for the lock (one order) or holding the row (two)

    writer = Thread(target=write_caption)
    _send(Session, case_id, file_id, errors, ready=start_writer)
    writer.join(30)
    assert not writer.is_alive()
    assert errors == []
    with Session() as db:
        file = db.get(EvidenceFile, file_id)
        assert (file.status, file.metadata_) == ("processing", {"caption": "panel"})
