"""Pictures found by words or by another picture, and copies of a picture, across one case.

Everything compared was made when the files were read (``evidence_image_vectors``): no file is opened here. Vectors of
two models cannot be compared, so a search uses one model and says how many pictures it left out.
"""
from __future__ import annotations

import base64
import os
from collections import defaultdict
from typing import Any
from uuid import UUID

import httpx
import numpy as np
from sqlalchemy import and_, func, select

from postgres.models.evidence import EvidenceFile
from postgres.models.reading import EvidenceImageVector, EvidenceReading, EvidenceReadingLayer

READ_AT_ONCE = 4000
COPY_BITS = 6            # of 64: a picture saved again, resized or lightly edited differs in no more than these
COPY_CLOSENESS = 0.92    # and the model must see the same picture, or two plain walls would pass for copies
MOMENTS = 6              # of one video, shown with its best
MOST_FOR_COPIES = 60_000


class SearchUnavailable(RuntimeError):
    """The search cannot run. The message is shown to the person."""


def readers_url() -> str:
    return os.getenv("LOUPE_READERS_URL", "").strip().rstrip("/")


def words_as_vector(words: str) -> tuple[np.ndarray, str]:
    """The words as the picture model sees them, and the model's digest. Asked of the readers on this machine only."""
    where = readers_url()
    if not where:
        raise SearchUnavailable("Searching pictures by words needs the picture readers, which are not set up on this installation.")
    try:
        with httpx.Client(timeout=httpx.Timeout(120, connect=5), trust_env=False) as client:
            model = client.get(f"{where}/health").json()["readers"]["vector"]
            found = client.post(f"{where}/words", json={"text": words}).json()
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise SearchUnavailable("The picture readers did not answer. Try again in a minute.") from exc
    if found.get("state") != "read" or not found.get("items"):
        raise SearchUnavailable(f"The picture readers could not take these words: {found.get('reason') or found.get('error') or 'no reason given'}")
    return _vector(base64.b64decode(found["items"][0])), str(model.get("digest") or model["model"])[:80]


def _vector(stored: bytes) -> np.ndarray:
    return np.frombuffer(stored, dtype="<f2").astype(np.float32)


def _held(case_id: UUID):
    """The pictures of a case whose file is not deleted."""
    return and_(EvidenceImageVector.case_id == case_id, EvidenceFile.id == EvidenceImageVector.evidence_file_id, EvidenceFile.deleted_at.is_(None))


def counts(db, case_id: UUID) -> dict[str, Any]:
    """How many pictures and stills can be searched, by the model that read them."""
    rows = db.execute(select(EvidenceImageVector.model, func.count(), func.count(func.distinct(EvidenceImageVector.evidence_file_id)))
                      .where(_held(case_id)).group_by(EvidenceImageVector.model)).all()
    return {"pictures": sum(row[1] for row in rows), "files": sum(row[2] for row in rows), "by_words": bool(readers_url())}


def closest(db, case_id: UUID, asked: np.ndarray, model: str, *, limit: int, offset: int = 0, leave_out: UUID | None = None) -> dict[str, Any]:
    """Files in order of their closest picture. Every picture of the case made by ``model`` is compared."""
    found: list[tuple[float, UUID, int | None]] = []
    compared = 0
    rows = db.execute(select(EvidenceImageVector.evidence_file_id, EvidenceImageVector.frame_ms, EvidenceImageVector.vector)
                      .where(_held(case_id), EvidenceImageVector.model == model).execution_options(yield_per=READ_AT_ONCE))
    for part in rows.partitions(READ_AT_ONCE):
        part = [row for row in part if len(row.vector) == asked.size * 2]
        if not part:
            continue
        close = np.frombuffer(b"".join(row.vector for row in part), dtype="<f2").reshape(len(part), -1).astype(np.float32) @ asked
        compared += len(part)
        found += [(float(one), row.evidence_file_id, row.frame_ms) for one, row in zip(close, part)]
    files: dict[UUID, list[tuple[float, int | None]]] = defaultdict(list)
    for close, file_id, ms in found:
        if file_id != leave_out:
            files[file_id].append((close, ms))
    ranked = sorted(((sorted(seen, key=lambda s: -s[0]), file_id) for file_id, seen in files.items()), key=lambda one: (-one[0][0][0], str(one[1])))
    page = ranked[offset:offset + limit]
    names = dict(db.execute(select(EvidenceFile.id, EvidenceFile.original_filename).where(EvidenceFile.id.in_([f for _, f in page]))).all()) if page else {}
    held = db.scalar(select(func.count()).select_from(EvidenceImageVector).join(EvidenceFile, EvidenceFile.id == EvidenceImageVector.evidence_file_id)
                     .where(_held(case_id)))
    return {"results": [{"evidence_id": str(file_id), "name": names.get(file_id), "ms": seen[0][1], "closeness": round(seen[0][0], 4),
                         "moments": sorted(ms for _, ms in seen[:MOMENTS] if ms is not None)} for seen, file_id in page],
            "total": len(ranked), "compared": compared, "not_compared": (held or 0) - compared}


