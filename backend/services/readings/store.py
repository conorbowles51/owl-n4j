"""Readings kept as they were made, what people said about their items, and the text with the corrections in it.

The reading never changes. A correction is a row of its own; the newest word on an item counts, and withdrawing it brings
the reading back. Search reads ``evidence_document_texts``, so a correction rewrites the passage there: the corrected words
take the place of the words read, and only they are found.
"""
from __future__ import annotations

import base64
import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import delete, func, select, update

from postgres.models.evidence import EvidenceDocumentText, EvidenceFile
from postgres.models.reading import EvidenceImageVector, EvidenceReading, EvidenceReadingLayer, EvidenceReadingReview
from services.readings.parsed_values import parse
from services.readings.reading_format import WORDS, item_key, items, require, words

VERDICTS = {"confirm": "confirmed", "correct": "corrected", "withdraw": "withdrawn"}
MOST_WORDS = 10_000


class ReviewRefused(ValueError):
    """A review that cannot be saved. The message is shown to the person."""


def _digest(found: dict[str, Any], text: str) -> str:
    body = json.dumps([text, found["file"], found["layers"], found.get("text_anchors") or []], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def save(db, file: EvidenceFile, found: dict[str, Any], text: str, *, engine_job_id: str | None = None) -> EvidenceReading:
    """Keep a reading of a file. The same reading again is not stored twice; a different one becomes the current one and
    the earlier stay. Does not commit."""
    require(found, text)
    digest = _digest(found, text)
    db.execute(select(EvidenceFile.id).where(EvidenceFile.id == file.id).with_for_update())
    now = db.scalar(select(EvidenceReading).where(EvidenceReading.evidence_file_id == file.id, EvidenceReading.current))
    if now is not None and now.digest == digest:
        return now
    if now is not None:
        db.execute(update(EvidenceReading).where(EvidenceReading.evidence_file_id == file.id, EvidenceReading.current).values(current=False))
        db.flush()
    row = EvidenceReading(
        case_id=file.case_id, evidence_file_id=file.id, engine_job_id=str(engine_job_id) if engine_job_id else None,
        format_version=found["version"], file={**found["file"], "sha256": file.sha256}, text=text, text_anchors=found.get("text_anchors") or [],
        digest=digest, current=True,
        layers=[EvidenceReadingLayer(position=n, layer_id=one["id"], kind=one["kind"], state=one["state"], reason=one.get("reason"),
                                     producer=one["producer"], notes=one.get("notes") or [], items=[{k: v for k, v in item.items() if k != "vector"} for item in one.get("items") or []])
                for n, one in enumerate(found["layers"])])
    db.add(row)
    db.flush()
    db.execute(delete(EvidenceImageVector).where(EvidenceImageVector.evidence_file_id == file.id))
    for one, item in items(found, "embedding"):
        if item.get("vector"):
            db.add(EvidenceImageVector(
                case_id=file.case_id, evidence_file_id=file.id, reading_id=row.id, frame_ms=item["anchor"].get("frame_ms"),
                model=str(one["producer"].get("digest") or one["producer"]["name"])[:80], vector=base64.b64decode(item["vector"]),
                phash=item.get("phash")))
    db.flush()
    return row


def current(db, file_id) -> EvidenceReading | None:
    return db.scalar(select(EvidenceReading).where(EvidenceReading.evidence_file_id == file_id, EvidenceReading.current))


def as_reading(row: EvidenceReading) -> dict[str, Any]:
    return {"format": "loupe-reading", "version": row.format_version, "file": row.file, "text_anchors": row.text_anchors,
            "layers": [{"id": one.layer_id, "kind": one.kind, "state": one.state, "reason": one.reason, "producer": one.producer,
                        "notes": one.notes, "items": one.items} for one in row.layers]}


def reviews(db, file_id) -> dict[str, EvidenceReadingReview]:
    """The newest word on each item, by its key. A withdrawn one is as if nothing was said."""
    rows = db.scalars(select(EvidenceReadingReview).where(EvidenceReadingReview.evidence_file_id == file_id)
                      .order_by(EvidenceReadingReview.number)).all()
    newest = {row.item_key: row for row in rows}
    return {key: row for key, row in newest.items() if row.verdict != "withdrawn"}


def _said(row: EvidenceReadingReview) -> dict[str, Any]:
    return {"verdict": row.verdict, "words": row.words, "by": row.actor_name, "at": row.created_at.isoformat() if row.created_at else None}


def view(db, file_id) -> dict[str, Any] | None:
    """The current reading for a screen: every item as read, with what a person said beside it, and the corrections
    made on an earlier reading whose item this one does not hold."""
    row = current(db, file_id)
    if row is None:
        return None
    found, said = as_reading(row), reviews(db, file_id)
    used = set()
    layers = []
    for one in found["layers"]:
        shown = []
        for item in one["items"]:
            key = item_key(one["kind"], item)
            review = said.get(key)
            used.add(key)
            shown.append({**item, "review": _said(review)} if review else item)
        layers.append({**one, "items": shown})
    earlier = [{"kind": r.kind, "item": r.item, "review": _said(r)} for key, r in said.items() if key not in used]
    return {"id": str(row.id), "file": row.file, "made_at": row.created_at.isoformat() if row.created_at else None, "layers": layers,
            "earlier_reviews": earlier,
            "readings": db.scalar(select(func.count()).select_from(EvidenceReading).where(EvidenceReading.evidence_file_id == file_id))}


def with_corrections(found: dict[str, Any], text: str, said: dict[str, EvidenceReadingReview]) -> tuple[str, list[dict[str, Any]]]:
    """The text with each corrected item's words in the place of the words read, and the anchors moved to match."""
    corrected = {item["id"]: review.words for one, item in items(found)
                 if (review := said.get(item_key(one["kind"], item))) is not None and review.verdict == "corrected"}
    anchors = sorted(found.get("text_anchors") or [], key=lambda a: a["start_char"])
    if not corrected:
        return text, anchors
    parts, moved, at, shift = [], [], 0, 0
    for span in anchors:
        start, end = span["start_char"], span["end_char"]
        words_now = corrected.get(span["item"])
        if words_now is None or start < at:  # a passage inside one already replaced keeps that one's place
            moved.append({**span, "start_char": start + shift, "end_char": end + shift})
            continue
        parts += [text[at:start], words_now]
        moved.append({**span, "start_char": start + shift, "end_char": start + shift + len(words_now)})
        shift += len(words_now) - (end - start)
        at = end
    parts.append(text[at:])
    return "".join(parts), moved


def corrected_for_processing(db, file_id, found: dict[str, Any], text: str) -> tuple[str, dict[str, Any]]:
    """What the rest of the pipeline reads when a file is processed: the text and reading with corrections made so far."""
    new_text, anchors = with_corrections(found, text, reviews(db, file_id))
    if new_text == text:
        return text, found
    said = reviews(db, file_id)
    layers = []
    for one in found["layers"]:
        kept = []
        for item in one["items"]:
            review = said.get(item_key(one["kind"], item))
            if review is not None and review.verdict == "corrected":
                item = {k: v for k, v in item.items() if k not in ("parsed", "confidence")}
                item[WORDS[one["kind"]]] = review.words
                values = parse(review.words) if one["kind"] == "ocr" else []
                if values:
                    item["parsed"] = values
            kept.append(item)
        layers.append({**one, "items": kept})
    return new_text, {**found, "layers": layers, "text_anchors": anchors}


def _rewrite_search_text(db, row: EvidenceReading) -> None:
    """Put the corrected words where word search reads them. A text that is no longer this reading's is left alone."""
    stored = db.get(EvidenceDocumentText, row.evidence_file_id)
    if stored is None or row.file.get("kind") == "audio":
        return
    text, moved = with_corrections(as_reading(row), row.text, reviews(db, row.evidence_file_id))
    if text == stored.content:
        return
    now = {span["item"]: span for span in moved}
    locations = [dict(loc) for loc in stored.source_locations or []]
    for loc in locations:
        if loc.get("item") in now:
            loc.update(start_char=now[loc["item"]]["start_char"], end_char=now[loc["item"]]["end_char"])
        elif loc.get("start_char") == 0 and not loc.get("item"):
            loc["end_char"] = len(text)
    stored.content, stored.content_sha256 = text, hashlib.sha256(text.encode("utf-8")).hexdigest()
    stored.character_count, stored.source_locations = len(text), locations


def review(db, file: EvidenceFile, item_id: str, verdict: str, *, said_words: str | None, actor_id, actor_name: str) -> dict[str, Any]:
    """Save what a person says about one item of the current reading. Returns the item with it. Does not commit."""
    if verdict not in VERDICTS:
        raise ReviewRefused("Choose to confirm, correct or undo.")
    db.execute(select(EvidenceFile.id).where(EvidenceFile.id == file.id).with_for_update())
    row = current(db, file.id)
    held = next(((one, item) for one, item in items(as_reading(row)) if item["id"] == item_id), None) if row else None
    if held is None:
        raise LookupError("This reading has no such item. The file may have been read again: reload it.")
    one, item = held
    key = item_key(one["kind"], item)
    said_words = (said_words or "").strip() or None
    if verdict == "correct":
        if one["kind"] not in WORDS or one["kind"] == "metadata":
            raise ReviewRefused("This comes from the file itself and cannot be corrected here.")
        if one["kind"] == "speech" and row.file.get("kind") == "audio":
            raise ReviewRefused("Correct the words of a recording in its transcript.")
        if not said_words:
            raise ReviewRefused("Write the corrected words first.")
        if len(said_words) > MOST_WORDS:
            raise ReviewRefused(f"The correction is {len(said_words):,} characters long; the most is {MOST_WORDS:,}.")
        if said_words == words(one["kind"], item):
            verdict, said_words = "confirm", None
    else:
        said_words = None
    number = (db.scalar(select(func.max(EvidenceReadingReview.number)).where(EvidenceReadingReview.evidence_file_id == file.id)) or 0) + 1
    made = EvidenceReadingReview(
        id=uuid.uuid4(), case_id=file.case_id, evidence_file_id=file.id, number=number, item_key=key, kind=one["kind"], item=item,
        verdict=VERDICTS[verdict], words=said_words, actor_id=actor_id, actor_name=actor_name[:300])
    db.add(made)
    db.flush()
    db.refresh(made)
    _rewrite_search_text(db, row)
    db.flush()
    return {**item, "kind": one["kind"], **({"review": _said(made)} if made.verdict != "withdrawn" else {})}


def history(db, file_id, item_id: str) -> list[dict[str, Any]] | None:
    """Everything people said about one item, oldest first, withdrawn words included."""
    row = current(db, file_id)
    held = next(((one, item) for one, item in items(as_reading(row)) if item["id"] == item_id), None) if row else None
    if held is None:
        return None
    key = item_key(held[0]["kind"], held[1])
    return [_said(r) for r in db.scalars(select(EvidenceReadingReview).where(
        EvidenceReadingReview.evidence_file_id == file_id, EvidenceReadingReview.item_key == key).order_by(EvidenceReadingReview.number))]
