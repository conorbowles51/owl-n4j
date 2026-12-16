"""Evidence work waits for a licence (app.services.licence_wait)."""
import asyncio

import pytest
from arq import Retry

from app.services import licence_wait
from loupe_licence import LicenceLocked


def test_a_worker_waits_until_the_licence_is_valid(monkeypatch):
    answers = [LicenceLocked("licence_expired"), LicenceLocked("licence_expired"), None]

    def require():
        answer = answers.pop(0)
        if answer:
            raise answer
    monkeypatch.setattr(licence_wait.licence_worker, "require", require)
    monkeypatch.setattr(licence_wait, "CHECK_SECONDS", 0)
    asyncio.run(licence_wait.wait_for_licence({}))
    assert answers == []


def test_a_job_goes_back_to_the_queue_and_the_worker_stops(monkeypatch):
    def require():
        raise LicenceLocked("revoked")
    stopped, ran = [], []
    monkeypatch.setattr(licence_wait.licence_worker, "require", require)
    monkeypatch.setattr(licence_wait.os, "kill", lambda pid, signal: stopped.append(signal))

    @licence_wait.licensed
    async def job(ctx):
        ran.append(1)
    with pytest.raises(Retry):
        asyncio.run(job({}))
    assert stopped and not ran
    assert job.__qualname__.endswith("job")
