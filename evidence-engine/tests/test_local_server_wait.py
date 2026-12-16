"""Background work waits for this machine's model server to come back instead of failing every file in flight."""
import io

import pytest

from app.services import openai_client
from services import local_models


@pytest.fixture
def pauses(monkeypatch):
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(openai_client.asyncio, "sleep", sleep)
    monkeypatch.setattr(local_models, "waits_for_server", lambda: [2.0, 4.0, 8.0, 16.0])
    return slept


def answering(monkeypatch, *outcomes):
    left = list(outcomes)

    async def once(url, model, **kwargs):
        outcome = left.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(openai_client, "_local_post_once", once)
    return left


@pytest.mark.asyncio
async def test_a_restarted_server_costs_a_wait_and_not_the_file(monkeypatch, pauses):
    away = local_models.LocalModelUnavailable("away")
    answering(monkeypatch, away, away, {"ok": True})
    assert await openai_client._local_post("http://m", "small") == {"ok": True}
    assert pauses == [2.0, 4.0]


@pytest.mark.asyncio
async def test_a_server_that_stays_away_fails_the_file_after_the_last_wait(monkeypatch, pauses):
    answering(monkeypatch, *[local_models.LocalModelUnavailable("away")] * 5)
    with pytest.raises(local_models.LocalModelUnavailable):
        await openai_client._local_post("http://m", "small")
    assert pauses == [2.0, 4.0, 8.0, 16.0]


@pytest.mark.asyncio
async def test_a_fault_the_server_answers_with_is_tried_three_times_in_all(monkeypatch, pauses):
    left = answering(monkeypatch, *[local_models.LocalModelUnavailable("500", answered=True)] * 5)
    with pytest.raises(local_models.LocalModelUnavailable):
        await openai_client._local_post("http://m", "small")
    assert len(left) == 2


@pytest.mark.asyncio
async def test_a_recording_is_sent_again_from_its_start(monkeypatch):
    sent = []

    class Client:
        def __init__(self, **kwargs): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *error): return None

        async def post(self, url, files):
            sent.append(files["file"][1].read())
            if len(sent) == 1:
                raise openai_client.httpx.ConnectError("away")
            return openai_client.httpx.Response(200, json={"text": "hello"})

    async def sleep(seconds): pass

    monkeypatch.setattr(openai_client.httpx, "AsyncClient", Client)
    monkeypatch.setattr(openai_client.asyncio, "sleep", sleep)
    monkeypatch.setattr(local_models, "waits_for_server", lambda: [0.0])
    monkeypatch.setattr(local_models, "timeout_seconds", lambda: 5)
    found = await openai_client._local_post("http://w", "whisper", files={"file": ("a.wav", io.BytesIO(b"sound"), "audio/wav")})
    assert found == {"text": "hello"} and sent == [b"sound", b"sound"]
