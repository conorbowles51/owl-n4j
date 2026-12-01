"""Timeline Router - endpoints for timeline visualization data."""

import logging
from typing import Any, Literal, Optional
from urllib.parse import quote
from uuid import UUID

from services.manual_changes import records
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from postgres.models.user import User
from postgres.session import get_db
from routers.users import get_current_db_user
from services.case_service import CaseAccessDenied, CaseNotFound, check_case_access, get_case_if_allowed
from services.neo4j_service import neo4j_service
from services.neo4j.graph_response_cache import cached_json, keys_digest, warm as warm_response
from services.neo4j.timeline_service import TimelineTooLarge
from services.significant_service import get_significant_entity_keys
from services.photo_data import photo_events
from services.timeline_entries import TimelineAddition, preview_addition, save_addition, list_entries, remove_entry
from services.timeline_view_service import (
    TimelineViewNotFound,
    batch_update_view_events,
    create_timeline_view,
    delete_timeline_view,
    export_timeline,
    get_timeline_view,
    list_timeline_views,
    update_timeline_view,
)

router = APIRouter(prefix="/api/timeline", tags=["timeline"])


class TimelineViewEventResponse(BaseModel):
    id: str
    view_id: str
    case_id: str
    event_key: str
    event_snapshot: dict[str, Any]
    sort_date: str | None = None
    sort_time: str | None = None
    position: int
    created_at: str | None = None
    updated_at: str | None = None


class TimelineViewResponse(BaseModel):
    id: str
    case_id: str
    title: str
    description: str | None = None
    visibility: str
    owner_user_id: str | None = None
    owner_email: str | None = None
    owner_name: str | None = None
    filter_snapshot: dict[str, Any]
    export_defaults: dict[str, Any]
    event_count: int
    created_at: str | None = None
    updated_at: str | None = None
    events: list[TimelineViewEventResponse] = []


class TimelineViewListResponse(BaseModel):
    views: list[TimelineViewResponse]
    total: int


class TimelineViewCreate(BaseModel):
    case_id: UUID
    title: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    event_keys: list[str] = Field(default_factory=list)
    filter_snapshot: dict[str, Any] = Field(default_factory=dict)
    export_defaults: dict[str, Any] = Field(default_factory=dict)


class TimelineViewUpdate(BaseModel):
    case_id: UUID
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)
    filter_snapshot: dict[str, Any] | None = None
    export_defaults: dict[str, Any] | None = None


class TimelineViewEventsBatch(BaseModel):
    case_id: UUID
    action: Literal["add", "remove", "set"]
    event_keys: list[str] = Field(default_factory=list)


class TimelineExportRequest(BaseModel):
    case_id: UUID
    source: Literal["view", "selection", "filtered"]
    format: Literal["pdf", "csv"] = "pdf"
    view_id: UUID | None = None
    event_keys: list[str] = Field(default_factory=list)
    title: str | None = Field(default=None, max_length=255)
    detail_level: Literal["compact", "standard", "detailed"] = "standard"
    fields: dict[str, bool] = Field(default_factory=dict)
    footer_label: str = Field(default="Confidential", max_length=80)


def _handle_error(exc: Exception) -> None:
    if isinstance(exc, CaseNotFound):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Case not found") from exc
    if isinstance(exc, TimelineViewNotFound):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Timeline view not found") from exc
    if isinstance(exc, CaseAccessDenied):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied") from exc
    if isinstance(exc, TimelineTooLarge):
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    raise exc


def _timeline_whole_read(page_args: dict, scope: str):
    """The saved-response key and the read of GET /api/timeline?whole=true."""
    whole_args = {name: value for name, value in page_args.items() if name not in ("limit", "cursor")}
    key = (
        "timeline-whole", page_args["case_id"], scope, keys_digest(page_args.get("entity_keys")),
        tuple(page_args["event_types"] or ()), page_args["start_date"], page_args["end_date"],
    )
    return key, lambda: neo4j_service.get_timeline_whole(**whole_args)


def warm_timeline_page(case_id, db=None) -> int:
    """The Timeline page's read as the page asks for it (whole=true&scope=all), into the saved responses. A case
    above the whole-Timeline ceiling is refused here as on the page, and nothing is saved: the refusal is that
    case's answer, so the warm-up records it as a refusal (422) on each pass, not as a failed warm-up."""
    page_args = {"event_types": None, "start_date": None, "end_date": None, "case_id": str(case_id),
                 "limit": 500, "cursor": None}
    try:
        return warm_response(*_timeline_whole_read(page_args, "all"))
    except TimelineTooLarge as exc:
        raise HTTPException(status_code=422, detail=f"{exc} (the page is refused the same way; nothing saved)") from exc


