"""Evidence by part (fraud plan U10): the case's evidence beyond the statements, searched for a matter and filed under
the four parts, with Loupe's readings of documents. GET needs case view; deciding a reading needs case edit and is a
person's decision (services.financial.evidence_parts)."""
import logging
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from postgres.session import get_db
from routers.case_access import case_access_dependency
from routers.users import get_current_db_user
from services.financial.quarantine_row import ActorError, actor_from_user

logger = logging.getLogger(__name__)


def _permission(request: Request, payload: dict):
    return ('case', 'view') if request.method == 'GET' else ('case', 'edit')


router = APIRouter(prefix='/api/financial/evidence-parts', tags=['financial'],
                   dependencies=[Depends(get_current_db_user), Depends(case_access_dependency(_permission))])


class ReadingDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    key: str = Field(min_length=8, max_length=64)
    matter_id: Optional[UUID] = None
    line_id: Optional[UUID] = None
    reason: str = Field(default='', max_length=4000)


def _errors():
    from services.financial.evidence_parts import EvidencePartsError
    from services.financial.matters import MatterError
    return (EvidencePartsError, MatterError, ActorError, ValueError)


def _fail(exc):
    raise HTTPException(status_code=getattr(exc, 'status_code', 422), detail=str(exc)) from exc


@router.get('')
def get_evidence_parts(case_id: UUID = Query(...), matter_id: UUID = Query(...), part: Optional[int] = Query(None, ge=0, le=4),
                       offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    from services.financial.evidence_parts import evidence_view
    try:
        return evidence_view(db, case_id=case_id, matter_id=matter_id, part=part, offset=offset, limit=limit)
    except _errors() as exc:
        _fail(exc)
    except Exception:
        logger.exception('Evidence by part failed for case %s', case_id)
        raise HTTPException(status_code=500, detail='The evidence search could not be run. Try again in a minute.')


@router.post('/readings/confirm')
def post_confirm(body: ReadingDecision, case_id: UUID = Query(...), db: Session = Depends(get_db),
                 current_user=Depends(get_current_db_user)):
    from services.financial.evidence_parts import confirm_reading
    if body.matter_id is None:
        raise HTTPException(status_code=422, detail='Choose the matter this belongs to.')
    try:
        return confirm_reading(db, case_id=case_id, matter_id=body.matter_id, key=body.key,
                               actor=actor_from_user(current_user), reason=body.reason, line_id=body.line_id)
    except _errors() as exc:
        _fail(exc)


@router.post('/readings/reject')
def post_reject(body: ReadingDecision, case_id: UUID = Query(...), db: Session = Depends(get_db),
                current_user=Depends(get_current_db_user)):
    from services.financial.evidence_parts import reject_reading
    try:
        return reject_reading(db, case_id=case_id, key=body.key, actor=actor_from_user(current_user), reason=body.reason)
    except _errors() as exc:
        _fail(exc)


@router.post('/readings/reopen')
def post_reopen(body: ReadingDecision, case_id: UUID = Query(...), db: Session = Depends(get_db),
                current_user=Depends(get_current_db_user)):
    from services.financial.evidence_parts import reopen_reading
    try:
        return reopen_reading(db, case_id=case_id, key=body.key, actor=actor_from_user(current_user), reason=body.reason)
    except _errors() as exc:
        _fail(exc)


@router.get('/case')
def get_case(case_id: UUID = Query(...), matter_id: UUID = Query(...), db: Session = Depends(get_db)):
    """The case, part by part (fraud plan U11): every item of the matter under the part it supports."""
    from services.financial.case_parts import case_view
    try:
        return case_view(db, case_id=case_id, matter_id=matter_id)
    except _errors() as exc:
        _fail(exc)
    except Exception:
        logger.exception('The case by part failed for case %s', case_id)
        raise HTTPException(status_code=500, detail='The case could not be put together. Try again in a minute.')


@router.get('/case/evidence')
def get_case_evidence(case_id: UUID = Query(...), matter_id: UUID = Query(...), part: int = Query(..., ge=0, le=4),
                      group: Optional[Literal['from', 'outside', 'against']] = Query(None), offset: int = Query(0, ge=0),
                      limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    from services.financial.case_parts import evidence_page
    try:
        return evidence_page(db, case_id=case_id, matter_id=matter_id, part=part, group=group, offset=offset, limit=limit)
    except _errors() as exc:
        _fail(exc)


@router.get('/case/export')
def get_case_export(case_id: UUID = Query(...), matter_id: UUID = Query(...), format: Literal['pdf', 'xlsx'] = Query('pdf'),
                    db: Session = Depends(get_db)):
    """The four columns with every item's source reference, as a PDF or a workbook."""
    from services.financial.case_parts_export import export_case
    try:
        content, media_type, name = export_case(db, case_id=case_id, matter_id=matter_id, kind=format)
    except _errors() as exc:
        _fail(exc)
    return Response(content=content, media_type=media_type, headers={'Content-Disposition': f'attachment; filename="{name}"',
                                                                     'Cache-Control': 'no-store'})
