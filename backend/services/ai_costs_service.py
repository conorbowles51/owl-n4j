from __future__ import annotations

import fnmatch
import logging
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from services import local_models
from postgres.models.ai_pricing_rate import AIPricingRate
from postgres.models.cost_record import CostJobType, CostRecord

logger = logging.getLogger(__name__)


class CostOperationKind:
    CHAT_COMPLETION = "chat_completion"
    EMBEDDING = "embedding"
    TRANSCRIPTION = "transcription"
    VISION = "vision"


class BillingBasis:
    INPUT_OUTPUT_TOKENS = "input_output_tokens"
    INPUT_TOKENS = "input_tokens"
    DURATION_MINUTES = "duration_minutes"


@dataclass
class UsageMetrics:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    duration_seconds: float | None = None


@dataclass
class AICostContext:
    job_type: CostJobType
    case_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    description: str | None = None
    engine_job_id: str | None = None
    evidence_file_id: uuid.UUID | None = None
    extra_metadata: dict[str, Any] | None = None
    # Each completed model call under this context writes its own cost record (see record_metered_call).
    meter_calls: bool = False


_current_cost_context: ContextVar[AICostContext | None] = ContextVar(
    "backend_ai_cost_context",
    default=None,
)


def _as_decimal(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    return Decimal(str(value))


def _matching_score(pattern: str, model_id: str, priority: int) -> tuple[int, int, int]:
    wildcard_penalty = pattern.count("*") + pattern.count("?")
    exact_match = 1 if pattern == model_id else 0
    return (exact_match, len(pattern) - wildcard_penalty, priority)


def _normalize_usage(
    *,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    total_tokens: int | None = None,
    duration_seconds: float | None = None,
) -> UsageMetrics:
    resolved_total = total_tokens
    if resolved_total is None and prompt_tokens is not None and completion_tokens is not None:
        resolved_total = prompt_tokens + completion_tokens
    return UsageMetrics(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=resolved_total,
        duration_seconds=duration_seconds,
    )


@contextmanager
def ai_cost_context(
    *,
    job_type: CostJobType,
    case_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    description: str | None = None,
    engine_job_id: str | None = None,
    evidence_file_id: uuid.UUID | None = None,
    extra_metadata: dict[str, Any] | None = None,
    meter_calls: bool = False,
):
    previous = _current_cost_context.get()
    merged = AICostContext(
        job_type=job_type,
        case_id=case_id if case_id is not None else (previous.case_id if previous else None),
        user_id=user_id if user_id is not None else (previous.user_id if previous else None),
        description=description or (previous.description if previous else None),
        engine_job_id=engine_job_id if engine_job_id is not None else (previous.engine_job_id if previous else None),
        evidence_file_id=evidence_file_id if evidence_file_id is not None else (previous.evidence_file_id if previous else None),
        extra_metadata={
            **(previous.extra_metadata or {} if previous else {}),
            **(extra_metadata or {}),
        }
        or None,
        meter_calls=meter_calls or bool(previous and previous.meter_calls),
    )
    token = _current_cost_context.set(merged)
    try:
        yield merged
    finally:
        _current_cost_context.reset(token)


def get_current_ai_cost_context() -> AICostContext | None:
    return _current_cost_context.get()


def resolve_pricing_rate(
    db: Session,
    *,
    provider: str,
    model_id: str,
    operation_kind: str,
    as_of: date | None = None,
) -> AIPricingRate | None:
    today = as_of or date.today()
    candidates = (
        db.query(AIPricingRate)
        .filter(AIPricingRate.provider == provider)
        .filter(AIPricingRate.operation_kind == operation_kind)
        .filter(AIPricingRate.effective_from <= today)
        .filter(
            (AIPricingRate.effective_to.is_(None))
            | (AIPricingRate.effective_to >= today)
        )
        .all()
    )
    matches = [
        rate
        for rate in candidates
        if fnmatch.fnmatch(model_id, rate.model_pattern)
    ]
    if not matches:
        return None
    matches.sort(
        key=lambda rate: (
            _matching_score(rate.model_pattern, model_id, rate.priority),
            rate.effective_from,
        ),
        reverse=True,
    )
    return matches[0]


# DeepSeek's published prices, USD per million tokens, read from https://api-docs.deepseek.com/quick_start/pricing on
# 2026-11-10: (cache hit, cache miss, output) at off-peak; peak is double ("Off-peak rates are half of the peak rates").
# Peak: 01:00-04:00 and 06:00-10:00 UTC, Monday to Friday. Chinese public holidays are off-peak too; this table does
# not know them, so a call on one is priced at peak (too high, never too low). The rate table's DeepSeek rows
# (deepseek_docs_2026_08_07: 0.435 in, 0.87 out for v4-pro) know no cache price and are out of date.
DEEPSEEK_PUBLISHED_VERSION = "deepseek_published_2026_11_10"
DEEPSEEK_PUBLISHED_OFFPEAK = (
    ("deepseek-v4-pro", (Decimal("0.022"), Decimal("0.66"), Decimal("1.98"))),
    # deepseek-v4-flash is a retired name, "billed at the Flash price".
    ("deepseek-v4-flash", (Decimal("0.003"), Decimal("0.15"), Decimal("0.6"))),
    ("deepseek-flash", (Decimal("0.003"), Decimal("0.15"), Decimal("0.6"))),
)
DEEPSEEK_PEAK_HOURS = ((1, 4), (6, 10))


def deepseek_peak(at: datetime) -> bool:
    """True when ``at`` (UTC) falls in DeepSeek's peak hours."""
    if at.tzinfo is not None:
        from datetime import timezone
        at = at.astimezone(timezone.utc)
    return at.weekday() < 5 and any(start <= at.hour < end for start, end in DEEPSEEK_PEAK_HOURS)


def deepseek_published_cost(model_id: str, *, prompt_tokens: int | None, cache_hit_tokens: int | None,
                            cache_miss_tokens: int | None, completion_tokens: int | None,
                            at: datetime | None = None) -> Decimal | None:
    """One DeepSeek call priced at the published rates, cache hits and misses apart. None for a model the table does
    not list. Prompt tokens DeepSeek did not report as hit or miss are priced as misses."""
    rates = next((r for prefix, r in DEEPSEEK_PUBLISHED_OFFPEAK if (model_id or "").startswith(prefix)), None)
    if rates is None:
        return None
    from datetime import timezone
    factor = Decimal(2) if deepseek_peak(at or datetime.now(timezone.utc)) else Decimal(1)
    hit = int(cache_hit_tokens or 0)
    miss = int(cache_miss_tokens) if cache_miss_tokens is not None else max(int(prompt_tokens or 0) - hit, 0)
    million = Decimal("1000000")
    return factor * (Decimal(hit) * rates[0] + Decimal(miss) * rates[1]
                     + Decimal(int(completion_tokens or 0)) * rates[2]) / million


def deepseek_published_cost_by_call(model_id: str, steps: list | None, times: list | None) -> Decimal | None:
    """A run of DeepSeek calls priced call by call, each at the hour its answer came back: ``steps`` holds each call's
    [prompt tokens, of them cache hits (None: not reported, priced as misses), completion tokens] and ``times`` when
    it came back (ISO, UTC; None: not marked, priced at the current hour). None when no call is marked or the lists
    do not line up, so the caller prices the run's totals as before. A run recorded once at its end, priced at that
    hour, overstated a run that started off-peak and ended in peak hours (17 Nov 2026: $9.74 at peak for two runs
    from 00:23 to 01:25 UTC), and understated one the other way round."""
    if not steps or not times or len(steps) != len(times) or not any(times):
        return None
    total = Decimal(0)
    for step, when in zip(steps, times):
        at = None
        if when:
            try:
                at = datetime.fromisoformat(str(when))
            except ValueError:
                at = None
        prompt, hit, completion = (list(step) + [None, None, None])[:3]
        cost = deepseek_published_cost(model_id, prompt_tokens=prompt, cache_hit_tokens=hit, cache_miss_tokens=None,
                                       completion_tokens=completion, at=at)
        if cost is None:
            return None
        total += cost
    return total


def calculate_cost(rate: AIPricingRate | None, usage: UsageMetrics) -> Decimal:
    if rate is None:
        return Decimal("0")

    if rate.billing_basis == BillingBasis.INPUT_OUTPUT_TOKENS:
        prompt = usage.prompt_tokens or 0
        completion = usage.completion_tokens or 0
        prompt_cost = (Decimal(prompt) / Decimal("1000000")) * _as_decimal(rate.input_cost_per_million)
        completion_cost = (Decimal(completion) / Decimal("1000000")) * _as_decimal(rate.output_cost_per_million)
        return prompt_cost + completion_cost

    if rate.billing_basis == BillingBasis.INPUT_TOKENS:
        input_tokens = usage.prompt_tokens if usage.prompt_tokens is not None else (usage.total_tokens or 0)
        return (Decimal(input_tokens) / Decimal("1000000")) * _as_decimal(rate.input_cost_per_million)

    if rate.billing_basis == BillingBasis.DURATION_MINUTES:
        if usage.duration_seconds is None:
            return Decimal("0")
        return (Decimal(str(usage.duration_seconds)) / Decimal("60")) * _as_decimal(rate.duration_cost_per_minute)

    return Decimal("0")


def record_cost(
    *,
    db: Session,
    job_type: CostJobType,
    provider: str,
    model_id: str,
    operation_kind: str,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    total_tokens: int | None = None,
    duration_seconds: float | None = None,
    case_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    agent_run_id: uuid.UUID | None = None,
    engine_job_id: str | None = None,
    evidence_file_id: uuid.UUID | None = None,
    description: str | None = None,
    extra_metadata: dict[str, Any] | None = None,
    priced_usd: float | None = None,
    pricing_version: str | None = None,
    prompt_cache_hit_tokens: int | None = None,
    prompt_cache_miss_tokens: int | None = None,
    call_steps: list | None = None,
    call_times: list | None = None,
) -> CostRecord:
    """``priced_usd``: the caller's own price for this call, with its ``pricing_version``, for spend priced outside the
    rate table (the statement page reader's). Without it the rate table prices the call.

    ``prompt_cache_hit_tokens`` / ``prompt_cache_miss_tokens``: what DeepSeek reported of the prompt as read from its
    cache. Kept on the record (extra_metadata); a DeepSeek chat call that reports them is priced at DeepSeek's
    published rates, hits and misses apart (DEEPSEEK_PUBLISHED_VERSION).

    ``call_steps`` / ``call_times``: a record for several calls (an agent run) with each call's tokens and when it
    came back; a DeepSeek run is then priced call by call at each call's hour (deepseek_published_cost_by_call)."""
    usage = _normalize_usage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        duration_seconds=duration_seconds,
    )
    rate = resolve_pricing_rate(
        db,
        provider=provider,
        model_id=model_id,
        operation_kind=operation_kind,
    )
    cost_usd = calculate_cost(rate, usage) if priced_usd is None else priced_usd
    published = None
    if (priced_usd is None and provider == "deepseek" and operation_kind == CostOperationKind.CHAT_COMPLETION
            and prompt_cache_hit_tokens is not None):
        published = deepseek_published_cost_by_call(model_id, call_steps, call_times)
        if published is None:
            published = deepseek_published_cost(model_id, prompt_tokens=usage.prompt_tokens,
                                                cache_hit_tokens=prompt_cache_hit_tokens,
                                                cache_miss_tokens=prompt_cache_miss_tokens,
                                                completion_tokens=usage.completion_tokens)
        if published is not None:
            cost_usd = published

    payload = dict(extra_metadata or {})
    if provider == local_models.PROVIDER:
        # A model on this machine costs nothing to ask; its exact digest and settings let the call be run again.
        cost_usd = 0
        payload.update(local_models.run_record(model_id))
    if prompt_cache_hit_tokens is not None:
        payload["prompt_cache_hit_tokens"] = int(prompt_cache_hit_tokens)
        payload["prompt_cache_miss_tokens"] = (int(prompt_cache_miss_tokens) if prompt_cache_miss_tokens is not None
                                               else max(int(usage.prompt_tokens or 0) - int(prompt_cache_hit_tokens), 0))
    if usage.duration_seconds is not None:
        payload.setdefault("duration_seconds", usage.duration_seconds)

    cost_record = CostRecord(
        job_type=job_type.value,
        provider=provider,
        model_id=model_id,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        total_tokens=usage.total_tokens,
        cost_usd=float(cost_usd),
        operation_kind=operation_kind,
        engine_job_id=engine_job_id,
        evidence_file_id=evidence_file_id,
        pricing_version=(DEEPSEEK_PUBLISHED_VERSION if published is not None
                         else pricing_version or (rate.pricing_version if rate else None)),
        case_id=case_id,
        user_id=user_id,
        agent_run_id=agent_run_id,
        description=description,
        extra_metadata=payload or None,
    )
    db.add(cost_record)
    try:
        db.flush()
    except Exception as exc:
        # A read-only session (the build jobs' checks) refuses the record but the call was billed: keep it for the
        # server to write (services.cost_spool). The caller sees the refusal as before.
        from services.cost_spool import is_read_only_refusal, spool_record
        if is_read_only_refusal(exc):
            spool_record(cost_record)
        raise
    db.refresh(cost_record)
    return cost_record


