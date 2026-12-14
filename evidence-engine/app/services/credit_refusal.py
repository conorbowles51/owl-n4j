"""A paid model service refusing for lack of credit: the work waits, nothing fails (lx-credits).

On 30 Nov 2026 DeepSeek answered every call with 402 Payment Required. Each file of the batch then failed with the raw
HTTP text, the batch-wide steps failed every file that had been read, and some steps went on without the model (a page
left unread, a summary missing). Credit running out says nothing about the files, so here it is not a failure:

* the batch stops cleanly where it is (files being read stop at their next model call, files not started never start),
  its rows are paused and resumable with a plain sentence saying which service ran out and what to do;
* the refusal is recorded in ``service_health_states`` (service ``credit:<provider>``) so the screens can say so;
* ``resume_credit_holds`` (a cron on every general worker) asks the provider whether credit is back, without spending,
  and resumes every batch held for it. Resume reuses every saved model answer.

Anything else (a bad request, a rate limit, a bug) keeps its old path.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx
from sqlalchemy import select, text, update

from app.dependencies import async_session
from app.models.job import Job, JobStatus

logger = logging.getLogger(__name__)

# The first words of the sentence on every row held for credit; the resume sweep finds the rows by it.
HOLD_PREFIX = "Held: no credit"
SERVICE_PREFIX = "credit:"
_PROVIDERS = {"api.deepseek.com": "DeepSeek", "api.openai.com": "OpenAI"}
_SERVICE_WORDS = {"DeepSeek": "the writing service that reads documents and writes summaries",
                  "OpenAI": "the service for search, pictures and transcription"}


# Providers whose balance can be asked without spending, so their held work resumes by itself.
AUTOMATIC_RESUME = frozenset({"DeepSeek"})


class CreditRefused(Exception):
    """Raised in place of a provider's refusal for lack of credit, so every step treats it alike."""

    def __init__(self, provider: str, detail: str = ""):
        super().__init__(f"{provider} has no credit left ({detail})" if detail else f"{provider} has no credit left")
        self.provider = provider


def _chain(exc: BaseException | None):
    seen: set[int] = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def credit_refusal_provider(exc: BaseException | None) -> str | None:
    """The provider that refused for lack of credit, anywhere in the exception's chain, else None."""
    for item in _chain(exc):
        if isinstance(item, CreditRefused):
            return item.provider
        response = getattr(item, "response", None)
        status = getattr(response, "status_code", None)
        host = ""
        try:
            host = response.request.url.host if response is not None else ""
        except Exception:  # noqa: BLE001 - a response built without a request
            host = ""
        provider = _PROVIDERS.get(host, "")
        if status == 402:
            return provider or "The AI service"
        code = getattr(item, "code", None)
        # Some errors (chromadb's ChromaError) have code() as a method: only a text code counts, so the
        # real error is never replaced by a TypeError raised here.
        body = (code if isinstance(code, str) else "", str(item))
        if "insufficient_quota" in body[0] or "insufficient_quota" in body[1] or "Insufficient Balance" in body[1]:
            return provider or ("OpenAI" if "quota" in body[1] else "DeepSeek")
    return None


def reraise_if_credit(exc: BaseException) -> None:
    """For a step that carries on without the model: a credit refusal must stop the work instead."""
    provider = credit_refusal_provider(exc)
    if provider:
        raise CreditRefused(provider, type(exc).__name__) from exc


def hold_sentence(provider: str) -> str:
    words = _SERVICE_WORDS.get(provider, "a paid AI service")
    return (f"{HOLD_PREFIX}. {provider}, {words}, has run out of credit. Nothing is lost and nothing failed: "
            "these files wait. "
            + (f"Add credit to the {provider} account; the files start again by themselves within 10 minutes, "
               "or press Resume." if provider in AUTOMATIC_RESUME
               else f"Add credit to the {provider} account, then press Resume."))


async def record_refusal(provider: str) -> None:
    """Say on the screens that this provider ran out. A report only: it never fails the work."""
    try:
        async with async_session() as db:
            await db.execute(text("""
                INSERT INTO service_health_states
                    (service, status, reason_code, reason, down_since, last_failure_at, failures_since_down,
                     backfill_pending, updated_at)
                VALUES (:service, 'down', 'no_credit', :reason, now(), now(), 1, false, now())
                ON CONFLICT (service) DO UPDATE SET
                    status = 'down', reason_code = 'no_credit', reason = :reason,
                    down_since = CASE WHEN service_health_states.status = 'down'
                                      THEN service_health_states.down_since ELSE now() END,
                    last_failure_at = now(),
                    failures_since_down = service_health_states.failures_since_down + 1,
                    updated_at = now()
            """), {"service": SERVICE_PREFIX + provider.lower(), "reason": f"{provider} has no credit left"})
            await db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("Could not record that %s ran out of credit", provider)


