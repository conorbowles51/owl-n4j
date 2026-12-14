"""A paid service refusing for lack of credit holds the work; nothing fails (lx-credits).

Each test simulates the refusal live showed on 30 Nov 2026: DeepSeek answering 402 Payment Required.
"""
from __future__ import annotations

import uuid

import httpx
import openai
import pytest

from app.models.job import JobStatus
from app.pipeline import batch_orchestrator
from app.services import credit_refusal
from app.services.credit_refusal import CreditRefused, credit_refusal_provider, hold_sentence, reraise_if_credit
from app.services.ingestion_checkpoints import IngestionPaused
from tests.test_ingest_while_embeddings_refused import _batch_harness, _job, _staged


def payment_required() -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://api.deepseek.com/chat/completions")
    response = httpx.Response(402, request=request, json={"error": {"message": "Insufficient Balance"}})
    return httpx.HTTPStatusError("Client error '402 Payment Required' for url "
                                 "'https://api.deepseek.com/chat/completions'", request=request, response=response)


def too_many_requests() -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://api.deepseek.com/chat/completions")
    response = httpx.Response(429, request=request)
    return httpx.HTTPStatusError("Client error '429 Too Many Requests'", request=request, response=response)


def openai_no_quota() -> openai.RateLimitError:
    response = httpx.Response(429, request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"))
    return openai.RateLimitError("You exceeded your current quota", response=response,
                                 body={"code": "insufficient_quota"})


class _CodeMethodError(Exception):
    """Like chromadb's ChromaError: code is a method, not a text field."""

    def code(self) -> int:
        return 500


def test_an_error_whose_code_is_a_method_is_not_a_refusal_and_does_not_raise() -> None:
    # Live 14 Dec: a ChromaError 'pool timed out' was hidden behind "argument of type 'method' is not iterable".
    assert credit_refusal_provider(_CodeMethodError("Database error: pool timed out")) is None
    reraise_if_credit(_CodeMethodError("Database error: pool timed out"))


def test_only_running_out_of_credit_counts() -> None:
    assert credit_refusal_provider(payment_required()) == "DeepSeek"
    assert credit_refusal_provider(openai_no_quota()) == "OpenAI"
    wrapped = RuntimeError("summary failed")
    wrapped.__cause__ = payment_required()
    assert credit_refusal_provider(wrapped) == "DeepSeek"
    assert credit_refusal_provider(too_many_requests()) is None
    assert credit_refusal_provider(ValueError("a bug")) is None
    with pytest.raises(CreditRefused):
        reraise_if_credit(payment_required())
    reraise_if_credit(ValueError("a bug"))  # anything else is left to the step


def test_the_sentence_names_the_service_and_what_to_do() -> None:
    sentence = hold_sentence("DeepSeek")
    assert sentence.startswith(credit_refusal.HOLD_PREFIX)
    assert "DeepSeek" in sentence and "Add credit" in sentence and "nothing failed" in sentence
    assert "—" not in sentence and "402" not in sentence
    assert "by themselves" in sentence
    assert "then press Resume" in hold_sentence("OpenAI") and "by themselves" not in hold_sentence("OpenAI")


@pytest.mark.asyncio
async def test_a_402_holds_the_batch_and_fails_no_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Before: every file failed with the raw HTTP text (32 files on 1 Dec) and the batch-wide steps failed the rest."""
    first, second, third = (_job(uuid.uuid4(), f"file{n}.pdf") for n in range(3))
    started: list[str] = []
    held: list[tuple[str, str]] = []

    async def extract(job_id: uuid.UUID, _path: str, name: str, *_a: object, **_k: object) -> tuple:
        started.append(name)
        if job_id == first.id:
            raise payment_required()
        return _staged(job_id, name)

    async def hold(case_id: str, _predicate: object, provider: str) -> None:
        held.append((case_id, provider))

    statuses, db = _batch_harness(monkeypatch, [first, second, third], extract)
    monkeypatch.setattr(batch_orchestrator.settings, "batch_file_max_concurrency", 1)
    monkeypatch.setattr(batch_orchestrator, "hold_for_credit", hold)

    with pytest.raises(IngestionPaused):
        await batch_orchestrator.run_batch_pipeline("batch-1", "case-1", db)  # type: ignore[arg-type]

    assert held == [("case-1", "DeepSeek")]
    assert started == ["file0.pdf"]  # the files not yet started wait
    assert not [s for s in statuses if s[1] == JobStatus.FAILED]


@pytest.mark.asyncio
async def test_a_402_in_the_batch_wide_steps_holds_instead_of_failing_what_was_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    only = _job(uuid.uuid4(), "read.pdf")
    held: list[str] = []
    failed: list[str] = []

    async def extract(job_id: uuid.UUID, _path: str, name: str, *_a: object, **_k: object) -> tuple:
        return _staged(job_id, name)

    async def hold(_case_id: str, _predicate: object, provider: str) -> None:
        held.append(provider)

    async def force_fail(_batch_id: str, reason: str) -> None:
        failed.append(reason)

    async def refused(*_a: object, **_k: object) -> None:
        raise payment_required()

    statuses, db = _batch_harness(monkeypatch, [only], extract)
    monkeypatch.setattr(batch_orchestrator, "hold_for_credit", hold)
    monkeypatch.setattr(batch_orchestrator, "_force_fail_unfinished_batch_rows", force_fail)
    monkeypatch.setattr(batch_orchestrator, "_activate_chunk_revisions", refused)

    with pytest.raises(IngestionPaused):
        await batch_orchestrator.run_batch_pipeline("batch-1", "case-1", db)  # type: ignore[arg-type]

    assert held == ["DeepSeek"]
    assert failed == []
    assert not [s for s in statuses if s[1] == JobStatus.FAILED]


@pytest.mark.asyncio
async def test_held_batches_resume_when_credit_is_back_and_not_before(monkeypatch: pytest.MonkeyPatch) -> None:
    resumed: list[str] = []
    back: list[str] = []
    balance = {"is_available": False}

    async def held() -> dict:
        return {"DeepSeek": [("batch-1", "job-1"), ("batch-2", "job-2")]}

    async def available(provider: str) -> bool:
        return balance["is_available"]

    async def resume(job_id: str) -> int:
        resumed.append(job_id)
        return 1

    async def credit_back(provider: str) -> None:
        back.append(provider)

    monkeypatch.setattr(credit_refusal, "held_batches", held)
    monkeypatch.setattr(credit_refusal, "credit_available", available)
    monkeypatch.setattr(credit_refusal, "record_credit_back", credit_back)

    assert await credit_refusal.resume_credit_holds({}, resume=resume) == 0
    assert resumed == [] and back == []

    balance["is_available"] = True
    assert await credit_refusal.resume_credit_holds({}, resume=resume) == 2
    assert resumed == ["job-1", "job-2"] and back == ["DeepSeek"]


@pytest.mark.asyncio
async def test_the_balance_is_asked_without_spending(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(200, json={"is_available": True, "balance_infos": []})

    async def key(_provider: str) -> str:
        return "sk-test"

    monkeypatch.setattr(credit_refusal, "_provider_key", key)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert await credit_refusal.credit_available("DeepSeek", client) is True
    assert asked == ["https://api.deepseek.com/user/balance"]
    assert await credit_refusal.credit_available("OpenAI") is None  # no free balance call: Resume button
