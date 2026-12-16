"""The document reader on a busy machine: slow to start, slow to stop."""
from __future__ import annotations

import io
import subprocess
import urllib.error
import urllib.request

from loupe_triage import extract


class Process:
    def __init__(self):
        self.killed = False

    def poll(self):
        return None

    def terminate(self):
        pass

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        if not self.killed:
            raise subprocess.TimeoutExpired("java", timeout)


def test_a_slow_start_and_a_slow_stop_do_not_end_the_run(monkeypatch):
    process, tries = Process(), []

    def urlopen(*a, **k):
        tries.append(1)
        if len(tries) < 400:
            raise urllib.error.URLError("not yet")
        return io.BytesIO(b"Apache Tika 3.4.0")
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: process)
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(extract.time, "sleep", lambda s: None)
    with extract.Tika() as tika:
        assert tika.version == "Apache Tika 3.4.0"
    assert process.killed
