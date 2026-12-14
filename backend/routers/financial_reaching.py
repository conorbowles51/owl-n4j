"""Money reaching the trusted circle (fraud plan U3): the routes from the owner's accounts to each trusted person and
other beneficiary on a matter, each sum counted once, and the brief's three groups. Read only: case view."""
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from postgres.session import get_db
from routers.case_access import case_access_dependency
from routers.users import get_current_db_user
from services.financial import money_reaching as R

logger = logging.getLogger(__name__)


def _permission(request: Request, payload: dict):
    return ('case', 'view')


router = APIRouter(prefix='/api/financial/reaching', tags=['financial'],
                   dependencies=[Depends(get_current_db_user), Depends(case_access_dependency(_permission))])


@router.get('/{matter_id}')
def get_reaching(matter_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db)):
    try:
        return R.reaching_view(db, case_id=case_id, matter_id=matter_id)
    except ValueError as exc:
        raise HTTPException(status_code=getattr(exc, 'status_code', 422), detail=str(exc)) from exc
