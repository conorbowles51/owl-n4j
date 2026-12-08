"""The waiting files of a case, with the estimated cost of processing them and any service out of credit (lx-credits).

Before: no list of waiting files and no estimate existed; a file stopped by DeepSeek running out of credit stayed
"failed" with nothing to say it could simply be processed again."""
from datetime import datetime, timezone

from services import evidence_waiting


class Rows:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class FakeDb:
    def __init__(self, files, costs, health):
        self.files, self.costs, self.health = files, costs, health
        self.sql = []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.sql.append(sql)
        if 'service_health_states' in sql:
            return Rows(self.health)
        if 'cost_records' in sql:
            return Rows(self.costs)
        return Rows(self.files)


def test_waiting_files_cost_and_credit_state():
    files = [('a', 'statement.pdf', 'unprocessed', False), ('b', 'scan.PDF', 'failed', True),
             ('c', 'photo.jpg', 'unprocessed', False), ('d', 'odd.xyz', 'unprocessed', False)]
    costs = [(f'{n}.pdf', 0.2) for n in range(5)] + [(f'{n}.jpg', 0.01) for n in range(5)] + [('one.xyz', 9.0)]
    since = datetime(2026, 11, 30, 22, 59, tzinfo=timezone.utc)
    db = FakeDb(files, costs, [('credit:deepseek', since)])

    summary = evidence_waiting.waiting_summary(db, 'case-1')

    assert summary['count'] == 4 and summary['file_ids'] == ['a', 'b', 'c', 'd']
    assert summary['stopped_for_credit'] == 1 and summary['never_processed'] == 3
    overall = (5 * 0.2 + 5 * 0.01 + 9.0) / 11  # .xyz has fewer than 5 measured files: the mean of all kinds
    assert summary['estimated_cost_usd'] == round(0.2 + 0.2 + 0.01 + overall, 2)
    assert summary['estimate_basis'] == {'files_measured': 11, 'days': 60}
    [credit] = summary['credit']
    assert credit['provider'] == 'DeepSeek' and credit['since'] == since.isoformat()
    assert 'run out of credit' in credit['message'] and 'Nothing is lost' in credit['message']
    assert '\u2014' not in credit['message']
    files_sql = [s for s in db.sql if 'FROM evidence_files e' in s and 'cost_records' not in s][0]
    assert "status = 'unprocessed'" in files_sql and '402 Payment Required' in files_sql
    assert 'is_duplicate' in files_sql and 'cellebrite' in files_sql and 'deleted_at IS NULL' in files_sql


def test_nothing_waiting_costs_nothing():
    summary = evidence_waiting.waiting_summary(FakeDb([], [], []), 'case-1')
    assert summary['count'] == 0 and summary['estimated_cost_usd'] == 0 and summary['credit'] == []


def test_a_copy_of_another_cases_file_waits_in_this_case():
    """Task walk 8 Dec (T01): a scan and an interview uploaded to this case were also in another case, so they were
    marked duplicates and left out of "3 files wait" over 6 unprocessed rows. A duplicate is a copy within one case;
    a file whose only other copy is in another case waits like any other. Needs the scratch PostgreSQL template."""
    import uuid
    import pytest
    from sqlalchemy import text
    from tests.phone_pg import TEMPLATE_REASON, TEMPLATE_URL, fresh_engine, make_case
    if not TEMPLATE_URL:
        pytest.skip(TEMPLATE_REASON)
    from sqlalchemy.orm import Session
    with fresh_engine() as engine:
        with engine.begin() as c:
            here, other = make_case(c), make_case(c)

            def put(case, name, sha, dup_of=None):
                fid = uuid.uuid4()
                c.execute(text("INSERT INTO evidence_files (id, case_id, original_filename, stored_path, sha256, size, "
                               "status, is_duplicate, duplicate_of_id) VALUES (:i, :c, :n, '/x', :s, 1, 'unprocessed', "
                               ":d, :o)"), {"i": fid, "c": case, "n": name, "s": sha, "d": dup_of is not None,
                                            "o": dup_of})
                return fid
            elsewhere = put(other, 'scan.pdf', 'a' * 64)
            first = put(here, 'statement.pdf', 'b' * 64)
            put(here, 'scan.pdf', 'a' * 64, dup_of=elsewhere)  # its only other copy is in the other case
            put(here, 'statement copy.pdf', 'b' * 64, dup_of=first)  # a copy within this case
        with Session(bind=engine) as db:
            names = sorted(f['name'] for f in evidence_waiting.waiting_files(db, here))
    assert names == ['scan.pdf', 'statement.pdf']
