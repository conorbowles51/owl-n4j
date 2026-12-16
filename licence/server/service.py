"""The activation server: two requests, both answered with signed documents. Runs behind its own TLS certificate."""
import json
import time
from collections import OrderedDict

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from store import Refused, Store, from_environment

MAX_BODY = 4096
PER_MINUTE = 10
ALL_PER_MINUTE = 120


class Limit:
    """Requests per address and in total, per minute. Memory is bounded."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.minute, self.counts, self.total = clock, None, OrderedDict(), 0

    def allows(self, address: str) -> bool:
        minute = int(self.clock() // 60)
        if minute != self.minute:
            self.minute, self.total = minute, 0
            self.counts.clear()
        self.total += 1
        self.counts[address] = self.counts.get(address, 0) + 1
        return self.total <= ALL_PER_MINUTE and self.counts[address] <= PER_MINUTE


def make_app(store: Store, limit: Limit | None = None) -> Starlette:
    limit = limit or Limit()

    async def answer(request):
        address = request.client.host if request.client else ""
        if not limit.allows(address):
            return JSONResponse({"error": "Too many requests. Try again in a minute."}, 429)
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY:
                return JSONResponse({"error": "The request is too large."}, 413)
        try:
            body = json.loads(raw)
            if not isinstance(body, dict) or ("code" in body) != request.url.path.endswith("/activate"):
                raise Refused("The request is not in the expected form.")
            return JSONResponse(await run_in_threadpool(store.answer, body, address))
        except ValueError:
            return JSONResponse({"error": "The request is not in the expected form."}, 400)
        except Refused as refused:
            return JSONResponse({"error": str(refused)}, 403)

    async def health(_request):
        return JSONResponse({"status": "ok"})

    return Starlette(routes=[Route("/v1/activate", answer, methods=["POST"]),
                             Route("/v1/renew", answer, methods=["POST"]),
                             Route("/health", health)])


def app():
    return make_app(from_environment())