async def record_credit_back(provider: str) -> None:
    try:
        async with async_session() as db:
            await db.execute(text("""
                UPDATE service_health_states SET status = 'up', reason_code = NULL, reason = NULL,
                    last_success_at = now(), failures_since_down = 0, updated_at = now()
                WHERE service = :service
            """), {"service": SERVICE_PREFIX + provider.lower()})
            await db.commit()
    except Exception:  # noqa: BLE001
        logger.exception("Could not record that %s has credit again", provider)


async def hold_for_credit(case_id: str, predicate, provider: str) -> None:
    """Put the plain sentence on every unfinished row of this scope and record the refusal. The caller then raises
    IngestionPaused so run_controlled pauses the rows (paused, resumable, pending)."""
    reason = hold_sentence(provider)
    async with async_session() as db:
        await db.execute(update(Job).where(predicate, Job.case_id == case_id, Job.status != JobStatus.COMPLETED)
                         .values(error_message=reason))
        await db.commit()
    await record_refusal(provider)
    logger.warning("Holding work of case %s: %s ran out of credit", case_id, provider)


async def _provider_key(provider: str) -> str | None:
    from app.services.ai_model_policy import load_ai_model_policy, resolve_provider_api_key  # noqa: PLC0415
    async with async_session() as db:
        await load_ai_model_policy(db)
    return resolve_provider_api_key(provider.lower())


async def credit_available(provider: str, client: Any = None) -> bool | None:
    """True or False when the provider says, without spending; None when it cannot be asked (OpenAI has no free
    balance call: those batches resume with the Resume button)."""
    if provider not in AUTOMATIC_RESUME:
        return None
    try:
        key = await _provider_key(provider)
        if not key:
            return None
        own = client is None
        client = client or httpx.AsyncClient(timeout=20)
        try:
            response = await client.get("https://api.deepseek.com/user/balance",
                                        headers={"Authorization": "Bearer " + key, "Accept": "application/json"})
        finally:
            if own:
                await client.aclose()
        if response.status_code != 200:
            return None
        return bool(response.json().get("is_available"))
    except Exception:  # noqa: BLE001
        logger.exception("Could not ask %s for its balance", provider)
        return None


async def held_batches() -> dict[str, list[tuple[str, str]]]:
    """Batches held for credit, by provider: [(batch_id, one job id)]."""
    async with async_session() as db:
        rows = (await db.execute(select(Job.batch_id, Job.id, Job.error_message).where(
            Job.paused.is_(True), Job.status == JobStatus.PENDING, Job.error_message.like(HOLD_PREFIX + "%"),
            Job.batch_id.is_not(None)))).all()
    out: dict[str, list[tuple[str, str]]] = {}
    seen: set[str] = set()
    for batch_id, job_id, message in rows:
        if str(batch_id) in seen:
            continue
        seen.add(str(batch_id))
        provider = next((p for p in _SERVICE_WORDS if f"{HOLD_PREFIX}. {p}," in (message or "")), "DeepSeek")
        out.setdefault(provider, []).append((str(batch_id), str(job_id)))
    return out


async def resume_credit_holds(ctx: dict | None = None, *, resume=None) -> int:
    """Resume every batch held for credit once its provider has credit again. Returns how many were resumed.
    A cron on every general worker; two workers cannot both resume a batch (rows are locked and re-checked)."""
    if resume is None:
        from app.api.routes.jobs import resume_batch_of  # noqa: PLC0415 - the same path as the Resume button
        pool = (ctx or {}).get("redis")

        async def resume(job_id: str) -> int:
            return await resume_batch_of(job_id, pool)
    resumed = 0
    for provider, batches in (await held_batches()).items():
        if await credit_available(provider) is not True:
            continue
        await record_credit_back(provider)
        for batch_id, job_id in batches:
            try:
                await resume(job_id)
                resumed += 1
                logger.info("Credit is back at %s: resumed batch %s", provider, batch_id)
            except Exception:  # noqa: BLE001 - one batch that cannot resume leaves the others
                logger.exception("Could not resume batch %s after credit came back", batch_id)
    return resumed
