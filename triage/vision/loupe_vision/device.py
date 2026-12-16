"""The device the readers run on, and the model files they read. Nothing is ever downloaded: a missing file is said."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path


class ReaderUnavailable(RuntimeError):
    """This reader cannot run here. The text is shown to a person."""


def weights(*path: str) -> Path:
    found = Path(os.getenv("VISION_WEIGHTS", "/weights")).joinpath(*path)
    if not found.exists():
        raise ReaderUnavailable(f"Its model files are not installed ({'/'.join(path)}).")
    return found


@lru_cache(maxsize=1)
def device() -> str:
    """``cuda`` for any card PyTorch can use (a Radeon through ROCm answers to the same name), else ``cpu``. A card that
    is listed and cannot compute, as with a ROCm build that lacks its family, is found out here and not later."""
    import torch

    asked = os.getenv("VISION_DEVICE", "auto")
    if asked == "cpu":
        return "cpu"
    try:
        if torch.cuda.is_available():
            square = torch.ones(64, 64, device="cuda")
            picture = torch.nn.functional.conv2d(torch.ones(1, 1, 32, 32, device="cuda"), torch.ones(1, 1, 3, 3, device="cuda"))
            if float((square @ square)[0, 0]) == 64.0 and float(picture[0, 0, 0, 0]) == 9.0:
                return "cuda"
            fault = "it gave a wrong sum"
        else:
            fault = "PyTorch finds none"
    except Exception as exc:  # noqa: BLE001 - whatever the driver raises
        fault = str(exc)[:200]
    if asked == "cuda":
        raise ReaderUnavailable(f"The graphics card cannot be used: {fault}.")
    return "cpu"


def precision():
    import torch

    return torch.float16 if device() == "cuda" else torch.float32


@lru_cache(maxsize=1)
def locked() -> dict[str, str]:
    """SHA-256 of each model file, by its path, as weights.lock states it."""
    path = Path(__file__).resolve().parent.parent / "weights.lock"
    rows = (line.split() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#"))
    return {row[1]: row[0] for row in rows}
