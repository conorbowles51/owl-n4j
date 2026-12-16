"""What is heard in a recording: PANNs CNN14 (Kong and others, 2020), 527 kinds of sound, each with its time.

The network is written out here from the paper and the published checkpoint, whose own filters make the spectrogram, so
no audio library takes part. Input: 32,000 samples a second, one channel.
"""
from __future__ import annotations

import csv
import os
from functools import lru_cache
from typing import Any

import numpy as np

from loupe_vision.device import device, weights

RATE = 32_000
# (window, step) in seconds. The long window knows sounds that go on; a glass that breaks under somebody's voice is lost in it.
# Nine short recorded sounds laid under loud speech: 2 named with the long window alone, 4 with both.
WINDOWS = ((4.0, 2.0), (1.0, 0.5))
LEAST = float(os.getenv("VISION_SOUND_CONFIDENCE", "0.3"))
SILENCE = 10 ** (-60 / 20)   # quieter than this throughout a window: nothing is looked for


def _network():
    import torch
    from torch import nn
    from torch.nn import functional as F

    class Block(nn.Module):
        def __init__(self, before: int, after: int):
            super().__init__()
            self.conv1 = nn.Conv2d(before, after, 3, padding=1, bias=False)
            self.conv2 = nn.Conv2d(after, after, 3, padding=1, bias=False)
            self.bn1, self.bn2 = nn.BatchNorm2d(after), nn.BatchNorm2d(after)

        def forward(self, x, pool):
            x = F.relu(self.bn2(self.conv2(F.relu(self.bn1(self.conv1(x))))))
            return F.avg_pool2d(x, 2) if pool else x

    class Cnn14(nn.Module):
        def __init__(self):
            super().__init__()
            self.register_buffer("real", torch.zeros(513, 1, 1024))
            self.register_buffer("imag", torch.zeros(513, 1, 1024))
            self.register_buffer("mel", torch.zeros(513, 64))
            self.bn0 = nn.BatchNorm2d(64)
            sizes = [1, 64, 128, 256, 512, 1024, 2048]
            for n in range(6):
                setattr(self, f"conv_block{n + 1}", Block(sizes[n], sizes[n + 1]))
            self.fc1, self.fc_audioset = nn.Linear(2048, 2048), nn.Linear(2048, 527)

        def forward(self, wave):
            x = F.pad(wave[:, None, :], (512, 512), mode="reflect")
            power = F.conv1d(x, self.real, stride=320) ** 2 + F.conv1d(x, self.imag, stride=320) ** 2
            x = 10 * torch.log10(torch.clamp(power.transpose(1, 2) @ self.mel, min=1e-10))
            x = self.bn0(x[:, None].transpose(1, 3)).transpose(1, 3)
            for n in range(1, 7):
                x = getattr(self, f"conv_block{n}")(x, pool=n < 6)
            x = x.mean(dim=3)
            return torch.sigmoid(self.fc_audioset(F.relu(self.fc1(x.max(dim=2).values + x.mean(dim=2)))))

    return Cnn14()


@lru_cache(maxsize=1)
def _model():
    import torch

    kept = torch.load(weights("panns", "Cnn14.pth"), map_location="cpu", weights_only=True)["model"]
    own = {"spectrogram_extractor.stft.conv_real.weight": "real", "spectrogram_extractor.stft.conv_imag.weight": "imag",
           "logmel_extractor.melW": "mel"}
    model = _network()
    model.load_state_dict({own.get(name, name): value for name, value in kept.items()})
    with open(weights("panns", "class_labels_indices.csv"), newline="", encoding="utf-8") as handle:
        names = [row["display_name"] for row in csv.DictReader(handle)]
    return model.to(device()).eval(), names


def heard(wave: np.ndarray, least: float = LEAST) -> list[dict[str, Any]]:
    """Each kind of sound with the stretch it is heard in. ``wave``: floats from -1 to 1 at RATE."""
    if len(wave) < RATE // 2:
        wave = np.pad(wave, (0, max(0, RATE // 2 - len(wave))))
    found: list[dict[str, Any]] = []
    for size_s, step_s in WINDOWS:
        for one in _stretches(wave, int(size_s * RATE), int(step_s * RATE), least):
            same = [f for f in found if f["label"] == one["label"] and one["start_ms"] < f["end_ms"] and f["start_ms"] < one["end_ms"]]
            for known in same:
                known["confidence"] = max(known["confidence"], one["confidence"])
            if not same:
                found.append(one)
    return sorted(found, key=lambda s: (s["start_ms"], -s["confidence"]))


def _stretches(wave: np.ndarray, size: int, step: int, least: float) -> list[dict[str, Any]]:
    import torch

    model, names = _model()
    starts = list(range(0, max(1, len(wave) - size + step), step))
    open_now: dict[int, dict[str, Any]] = {}
    done: list[dict[str, Any]] = []
    whole = len(wave) / RATE * 1000
    for first in range(0, len(starts), 16):
        batch = starts[first:first + 16]
        cuts = [wave[at:at + size] for at in batch]
        loud = [bool(len(cut)) and float(np.abs(cut).max()) > SILENCE for cut in cuts]
        pieces = np.stack([np.pad(cut, (0, size - len(cut))) for cut in cuts]).astype(np.float32)
        with torch.inference_mode():
            sure = model(torch.from_numpy(pieces).to(device())).float().cpu().numpy()
        for at, row, audible in zip(batch, sure, loud):
            start, end = at / RATE * 1000, min(whole, (at + size) / RATE * 1000)
            now = {int(n) for n in np.flatnonzero(row >= least)} if audible else set()
            for n in [n for n in open_now if n not in now]:
                done.append(open_now.pop(n))
            for n in now:
                one = open_now.setdefault(n, {"label": names[n], "confidence": 0.0, "start_ms": round(start), "end_ms": 0})
                one["end_ms"] = round(end)
                one["confidence"] = max(one["confidence"], round(float(row[n]), 3))
    return [*done, *open_now.values()]
