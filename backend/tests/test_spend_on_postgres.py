"""The spending groups, the waiting files and the spooled cost records on PostgreSQL itself (lx-credits).

The first form of the groups query bound 'origin' twice, once in the select and once in the group, and PostgreSQL
refused it ("must appear in the GROUP BY clause"); a test with stand-in rows could not see that. Each test builds its
own schema in the scratch database and drops it."""
import json
import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

HEALTH_TABLE = """CREATE TABLE IF NOT EXISTS service_health_states (service varchar(64) PRIMARY KEY, status varchar(16),
    reason_code varchar(64), reason text, down_since timestamptz, last_failure_at timestamptz,
    last_success_at timestamptz, failures_since_down integer, backfill_pending boolean, updated_at timestamptz)"""

pytestmark = pytest.mark.skipif(os.getenv('LOUPE_TEST_LOCAL_POSTGRES') != '1',
                                reason='Requires isolated local PostgreSQL')


def _with_dependencies(names):
    """The tables named and every table they refer to, in creation order."""
    from postgres.base import Base
    wanted, todo = set(), list(names)
    while todo:
        table = Base.metadata.tables[todo.pop()]
        if table.name in wanted:
            continue
        wanted.add(table.name)
        todo.extend(fk.column.table.name for fk in table.foreign_keys)
    return [table for table in Base.metadata.sorted_tables if table.name in wanted]


@pytest.fixture
def db():
    import postgres.models  # noqa: F401 - every model on the metadata
    from postgres.base import Base
    url = make_url(os.environ['LOUPE_TEST_LOCAL_POSTGRES_URL'])
    assert (url.host, url.database) == ('127.0.0.1', 'loupe_local')
    schema = 'lx_credits_' + uuid.uuid4().hex
    admin = create_engine(url, connect_args={'connect_timeout': 2})
    engine = create_engine(url, connect_args={'connect_timeout': 2, 'options': '-csearch_path=' + schema})
    with admin.begin() as conn:
        conn.execute(text('CREATE SCHEMA ' + schema))
    try:
        tables = _with_dependencies(['cost_records', 'evidence_files'])
        from sqlalchemy import Enum
        with engine.begin() as conn:  # the models leave their enum types to the migrations
            for table in tables:
                for column in table.columns:
                    if isinstance(column.type, Enum) and column.type.name:
                        labels = ', '.join("'" + value.replace("'", "''") + "'" for value in column.type.enums)
                        conn.execute(text(f"DO $$ BEGIN CREATE TYPE {column.type.name} AS ENUM ({labels}); "
                                          "EXCEPTION WHEN duplicate_object THEN NULL; END $$"))
        Base.metadata.create_all(engine, tables=tables)
        with engine.begin() as conn:
            conn.execute(text(HEALTH_TABLE))
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text('DROP SCHEMA ' + schema + ' CASCADE'))
        admin.dispose()


def _user(db, name):
    user_id = uuid.uuid4()
    db.execute(text("INSERT INTO users (id, email, name, password_hash, global_role, is_active, created_at, updated_at) "
                    "VALUES (:id, :email, :name, 'x', 'user', true, now(), now())"),
               dict(id=user_id, email=f'{user_id}@example.invalid', name=name))
    return user_id


def _case(db, owner):
    case_id = uuid.uuid4()
    db.execute(text("INSERT INTO cases (id, title, created_by_user_id, owner_user_id, created_at, updated_at) "
                    "VALUES (:id, 'Spend groups (synthetic)', :u, :u, now(), now())"), dict(id=case_id, u=owner))
    return case_id


def _cost(db, usd, *, case_id=None, user_id=None, origin=None):
    db.execute(text(
        "INSERT INTO cost_records (id, job_type, provider, model_id, cost_usd, case_id, user_id, extra_metadata, "
        "created_at, updated_at) VALUES (:id, 'ai_assistant', 'synthetic-provider', 'm', :usd, :case_id, :user_id, "
        "CAST(:meta AS JSONB), now(), now())"),
        dict(id=uuid.uuid4(), usd=usd, case_id=case_id, user_id=user_id,
             meta=json.dumps({'origin': origin} if origin else {})))


def test_the_groups_query_runs_on_postgres_and_counts_each_record_once(db):
    from routers.admin_ai_costs import get_ai_cost_summary
    person = _user(db, 'Synthetic investigator')
    jobs = _user(db, 'Synthetic jobs (automated checks)')
    case_id = _case(db, person)
    _cost(db, 3.0, case_id=case_id, user_id=person)
    _cost(db, 5.0, case_id=case_id, user_id=jobs)
    _cost(db, 0.5, case_id=case_id)
    _cost(db, 0.25)
    _cost(db, 1.0, origin='build_jobs')
    db.flush()
    summary = get_ai_cost_summary(source=None, user_id=None, case_id=None, provider='synthetic-provider',
                                  model_id=None, operation_kind=None, start_date=None, end_date=None, db=db, _=None)
    groups = {item.label: item.cost_usd for item in summary.by_origin}
    assert groups == {'Tests by the build jobs': 6.0, "People's work": 3.0, 'Background work': 0.5,
                      'Not tied to a case': 0.25}
    assert sum(groups.values()) == pytest.approx(summary.total_cost_usd)


def test_spooled_records_are_written_once_on_postgres(db, tmp_path):
    from services import cost_spool
    record_id = str(uuid.uuid4())
    line = {name: None for name in cost_spool._COLUMNS}
    line.update(id=record_id, job_type='ai_assistant', provider='synthetic-provider', model_id='m', cost_usd=0.75,
                extra_metadata={'origin': 'build_jobs', 'spooled': True}, created_at='2026-11-20T10:00:00+00:00')
    (tmp_path / '20261120-1.jsonl').write_text(json.dumps(line) + '\n')
    assert cost_spool.load_spooled(db, tmp_path) == 1
    assert cost_spool.load_spooled(db, tmp_path) == 0
    stored = db.execute(text("SELECT cost_usd, extra_metadata->>'origin' FROM cost_records WHERE id = :id"),
                        dict(id=record_id)).one()
    assert float(stored[0]) == 0.75 and stored[1] == 'build_jobs'


def test_waiting_summary_runs_on_postgres(db):
    from services.evidence_waiting import waiting_summary
    person = _user(db, 'Synthetic investigator')
    case_id = _case(db, person)
    summary = waiting_summary(db, case_id)
    assert summary['count'] == 0 and summary['file_ids'] == []
