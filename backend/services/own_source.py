"""The SHA-256 of Loupe's own source files, also where the source itself is not shipped.

Readings, report parts and caches record which code made them by the digest of that code's source. The images for a
client's machine hold compiled code only, so the image build writes the digest of every source file it compiled into
``source-digests.json`` beside the package, and the same questions are answered from that list. Where the source is
there, it is read, as before.
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path

LIST_NAME = "source-digests.json"


@lru_cache(maxsize=None)
def _list_in(folder: Path) -> dict[str, str]:
    try:
        return json.loads((folder / LIST_NAME).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def source_path(path) -> Path:
    """The source file of a module file: the .py of a .pyc or of a native module."""
    path = Path(path)
    return path if path.suffix in (".py", ".json") else path.with_name(path.name.split(".")[0] + ".py")


def sha256(path) -> str:
    """Hex digest of one source file. ``FileNotFoundError`` when neither the file nor its recorded digest is here."""
    path = source_path(path)
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        for folder in path.parents:
            found = _list_in(folder).get(path.relative_to(folder).as_posix())
            if found:
                return found
        raise


def material(path) -> bytes:
    """What a digest over several files takes for one: its source, or its recorded digest where no source is."""
    path = source_path(path)
    return path.read_bytes() if path.exists() else sha256(path).encode()


def files(folder) -> list[Path]:
    """Every .py file below ``folder``, sorted: those on disk and those only recorded."""
    folder = Path(folder)
    found = {path for path in folder.rglob("*.py") if "__pycache__" not in path.parts}
    for parent in (folder, *folder.parents):
        prefix = "" if parent == folder else folder.relative_to(parent).as_posix() + "/"
        found |= {parent / name for name in _list_in(parent) if name.startswith(prefix)}
    return sorted(found)