SERVER_PROCESS_ROLES = frozenset({'web', 'case-export', 'phone-sweep', 'prepare'})


def call_origin(role: str | None = None) -> str:
    """``build_jobs`` for a model call made by a script run by hand on the server (the build jobs' tests, checks and
    measurements; postgres.session.process_role), else ``unattributed``: the app itself, with no case or person."""
    if role is None:
        from postgres.session import process_role
        role = process_role()
    return 'unattributed' if role in SERVER_PROCESS_ROLES else 'build_jobs'


def unattributed_context() -> AICostContext:
    origin = call_origin()
    return AICostContext(
        job_type=CostJobType.AI_ASSISTANT, case_id=None, user_id=None,
        description='Tests by the build jobs' if origin == 'build_jobs' else 'Not tied to a case',
        engine_job_id=None, evidence_file_id=None, extra_metadata={'origin': origin}, meter_calls=True)


def record_metered_call(provider: str, model_id: str, usage: dict[str, Any] | None) -> None:
    """Write one cost record for one model call made under ``ai_cost_context(meter_calls=True)``.

    Before this, a model call wrote a record only if its caller remembered to: 16 kinds of call wrote none. The write
    has its own session, so it never joins the caller's transaction, and a failure loses the record, never the answer."""
    context = _current_cost_context.get()
    if not usage:
        return
    if context is None:
        # No caller named the work: still billed, so still recorded (lx-credits: 15 to 30 Nov 2026, $69.24 of
        # $207.18 DeepSeek charged had no record), marked for the AI costs page (services.spend_origin).
        context = unattributed_context()
    elif not context.meter_calls:
        return
    try:
        from postgres.session import get_background_session

        with get_background_session() as db:
            record_cost(
                db=db,
                job_type=context.job_type,
                provider=provider,
                model_id=model_id,
                operation_kind=CostOperationKind.CHAT_COMPLETION,
                prompt_tokens=usage.get("prompt_tokens"),
                completion_tokens=usage.get("completion_tokens"),
                total_tokens=usage.get("total_tokens"),
                prompt_cache_hit_tokens=usage.get("prompt_cache_hit_tokens"),
                prompt_cache_miss_tokens=usage.get("prompt_cache_miss_tokens"),
                case_id=context.case_id,
                user_id=context.user_id,
                description=context.description,
                extra_metadata=context.extra_metadata,
            )
    except Exception:  # noqa: BLE001
        logger.warning("Model call cost was not recorded (%s %s)", provider, model_id, exc_info=True)


