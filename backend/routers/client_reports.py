"""Client reports: the case work a person chooses for a client, as a PDF or Word file (cf-casereport).

Reading and printing need case view; making, changing and adding to a report need case edit.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from postgres.models.user import User
from postgres.session import get_db
from routers.case_access import require_case_edit, require_case_view
from routers.users import get_current_db_user
from services import client_report as CR

router = APIRouter(prefix="/api/cases/{case_id}/client-reports", tags=["client-reports"])


class ReportCreate(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    client_name: str | None = Field(default=None, max_length=300)


class ReportUpdate(BaseModel):
    expected_version: int
    title: str | None = Field(default=None, max_length=300)
    client_name: str | None = Field(default=None, max_length=300)
    privilege_marking: str | None = None
    sections: list[dict[str, Any]] | None = None


class ItemAdd(BaseModel):
    type: str
    id: str = Field(max_length=512)
    report_id: UUID | None = None


def _fail(exc: Exception):
    if isinstance(exc, CR.ClientReportNotFound):
        raise HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, CR.ClientReportConflict):
        raise HTTPException(status_code=409, detail=str(exc))
    raise HTTPException(status_code=422, detail=str(exc))


@router.get("", dependencies=[Depends(require_case_view)])
def list_client_reports(case_id: UUID, db: Session = Depends(get_db)):
    return {"reports": CR.list_reports(db, case_id)}


@router.post("", dependencies=[Depends(require_case_edit)], status_code=201)
def create_client_report(case_id: UUID, body: ReportCreate, db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    return CR.create_report(db, case_id, user, title=body.title, client_name=body.client_name)


@router.get("/options", dependencies=[Depends(require_case_view)])
def client_report_options(case_id: UUID, kind: str, q: str = Query("", max_length=200), db: Session = Depends(get_db)):
    try:
        return {"options": CR.options(db, case_id, kind, q)}
    except CR.ClientReportError as exc:
        _fail(exc)


@router.post("/items", dependencies=[Depends(require_case_edit)])
def add_client_report_item(case_id: UUID, body: ItemAdd, db: Session = Depends(get_db),
                           user: User = Depends(get_current_db_user)):
    """Adds to the report named, or to the case's most recently changed report (a new one when there is none)."""
    try:
        return CR.add_item(db, case_id, user, item_type=body.type, item_id=body.id, report_id=body.report_id)
    except CR.ClientReportError as exc:
        _fail(exc)


@router.get("/{report_id}", dependencies=[Depends(require_case_view)])
def get_client_report(case_id: UUID, report_id: UUID, resolved: bool = False, db: Session = Depends(get_db)):
    """The report; with ``resolved`` each item as it will print: heading, source lines and the places they open."""
    try:
        report = CR.get_report(db, case_id, report_id)
    except CR.ClientReportError as exc:
        _fail(exc)
    if resolved:
        report["resolved"] = [{"kind": s["kind"], "title": s["title"], "items": [
            {k: v for k, v in item.items() if k != "html"} for item in s["items"]]}
            for s in CR.resolve(db, case_id, report)]
    return report


@router.patch("/{report_id}", dependencies=[Depends(require_case_edit)])
def update_client_report(case_id: UUID, report_id: UUID, body: ReportUpdate, db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    try:
        return CR.update_report(db, case_id, report_id, user, expected_version=body.expected_version,
                                title=body.title, client_name=body.client_name,
                                privilege_marking=body.privilege_marking, sections=body.sections)
    except CR.ClientReportError as exc:
        _fail(exc)


@router.delete("/{report_id}", dependencies=[Depends(require_case_edit)], status_code=204)
def delete_client_report(case_id: UUID, report_id: UUID, db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    try:
        CR.delete_report(db, case_id, report_id, user)
    except CR.ClientReportError as exc:
        _fail(exc)
    return Response(status_code=204)


@router.post("/{report_id}/export", dependencies=[Depends(require_case_view)])
def export_client_report(case_id: UUID, report_id: UUID, format: Literal["pdf", "docx"] = "pdf",
                         db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    from postgres.models.case import Case
    try:
        report = CR.get_report(db, case_id, report_id)
        sections = CR.resolve(db, case_id, report)
        case = db.query(Case).filter(Case.id == case_id).first()
        kwargs = dict(case_name=case.title if case else "", prepared_by=user.name or user.email)
        content = CR.render_pdf(report, sections, **kwargs) if format == "pdf" else CR.render_docx(report, sections, **kwargs)
    except CR.ClientReportError as exc:
        _fail(exc)
    stem = "".join(c if c.isalnum() or c in "-_" else "-" for c in report["title"].lower()).strip("-")[:60] or "client-report"
    filename = f"{stem}-{datetime.now().strftime('%Y%m%d')}.{format}"
    media = "application/pdf" if format == "pdf" else \
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return Response(content=content, media_type=media, headers={
        "Content-Disposition": f'attachment; filename="{filename}"; filename*=UTF-8\'\'{quote(filename)}'})
