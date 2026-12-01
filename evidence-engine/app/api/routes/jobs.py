import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.dependencies import get_db
from app.models.job import Job, JobStatus
from app.schemas.job import JobDetailResponse, JobResponse

router = APIRouter()


@router.post("/jobs/{job_id}/{action}")
async def control_job(job_id: uuid.UUID, action: str, request: Request,
                      case_id: str = Query(...), db: AsyncSession = Depends(get_db)):
    if action not in {"pause", "resume"}:
        raise HTTPException(404, "Unknown job action")
    job = await db.get(Job, job_id)
    if job is None or job.case_id != case_id:
        raise HTTPException(404, "Job not found in this case")
    if job.job_type not in {"ingestion", "pdf_review", "audio_review", "phone_capture"}:
        raise HTTPException(409, "This processing type does not yet support checkpoint recovery")
    predicate = Job.batch_id == job.batch_id if job.batch_id else Job.id == job.id
    result = await db.execute(select(Job).where(predicate, Job.case_id == case_id)
                              .order_by(Job.id).with_for_update())
    rows = result.scalars().all()
    jobs = [item for item in rows if item.status != JobStatus.COMPLETED]
    if not jobs:
        return {"state": "completed", "affected_jobs": 0}
    # Neither may undo a cancel: a run started now would pick up every row of the batch, the cancelled ones too.
    if any(item.cancel_requested for item in jobs):
        if all(item.status == JobStatus.FAILED for item in jobs):
            raise HTTPException(409, "This processing was cancelled. Process the file again to start a new run.")
        raise HTTPException(409, "This processing is being cancelled. It stops after the step it is on.")
    if action == "pause":
        queued = all(item.status == JobStatus.PENDING for item in jobs)
        for item in jobs:
            item.pause_requested = True
            if queued:
                item.paused = True
                item.resumable = True
        await db.commit()
        return {"state": "paused" if queued else "pausing", "affected_jobs": len(jobs)}
    # A failed row has no worker: a pause asked of a worker that then died is not still "pausing".
    if any(item.pause_requested and not item.paused and item.status != JobStatus.FAILED for item in jobs):
        raise HTTPException(409, "Pausing: the current work unit is still finishing. Resume will be available when it has stopped.")
    if not all(item.paused or item.status == JobStatus.FAILED for item in jobs):
        # Repeated Resume after a lost response does not create a new attempt.
        return {"state": "running", "affected_jobs": len(jobs)}
    if not all(item.resumable for item in jobs):
        raise HTTPException(409, "This older run has no saved ingestion checkpoints. Use Retry to process the original file again.")
    await _resume_rows(jobs, case_id, db, request.app.state.arq_pool)
    return {"state": "queued", "affected_jobs": len(jobs)}


async def _resume_rows(jobs, case_id: str, db: AsyncSession, arq_pool) -> None:
    """Start a paused (or failed, resumable) batch again from its checkpoints: the Resume button and the credit sweep."""
    generation = max(item.resume_generation for item in jobs) + 1
    for item in jobs:
        item.pause_requested = False
        item.paused = False
        item.status = JobStatus.PENDING
        item.error_message = None
        item.resume_generation = generation
    owner = jobs[0]
    from app.services.pipeline_run_state import transition_batch_dispatch
    state = dict(owner.pipeline_state or {})
    state.pop("batch_dispatch", None)
    state = transition_batch_dispatch(state, dispatch_state="ready",
        batch_id=str(owner.batch_id or owner.id), case_id=case_id)
    state["batch_dispatch"]["queue_job_id"] = f"evidence-resume:{owner.batch_id or owner.id}:{generation}"
    state["batch_dispatch"]["function"] = ("process_file" if owner.job_type == "audio_review" else "process_phone_capture" if owner.job_type == "phone_capture"
        else "process_batch" if owner.batch_id else "process_file")
    owner.pipeline_state = state
    await db.commit()
    from app.services.batch_dispatch import dispatch_ingestion_batch
    await dispatch_ingestion_batch(owner, db, arq_pool)


async def resume_batch_of(job_id: str, arq_pool) -> int:
    """Resume the batch of a row held for credit (app.services.credit_refusal), as Resume would. Rows that are not all
    paused or failed, or not resumable, or being cancelled, are left alone. Returns the rows resumed."""
    from app.dependencies import async_session
    async with async_session() as db:
        job = await db.get(Job, uuid.UUID(str(job_id)))
        if job is None:
            return 0
        predicate = Job.batch_id == job.batch_id if job.batch_id else Job.id == job.id
        rows = (await db.execute(select(Job).where(predicate, Job.case_id == job.case_id)
                                 .order_by(Job.id).with_for_update())).scalars().all()
        jobs = [item for item in rows if item.status != JobStatus.COMPLETED]
        if (not jobs or any(item.cancel_requested for item in jobs)
                or not all(item.paused or item.status == JobStatus.FAILED for item in jobs)
                or not all(item.resumable for item in jobs)):
            return 0
        await _resume_rows(jobs, job.case_id, db, arq_pool)
        return len(jobs)


@router.get("/jobs/{job_id}", response_model=JobDetailResponse)
async def get_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Job).where(Job.id == job_id))
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


# The list answers with JobResponse only. Loading the other columns (sibling files, folder context, effective
# instructions, transcripts, merge payloads) cost the backend's jobs poll on every call: on d5b330d1 (1,593 jobs)
# they are 4.3 MB of the 6.7 MB read, and the read took 0.23-0.40 s with them, 0.13-0.19 s without; the answer's
# bytes are identical. A field added to JobResponse is loaded automatically.
LIST_COLUMNS = tuple(getattr(Job, name) for name in JobResponse.model_fields)


def list_jobs_statement(case_id: str):
    return (select(Job).options(load_only(*LIST_COLUMNS, raiseload=True))
            .where(Job.case_id == case_id).order_by(Job.created_at.desc()))


@router.get("/cases/{case_id}/jobs", response_model=list[JobResponse])
async def list_jobs(case_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(list_jobs_statement(case_id))
    return result.scalars().all()


@router.delete("/jobs/{job_id}")
async def delete_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Job).where(Job.id == job_id))
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status not in (JobStatus.COMPLETED, JobStatus.FAILED):
        raise HTTPException(status_code=409, detail="Only completed or failed jobs can be deleted")
    await db.delete(job)
    await db.commit()
    return {"deleted": 1, "job_id": str(job_id)}


@router.delete("/cases/{case_id}/jobs")
async def clear_case_jobs(
    case_id: str,
    terminal_only: bool = Query(True),
    db: AsyncSession = Depends(get_db),
):
    stmt = delete(Job).where(Job.case_id == case_id)
    if terminal_only:
        stmt = stmt.where(Job.status.in_([JobStatus.COMPLETED, JobStatus.FAILED]))
    result = await db.execute(stmt)
    await db.commit()
    return {"deleted": result.rowcount or 0, "case_id": case_id}