def by_words(db, case_id: UUID, words: str, *, limit: int, offset: int = 0) -> dict[str, Any]:
    asked, model = words_as_vector(words)
    return closest(db, case_id, asked, model, limit=limit, offset=offset)


def by_picture(db, case_id: UUID, file_id: UUID, ms: int | None, *, limit: int, offset: int = 0) -> dict[str, Any]:
    """Pictures like one already read: the file's picture, or its still nearest to ``ms``."""
    rows = db.execute(select(EvidenceImageVector.frame_ms, EvidenceImageVector.vector, EvidenceImageVector.model)
                      .where(_held(case_id), EvidenceImageVector.evidence_file_id == file_id)).all()
    if not rows:
        raise SearchUnavailable("This file has not been read for picture search. Process it first.")
    like = min(rows, key=lambda row: abs((row.frame_ms or 0) - (ms or 0)))
    found = closest(db, case_id, _vector(like.vector), like.model, limit=limit, offset=offset, leave_out=file_id)
    return {**found, "like_ms": like.frame_ms}


def copies(db, case_id: UUID) -> dict[str, Any]:
    """Photographs that are copies or near copies of each other, with what their own data says where it differs.
    Both the fingerprint and the model must agree. Nothing is merged or hidden: a person decides."""
    rows = db.execute(select(EvidenceImageVector.evidence_file_id, EvidenceImageVector.phash, EvidenceImageVector.vector,
                             EvidenceImageVector.model, EvidenceFile.original_filename, EvidenceFile.sha256)
                      .where(_held(case_id), EvidenceImageVector.frame_ms.is_(None), EvidenceImageVector.phash.is_not(None))
                      .order_by(EvidenceFile.original_filename, EvidenceFile.id).limit(MOST_FOR_COPIES + 1)).all()
    clipped = len(rows) > MOST_FOR_COPIES
    rows = rows[:MOST_FOR_COPIES]
    prints = np.array([int(row.phash, 16) for row in rows], dtype=np.uint64)
    parent = list(range(len(rows)))

    def root(n: int) -> int:
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n

    for n in range(len(rows) - 1):
        near = np.nonzero(np.bitwise_count(prints[n + 1:] ^ prints[n]) <= COPY_BITS)[0]
        for m in near + n + 1:
            one, other = rows[n], rows[m]
            if root(int(m)) == root(n):
                continue
            if one.sha256 != other.sha256 and (one.model != other.model or float(_vector(one.vector) @ _vector(other.vector)) < COPY_CLOSENESS):
                continue
            parent[root(int(m))] = root(n)
    groups: dict[int, list[Any]] = defaultdict(list)
    for n, row in enumerate(rows):
        groups[root(n)].append(row)
    held = [group for group in groups.values() if len(group) > 1]
    told = _photo_data(db, [row.evidence_file_id for group in held for row in group])
    shown = []
    for group in held:
        names = sorted({name for row in group for name in told[row.evidence_file_id]})
        differ = []
        for name in names:
            values = {row.evidence_file_id: told[row.evidence_file_id].get(name) for row in group}
            if len(set(values.values())) > 1:
                differ.append({"name": name, "values": [{"evidence_id": str(key), "printed": value} for key, value in values.items()]})
        shown.append({"files": [{"evidence_id": str(row.evidence_file_id), "name": row.original_filename} for row in group],
                      "same_bytes": len({row.sha256 for row in group}) == 1, "differ": differ})
    shown.sort(key=lambda group: (not group["differ"], -len(group["files"]), group["files"][0]["name"] or ""))
    return {"groups": shown, "compared": len(rows), "clipped": clipped}


COMPARED_FIELDS = ("time", "place", "device")


def _photo_data(db, file_ids: list[UUID]) -> dict[UUID, dict[str, str]]:
    """What each photograph's own data states of its time, place and camera, by the field's name."""
    told: dict[UUID, dict[str, str]] = defaultdict(dict)
    for at in range(0, len(file_ids), 1000):
        rows = db.execute(select(EvidenceReading.evidence_file_id, EvidenceReadingLayer.items)
                          .join(EvidenceReadingLayer, EvidenceReadingLayer.reading_id == EvidenceReading.id)
                          .where(EvidenceReading.current, EvidenceReading.evidence_file_id.in_(file_ids[at:at + 1000]),
                                 EvidenceReadingLayer.kind == "metadata")).all()
        for file_id, items in rows:
            for item in items or []:
                if item.get("source") == "exif" and item.get("field") in COMPARED_FIELDS:
                    told[file_id].setdefault(item["name"].split(":")[-1], item["printed"])
    return told
