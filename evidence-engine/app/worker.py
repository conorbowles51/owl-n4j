import asyncio
import logging

from arq import cron
from arq.connections import RedisSettings
from arq.constants import default_queue_name

from app.config import settings
from app.dependencies import async_session
from app.jobs.janitor import reap_stale_jobs, recover_interrupted_work
from app.services.chunk_publication import recover_chunk_publications
from app.services.pending_chunks import embed_pending_chunks
from app.services.credit_refusal import resume_credit_holds
from app.services.batch_dispatch import close_idle_open_batches, recover_batch_dispatches
from app.pipeline.batch_orchestrator import run_batch_pipeline
from app.pipeline.merge_orchestrator import run_merge_pipeline
from app.pipeline.orchestrator import run_pipeline
from app.services.ingestion_control import run_controlled
from app.services.licence_wait import licensed, wait_for_licence

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@licensed
async def process_file(ctx: dict, job_id: str) -> None:
    """Process a single file directly (for ad-hoc use)."""
    logger.info("Processing job %s", job_id)
    async with async_session() as db:
        from app.models.job import Job
        job = await db.get(Job, job_id)
        if job is None:
            raise ValueError("Processing job no longer exists")
        if job.job_type == 'audio_review':
            from app.pipeline.audio_review import prepare_audio_review
            from app.pipeline.batch_orchestrator import _update_job_status
            from app.models.job import JobStatus
            async def operation():
                from app.services.ai_budget import hold_if_reached
                await hold_if_reached(job.case_id, Job.id == job.id)
                try:
                    await prepare_audio_review(job, _update_job_status)
                except Exception:
                    await _update_job_status(job.id, JobStatus.FAILED, 0.0,
                        'Transcription failed', error_message='Transcription failed; retry the saved recording.')
                    raise
        elif job.job_type == "pdf_review":
            from app.pipeline.prepare_pdf_review import prepare_pdf_review
            from app.pipeline.batch_orchestrator import _update_job_status
            from app.models.job import JobStatus

            async def operation():
                try:
                    await prepare_pdf_review(job, _update_job_status)
                except (Exception, asyncio.CancelledError):
                    await _update_job_status(job.id, JobStatus.FAILED, job.progress or 0.0,
                        "PDF source preparation stopped", error_message="PDF source preparation stopped; retry this reading.")
                    raise
        else:
            operation = lambda: run_pipeline(job_id, db)
        await run_controlled(job_id, job.case_id, operation, batch=False)
    logger.info("Completed job %s", job_id)


@licensed
async def process_batch(ctx: dict, batch_id: str, case_id: str) -> None:
    """Process a batch of files: parallel extraction + unified dedup."""
    logger.info("Processing batch %s for case %s", batch_id, case_id)
    async with async_session() as db:
        await run_controlled(batch_id, case_id, lambda: run_batch_pipeline(batch_id, case_id, db))
    logger.info("Completed batch %s", batch_id)


@licensed
async def process_merge(ctx: dict, job_id: str, case_id: str) -> None:
    """Process an entity merge job: AI property merging + graph write."""
    logger.info("Processing merge job %s for case %s", job_id, case_id)
    async with async_session() as db:
        await run_merge_pipeline(job_id, db)
    logger.info("Completed merge job %s", job_id)


@licensed
async def check_unreviewed_claims(ctx: dict, case_id: str) -> None:
    """Check the claims earlier ingestions left unreviewed in this case (app.services.claim_backfill), cheapest file
    first, until the case's AI spending limit."""
    from app.services import checked_claims_graph, claim_backfill
    outcome = await claim_backfill.check_case(async_session, case_id, apply=True)
    logger.info("Claim check of case %s: %s", case_id, claim_backfill.summary([outcome]))
    # the claims that passed join the graph through the ingestion graph write, as passed claims do at ingestion
    await checked_claims_graph.add_passed_claims(async_session, case_id, apply=True)


@licensed
async def process_phone_capture(ctx: dict, job_id: str, case_id: str) -> None:
    """Capture one phone report root (01 section 10)."""
    from app.phone.job import run_phone_capture
    logger.info("Processing phone capture job %s for case %s", job_id, case_id)
    async with async_session() as db:
        await run_controlled(job_id, case_id, lambda: run_phone_capture(job_id, db), batch=False)
    logger.info("Completed phone capture job %s", job_id)


@licensed
async def process_phone_reparse(ctx: dict, run_id: str, case_id: str) -> None:
    """05 section 17.3: one re-parse run (pinned ALEAPP or iLEAPP), on the phone queue, one at a time."""
    import asyncio

    from app.phone import paths
    from app.phone.store import connect
    from app.pipeline.reparse import job as reparse_job

    def go():
        conn = connect(settings.database_url)
        try:
            return reparse_job.execute(conn, run_id, str(paths.data_root() / str(case_id)), settings.storage_path)
        finally:
            conn.close()
    logger.info("Re-parse run %s for case %s: %s", run_id, case_id, await asyncio.to_thread(go))