@router.get("")
def get_timeline(
    types: Optional[str] = Query(
        None,
        description="Comma-separated event types to include (e.g., 'Transaction,Payment')"
    ),
    start_date: Optional[str] = Query(
        None,
        description="Filter events on or after this date (YYYY-MM-DD)"
    ),
    end_date: Optional[str] = Query(
        None,
        description="Filter events on or before this date (YYYY-MM-DD)"
    ),
    case_id: UUID = Query(
        ...,
        description="REQUIRED: Filter to events in this case"
    ),
    limit: int = Query(500, ge=1, le=2000, description="Maximum events to return"),
    cursor: Optional[str] = Query(None, description="Opaque cursor from a previous response"),
    scope: Literal["all", "significant"] = Query("all", description="Case layer to project"),
    whole: bool = Query(
        False,
        description="Every event in one response (limit and cursor ignored); refused with 413 above 200,000 events",
    ),
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    """
    Get timeline events sorted chronologically for a specific case.

    Returns events (Transaction, Payment, Communication, etc.) that have dates,
    along with their connected entities.
    """
    try:
        get_case_if_allowed(db=db, case_id=case_id, user=current_user)
        event_types = None
        if types:
            event_types = [t.strip() for t in types.split(",") if t.strip()]

        page_args = {
            "event_types": event_types,
            "start_date": start_date,
            "end_date": end_date,
            "case_id": str(case_id),
            "limit": limit,
            "cursor": cursor,
        }
        if scope == "significant":
            page_args["entity_keys"] = get_significant_entity_keys(
                db,
                case_id=case_id,
            )
        # The page is read from the graph database only; the significant keys come from PostgreSQL and
        # are part of the key, so a change to them reads again.
        if whole is True:
            key, compute = _timeline_whole_read(page_args, scope)
        else:
            key = (
                "timeline", page_args["case_id"], scope, keys_digest(page_args.get("entity_keys")),
                tuple(event_types or ()), start_date, end_date, limit, cursor,
            )
            compute = lambda: neo4j_service.get_timeline_page(**page_args)
        return cached_json(
            key,
            compute,
            request.headers.get("accept-encoding") if request is not None else None,
        )
    except Exception as exc:
        _handle_error(exc)


@router.get("/views", response_model=TimelineViewListResponse)
def list_case_timeline_views(
    case_id: UUID = Query(...),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    try:
        get_case_if_allowed(db=db, case_id=case_id, user=current_user)
        return list_timeline_views(db, case_id=case_id, limit=limit, offset=offset)
    except Exception as exc:
        _handle_error(exc)


@router.post("/views", response_model=TimelineViewResponse, status_code=status.HTTP_201_CREATED)
def create_case_timeline_view(
    request: TimelineViewCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    try:
        check_case_access(db=db, case_id=request.case_id, user=current_user, required_permission=("case", "edit"))
        return create_timeline_view(
            db,
            case_id=request.case_id,
            current_user=current_user,
            title=request.title,
            description=request.description,
            event_keys=request.event_keys,
            filter_snapshot=request.filter_snapshot,
            export_defaults=request.export_defaults,
        )
    except Exception as exc:
        _handle_error(exc)


@router.get("/views/{view_id}", response_model=TimelineViewResponse)
def get_case_timeline_view(
    view_id: UUID,
    case_id: UUID = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    try:
        get_case_if_allowed(db=db, case_id=case_id, user=current_user)
        return get_timeline_view(db, case_id=case_id, view_id=view_id)
    except Exception as exc:
        _handle_error(exc)


@router.patch("/views/{view_id}", response_model=TimelineViewResponse)
def update_case_timeline_view(
    view_id: UUID,
    request: TimelineViewUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    try:
        check_case_access(db=db, case_id=request.case_id, user=current_user, required_permission=("case", "edit"))
        data = request.model_dump(exclude_unset=True)
        return update_timeline_view(
            db,
            case_id=request.case_id,
            view_id=view_id,
            current_user=current_user,
            title=data.get("title"),
            description=data.get("description"),
            filter_snapshot=data.get("filter_snapshot"),
            export_defaults=data.get("export_defaults"),
        )
    except Exception as exc:
        _handle_error(exc)


@router.delete("/views/{view_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_case_timeline_view(
    view_id: UUID,
    case_id: UUID = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    try:
        check_case_access(db=db, case_id=case_id, user=current_user, required_permission=("case", "edit"))
        delete_timeline_view(db, case_id=case_id, view_id=view_id, current_user=current_user)
    except Exception as exc:
        _handle_error(exc)


@router.post("/views/{view_id}/events:batch", response_model=TimelineViewResponse)
def batch_update_case_timeline_view_events(
    view_id: UUID,
    request: TimelineViewEventsBatch,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    try:
        check_case_access(db=db, case_id=request.case_id, user=current_user, required_permission=("case", "edit"))
        return batch_update_view_events(
            db,
            case_id=request.case_id,
            view_id=view_id,
            current_user=current_user,
            action=request.action,
            event_keys=request.event_keys,
        )
    except Exception as exc:
        _handle_error(exc)


@router.post("/export")
def export_case_timeline(
    request: TimelineExportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    try:
        case = get_case_if_allowed(db=db, case_id=request.case_id, user=current_user)
        exported = export_timeline(
            db,
            case_id=request.case_id,
            case_name=case.title,
            current_user=current_user,
            export_format=request.format,
            source=request.source,
            view_id=request.view_id,
            event_keys=request.event_keys,
            title=request.title,
            detail_level=request.detail_level,
            fields=request.fields,
            footer_label=request.footer_label,
        )
        ascii_filename = exported.filename.encode("ascii", "ignore").decode("ascii") or "timeline-export"
        disposition = (
            f'attachment; filename="{ascii_filename}"; '
            f"filename*=UTF-8''{quote(exported.filename)}"
        )
        return Response(
            content=exported.content,
            media_type=exported.media_type,
            headers={"Content-Disposition": disposition},
        )
    except Exception as exc:
        _handle_error(exc)


@router.get("/types")
def get_event_types(_: User = Depends(get_current_db_user)):
    """
    Get available event types that can appear on the timeline.
    
    Returns types and counts for events that have dates.
    """
    # This could be dynamic based on what's in the DB,
    # but for now return the standard event types
    return {
        "event_types": [
            "Transaction",
            "Transfer", 
            "Payment",
            "Communication",
            "Email",
            "PhoneCall",
            "Meeting",
        ]
    }




@router.post("/entries/preview")
def preview_timeline_addition(request: TimelineAddition, case_id: UUID = Query(...),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_db_user)):
    try:
        check_case_access(db=db, case_id=case_id, user=current_user, required_permission=("case", "edit"))
        return preview_addition(db, case_id=case_id, request=request)
    except Exception as exc:
        _handle_error(exc)


@router.post("/entries")
@records('timeline_event_add', 'confirm', subject_type='timeline_event', subject=lambda c: c['body'].get('source_id') or '', field=lambda c: c['body'].get('source_kind') or 'event')
def add_timeline_entries(request: TimelineAddition, case_id: UUID = Query(...),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_db_user)):
    try:
        check_case_access(db=db, case_id=case_id, user=current_user, required_permission=("case", "edit"))
        return save_addition(db, case_id=case_id, request=request, actor=current_user.email)
    except Exception as exc:
        _handle_error(exc)


@router.delete("/entries")
@records('timeline_event_remove', 'change', subject_type='timeline_event', subject=lambda c: (c['result'] or {}).get('source_id') or '', field='phone_record')
def remove_timeline_entry(case_id: UUID = Query(...), event_key: str = Query(..., max_length=200),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_db_user)):
    """Take a phone record a person added off the case Timeline, in one step."""
    try:
        check_case_access(db=db, case_id=case_id, user=current_user, required_permission=("case", "edit"))
        return remove_entry(db, case_id=case_id, event_key=event_key)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        _handle_error(exc)


@router.get("/entries")
def get_timeline_entries(case_id: UUID = Query(...), offset: int = Query(0, ge=0),
    limit: int = Query(2000, ge=1, le=2000), scope: Literal["all", "significant"] = "all",
    confirmed_dates_only: bool = Query(False, description="Leave out document dates nobody has confirmed"),
    db: Session = Depends(get_db), current_user: User = Depends(get_current_db_user)):
    try:
        get_case_if_allowed(db=db, case_id=case_id, user=current_user)
        events = list_entries(db, case_id=case_id, offset=offset, limit=limit + 1)
        more = len(events) > limit
        events = events[:limit]
        if scope == "significant":
            keys = set(get_significant_entity_keys(db, case_id=case_id))
            events = [event for event in events if event["key"] in keys]
        elif not more:
            # Photos with a date taken, from the photo's own data. They come with the last page, so each is
            # listed once; a photo a person has added by hand is already in the entries above.
            events = events + photo_events(db, case_id)
            # Dates read from document text, each labelled as read by Loupe until a person confirms it.
            # They are added, never swapped in: if they cannot be read, the entries above still come back.
            from services.document_date_store import document_date_events
            try:
                with db.begin_nested():
                    events = events + document_date_events(db, case_id, confirmed_only=confirmed_dates_only)
            except Exception:  # noqa: BLE001
                logging.getLogger(__name__).exception("document dates left off the Timeline for case %s", case_id)
        return dict(case_id=str(case_id), events=events, next_offset=offset + limit if more else None)
    except Exception as exc:
        _handle_error(exc)


class EventFilesBody(BaseModel):
    event_key: str = Field(min_length=1, max_length=200)
    evidence_file_ids: list[UUID] = Field(min_length=1, max_length=500)


def _event_file_view(row):
    return dict(id=str(row.id), event_key=row.event_key, evidence_file_id=str(row.evidence_file_id),
                added_by=row.added_by, created_at=row.created_at.isoformat() if row.created_at else None,
                thumbnail_url=f"/api/photos/{row.evidence_file_id}/thumbnail?case_id={row.case_id}")


@router.get("/event-files")
def list_event_files(case_id: UUID = Query(...), db: Session = Depends(get_db),
                     current_user: User = Depends(get_current_db_user)):
    """Files attached to Timeline events, each with who attached it. The event stays as it was."""
    from postgres.models.evidence import EvidenceFile
    from postgres.models.timeline_event_file import TimelineEventFile
    try:
        get_case_if_allowed(db=db, case_id=case_id, user=current_user)
        rows = db.query(TimelineEventFile, EvidenceFile.original_filename).join(
            EvidenceFile, EvidenceFile.id == TimelineEventFile.evidence_file_id).filter(
            TimelineEventFile.case_id == case_id, EvidenceFile.deleted_at.is_(None)).order_by(TimelineEventFile.created_at).all()
        return dict(case_id=str(case_id), files=[{**_event_file_view(row), "name": name} for row, name in rows])
    except Exception as exc:
        _handle_error(exc)


@router.post("/event-files")
def attach_event_files(body: EventFilesBody, case_id: UUID = Query(...), db: Session = Depends(get_db),
                       current_user: User = Depends(get_current_db_user)):
    """Attach files to an event. Repeating the call adds nothing twice. No description is needed."""
    from postgres.models.evidence import EvidenceFile
    from postgres.models.timeline_event_file import TimelineEventFile
    try:
        check_case_access(db=db, case_id=case_id, user=current_user, required_permission=("case", "edit"))
        ids = list(dict.fromkeys(body.evidence_file_ids))
        found = {row for row in db.scalars(select_files(case_id, ids))}
        if len(found) != len(ids):
            raise ValueError("A selected file is no longer in this case. Refresh the file list.")
        have = {row for row in db.scalars(select_attached(case_id, body.event_key))}
        added = 0
        for file_id in ids:
            if file_id not in have:
                db.add(TimelineEventFile(case_id=case_id, event_key=body.event_key, evidence_file_id=file_id,
                                         added_by=current_user.email))
                added += 1
        db.commit()
        return dict(added=added, already_attached=len(ids) - added)
    except Exception as exc:
        db.rollback()
        _handle_error(exc)


@router.delete("/event-files")
def detach_event_file(event_key: str = Query(...), evidence_file_id: UUID = Query(...), case_id: UUID = Query(...),
                      db: Session = Depends(get_db), current_user: User = Depends(get_current_db_user)):
    """Undo one attachment. The file and the event are untouched."""
    from postgres.models.timeline_event_file import TimelineEventFile
    try:
        check_case_access(db=db, case_id=case_id, user=current_user, required_permission=("case", "edit"))
        count = db.query(TimelineEventFile).filter(TimelineEventFile.case_id == case_id,
            TimelineEventFile.event_key == event_key, TimelineEventFile.evidence_file_id == evidence_file_id).delete()
        db.commit()
        return dict(removed=count)
    except Exception as exc:
        db.rollback()
        _handle_error(exc)


def select_files(case_id, ids):
    from sqlalchemy import select
    from postgres.models.evidence import EvidenceFile
    return select(EvidenceFile.id).where(EvidenceFile.case_id == case_id, EvidenceFile.id.in_(ids), EvidenceFile.deleted_at.is_(None))


def select_attached(case_id, event_key):
    from sqlalchemy import select
    from postgres.models.timeline_event_file import TimelineEventFile
    return select(TimelineEventFile.evidence_file_id).where(TimelineEventFile.case_id == case_id, TimelineEventFile.event_key == event_key)
