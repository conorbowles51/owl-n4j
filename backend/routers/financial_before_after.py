"""What changed (fraud plan U5): the owner's money before and after the matter's dates, cash, deposits with no source,
balances and signs of harm. Read-only; needs case view. Every figure carries the payments it counts."""
import logging
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from postgres.session import get_db
from routers.case_access import case_access_dependency
from routers.users import get_current_db_user
from services.financial.view_cache import cached_view

logger = logging.getLogger(__name__)

router = APIRouter(prefix='/api/financial/before-after', tags=['financial'],
                   dependencies=[Depends(get_current_db_user), Depends(case_access_dependency(lambda request, payload: ('case', 'view')))])


@router.get('')
@cached_view('before-after')
def get_before_after(case_id: UUID = Query(...), matter_id: Optional[UUID] = Query(None), db: Session = Depends(get_db)):
    from services.financial.before_after import BeforeAfterError, before_after
    from services.financial.ledger_summary import LedgerSummaryError
    from services.financial.matters import MatterError
    try:
        return before_after(db, case_id=case_id, matter_id=matter_id)
    except (BeforeAfterError, MatterError) as exc:
        raise HTTPException(status_code=getattr(exc, 'status_code', 422), detail=str(exc)) from exc
    except LedgerSummaryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except Exception:
        logger.exception('What changed failed for case %s', case_id)
        raise HTTPException(status_code=500, detail='What changed could not be worked out. Try again in a minute.')
