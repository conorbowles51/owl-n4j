"""Evidence work waits for a valid licence (licence/DESIGN.md); it is not marked failed because the licence ran out.

A worker that starts locked waits before it takes work. One that finds the licence locked when a job arrives gives the
job back to the queue and stops; its service manager starts it again, and it then waits.
"""
import asyncio
import functools
import logging
import os
import signal

from arq import Retry

from loupe_licence import LicenceLocked
from loupe_licence.points import worker as licence_worker

logger = logging.getLogger(__name__)
CHECK_SECONDS = 20


async def wait_for_licence(_ctx: dict | None = None) -> None:
    told = None
    while True:
        try:
            return licence_worker.require()
        except LicenceLocked as locked:
            if locked.code != told:
                told = locked.code
                logger.warning("Evidence work is waiting: %s", locked.message)
        await asyncio.sleep(CHECK_SECONDS)


def licensed(job):
    @functools.wraps(job)
    async def run(ctx, *args, **kwargs):
        try:
            licence_worker.require()
        except LicenceLocked as locked:
            logger.warning("Evidence work stops: %s", locked.message)
            os.kill(os.getpid(), signal.SIGTERM)
            raise Retry(defer=CHECK_SECONDS) from None
        return await job(ctx, *args, **kwargs)
    return run
