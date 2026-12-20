"""Retry every batch file of a case whose statement preparation failed, as its Retry button does.

Calls ``services.financial.import_batches.retry_file`` (the function behind each failed file's Retry in the statement
queue) for every file of the case's batches whose status is 'error'. A file whose saved reading is complete has its
statement reviews prepared again from that reading (no new engine job, saved corrections kept); any other file gets
what its Retry would give it.

Dry run (default, read only): each failed file is listed with what its Retry would do
(``reading_recovery.inspect_completed_reading``). ``--apply`` retries them, one file per transaction.

    python -m scripts.financial_retry_failed_files --case <id> [--case <id> ...] [--apply]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from uuid import UUID

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))


def failed_files(session, case_id):
    from sqlalchemy import select
    from postgres.models.financial_import_batches import FinancialImportBatch as Batch
    out = []
    for batch in session.scalars(select(Batch).where(Batch.case_id == case_id, Batch.status != 'removed')
                                 .order_by(Batch.created_at, Batch.id)):
        out += [(batch.id, entry) for entry in batch.files if entry.get('status') == 'error']
    return out


def plan(session, case_id):
    from postgres.models.evidence import EvidenceFile
    from services.financial.reading_recovery import inspect_completed_reading
    rows = []
    for batch_id, entry in failed_files(session, case_id):
        prepared = session.get(EvidenceFile, UUID(entry['file_id'])) if entry.get('file_id') else None
        if prepared is not None and prepared.status == 'processed':
            action = inspect_completed_reading(session, case_id=case_id, file=prepared,
                                               currency=entry.get('currency'))['action']
            action = 'prepare_statements_again' if action == 'review_required' else action
        else:
            action = 'retry_reading'
        rows.append(dict(batch_id=str(batch_id), source_id=entry['source_id'], filename=entry.get('filename'),
                         error=entry.get('error'), retry_would=action))
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--case', action='append', required=True, help='case id (repeat)')
    parser.add_argument('--apply', action='store_true', help='retry them (default: dry run, read only)')
    args = parser.parse_args(argv)
    from collections import Counter
    from sqlalchemy import text
    from postgres.session import _get_session_local
    from services.financial.import_batches import retry_file
    factory = _get_session_local()
    report = {}
    for case in args.case:
        case_id = UUID(case)
        with factory() as session:
            session.execute(text('SET TRANSACTION READ ONLY'))
            rows = plan(session, case_id)
            session.rollback()
        summary = dict(failed_files=len(rows), retry_would=dict(Counter(row['retry_would'] for row in rows)))
        if args.apply:
            done = Counter()
            for row in rows:
                with factory() as session:
                    receipt = retry_file(session, case_id=case_id, batch_id=UUID(row['batch_id']),
                                         source_id=UUID(row['source_id']))
                done[receipt.get('action') if receipt.get('queued') else 'not_queued:' + str(receipt.get('action'))] += 1
            summary['retried'] = dict(done)
        report[case] = summary
    print(json.dumps(dict(mode='apply' if args.apply else 'dry-run', cases=report), indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
