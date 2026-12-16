"""People followed from frame to frame: ByteTrack (Zhang and others, 2022), written out from the paper.

A track is "the same person, as far as place and movement tell". Nothing about the person is looked at, so one who leaves
the picture and comes back gets a new number, and two who cross may swap. The caller says so beside the tracks.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment

from loupe_vision.pictures import overlap

SURE, NEW_AT = 0.5, 0.6
FIRST_JOIN, SECOND_JOIN = 0.2, 0.5   # least overlap with where the person was expected
LOST_FOR_S = 2.0
SEEN_LEAST = 2                       # a track seen on one frame only is a flicker, unless the clip has only one


class _Path:
    """One person's box as centre, shape (width over height), height and their speeds: a Kalman filter."""

    MOVE = np.eye(8) + np.eye(8, k=4)

    def __init__(self, box: np.ndarray, sure: float, frame: int):
        self.mean = np.concatenate([self.centred(box), np.zeros(4)])
        height = self.mean[3]
        self.spread = np.diag(np.square([height / 10, height / 10, 0.01, height / 10, height / 16, height / 16, 1e-5, height / 16]))
        self.sightings = [(frame, box, sure)]

    @staticmethod
    def centred(box: np.ndarray) -> np.ndarray:
        width, height = box[2] - box[0], box[3] - box[1]
        return np.array([box[0] + width / 2, box[1] + height / 2, width / height, height])

    def expect(self) -> None:
        height = self.mean[3]
        noise = np.square([height / 20, height / 20, 0.01, height / 20, height / 160, height / 160, 1e-5, height / 160])
        self.mean, self.spread = self.MOVE @ self.mean, self.MOVE @ self.spread @ self.MOVE.T + np.diag(noise)

    def box(self) -> np.ndarray:
        x, y, shape, height = self.mean[:4]
        height = max(height, 1e-3)
        width = max(shape * height, 1e-3)
        return np.array([x - width / 2, y - height / 2, x + width / 2, y + height / 2])

    def see(self, box: np.ndarray, sure: float, frame: int) -> None:
        height = self.mean[3]
        doubt = self.spread[:4, :4] + np.diag(np.square([height / 20, height / 20, 0.1, height / 20]))
        gain = np.linalg.solve(doubt, self.spread[:4, :]).T
        self.mean = self.mean + gain @ (self.centred(box) - self.mean[:4])
        self.spread = self.spread - gain @ doubt @ gain.T
        self.sightings.append((frame, box, sure))


def _join(paths: list[_Path], seen: list[tuple[np.ndarray, float]], least: float, weigh: bool):
    """(pairs, paths left, sightings left): the pairing with the most overlap in all."""
    if not paths or not seen:
        return [], list(range(len(paths))), list(range(len(seen)))
    boxes = np.array([box for box, _ in seen])
    like = np.stack([overlap(path.box(), boxes) for path in paths])
    if weigh:
        like = like * np.array([sure for _, sure in seen])
    rows, columns = linear_sum_assignment(-like)
    pairs = [(int(r), int(c)) for r, c in zip(rows, columns) if like[r, c] >= least]
    return pairs, [n for n in range(len(paths)) if n not in {r for r, _ in pairs}], \
        [n for n in range(len(seen)) if n not in {c for _, c in pairs}]


def tracks(frames: list[dict[str, Any]], width: int, height: int) -> list[list[dict[str, Any]]]:
    """``frames``: [{"ms", "people": [{"box", "confidence"}]}] in time order, boxes as fractions. Returns, for each track,
    its sightings [{"ms", "box", "confidence"}], in the order the people first appear."""
    size = np.array([width, height, width, height], dtype=float)
    live: list[_Path] = []
    every: list[_Path] = []
    for number, frame in enumerate(frames):
        seen = [(np.array(p["box"], dtype=float) * size, float(p["confidence"])) for p in frame.get("people") or []]
        sure = [s for s in seen if s[1] >= SURE]
        faint = [s for s in seen if s[1] < SURE]
        live = [p for p in live if frame["ms"] - frames[p.sightings[-1][0]]["ms"] <= LOST_FOR_S * 1000]
        for path in live:
            path.expect()
        pairs, left, fresh = _join(live, sure, FIRST_JOIN, True)
        for p, s in pairs:
            live[p].see(*sure[s], number)
        waiting = [live[p] for p in left if live[p].sightings[-1][0] == number - 1]
        for p, s in _join(waiting, faint, SECOND_JOIN, False)[0]:
            waiting[p].see(*faint[s], number)
        for s in fresh:
            if sure[s][1] >= NEW_AT:
                path = _Path(*sure[s], number)
                live.append(path)
                every.append(path)
    least = SEEN_LEAST if len(frames) > 1 else 1
    return [[{"ms": frames[n]["ms"], "box": [round(float(min(1, max(0, v))), 4) for v in box / size], "confidence": round(sure, 3)}
             for n, box, sure in path.sightings] for path in every if len(path.sightings) >= least]
