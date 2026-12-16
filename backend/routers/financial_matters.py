"""Whose money a case is about (fraud plan U1): matters and Loupe's suggestions for them.

GET routes need case view; every other route needs case edit. Every write is a person's decision
(services.financial.matters); a model's actor is refused there.
"""
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from postgres.session import get_db
from routers.case_access import case_access_dependency
from routers.users import get_current_db_user
from services.financial.quarantine_row import ActorError, actor_from_user
from services.financial import matters as M
from services.financial import matter_suggestions as S
from services.financial import matter_brief as B

logger = logging.getLogger(__name__)


def _permission(request: Request, payload: dict):
    return ('case', 'view') if request.method == 'GET' else ('case', 'edit')


router = APIRouter(prefix='/api/financial/matters', tags=['financial'],
                   dependencies=[Depends(get_current_db_user), Depends(case_access_dependency(_permission))])


def _fail(exc):
    raise HTTPException(status_code=getattr(exc, 'status_code', 422), detail=str(exc)) from exc


class SuggestionDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    matter_id: UUID | None = None
    choice: str | None = Field(default=None, max_length=24)
    reason: str = Field(default='', max_length=4000)


@router.get('')
def get_matters(case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """The case's matters, each with its relationship, roles, account kinds, authority, history and tests."""
    try:
        return M.list_matters(db, case_id=case_id)
    except M.MatterError as exc:
        _fail(exc)


@router.get('/files')
def get_files(case_id: UUID = Query(...), q: str = Query('', max_length=200), db: Session = Depends(get_db)):
    """Files of the case to cite for an authority item, found by name."""
    return M.find_files(db, case_id=case_id, q=q)


@router.get('/parties')
def get_parties(case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """People and businesses of the case to choose from when adding a role."""
    return M.list_parties(db, case_id=case_id)


@router.post('')
def post_matter(body: M.NewMatter, case_id: UUID = Query(...), db: Session = Depends(get_db),
                current_user=Depends(get_current_db_user)):
    try:
        return M.create_matter(db, case_id=case_id, request=body, actor=actor_from_user(current_user))
    except (M.MatterError, ActorError) as exc:
        _fail(exc)


@router.post('/{matter_id}/changes')
def post_matter_change(matter_id: UUID, body: M.MatterChange, case_id: UUID = Query(...), db: Session = Depends(get_db),
                       current_user=Depends(get_current_db_user)):
    try:
        return M.change_matter(db, case_id=case_id, matter_id=matter_id, request=body, actor=actor_from_user(current_user))
    except (M.MatterError, ActorError) as exc:
        _fail(exc)


@router.get('/suggestions')
def get_suggestions(case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """Loupe's suggestions, rebuilt first when the case's payments or accounts changed since the last build."""
    try:
        return S.suggestions_view(db, case_id=case_id)
    except S.SuggestionError as exc:
        _fail(exc)
    except Exception:
        logger.exception('Matter suggestions failed for case %s', case_id)
        raise HTTPException(status_code=500, detail="Loupe's suggestions could not be prepared.")


@router.post('/suggestions/rebuild')
def post_rebuild(case_id: UUID = Query(...), db: Session = Depends(get_db)):
    try:
        return S.suggestions_view(db, case_id=case_id, force=True)
    except S.SuggestionError as exc:
        _fail(exc)


@router.post('/suggestions/{suggestion_id}/confirm')
def post_confirm(suggestion_id: UUID, body: SuggestionDecision, case_id: UUID = Query(...), db: Session = Depends(get_db),
                 current_user=Depends(get_current_db_user)):
    if body.matter_id is None:
        raise HTTPException(status_code=422, detail='Choose the matter this belongs to.')
    try:
        return S.confirm(db, case_id=case_id, suggestion_id=suggestion_id, matter_id=body.matter_id,
                         actor=actor_from_user(current_user), choice=body.choice, reason=body.reason)
    except (S.SuggestionError, M.MatterError, ActorError) as exc:
        _fail(exc)


@router.post('/suggestions/{suggestion_id}/reject')
def post_reject(suggestion_id: UUID, body: SuggestionDecision, case_id: UUID = Query(...), db: Session = Depends(get_db),
                current_user=Depends(get_current_db_user)):
    try:
        return S.reject(db, case_id=case_id, suggestion_id=suggestion_id, actor=actor_from_user(current_user), reason=body.reason)
    except (S.SuggestionError, M.MatterError, ActorError) as exc:
        _fail(exc)


@router.post('/suggestions/{suggestion_id}/reopen')
def post_reopen(suggestion_id: UUID, body: SuggestionDecision, case_id: UUID = Query(...), db: Session = Depends(get_db),
                current_user=Depends(get_current_db_user)):
    try:
        return S.reopen(db, case_id=case_id, suggestion_id=suggestion_id, actor=actor_from_user(current_user), reason=body.reason)
    except (S.SuggestionError, M.MatterError, ActorError) as exc:
        _fail(exc)


@router.get('/{matter_id}/brief')
def get_brief(matter_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """The matter's brief, its versions, the latest reading by the model with each point's decision, and the names in
    the production that match each person."""
    try:
        return B.brief_view(db, case_id=case_id, matter_id=matter_id)
    except (B.BriefError, M.MatterError) as exc:
        _fail(exc)


@router.post('/{matter_id}/brief/read')
def post_brief_read(matter_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                    current_user=Depends(get_current_db_user)):
    """Ask the model to read the current brief. Its reading is stored as suggestions; nothing in the matter changes."""
    try:
        return B.read_brief(db, case_id=case_id, matter_id=matter_id, actor=actor_from_user(current_user))
    except (B.BriefError, M.MatterError, ActorError) as exc:
        _fail(exc)


@router.post('/{matter_id}/brief/items')
def post_brief_item(matter_id: UUID, body: B.ItemDecision, case_id: UUID = Query(...), db: Session = Depends(get_db),
                    current_user=Depends(get_current_db_user)):
    """A person's Confirm, Change or Drop on one point of the reading."""
    try:
        return B.decide(db, case_id=case_id, matter_id=matter_id, request=body, actor=actor_from_user(current_user))
    except (B.BriefError, M.MatterError, ActorError) as exc:
        _fail(exc)


@router.get('/{matter_id}/paid-for')
def get_paid_for(matter_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """Paid for the trusted person (fraud plan U4): payments from the owner's money to payees tied to the trusted
    person, as leads with their statement lines. Runs on every payment of the accounts the matter marks."""
    from services.financial import paid_for as P
    try:
        return P.paid_for_view(db, case_id=case_id, matter_id=matter_id)
    except P.PaidForError as exc:
        _fail(exc)


@router.get('/{matter_id}/owed')
def get_owed(matter_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """Accounts holding several owners' money (fraud plan U7): what is owed to each owner against the bank balance,
    the shortfall, the leads, each joint holder's contribution and the tracing rules. Read-only."""
    from services.financial import several_owners as S
    try:
        return S.owed_view(db, case_id=case_id, matter_id=matter_id)
    except S.SeveralOwnersError as exc:
        _fail(exc)


@router.get('/{matter_id}/stated-loss')
def get_stated_loss(matter_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """A loss figure or schedule someone else stated (fraud plan U9), tested line by line: each line's verdicts with
    their reasons and statement lines, and the money the lines leave out. Read-only."""
    from services.financial import stated_loss as T
    try:
        return T.verdicts_view(db, case_id=case_id, matter_id=matter_id)
    except T.StatedLossError as exc:
        _fail(exc)
