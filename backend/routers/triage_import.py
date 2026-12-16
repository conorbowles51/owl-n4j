"""Import from triage: the bundles in this machine's import folder, and reading one into a case."""
import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from postgres.models.user import User
from postgres.session import get_db
from routers.users import get_current_db_user
from services import triage_import
from services.background_task_storage import background_task_storage

router = APIRouter(prefix='/api/triage-import', tags=['triage-import'])


def _check(db, case_id, user):
    from services.case_service import CaseAccessDenied, CaseNotFound, check_case_access
    try:
        check_case_access(db, case_id, user, required_permission=('evidence', 'upload'))
    except (CaseNotFound, CaseAccessDenied) as exc:
        raise HTTPException(403, str(exc)) from exc


class StartImport(BaseModel):
    case_id: UUID
    bundle: str
    process: bool = True


@router.get('')
def read_imports(case_id: UUID, user: User = Depends(get_current_db_user), db: Session = Depends(get_db)):
    """Whether this installation imports from triage, the bundles waiting, and this case's imports, newest first."""
    _check(db, case_id, user)
    if triage_import.import_root() is None:
        return dict(available=False, bundles=[], imports=[])
    tasks = background_task_storage.list_tasks(case_id=str(case_id), db=db)
    return dict(available=True, bundles=triage_import.bundles(),
                imports=[triage_import.state(t) for t in tasks if t['task_type'] == triage_import.TASK_TYPE])


@router.post('', status_code=202)
async def start_import(body: StartImport, user: User = Depends(get_current_db_user), db: Session = Depends(get_db)):
    """Start reading a bundle into a case, or continue one that stopped."""
    from postgres.session import _get_session_local

    def begin():
        _check(db, body.case_id, user)
        return triage_import.start(body.bundle, case_id=body.case_id, user=user, process=body.process,
                                   session=_get_session_local(), engine=db.get_bind())
    try:
        started = await run_in_threadpool(begin)
    except triage_import.ImportProblem as exc:
        raise HTTPException(409, str(exc)) from exc
    coroutine = started.pop('coroutine', None)
    if coroutine is not None:
        task = asyncio.create_task(coroutine)
        triage_import._running.add(task)
        task.add_done_callback(triage_import._running.discard)
    return started