def normalize_openai_usage(usage: Any) -> UsageMetrics:
    if usage is None:
        return UsageMetrics()

    if isinstance(usage, dict):
        prompt_tokens = usage.get("prompt_tokens") or usage.get("input_tokens")
        completion_tokens = usage.get("completion_tokens") or usage.get("output_tokens")
        total_tokens = usage.get("total_tokens")
        duration_seconds = (
            usage.get("duration_seconds")
            or usage.get("seconds")
            or usage.get("audio_duration_seconds")
        )
        return _normalize_usage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            duration_seconds=duration_seconds,
        )

    prompt_tokens = getattr(usage, "prompt_tokens", None)
    completion_tokens = getattr(usage, "completion_tokens", None)
    input_tokens = getattr(usage, "input_tokens", None)
    output_tokens = getattr(usage, "output_tokens", None)
    total_tokens = getattr(usage, "total_tokens", None)
    duration_seconds = (
        getattr(usage, "duration_seconds", None)
        or getattr(usage, "seconds", None)
        or getattr(usage, "audio_duration_seconds", None)
    )
    return _normalize_usage(
        prompt_tokens=prompt_tokens if prompt_tokens is not None else input_tokens,
        completion_tokens=completion_tokens if completion_tokens is not None else output_tokens,
        total_tokens=total_tokens,
        duration_seconds=duration_seconds,
    )