def recovers(queue_name, then=None):
    """An on_startup hook: ARQ runs it before this worker polls, so it can tell a dead run from one of its own."""
    async def recover(ctx: dict) -> None:
        await wait_for_licence()
        try:
            await recover_interrupted_work(ctx["redis"], queue_name)
        except Exception:
            # The janitor still catches the work. A worker must start without this.
            logger.exception("Worker start recovery failed for %s", queue_name)
        if then is not None:
            await then(ctx)
    return recover


class WorkerSettings:
    on_startup = recovers(default_queue_name)
    functions = [process_file, process_batch, process_merge, check_unreviewed_claims]
    cron_jobs = [
        # Stale-job janitor: every 5 minutes, mark any non-terminal job whose
        # updated_at hasn't moved in JANITOR_STALE_THRESHOLD_SECONDS (default 2h)
        # as failed. Safety net for cases where in-code CancelledError handlers
        # don't fire (SIGKILL, OOM, network partition mid-DB-write).
        cron(reap_stale_jobs, minute=set(range(0, 60, 5))),
        cron(recover_batch_dispatches, minute=set(range(0, 60))),
        # A batch sent in chunks whose sender never closed it (app/services/batch_dispatch.py).
        cron(close_idle_open_batches, minute=set(range(0, 60))),
        cron(recover_chunk_publications, minute=set(range(0, 60))),
        # One probe of the embedding service per sweep (app/services/pending_chunks.py).
        cron(embed_pending_chunks, minute=set(range(2, 60, 5))),
        # Batches held because a paid service ran out of credit start again once it has credit (credit_refusal.py).
        cron(resume_credit_holds, minute=set(range(4, 60, 10))),
    ]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 4
    job_timeout = settings.job_timeout_seconds  # a batch may process many files
    job_completion_wait = settings.job_timeout_seconds + 30  # Stop picking jobs, finish current work on SIGTERM.
    retry_jobs = True
    max_tries = 3


class PdfReviewWorkerSettings:
    """Financial PDF work keeps moving when all general ingestion slots are busy."""
    from app.services.processing_queues import PDF_REVIEW_QUEUE as queue_name
    from app.services.pdf_queue_recovery import recover_waiting_pdf_jobs
    on_startup = recovers(queue_name)
    functions = [process_batch, process_file]
    cron_jobs = [cron(recover_waiting_pdf_jobs, minute=set(range(0, 60)), run_at_startup=True)]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 2
    job_timeout = settings.job_timeout_seconds
    job_completion_wait = settings.job_timeout_seconds + 30
    retry_jobs = True
    max_tries = 3


class PhoneCaptureWorkerSettings:
    """Phone extractions get their own slot so a long read never blocks statements or documents."""
    from app.services.processing_queues import PHONE_CAPTURE_QUEUE as queue_name
    from app.phone.recovery import recover_waiting_phone_jobs
    on_startup = wait_for_licence
    functions = [process_phone_capture, process_phone_reparse]
    cron_jobs = [cron(recover_waiting_phone_jobs, minute=set(range(0, 60)), run_at_startup=True)]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 1
    # v1's longest phone ingest took 292 minutes (01 section 1.7); the 10.8 target for the largest phone is 30.
    # Six hours leaves room for the largest phone on a loaded host without a run being cut off midway.
    job_timeout = 21600
    job_completion_wait = 21630
    retry_jobs = True
    max_tries = 3


class MergeWorkerSettings:
    """A person's entity merge never waits behind document ingests (23 Nov: 17+ min behind 4 batches)."""
    from app.services.processing_queues import MERGE_QUEUE as queue_name
    from app.services.merge_queue_recovery import move_waiting_merges
    on_startup = recovers(queue_name, move_waiting_merges)
    functions = [process_merge]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    max_jobs = 2
    job_timeout = settings.job_timeout_seconds
    job_completion_wait = settings.job_timeout_seconds + 30
    retry_jobs = True
    max_tries = 3


class AudioReviewWorkerSettings(WorkerSettings):
    """Versioned queue: older ingestion workers cannot consume review jobs."""
    from app.services.processing_queues import AUDIO_REVIEW_QUEUE as queue_name, audio_worker_heartbeat
    on_startup = recovers(queue_name, audio_worker_heartbeat)
    functions = [process_file, process_batch]
    cron_jobs = WorkerSettings.cron_jobs + [cron(audio_worker_heartbeat, second={0, 30}, unique=True)]
    max_jobs = 2
    # ARQ converts vars(settings_class), rather than inherited attributes.
    redis_settings = WorkerSettings.redis_settings
    job_timeout = WorkerSettings.job_timeout
    job_completion_wait = WorkerSettings.job_completion_wait
    retry_jobs = True
    max_tries = 3
