"""A PDF viewing copy of an office document (Word, Excel, PowerPoint and their OpenDocument and older forms), made on
this server by LibreOffice headless, so the document opens in Loupe's viewer instead of downloading.

- The original is never touched: LibreOffice reads a private copy in a scratch folder, and Download still gives the
  original's bytes. Search and processing keep reading the original's text; only the viewer reads this copy.
- One copy per content (keyed by the original's sha256), kept under DATA_HOME/data/office_view_copies.
- Made in the background on first open (measured 1 Dec 2026 at load 28-55 on real case files: 5 s for a 75 KB .doc,
  44 s for a 1.4 MB .docx, 193 s for an 82 MB .docx), one conversion at a time across the backend's workers.
- A conversion that fails or runs past CONVERT_TIMEOUT_S is recorded beside the copy, with the reason, and tried
  again only when someone asks again after RETRY_AFTER_S.
"""
from __future__ import annotations

import fcntl
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

# The suffixes LibreOffice turns into a PDF here (each measured on this server, LX-ACCESS-STATUS.md).
OFFICE_SUFFIXES = frozenset({".doc", ".docx", ".odt", ".rtf", ".xls", ".xlsx", ".ods", ".ppt", ".pptx", ".odp"})
CONVERT_TIMEOUT_S = 600
RETRY_AFTER_S = 600

_running: set[str] = set()
_running_lock = threading.Lock()


def is_office(filename: str | None) -> bool:
    return Path(filename or "").suffix.lower() in OFFICE_SUFFIXES


def copies_dir() -> Path:
    from config import DATA_HOME
    return Path(os.environ.get("LOUPE_OFFICE_VIEW_DIR") or (DATA_HOME / "data" / "office_view_copies"))


def _soffice() -> str | None:
    return shutil.which("soffice") or shutil.which("libreoffice")


def copy_path(sha256: str) -> Path:
    return copies_dir() / f"{sha256.lower()}.pdf"


def _failed_path(sha256: str) -> Path:
    return copies_dir() / f"{sha256.lower()}.failed"


def state(sha256: str) -> dict:
    """{"state": "ready" | "preparing" | "failed" | "absent", "detail": str | None}."""
    if copy_path(sha256).exists():
        return {"state": "ready", "detail": None}
    with _running_lock:
        if sha256 in _running:
            return {"state": "preparing", "detail": None}
    failed = _failed_path(sha256)
    if failed.exists():
        return {"state": "failed", "detail": failed.read_text(errors="replace").strip() or None,
                "age_s": time.time() - failed.stat().st_mtime}
    return {"state": "absent", "detail": None}


def ensure(source: Path, sha256: str, filename: str, *, background: bool = True) -> dict:
    """Start making the viewing copy if it is not there and not being made; returns state() after."""
    now = state(sha256)
    if now["state"] in ("ready", "preparing"):
        return now
    if now["state"] == "failed" and now.get("age_s", 0) < RETRY_AFTER_S:
        return now
    with _running_lock:
        if sha256 in _running:
            return {"state": "preparing", "detail": None}
        _running.add(sha256)
    if not background:
        _make(source, sha256, filename)
        return state(sha256)
    threading.Thread(target=_make, args=(source, sha256, filename), daemon=True,
                     name=f"office-view-{sha256[:8]}").start()
    return {"state": "preparing", "detail": None}


def _make(source: Path, sha256: str, filename: str) -> None:
    try:
        convert(source, sha256, filename)
    except Exception as exc:  # recorded for the viewer; the original is untouched either way
        logger.warning("Viewing copy of %s failed: %s", filename, exc)
        try:
            copies_dir().mkdir(parents=True, exist_ok=True)
            _failed_path(sha256).write_text(str(exc))
        except OSError:
            pass
    finally:
        with _running_lock:
            _running.discard(sha256)


class ConversionFailed(RuntimeError):
    pass


def convert(source: Path, sha256: str, filename: str) -> Path:
    """Make the PDF viewing copy now (blocking). One LibreOffice run at a time on this server (a file lock, since the
    backend runs several worker processes); each run uses its own profile under the copies folder."""
    binary = _soffice()
    if binary is None:
        raise ConversionFailed("This server cannot make copies of office files for viewing.")
    suffix = Path(filename).suffix.lower()
    if suffix not in OFFICE_SUFFIXES:
        raise ConversionFailed(f"{suffix or 'This'} files are not converted for viewing.")
    root = copies_dir()
    root.mkdir(parents=True, exist_ok=True)
    target = copy_path(sha256)
    with open(root / ".convert.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if target.exists():
            return target
        with tempfile.TemporaryDirectory(dir=root, prefix=".work-") as work:
            work = Path(work)
            # LibreOffice picks its reader by the suffix and leaves lock files beside what it opens, so it reads a
            # private copy named by the original's suffix, never the evidence file itself.
            private = work / f"original{suffix}"
            shutil.copyfile(source, private)
            started = time.monotonic()
            try:
                run = subprocess.run(
                    [binary, f"-env:UserInstallation=file://{work / 'profile'}", "--headless", "--norestore",
                     "--nolockcheck", "--convert-to", "pdf", "--outdir", str(work), str(private)],
                    capture_output=True, text=True, timeout=CONVERT_TIMEOUT_S, cwd=work)
            except subprocess.TimeoutExpired:
                raise ConversionFailed(f"Making a copy for viewing took longer than {CONVERT_TIMEOUT_S // 60} minutes "
                                       "and was stopped.")
            made = work / "original.pdf"
            if run.returncode != 0 or not made.exists() or made.stat().st_size == 0:
                raise ConversionFailed("This file could not be turned into a copy for viewing.")
            partial = root / f".{sha256.lower()}.partial"
            shutil.move(str(made), partial)
            os.replace(partial, target)
            logger.info("Viewing copy of %s made in %.1f s", filename, time.monotonic() - started)
    try:
        _failed_path(sha256).unlink()
    except FileNotFoundError:
        pass
    return target
