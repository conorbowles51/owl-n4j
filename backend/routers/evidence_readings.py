"""The layered reading of an evidence file: shown beside the original, confirmed and corrected item by item."""
from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import tempfile
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from config import DATA_HOME
from postgres.models.user import User
from postgres.session import get_db
from routers.case_access import authorize_case, authorize_case_edit, authorize_case_view
from routers.evidence import _evidence_record_for_id, _resolve_stored_path
from routers.users import get_current_db_user
from services.readings import picture_search, store

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/evidence-readings", tags=["evidence"])
FRAMES_DIR = DATA_HOME / "data" / "video_moments"
WIDTHS = (160, 320, 960)


class ItemReview(BaseModel):
    verdict: str
    words: str | None = None


def _file(db: Session, evidence_id: str, user: User, *, edit: bool = False):
    record = _evidence_record_for_id(db, evidence_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Evidence not found")
    if edit:
        authorize_case_edit(db, record.case_id, user)
    else:
        authorize_case(db, record.case_id, user, ("case", "view"))
    return record


@router.get("/pictures/status")
def get_picture_search_status(case_id: UUID = Query(...), db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """How many pictures and video stills of a case can be searched, and whether words can be used."""
    return picture_search.counts(db, authorize_case_view(db, case_id, user))


@router.get("/pictures/search")
def search_pictures(case_id: UUID = Query(...), q: str | None = Query(None, min_length=2, max_length=300),
                    like: UUID | None = Query(None), ms: int | None = Query(None, ge=0), limit: int = Query(48, ge=1, le=200),
                    offset: int = Query(0, ge=0), db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Pictures and video stills of a case in order of how close they are to some words, or to a picture already in it."""
    case_uuid = authorize_case_view(db, case_id, user)
    words = (q or "").strip()
    if bool(words) == bool(like):
        raise HTTPException(status_code=422, detail="Search by words or by one picture.")
    try:
        if words:
            return picture_search.by_words(db, case_uuid, words, limit=limit, offset=offset)
        return picture_search.by_picture(db, case_uuid, like, ms, limit=limit, offset=offset)
    except picture_search.SearchUnavailable as gone:
        raise HTTPException(status_code=409, detail=str(gone)) from gone


@router.get("/pictures/copies")
def get_picture_copies(case_id: UUID = Query(...), db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Photographs of a case that are copies or near copies of each other, and where their own data differs."""
    return picture_search.copies(db, authorize_case_view(db, case_id, user))


@router.get("/{evidence_id}")
def get_reading(evidence_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The current reading with what people said about its items; ``reading`` is null when the file has none."""
    return {"reading": store.view(db, _file(db, evidence_id, user).id)}


@router.get("/{evidence_id}/items/{item_id}/history")
def get_item_history(evidence_id: str, item_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    found = store.history(db, _file(db, evidence_id, user).id, item_id)
    if found is None:
        raise HTTPException(status_code=404, detail="This reading has no such item.")
    return {"reviews": found}


@router.post("/{evidence_id}/items/{item_id}/review")
def review_item(evidence_id: str, item_id: str, body: ItemReview, db: Session = Depends(get_db),
                user: User = Depends(get_current_db_user)):
    record = _file(db, evidence_id, user, edit=True)
    try:
        item = store.review(db, record, item_id, body.verdict, said_words=body.words, actor_id=user.id,
                            actor_name=user.name or user.email)
    except store.ReviewRefused as refused:
        raise HTTPException(status_code=422, detail=str(refused)) from refused
    except LookupError as missing:
        raise HTTPException(status_code=404, detail=str(missing)) from missing
    db.commit()
    return {"item": item}


@router.get("/{evidence_id}/moment")
def get_moment(evidence_id: str, ms: int = Query(ge=0), width: int = Query(320), db: Session = Depends(get_db),
               user: User = Depends(get_current_db_user)):
    """The frame of a video at one moment, as a small picture. Made once from a read of the file and kept."""
    record = _file(db, evidence_id, user)
    if width not in WIDTHS:
        raise HTTPException(status_code=422, detail=f"Width must be one of {', '.join(map(str, WIDTHS))}.")
    path = _resolve_stored_path(record.stored_path)
    if path is None or not Path(path).exists():
        raise HTTPException(status_code=404, detail="The video is not on disk.")
    name = hashlib.sha256(f"{record.sha256}:{ms}:{width}".encode()).hexdigest()
    kept = FRAMES_DIR / str(UUID(str(record.id))) / f"{name}.jpg"
    if not kept.exists():
        _take_moment(Path(path), ms, width, kept)
    return FileResponse(kept, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


def _take_moment(video: Path, ms: int, width: int, kept: Path) -> None:
    kept.parent.mkdir(parents=True, exist_ok=True)
    handle, made = tempfile.mkstemp(dir=kept.parent, suffix=".jpg")
    os.close(handle)
    try:
        done = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-ss", f"{ms / 1000:.3f}", "-i", str(video),
                               "-frames:v", "1", "-vf", f"scale='min({width},iw)':-2", "-q:v", "4", made],
                              capture_output=True, timeout=60)
        if done.returncode != 0 or not os.path.getsize(made):
            logger.warning("No frame at %s ms of %s: %s", ms, video.name, done.stderr.decode("utf-8", "replace")[:200])
            raise HTTPException(status_code=404, detail="There is no picture at this moment of the video.")
        os.replace(made, kept)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(status_code=503, detail="The picture could not be made now. Try again.") from exc
    finally:
        if os.path.exists(made):
            os.unlink(made)
