"""The run log: one JSON line per event, each carrying the hash of the line before it.

Changing, removing or reordering a line breaks every hash after it. Cutting lines off the end is caught by the number
and hash of the last line, which the run database keeps (``run.log_seq``, ``run.log_head``)."""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path

ZERO = "0" * 64


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _digest(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


class RunLog:
    def __init__(self, path: Path, who: str):
        self.path, self.who = Path(path), who

    def _last(self) -> tuple[int, str]:
        if not self.path.exists() or self.path.stat().st_size == 0:
            return 0, ZERO
        with open(self.path, "rb") as f:
            f.seek(0, os.SEEK_END)
            back = 4096
            while True:
                start = max(0, f.tell() - back)
                f.seek(start)
                lines = f.read().splitlines()
                if len(lines) > 1 or start == 0:
                    last = json.loads(lines[-1])
                    return last["seq"], last["hash"]
                back *= 2
                f.seek(0, os.SEEK_END)

    def add(self, event: str, **data) -> dict:
        with open(self.path, "ab") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            seq, prev = self._last()
            body = {"seq": seq + 1, "at": utcnow(), "who": self.who, "event": event, "data": data, "prev": prev}
            body["hash"] = _digest(body)
            f.write(json.dumps(body, ensure_ascii=False).encode() + b"\n")
            f.flush()
            os.fsync(f.fileno())
        return body


def verify(path: Path, seq: int | None = None, head: str | None = None) -> tuple[bool, str]:
    """(ok, what is wrong). ``seq`` and ``head`` are the last line the database knows of."""
    prev, n, at_seq = ZERO, 0, None
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            try:
                body = json.loads(line)
                stated = body.pop("hash")
            except (ValueError, KeyError):
                return False, f"line {n} cannot be read"
            if body.get("seq") != n or body.get("prev") != prev or _digest(body) != stated:
                return False, f"line {n} was changed, removed or moved"
            prev = stated
            if n == seq:
                at_seq = stated
    if seq and at_seq != head:
        return False, f"the log ends before line {seq}, or line {seq} was rewritten"
    return True, f"{n} lines, unbroken"
