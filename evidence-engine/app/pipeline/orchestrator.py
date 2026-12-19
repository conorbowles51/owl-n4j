import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.pipeline.failure_reason import failure_reason
from app.config import settings
from app.models.job import Job, JobStatus
from app.pipeline.chunk_embed import (
    chunk_and_embed,
    get_document_revision_id,
)
from app.pipeline.consolidate_entities import consolidate_entities
from app.pipeline.context_injector import build_enriched_context
from app.pipeline.extract_entities import extract_entities_and_relationships, with_unread_parts
from app.pipeline.extract_text import (
    extract_text,
    get_transcription,
    get_transcription_segments,
)
from app.pipeline.financial_route import (
    detect_financial_route,
    refusal_message,
)
from app.pipeline.pdf_extraction import PdfExtractionProgress
from app.pipeline.generate_document_summary import generate_document_summary
from app.pipeline.generate_summaries import generate_summaries
from app.pipeline.link_transaction_parties import link_transaction_parties
from app.pipeline.resolve_entities import resolve_entities
from app.pipeline.resolve_relationships import resolve_relationships
from app.pipeline.write_graph import write_graph
from app.services.ai_budget import hold_if_reached
from app.services.credit_refusal import credit_refusal_provider, hold_for_credit
from app.services.ingestion_checkpoints import IngestionPaused
from app.services.cost_tracking import ingestion_cost_context
from app.services.ai_model_policy import get_ai_runtime_snapshot, load_ai_model_policy
from app.services.evidence_document_text import store_photo_data, store_reading, upsert_evidence_document_text
from app.services.evidence_table_geometry import replace_evidence_table_geometry
from app.services.redis_client import publish_progress
from app.services.pipeline_run_state import (
    add_embedding_skips,
    add_verification_quality,
    build_extraction_quality_report,
    transition_chunk_publication,
    transition_pipeline_state,
)
from app.services.chunk_publication import publish_chunk_revision
from app.services.ingestion_control import begin_publication
from app.services.embedding_refusal import chunk_progress_message, start_collecting_skipped
from app.services.claim_ledger import (
    attach_claim_ids,
    compile_grounded_claims,
    persist_grounded_claims,
)
from app.pipeline.verify_claims import verify_grounded_claims

logger = logging.getLogger(__name__)


async def _update_job(
    job: Job,
    status: JobStatus,
    progress: float,
    db: AsyncSession,
    message: str = "",
    error_message: str | None = None,
) -> None:
    job.status = status
    job.progress = progress
    if error_message is not None:
        job.error_message = error_message
    job.pipeline_state = transition_pipeline_state(
        getattr(job, "pipeline_state", None),
        stage=status.value,
        message=message,
        error=error_message,
    )
    await db.commit()
    payload = {
        "job_id": str(job.id),
        "status": status.value,
        "progress": progress,
        "message": message,
    }
    if error_message is not None:
        payload["error_message"] = error_message
    await publish_progress(str(job.id), payload)


