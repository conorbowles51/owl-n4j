"""The files of a case that wait to be processed, what processing them is estimated to cost, and whether a paid AI
service has run out of credit (lx-credits).

Waiting means: uploaded and never processed, or stopped because a paid AI service ran out of credit (the file itself
is fine). Duplicates and phone report items are left out: they are not processed as files. A duplicate is a copy of a
file in the same case: a file whose only other copy is in another case is this case's own evidence and waits like any
other (task walk 8 Dec, T01: a scan and an interview also in another synthetic case were left out of "3 files wait";
on live the real case SB4 - Pop & Locke held 50 such unprocessed files, copies of its sibling case's).

The estimate is the mean measured cost of files of the same kind (by file ending) processed in the last 60 days, from
the cost records; a kind with fewer than 5 such files takes the mean of all kinds. It is an estimate, not a
measurement, and the screen says so.
"""
from __future__ import annotations

from collections import Counter

from sqlalchemy import text

CREDIT_FAILURE_SQL = ("(e.last_error ILIKE '%402 Payment Required%' OR e.last_error ILIKE '%Insufficient Balance%' "
                      "OR e.last_error ILIKE '%insufficient_quota%' OR e.last_error ILIKE '%no credits remaining%')")
ESTIMATE_DAYS = 60
MIN_FILES_PER_KIND = 5

_SERVICE_WORDS = {
    'deepseek': ('DeepSeek', 'reading documents and writing summaries'),
    'openai': ('OpenAI', 'search, pictures and transcription'),
}


def _kind(name: str) -> str:
    name = (name or '').lower()
    return name.rsplit('.', 1)[-1] if '.' in name else ''


def credit_states(db) -> list[dict]:
    """Every paid service that has run out of credit and not yet come back, in plain words."""
    rows = db.execute(text(
        "SELECT service, down_since FROM service_health_states "
        "WHERE service LIKE 'credit:%' AND status = 'down'")).all()
    out = []
    for service, since in rows:
        key = service.split(':', 1)[1]
        name, work = _SERVICE_WORDS.get(key, (key.capitalize(), 'AI work'))
        out.append(dict(
            provider=name, since=since.isoformat() if since else None,
            message=(f'{name} has run out of credit, so {work} has stopped. Nothing is lost: files wait and start '
                     f'again by themselves once credit is added to the {name} account.')))
    return out


def cost_per_kind(db) -> tuple[dict[str, float], float, int]:
    """(mean cost per file by kind, mean over all kinds, files measured)."""
    rows = db.execute(text(f"""
        SELECT e.original_filename, SUM(c.cost_usd)
        FROM cost_records c JOIN evidence_files e ON e.id = c.evidence_file_id
        WHERE c.evidence_file_id IS NOT NULL AND c.created_at > now() - interval '{ESTIMATE_DAYS} days'
        GROUP BY e.id, e.original_filename""")).all()
    sums: Counter = Counter()
    counts: Counter = Counter()
    for name, usd in rows:
        kind = _kind(name)
        sums[kind] += float(usd or 0)
        counts[kind] += 1
    total_n = sum(counts.values())
    overall = (sum(sums.values()) / total_n) if total_n else 0.0
    means = {kind: sums[kind] / counts[kind] for kind in counts if counts[kind] >= MIN_FILES_PER_KIND}
    return means, overall, total_n


def waiting_files(db, case_id) -> list[dict]:
    rows = db.execute(text(f"""
        SELECT e.id, e.original_filename, e.status, {CREDIT_FAILURE_SQL} AS no_credit
        FROM evidence_files e
        WHERE e.case_id = :case_id AND e.deleted_at IS NULL
          AND NOT (coalesce(e.is_duplicate, false) AND (e.duplicate_of_id IS NULL OR EXISTS (
              SELECT 1 FROM evidence_files o WHERE o.id = e.duplicate_of_id AND o.case_id = e.case_id)))
          AND coalesce(e.source_type, '') <> 'cellebrite'
          AND (e.status = 'unprocessed' OR (e.status = 'failed' AND {CREDIT_FAILURE_SQL}))
        ORDER BY e.created_at"""), dict(case_id=str(case_id))).all()
    return [dict(id=str(r[0]), name=r[1], status=r[2], no_credit=bool(r[3])) for r in rows]


def waiting_summary(db, case_id) -> dict:
    files = waiting_files(db, case_id)
    means, overall, measured = cost_per_kind(db)
    estimate = sum(means.get(_kind(f['name']), overall) for f in files)
    kinds = Counter(_kind(f['name']) or 'other' for f in files)
    return dict(
        count=len(files),
        file_ids=[f['id'] for f in files],
        stopped_for_credit=sum(1 for f in files if f['no_credit']),
        never_processed=sum(1 for f in files if not f['no_credit']),
        kinds=[dict(kind=k, count=n) for k, n in kinds.most_common()],
        estimated_cost_usd=round(estimate, 2),
        estimate_basis=dict(files_measured=measured, days=ESTIMATE_DAYS),
        credit=credit_states(db),
    )
