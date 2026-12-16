"""Leads of the Review step (fraud plan U2): the list for a matter, one lead's payments page by page, and a
person's decision on a lead. GET needs case view; POST needs case edit. Only a person decides
(services.financial.leads); a model's actor is refused there."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from postgres.session import get_db
from routers.case_access import case_access_dependency
from routers.users import get_current_db_user
from services.financial import leads as L
from services.financial import schedule as S
from services.financial.matters import MatterError
from services.financial.quarantine_row import ActorError, actor_from_user


def _permission(request: Request, payload: dict):
    return ('case', 'view') if request.method == 'GET' else ('case', 'edit')


router = APIRouter(prefix='/api/financial/matters', tags=['financial'],
                   dependencies=[Depends(get_current_db_user), Depends(case_access_dependency(_permission))])


def _fail(exc):
    raise HTTPException(status_code=getattr(exc, 'status_code', 422), detail=str(exc)) from exc


class LeadDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decision: Literal['explained', 'unexplained', 'needs_record', 'reopened']
    reason: str = Field(default='', max_length=4000)
    line_ids: list[str] | None = Field(default=None, max_length=100000)
    proposal: Literal['allowed_pay', 'reimbursement', 'gift_habit'] | None = None
    authority_id: str | None = Field(default=None, max_length=64)
    record: str | None = Field(default=None, max_length=500)


@router.get('/{matter_id}/leads')
def get_leads(matter_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """Every check with its counts and every lead with its payments, proposals and decisions."""
    try:
        return L.review(db, case_id=case_id, matter_id=matter_id)
    except (L.LeadError, MatterError) as exc:
        _fail(exc)


@router.get('/{matter_id}/leads/{lead_id}/lines')
def get_lead_lines(matter_id: UUID, lead_id: str, case_id: UUID = Query(...), offset: int = Query(0, ge=0),
                   limit: int = Query(L.MAX_LINES_IN_LIST, ge=1, le=1000), db: Session = Depends(get_db)):
    try:
        return L.lead_lines(db, case_id=case_id, matter_id=matter_id, lead_id_=lead_id, offset=offset, limit=limit)
    except (L.LeadError, MatterError) as exc:
        _fail(exc)


@router.post('/{matter_id}/leads/{lead_id}/decisions')
def post_lead_decision(matter_id: UUID, lead_id: str, body: LeadDecision, case_id: UUID = Query(...),
                       db: Session = Depends(get_db), current_user=Depends(get_current_db_user)):
    try:
        return L.decide(db, case_id=case_id, matter_id=matter_id, lead_id_=lead_id, decision=body.decision,
                        reason=body.reason, line_ids=body.line_ids, proposal=body.proposal,
                        authority_id=body.authority_id, record=body.record, actor=actor_from_user(current_user))
    except (L.LeadError, MatterError, ActorError) as exc:
        _fail(exc)


# The schedule (fraud plan U8): the payments marked unexplained, each sum counted once.

class ScheduleDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    decision: Literal['unexplained', 'reopened']
    reason: str = Field(max_length=4000)
    line_ids: list[str] = Field(min_length=1, max_length=S.MAX_DECIDE)


@router.get('/{matter_id}/schedule')
def get_schedule(matter_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """The schedule: its lines with their payments, the total, what adds 0 and why, and money put back."""
    try:
        return S.schedule_view(db, case_id=case_id, matter_id=matter_id)
    except (S.ScheduleError, MatterError) as exc:
        _fail(exc)


@router.get('/{matter_id}/schedule/payments')
def find_schedule_payments(matter_id: UUID, case_id: UUID = Query(...), q: str = Query('', max_length=200),
                           offset: int = Query(0, ge=0), limit: int = Query(S.MAX_FOUND, ge=1, le=200),
                           db: Session = Depends(get_db)):
    """Payments in the case a person can add to the schedule."""
    try:
        return S.find_payments(db, case_id=case_id, matter_id=matter_id, q=q, offset=offset, limit=limit)
    except (S.ScheduleError, MatterError) as exc:
        _fail(exc)


@router.post('/{matter_id}/schedule/decisions')
def post_schedule_decision(matter_id: UUID, body: ScheduleDecision, case_id: UUID = Query(...),
                           db: Session = Depends(get_db), current_user=Depends(get_current_db_user)):
    """A person adds payments to the schedule, or takes them out."""
    try:
        return S.decide(db, case_id=case_id, matter_id=matter_id, line_ids=body.line_ids, decision=body.decision,
                        reason=body.reason, actor=actor_from_user(current_user))
    except (S.ScheduleError, MatterError, ActorError) as exc:
        _fail(exc)


@router.get('/{matter_id}/schedule/export')
def export_schedule(matter_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """The whole schedule as a workbook, with the file, page and printed text of every statement line."""
    try:
        content = S.export_xlsx(db, case_id=case_id, matter_id=matter_id)
    except (S.ScheduleError, MatterError) as exc:
        _fail(exc)
    return Response(content, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                    headers={'Content-Disposition': f'attachment; filename="schedule-{str(matter_id)[:8]}.xlsx"'})
