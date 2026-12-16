"""The licence check, called at the start of the tool, before every stage and inside the long loops.

``loupe_licence`` is copied into the shipped image and compiled with enforcement on. In the repo it is a no-op. A lock
stops the run with its message; nothing is dropped, and the same command continues once the licence is renewed."""
from __future__ import annotations

import time

_last = 0.0


def require(every: float = 0.0) -> None:
    """Raise when the licence does not allow the run. ``every``: at most one check per that many seconds (loops)."""
    global _last
    now = time.monotonic()
    if every and now - _last < every:
        return
    _last = now
    from loupe_licence.points import triage
    triage.require()
