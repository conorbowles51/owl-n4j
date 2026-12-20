"""The case row as a lock that serialises work within a case, without waiting on rows being added to the case.

Adding a row that references a case (a phone text, an evidence file, a payment) makes Postgres take FOR KEY SHARE on
the case row until that transaction ends. SELECT ... FOR UPDATE conflicts with FOR KEY SHARE, so a work lock taken
FOR UPDATE waited for every long insert into the case: the phone sweep copies a phone's texts and places in one
transaction, and on 18 Dec 2026 a 1,500-file folder move on a synthetic case waited about 20 minutes on it, and a
statement's preparation failed on its lock timeout.

FOR NO KEY UPDATE does not conflict with FOR KEY SHARE, and conflicts with FOR NO KEY UPDATE, FOR UPDATE and FOR SHARE,
so work locks taken this way still exclude each other and every FOR UPDATE on the case row, and the row is never
deleted or its id changed under them.
"""
from __future__ import annotations

from sqlalchemy import select


def lock_case_row(session, case_id, *, nowait: bool = False, skip_locked: bool = False):
    """SELECT the case id FOR NO KEY UPDATE; returns the result (one row, or none when the case does not exist)."""
    from postgres.models.case import Case
    return session.execute(select(Case.id).where(Case.id == case_id).with_for_update(
        key_share=True, nowait=nowait, skip_locked=skip_locked))
