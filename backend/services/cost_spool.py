"""Cost records a read-only database session could not write, kept in a file until the server writes them (lx-credits).

The build jobs read the live database in read-only sessions. A model call they made was billed, but its cost record
was refused with the transaction, so the money went unrecorded: 15 Nov to 22 Nov 2026, $58.97 of DeepSeek's charges
fell in hours when only the build jobs were working and had no record. Now ``record_cost`` writes a refused record here
(one JSON line, in ``<DATA_HOME>/cost-spool``), and the server's loop (``load_forever``) writes each line once, keyed
by the record's id, marked ``origin: build_jobs``.
"""
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

logger = logging.getLogger(__name__)

KEEP_DAYS = 14
LOAD_INTERVAL_SECONDS = 600
_COLUMNS = ('id', 'job_type', 'provider', 'model_id', 'prompt_tokens', 'completion_tokens', 'total_tokens',
            'cost_usd', 'operation_kind', 'engine_job_id', 'evidence_file_id', 'pricing_version', 'case_id',
            'user_id', 'agent_run_id', 'description', 'extra_metadata', 'created_at')


def spool_dir() -> Path:
    override = os.getenv('LOUPE_COST_SPOOL_DIR')
    if override:
        return Path(override)
    from config import DATA_HOME
    return Path(DATA_HOME) / 'cost-spool'


def is_read_only_refusal(exc: BaseException) -> bool:
    return 'read-only transaction' in str(exc)


def _plain(value):
    if isinstance(value, (uuid.UUID,)):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return getattr(value, 'value', value)


def spool_record(record, directory: Path | None = None) -> Path | None:
    """Append one refused cost record. Never raises: losing the line loses only what was already being lost."""
    try:
        directory = directory or spool_dir()
        directory.mkdir(parents=True, exist_ok=True)
        line = {name: _plain(getattr(record, name, None)) for name in _COLUMNS}
        line['id'] = line['id'] or str(uuid.uuid4())
        line['created_at'] = line['created_at'] or datetime.now(timezone.utc).isoformat()
        line['extra_metadata'] = {**(line['extra_metadata'] or {}), 'origin': 'build_jobs', 'spooled': True}
        path = directory / f"{datetime.now(timezone.utc):%Y%m%d}-{os.getpid()}.jsonl"
        with open(path, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(line, sort_keys=True) + '\n')
        return path
    except Exception:  # noqa: BLE001
        logger.warning('A refused cost record could not be kept either', exc_info=True)
        return None


def load_spooled(db, directory: Path | None = None, now: float | None = None) -> int:
    """Write every spooled line not yet written (by id). Returns the number written."""
    from sqlalchemy import text
    directory = directory or spool_dir()
    if not directory.is_dir():
        return 0
    cutoff = (now or time.time()) - KEEP_DAYS * 86400
    written = 0
    for path in sorted(directory.glob('*.jsonl')):
        if path.stat().st_mtime < cutoff:
            continue
        for raw in path.read_text(encoding='utf-8').splitlines():
            try:
                line = json.loads(raw)
            except ValueError:
                continue  # a line cut short by a killed writer
            params = {name: line.get(name) for name in _COLUMNS}
            params['extra_metadata'] = json.dumps(params['extra_metadata'] or {})
            result = db.execute(text(
                'INSERT INTO cost_records (id, job_type, provider, model_id, prompt_tokens, completion_tokens, '
                'total_tokens, cost_usd, operation_kind, engine_job_id, evidence_file_id, pricing_version, case_id, '
                'user_id, agent_run_id, description, extra_metadata, created_at, updated_at) VALUES (:id, :job_type, '
                ':provider, :model_id, :prompt_tokens, :completion_tokens, :total_tokens, :cost_usd, :operation_kind, '
                ':engine_job_id, :evidence_file_id, :pricing_version, :case_id, :user_id, :agent_run_id, '
                ':description, CAST(:extra_metadata AS JSONB), :created_at, :created_at) ON CONFLICT (id) DO NOTHING'),
                params)
            written += result.rowcount or 0
    db.commit()
    return written


async def load_forever() -> None:
    """Lifespan loop: write the spooled records every LOAD_INTERVAL_SECONDS."""
    import asyncio
    from postgres.session import get_background_session

    def once() -> int:
        with get_background_session() as db:
            return load_spooled(db)

    while True:
        try:
            written = await asyncio.to_thread(once)
            if written:
                logger.info('Wrote %d cost records kept while the database refused them', written)
        except asyncio.CancelledError:
            raise
        except Exception as err:  # noqa: BLE001
            logger.warning('Spooled cost records could not be written: %s', err)
        await asyncio.sleep(LOAD_INTERVAL_SECONDS)
