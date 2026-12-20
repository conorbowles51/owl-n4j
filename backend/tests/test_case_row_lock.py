"""The case row as a work lock is not held up by rows being added to the case (services/case_row_lock.py).

18 Dec 2026, synthetic case 83554f38: the phone sweep's long transaction adding a phone's texts held FOR KEY SHARE on
the case row; a folder move (FOR UPDATE on the case row) waited about 20 minutes, and a statement's preparation failed
on its lock timeout."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from services.case_row_lock import lock_case_row
from services.evidence_db_storage import EvidenceDBStorage
from tests.phone_pg import fresh_engine, make_case, needs_template

pytestmark = needs_template


def _adding_rows(engine, case):
    """A transaction that has added a row referencing the case and is still open, as the sweep's is."""
    conn = engine.connect()
    tx = conn.begin()
    conn.execute(text(
        "INSERT INTO evidence_files (id, case_id, original_filename, stored_path, size, sha256, status, created_at, "
        "updated_at) VALUES (:i, :c, 'a.txt', 'x/a.txt', 1, '00', 'processed', now(), now())"),
        {"i": uuid.uuid4(), "c": case})
    return conn, tx


def _session(engine):
    db = Session(bind=engine)
    db.execute(text("SET lock_timeout = '1s'"))
    return db


def test_a_folder_change_and_statement_work_do_not_wait_for_rows_being_added_to_the_case():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
        conn, tx = _adding_rows(engine, case)
        try:
            db = _session(engine)
            try:
                EvidenceDBStorage._lock_case(db, case)  # the folder move's lock: waited before
                db.rollback()
                db.execute(text("SET lock_timeout = '1s'"))
                assert lock_case_row(db, case).all()
            finally:
                db.rollback()
                db.close()
        finally:
            tx.rollback()
            conn.close()


def test_two_pieces_of_work_on_one_case_still_exclude_each_other():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
        holder = Session(bind=engine)
        try:
            lock_case_row(holder, case).all()
            db = _session(engine)
            try:
                with pytest.raises(OperationalError):
                    EvidenceDBStorage._lock_case(db, case)
                db.rollback()
                db.execute(text("SET lock_timeout = '1s'"))
                with pytest.raises(OperationalError):  # a FOR UPDATE elsewhere waits as before
                    db.execute(text("SELECT id FROM cases WHERE id = :c FOR UPDATE"), {"c": case}).all()
            finally:
                db.rollback()
                db.close()
        finally:
            holder.rollback()
            holder.close()
