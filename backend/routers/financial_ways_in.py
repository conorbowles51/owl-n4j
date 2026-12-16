"""The ways in to the Embezzlement review besides a brief (fraud plan U1B, F to I): from a person or business, from an
account, from a stated figure, or from the whole production. GET routes need case view; starting a matter needs case
edit and is a person's decision (services.financial.ways_in)."""
import logging
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from postgres.session import get_db
from routers.case_access import case_access_dependency
from routers.users import get_current_db_user
from services.financial import ways_in as W
from services.financial.matters import MatterError
from services.financial.quarantine_row import ActorError, actor_from_user
from services.financial.view_cache import cached_view

logger = logging.getLogger(__name__)


def _permission(request: Request, payload: dict):
    return ('case', 'view') if request.method == 'GET' else ('case', 'edit')


router = APIRouter(prefix='/api/financial/ways-in', tags=['financial'],
                   dependencies=[Depends(get_current_db_user), Depends(case_access_dependency(_permission))])


def _run(read):
    try:
        return read()
    except ValueError as exc:  # the modules' own refusals, in words for the screen
        raise HTTPException(status_code=getattr(exc, 'status_code', 422), detail=str(exc)) from exc


@router.get('/people')
def get_people(case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """The people and businesses to start from, with how many accounts each holds."""
    return _run(lambda: W.choices(db, case_id=case_id))


@router.get('/production')
@cached_view('ways-in-production')
def get_production(case_id: UUID = Query(...), db: Session = Depends(get_db)):
    """Every account with its holder, and the money that moved between holders, largest first."""
    return _run(lambda: W.production_view(db, case_id=case_id))


@router.get('/production/lines')
@cached_view('ways-in-production-lines')
def get_production_lines(case_id: UUID = Query(...), kind: Literal['between', 'own', 'shared', 'unknown', 'amount_only'] = Query('between'),
                         from_key: Optional[str] = Query(None, max_length=600), to_key: Optional[str] = Query(None, max_length=600),
                         from_account: Optional[UUID] = Query(None), to_account: Optional[UUID] = Query(None),
                         offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=W.MAX_PAGE), db: Session = Depends(get_db)):
    """One page of the paired lines behind a figure of the production view, with their total."""
    return _run(lambda: W.production_lines(db, case_id=case_id, kind=kind, from_key=from_key, to_key=to_key,
                                           from_account=str(from_account) if from_account else None,
                                           to_account=str(to_account) if to_account else None, offset=offset, limit=limit))


@router.get('/person')
@cached_view('ways-in-person')
def get_person(case_id: UUID = Query(...), party_id: Optional[UUID] = Query(None), name: Optional[str] = Query(None, max_length=255),
               db: Session = Depends(get_db)):
    """A person or business: their accounts, the money that reached them, who they paid and were paid by."""
    return _run(lambda: W.person_view(db, case_id=case_id, party_id=party_id, name=name))


@router.get('/account')
@cached_view('ways-in-account')
def get_account(case_id: UUID = Query(...), account_id: UUID = Query(...), db: Session = Depends(get_db)):
    """An account: its holders, the facts Loupe suggests about it, and its counterparties in and out."""
    return _run(lambda: W.account_view(db, case_id=case_id, account_id=account_id))


@router.get('/counterparty-lines')
@cached_view('ways-in-counterparty-lines')
def get_counterparty_lines(case_id: UUID = Query(...), way: Literal['in', 'out'] = Query(...), key: str = Query(..., max_length=600),
                           account_id: Optional[UUID] = Query(None), party_id: Optional[UUID] = Query(None),
                           name: Optional[str] = Query(None, max_length=255), offset: int = Query(0, ge=0),
                           limit: int = Query(50, ge=1, le=W.MAX_PAGE), db: Session = Depends(get_db)):
    """One page of the lines behind one counterparty of an account or a person, with their total."""
    return _run(lambda: W.counterparty_lines(db, case_id=case_id, way=way, key=key, account_id=account_id, party_id=party_id,
                                             name=name, offset=offset, limit=limit))


@router.post('/start')
def post_start(body: W.StartInput, case_id: UUID = Query(...), db: Session = Depends(get_db),
               current_user=Depends(get_current_db_user)):
    """Open a matter, or add to one, with the roles, account kinds and stated figures the person chose."""
    try:
        return W.start(db, case_id=case_id, request=body, actor=actor_from_user(current_user))
    except (W.WaysInError, MatterError, ActorError) as exc:
        raise HTTPException(status_code=getattr(exc, 'status_code', 422), detail=str(exc)) from exc