async def run_pipeline(job_id: str, db: AsyncSession) -> None:
    await load_ai_model_policy(db)
    result = await db.execute(select(Job).where(Job.id == job_id))
    job = result.scalar_one()
    await hold_if_reached(job.case_id, Job.id == job.id)
    job.pipeline_state = dict(getattr(job, "pipeline_state", None) or {})
    job.pipeline_state["ai_runtime"] = get_ai_runtime_snapshot()
    await db.commit()

    skipped_steps = start_collecting_skipped()
    try:
        from app.services.graph_identity import ensure_identity_indexes
        await ensure_identity_indexes()
        # Pre-stage: is this a bank file the ledger reads directly?  Before the
        # cost context opens, so a job about to be turned away does not leave an
        # ingestion cost record behind for work nobody did, and before any text
        # is extracted, because extracting it is the thing being prevented.
        route = await asyncio.to_thread(detect_financial_route, job.file_path)
        routed_state = dict(getattr(job, "pipeline_state", None) or {})
        routed_state["financial_route"] = route.as_state()
        job.pipeline_state = routed_state
        await db.commit()

        if route.is_native:
            logger.warning(
                "Job %s is a %s bank file; refusing the document pipeline",
                job_id,
                route.detected_format,
            )
            await _update_job(
                job,
                JobStatus.FAILED,
                0.0,
                db,
                "Belongs to the financial ledger",
                error_message=refusal_message(route, job.file_name),
            )
            # Returned, not raised: arq retries what is raised to it, and a
            # file's format is the same on the second attempt as the first.
            return

        async with ingestion_cost_context(
            case_id=job.case_id,
            requested_by_user_id=str(job.requested_by_user_id) if job.requested_by_user_id else None,
            engine_job_id=str(job.id),
            source_evidence_file_id=str(job.source_evidence_file_id) if job.source_evidence_file_id else None,
            description=f"Evidence ingestion: {job.file_name}",
            extra_metadata={
                "file_name": job.file_name,
                "pipeline_scope": "single_job",
                "ai_runtime": get_ai_runtime_snapshot(),
            },
        ):
            # Stage 1: Text extraction -> 0-15%
            await _update_job(job, JobStatus.EXTRACTING_TEXT, 0.0, db, "Extracting text...")

            async def report_pdf_progress(update: PdfExtractionProgress) -> None:
                if update.total > 0:
                    fraction = min(1.0, max(0.0, update.completed / update.total))
                    progress = 0.02 + (0.12 * fraction)
                else:
                    progress = 0.02
                await _update_job(
                    job,
                    JobStatus.EXTRACTING_TEXT,
                    progress,
                    db,
                    update.message,
                )

            from app.pipeline.audio_review import ingestion_document
            doc = await ingestion_document(
                job.id, job.file_path, job.file_name, job.case_id, job.source_evidence_file_id,
                revision_id=(job.pipeline_state or {}).get('transcript_revision_id'),
                extractor=extract_text,
                supplied=(job.pipeline_state or {}).get('supplied_reading'),
                progress_callback=report_pdf_progress,
            )
            if doc.metadata.get('transcript_revision_id'):
                job.pipeline_state = {**job.pipeline_state, 'transcript_revision_id': doc.metadata['transcript_revision_id'],
                    'transcript_input_format': doc.metadata.get('transcript_input_format')}
            if job.source_evidence_file_id:
                await store_reading(db, evidence_file_id=job.source_evidence_file_id, engine_job_id=job.id, doc=doc)
            chunk_evidence_file_id = str(job.source_evidence_file_id or job.id)
            chunk_revision_id = get_document_revision_id(doc)
            if job.source_evidence_file_id:
                await upsert_evidence_document_text(
                    db,
                    evidence_file_id=job.source_evidence_file_id,
                    engine_job_id=job.id,
                    doc=doc,
                )
                # What the photo's own data says (date taken, place, camera) is kept on the evidence file.
                await store_photo_data(db, evidence_file_id=job.source_evidence_file_id, doc=doc)
                # Geometry is auxiliary to the job: a failure here costs the
                # click-through highlight, not the text or the transactions,
                # so it is logged rather than allowed to fail the ingestion.
                try:
                    geometry = await replace_evidence_table_geometry(
                        db,
                        evidence_file_id=job.source_evidence_file_id,
                        engine_job_id=job.id,
                        metadata=doc.metadata,
                    )
                except Exception:
                    logger.exception(
                        "Table geometry persistence failed for job %s", job.id
                    )
                    # The session is shared with the rest of the pipeline; a
                    # half-done geometry transaction must not poison the next
                    # commit.  The document text above already committed, so
                    # nothing else is lost by rolling back.
                    await db.rollback()
                else:
                    if geometry.entries_invalid:
                        logger.warning(
                            "Table geometry for job %s: %d malformed entries not stored",
                            job.id,
                            geometry.entries_invalid,
                        )
            job.transcription = get_transcription(doc)
            job.transcription_segments = get_transcription_segments(doc)
            await _update_job(job, JobStatus.EXTRACTING_TEXT, 0.15, db, "Text extracted")

            # Stage 1.5: Document summary -> 15-20%
            await _update_job(job, JobStatus.EXTRACTING_TEXT, 0.15, db, "Generating document summary...")
            enriched_context = build_enriched_context(
                job.folder_context,
                job.sibling_files,
                job.llm_profile or "",
                job.file_name,
            )
            summary_context = job.effective_context or enriched_context
            doc_summary = await generate_document_summary(
                doc,
                job.file_name,
                case_context=summary_context,
                mandatory_instructions=job.effective_mandatory_instructions or [],
                special_entity_types=job.effective_special_entity_types or [],
            )
            job.document_summary = doc_summary
            await _update_job(
                job,
                JobStatus.EXTRACTING_TEXT,
                0.20,
                db,
                "Document summary " + ("generated" if doc_summary else "skipped"),
            )
            logger.info("Document summary for %s: %s", job.file_name, "generated" if doc_summary else "skipped/failed")

            # Stage 2: Chunking & embedding -> 20-30%
            await _update_job(job, JobStatus.CHUNKING, 0.20, db, "Chunking document...")
            chunks = await chunk_and_embed(
                doc,
                job.case_id,
                str(job.id),
                job.file_name,
                evidence_file_id=chunk_evidence_file_id,
                revision_id=chunk_revision_id,
            )
            if chunks:
                job.pipeline_state = transition_chunk_publication(
                    getattr(job, "pipeline_state", None),
                    publication_state="staged",
                    evidence_file_id=chunk_evidence_file_id,
                    revision_id=chunk_revision_id,
                    file_name=job.file_name,
                )
            await _update_job(job, JobStatus.CHUNKING, 0.30, db, chunk_progress_message(chunks))

            # Stage 3: Entity & relationship extraction -> 30-55%
            await _update_job(job, JobStatus.EXTRACTING_ENTITIES, 0.30, db, "Extracting entities...")
            unread_parts: list[dict] = []
            raw_entities, raw_rels = await extract_entities_and_relationships(
                chunks,
                summary_context,
                job.file_name,
                mandatory_instructions=job.effective_mandatory_instructions or [],
                special_entity_types=job.effective_special_entity_types or [],
                unread=unread_parts,
            )
            verification = None
            if settings.claim_verification_enabled:
                verification = await verify_grounded_claims(raw_entities, raw_rels)
            job.quality_report = with_unread_parts(build_extraction_quality_report(
                entities=raw_entities,
                relationships=raw_rels,
                chunk_count=len(chunks),
                document_metadata=doc.metadata,
            ), unread_parts, len(chunks))
            if job.source_evidence_file_id:
                claims = compile_grounded_claims(
                    entities=raw_entities,
                    relationships=raw_rels,
                    case_id=job.case_id,
                    evidence_file_id=str(job.source_evidence_file_id),
                    revision_id=chunk_revision_id,
                    engine_job_id=str(job.id),
                )
                attach_claim_ids(raw_entities, raw_rels, claims)
                await persist_grounded_claims(db, claims)
                job.quality_report = {
                    **job.quality_report,
                    "grounded_claim_count": len(claims),
                }
            if verification is not None:
                job.quality_report = add_verification_quality(
                    job.quality_report,
                    verification.quality_metadata(),
                )
                raw_entities, raw_rels = verification.projection_inputs()
            await _update_job(
                job,
                JobStatus.EXTRACTING_ENTITIES,
                0.55,
                db,
                f"Extracted {len(raw_entities)} entities, {len(raw_rels)} relationships",
            )

            # Stage 3.5: Entity consolidation -> 55-60%
            await _update_job(job, JobStatus.EXTRACTING_ENTITIES, 0.55, db, "Consolidating entities...")
            raw_entities, raw_rels = await consolidate_entities(raw_entities, raw_rels)
            await _update_job(job, JobStatus.EXTRACTING_ENTITIES, 0.60, db, "Entities consolidated")

            # Stage 4: Entity resolution / deduplication -> 60-70%
            await _update_job(job, JobStatus.RESOLVING_ENTITIES, 0.60, db, "Resolving entities...")
            from app.pipeline.transcript_replacement import load_retired_claims
            retired_claims = await load_retired_claims(job.case_id,
                {str(job.source_evidence_file_id): chunk_revision_id}
                if job.source_evidence_file_id and doc.metadata.get('transcript_revision_id') else {})
            replacement = {'retired_claims': retired_claims} if retired_claims else {}
            resolved_ents, resolved_rels = await resolve_entities(raw_entities, raw_rels, job.case_id, **replacement)
            await _update_job(
                job,
                JobStatus.RESOLVING_ENTITIES,
                0.70,
                db,
                f"Resolved to {len(resolved_ents)} entities",
            )

            # Stage 5: Relationship deduplication -> 70-75%
            await _update_job(job, JobStatus.RESOLVING_RELATIONSHIPS, 0.70, db, "Deduplicating relationships...")
            resolved_rels = await resolve_relationships(resolved_rels, resolved_ents)
            resolved_rels = link_transaction_parties(resolved_ents, resolved_rels)
            await _update_job(
                job,
                JobStatus.RESOLVING_RELATIONSHIPS,
                0.75,
                db,
                f"Deduplicated to {len(resolved_rels)} relationships",
            )

            # Stage 6: Generate entity summaries -> 75-85%
            await _update_job(job, JobStatus.GENERATING_SUMMARIES, 0.75, db, "Generating entity summaries...")
            resolved_ents = await generate_summaries(resolved_ents, resolved_rels)
            await _update_job(job, JobStatus.GENERATING_SUMMARIES, 0.85, db, "Summaries generated")

            # Stage 7: Write to Neo4j + embed for RAG -> 85-100%
            await begin_publication([job.id])
            await db.refresh(job)  # it wrote pipeline_state in its own session; _update_job rewrites the whole value
            await _update_job(job, JobStatus.WRITING_GRAPH, 0.85, db, "Writing graph...")
            await write_graph(resolved_ents, resolved_rels, job.case_id, str(job.id), **replacement)
            if skipped_steps:
                job.quality_report = add_embedding_skips(job.quality_report, skipped_steps)
            if not chunks:
                from app.pipeline.audio_review import publish_audio_document_text
                await publish_audio_document_text(job, db)
            job.entity_count = len(resolved_ents)
            job.relationship_count = len(resolved_rels)
            if chunks:
                job.pipeline_state = transition_chunk_publication(
                    job.pipeline_state,
                    publication_state="ready",
                )
                await db.commit()
                try:
                    await publish_chunk_revision(job, db)
                except Exception:
                    logger.warning(
                        "Chunk publication queued for recovery for job %s",
                        job.id,
                    )
                    await _update_job(
                        job,
                        JobStatus.WRITING_GRAPH,
                        0.95,
                        db,
                        "Graph written; search-index publication queued for automatic retry",
                    )
                    return

        job.status = JobStatus.COMPLETED
        job.progress = 1.0
        job.pipeline_state = transition_pipeline_state(
            getattr(job, "pipeline_state", None),
            stage=JobStatus.COMPLETED.value,
            message="Processing complete",
        )
        await db.commit()
        await publish_progress(
            str(job.id),
            {
                "job_id": str(job.id),
                "status": JobStatus.COMPLETED.value,
                "progress": 1.0,
                "message": "Processing complete",
                "entity_count": len(resolved_ents),
                "relationship_count": len(resolved_rels),
                "document_summary": doc_summary,
            },
        )
    except asyncio.CancelledError:
        # arq cancels the task on job_timeout / shutdown; CancelledError inherits
        # from BaseException, not Exception, so the broader handler below misses
        # it and the row would otherwise stay in its last intermediate status
        # (the "zombie ingestion" failure mode). Mark failed, then re-raise to
        # honor cooperative cancellation.
        logger.warning("Pipeline interrupted for job %s at %s", job_id, job.status)
        try:
            await _update_job(
                job,
                JobStatus.FAILED,
                job.progress,
                db,
                "Interrupted (worker timeout or shutdown)",
                error_message=f"Job interrupted (worker timeout or shutdown) during '{job.status.value}'.",
            )
        except Exception:
            logger.exception("Failed to mark job %s as failed during cancellation", job_id)
        raise
    except Exception as e:
        provider = credit_refusal_provider(e)
        if provider:
            # No credit says nothing about the file: the job is held (paused, resumable), never failed.
            await hold_for_credit(job.case_id, Job.id == job.id, provider)
            raise IngestionPaused() from e
        logger.exception("Pipeline failed for job %s", job_id)
        await _update_job(
            job,
            JobStatus.FAILED,
            job.progress,
            db,
            f"Failed: {failure_reason(e)}",
            error_message=failure_reason(e),
        )
        raise
