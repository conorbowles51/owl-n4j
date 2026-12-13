"""Phone interpretation API, prefix ``/api/phones`` (02; placement fixed by 03 section 4.1).

Registry review queue (02 section 3.4): admin only, because the registry is global. Coverage map (02 section 7)
and the readings queue (02 sections 6.8, 6.10): anyone who can view the case; deciding needs case edit.
"""
from __future__ import annotations

import os
from datetime import date, datetime
from typing import List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from services.phone import view_zone
from services.phone.view_zone import viewer_scope
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from postgres.models.user import User
from postgres.session import get_db
from routers.case_access import authorize_case
from routers.users import get_current_db_user, require_admin, require_super_admin
from services.financial.quarantine_row import ActorError, actor_from_user
from services.phone import (corrections, coverage, external_processing, identities, identity_decisions, phone_setup,
                           readings, registry)

# Phone times follow the asking person's own view zone on every screen route; exports keep the case zone (view_zone).
router = APIRouter(prefix="/api/phones", tags=["phones"], dependencies=[Depends(viewer_scope)])

FlagState = Literal["open", "acknowledged", "mapping_needed", "mapped", "dismissed"]


class FlagTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to: Literal["open", "acknowledged", "mapping_needed", "dismissed"]
    reason: str = Field(min_length=1, max_length=4000)


class ExportDescribeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    filter: dict
    # "timeline_lens": the filter is the Timeline phone lens filter and the totals are the lens's (03 12.2)
    source: Literal["stream", "timeline_lens"] = "stream"


class ExportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    format: Literal["pdf", "rsmf"] = "pdf"
    source: Literal["stream", "timeline_lens", "collection", "finding", "dossier", "statement_check",
                    "analysis_result", "incident_window", "phone_profile"] = "stream"
    filter: dict
    options: dict = Field(default_factory=dict)


@router.post("/exports/describe")
def describe_export(body: ExportDescribeBody, db: Session = Depends(get_db),
                    user: User = Depends(get_current_db_user)):
    """What an export of this filter holds (03 section 12.2 steps 1 and 2): totals, phones, zone, unconfirmed rows."""
    from services.phone.exports import jobs
    authorize_case(db, body.case_id, user, ("case", "view"))
    try:
        out = jobs.describe_source(db.connection(), body.case_id, body.source, body.filter)
        # machine text on the attachments in scope: the dialog asks to confirm it or keep it marked (07 5 Media)
        out["machine_text"] = jobs.describe_machine_text(db.connection(), body.case_id, body.filter,
                                                         lens=body.source == "timeline_lens")
        return out
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc.errors()[0].get("msg")))


@router.post("/exports", status_code=202)
def create_export(body: ExportBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Queue an export (03 section 12.2); the phone worker draws it."""
    from services.phone.exports import jobs
    authorize_case(db, body.case_id, user, ("case", "view"))
    try:
        out = jobs.create(db.connection(), case_id=body.case_id, user_id=user.id, fmt=body.format,
                          source=body.source, filter_body=body.filter, options=body.options)
    except jobs.ExportError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc.errors()[0].get("msg")))
    db.commit()
    return out


class ExportPreviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    source: Literal["stream", "timeline_lens", "collection", "finding", "dossier", "statement_check",
                    "analysis_result", "incident_window"] = "stream"
    filter: dict
    options: dict = Field(default_factory=dict)


@router.post("/exports/preview")
def preview_export(body: ExportPreviewBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The first page of the PDF, drawn by the export's own formatter (07 J-14 step 4); nothing is stored."""
    from services.phone.exports import jobs, pdf
    authorize_case(db, body.case_id, user, ("case", "view"))
    try:
        return jobs.preview(db.get_bind(), body.case_id, user.id, body.source, body.filter, body.options)
    except jobs.ExportError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc.errors()[0].get("msg")))
    except pdf.RenderStopped as exc:
        raise _failure("The preview could not be drawn.", exc)


@router.get("/exports")
def export_history(case_id: UUID = Query(...), db: Session = Depends(get_db),
                   user: User = Depends(get_current_db_user)):
    from services.phone.exports import jobs
    authorize_case(db, case_id, user, ("case", "view"))
    return {"case_id": str(case_id), "items": jobs.history(db.connection(), case_id)}


@router.get("/exports/{export_id}")
def export_state(export_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                 user: User = Depends(get_current_db_user)):
    from services.phone.exports import jobs
    authorize_case(db, case_id, user, ("case", "view"))
    out = jobs.get(db.connection(), case_id, export_id)
    if out is None:
        raise HTTPException(status_code=404, detail="That export is not in this case.")
    return out


@router.get("/exports/{export_id}/file")
def export_file(export_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                user: User = Depends(get_current_db_user)):
    from fastapi.responses import FileResponse

    from services.phone.exports import jobs
    authorize_case(db, case_id, user, ("case", "view"))
    r = jobs.file_of(db.connection(), case_id, export_id)
    if r is None or not r.storage_path or not os.path.exists(r.storage_path):
        raise HTTPException(status_code=404, detail="That export has no finished file.")
    # an RSMF file is an RFC 5322 message (Relativity's RSMF specification)
    media = "message/rfc822" if (r.filename or "").endswith(".rsmf") else "application/pdf"
    return FileResponse(r.storage_path, media_type=media, filename=r.filename,
                        headers={"X-Content-SHA256": r.sha256 or ""})


@router.get("/compare")
def compare_phones(case_id: UUID = Query(...), a: UUID = Query(...), b: UUID = Query(...),
                   person: Optional[str] = Query(None, max_length=512), db: Session = Depends(get_db),
                   user: User = Depends(get_current_db_user)):
    """Compare two phones of the case (07 J-16): messages and calls on both, only on one, only on the other."""
    from services.phone import compare as phone_compare
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return phone_compare.compare(db.connection(), case_id, a, b, person=person or None)
    except phone_compare.NotFound:
        raise HTTPException(status_code=404, detail="Both phones must be in this case.")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/person-across")
def person_across(case_id: UUID = Query(...), people: str = Query(..., max_length=4000),
                  phones: Optional[str] = Query(None, max_length=4000), with_people: Optional[str] = Query(
                      None, alias="with", max_length=4000), only: Optional[str] = Query(None, max_length=80),
                  offset: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=500), db: Session = Depends(get_db),
                  user: User = Depends(get_current_db_user)):
    """One person across every phone in scope (phones redesign screen 3): a card per phone, their contacts once each
    with the phones that hold them, what differs between the phones, contact over time, places and next steps."""
    from services.phone import person_across as PA
    authorize_case(db, case_id, user, ("case", "view"))
    split = (lambda v: [x for x in (v or "").split(",") if x])
    try:
        return PA.person_across(db.connection(), case_id, split(people), phones=split(phones) or None,
                                with_keys=split(with_people) or None, offset=offset, limit=limit, only=only or None)
    except PA.NotInCase as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/moment/picker")
def phones_moment_picker(case_id: UUID = Query(...), db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    """Around a moment opened on its own (pd-multi): each phone's first and last record and a moment to start on,
    inside the time the most phones cover."""
    from services.phone import moment as MO
    authorize_case(db, case_id, user, ("case", "view"))
    return MO.picker(db.connection(), case_id)


@router.get("/between/choices")
def between_choices(case_id: UUID = Query(...), a: Optional[str] = Query(None, max_length=4000),
                    phones: Optional[str] = Query(None, max_length=4000), db: Session = Depends(get_db),
                    user: User = Depends(get_current_db_user)):
    """Between two people (pd-search): the picker's choices, each phone's owner and the busiest people, and with a
    first person ``a``, who they are most in touch with, each count the one the conversation opens with."""
    from services.phone import between as BW
    from services.phone import person_across as PA
    authorize_case(db, case_id, user, ("case", "view"))
    split = (lambda v: [x for x in (v or "").split(",") if x])
    try:
        return BW.choices(db.connection(), case_id, split(a) or None, phones=split(phones) or None)
    except PA.NotInCase as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/moment")
def phones_moment(case_id: UUID = Query(...), from_at: str = Query(..., alias="from", max_length=40),
                  to_at: str = Query(..., alias="to", max_length=40), phones: Optional[str] = Query(None, max_length=4000),
                  at: Optional[str] = Query(None, max_length=40), from_record: Optional[str] = Query(None, max_length=80),
                  db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Around a moment on every phone in scope (phones redesign screen 4): a lane per phone with not recording drawn
    apart from quiet, together and apart for every pair of phones, the records in order, the places and next steps."""
    from services.phone import moment as MO
    from services.phone import person_across as PA
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return MO.moment(db.connection(), case_id, from_at, to_at,
                         phones=[x for x in (phones or "").split(",") if x] or None, at=at, from_record=from_record)
    except PA.NotInCase as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


def _chrono_args(phones: str, kinds: Optional[str]):
    from services.phone import chronology as CH
    ph = [x for x in phones.split(",") if x]
    if not ph:
        raise HTTPException(status_code=422, detail="Choose a phone.")
    try:
        ph = [str(UUID(x)) for x in ph]
    except ValueError:
        raise HTTPException(status_code=422, detail="A phone in the address is not a phone of this case.")
    ks = [x for x in (kinds or "").split(",") if x] or list(CH.DEFAULT_KINDS)
    return ph, ks


def _chrono_phones_in_case(db, case_id, phones):
    from sqlalchemy import text as _t
    found = {str(r[0]) for r in db.execute(_t("SELECT extraction_id FROM pv_extraction WHERE case_id = :c AND "
                                              "extraction_id = ANY(CAST(:p AS uuid[]))"), {"c": str(case_id), "p": phones})}
    if set(phones) - found:
        raise HTTPException(status_code=404, detail="A phone in the address is not a phone of this case.")


@router.get("/chronology/days")
def phones_chronology_days(case_id: UUID = Query(...), phones: str = Query(..., max_length=4000),
                           kinds: Optional[str] = Query(None, max_length=400),
                           db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """A phone's chronology (or several phones'): every day with records of the chosen kinds, in the case time zone,
    with each kind's count."""
    from services.phone import chronology as CH
    authorize_case(db, case_id, user, ("case", "view"))
    ph, ks = _chrono_args(phones, kinds)
    _chrono_phones_in_case(db, case_id, ph)
    try:
        return CH.days(db.connection(), case_id, ph, ks)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/chronology/day")
def phones_chronology_day(case_id: UUID = Query(...), phones: str = Query(..., max_length=4000),
                          day: Optional[str] = Query(None, max_length=10), kinds: Optional[str] = Query(None, max_length=400),
                          db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Every record of one day (no day: the records with no time) of the chosen kinds, in time order, with who, what
    and where, whether each is on the case Timeline, and the day's places."""
    from services.phone import chronology as CH
    authorize_case(db, case_id, user, ("case", "view"))
    ph, ks = _chrono_args(phones, kinds)
    _chrono_phones_in_case(db, case_id, ph)
    try:
        return CH.day(db.connection(), case_id, ph, day, ks)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/chronology/locate")
def phones_chronology_locate(case_id: UUID = Query(...), record_uid: UUID = Query(...),
                             db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The phone and day of a record, for Show on Timeline."""
    from services.phone import chronology as CH
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return CH.locate(db.connection(), case_id, str(record_uid))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


class ReplacedLinksBody(BaseModel):
    case_id: UUID
    record_uids: list[str] = Field(default_factory=list)


@router.post("/records/replacements")
def replaced_links(body: ReplacedLinksBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """For linked phone records: whether each is on a replaced report, and the record with the equal natural key in
    the report that replaced it, or why none is offered (07 CO-9a and CO-9b). A read, so POST carries the list."""
    from services.phone import replaced_links as R
    authorize_case(db, body.case_id, user, ("case", "view"))
    try:
        return {"items": R.replacements(db.connection(), body.case_id, body.record_uids)}
    except R.TooMany as exc:
        raise HTTPException(status_code=422, detail=str(exc))


class LinkStatesBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    container: Literal["entry", "dossier"]
    container_id: UUID


@router.post("/links/states")
def link_states_of(body: LinkStatesBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The state of every phone link of one finding or dossier, worked out now (07 section 6.3): corrected, reading
    changed, set aside, from a replaced copy, with what the viewer may do. A read, one call per finding or dossier."""
    from services.phone import link_states
    authorize_case(db, body.case_id, user, ("case", "view"))
    return {"links": link_states.of_container(db.connection(), body.case_id, body.container, body.container_id, user.id)}


class LinkChoiceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    link_kind: Literal["entry", "dossier", "assessment"]
    choice: Literal["keep", "remove"]
    through_seq: int
    expected_version: Optional[int] = Field(default=None, ge=1)


@router.post("/links/{link_id}/choice")
def link_choice(link_id: UUID, body: LinkChoiceBody, db: Session = Depends(get_db),
                user: User = Depends(get_current_db_user)):
    """Keep or Remove by the person who added a link whose reading changed (07 section 6.3). The stored link is not
    touched by Keep; Remove is the link's own removal, which keeps its record. Each choice is recorded."""
    from services.phone import link_states
    from services.workspace_entry_service import WorkspaceEntryConflict
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        return link_states.choose(db, case_id=body.case_id, link_kind=body.link_kind, link_id=link_id,
                                  choice=body.choice, through_seq=body.through_seq, user=user,
                                  expected_version=body.expected_version)
    except link_states.LinkStateError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=str(exc))
    except WorkspaceEntryConflict as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/financial-presence")
def financial_presence(case_id: UUID = Query(...), db: Session = Depends(get_db),
                       user: User = Depends(get_current_db_user)):
    """Whether the case holds financial evidence, and the sentence every money part shows when it does not (07
    section 8). Case view only: a person with no financial access still sees why the money parts are empty."""
    from services.phone import money_presence
    authorize_case(db, case_id, user, ("case", "view"))
    return money_presence.presence(db.connection(), case_id)


@router.get("/crossings/payment/{transaction_id}")
def crossing_payment(transaction_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                     user: User = Depends(get_current_db_user)):
    """XF-1: phone activity around a payment, its counterparty's linked people, the payment date and a day either
    side, each count equal to the Conversations page it opens."""
    from services.phone import crossings
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return crossings.payment_activity(db, case_id, transaction_id)
    except crossings.NotInCase as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/crossings/payment/{transaction_id}/payee-dossier", status_code=201)
def crossing_payee_dossier(transaction_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                           user: User = Depends(get_current_db_user)):
    """XF-1: a payee that exists only on payments gets a person dossier, unlinked until a person links it."""
    from services.phone import crossings
    authorize_case(db, case_id, user, ("case", "edit"))
    try:
        out = crossings.create_payee_dossier(db, case_id, transaction_id, user)
        db.commit()
        return out
    except crossings.NotInCase as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/crossings/person")
def crossing_person(case_id: UUID = Query(...), dossier_id: Optional[UUID] = Query(None),
                    entity_key: Optional[str] = Query(None, max_length=512), db: Session = Depends(get_db),
                    user: User = Depends(get_current_db_user)):
    """XF-2: a Graph person (its dossier) to its messages and calls on the phones, the count Conversations shows."""
    from services.phone import crossings
    authorize_case(db, case_id, user, ("case", "view"))
    if not dossier_id and not entity_key:
        raise HTTPException(status_code=422, detail="Name a dossier or a graph entity.")
    try:
        return crossings.person_activity(db.connection(), case_id, dossier_id=dossier_id, entity_key=entity_key)
    except crossings.NotInCase as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/crossings/period")
def crossing_period(case_id: UUID = Query(...), from_day: date = Query(..., alias="from"),
                    to_day: date = Query(..., alias="to"), db: Session = Depends(get_db),
                    user: User = Depends(get_current_db_user)):
    """XF-4: what the phones did in a Timeline period, per phone, equal to the lens lanes and Conversations."""
    from services.phone import crossings
    authorize_case(db, case_id, user, ("case", "view"))
    if (to_day - from_day).days > 3700:
        raise HTTPException(status_code=422, detail="Choose a period of ten years or less.")
    try:
        return crossings.period_activity(db.connection(), case_id, from_day, to_day)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/crossings/counterparty-suggestions")
def crossing_counterparty_suggestions(case_id: UUID = Query(...), identity_key: str = Query(..., max_length=512),
                                      db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """XF-8: a phone contact's number or address used as a reviewed account reference suggests that account's
    payments. Suggested, not reviewed; nothing on the ledger changes."""
    from services.phone import crossings
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return crossings.counterparty_suggestions(db, case_id, identity_key)
    except crossings.NotInCase as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/findings/{entry_id}/explain")
def explain_finding(entry_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                    user: User = Depends(get_current_db_user)):
    """How this was found (07 J-17): generated from the finding's phone links; nothing in it is typed."""
    from services.phone import explain as phone_explain
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return phone_explain.explain(db.connection(), case_id, entry_id)
    except phone_explain.NotFound:
        raise HTTPException(status_code=404, detail="This finding is not in this case.")


class MapFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phones: list[UUID] = Field(default_factory=list)
    source_kinds: list[str] = Field(default_factory=list)
    affiliations: list[str] = Field(default_factory=list)
    from_instant: Optional[str] = None
    to_instant: Optional[str] = None
    include_no_time: bool = True


class MapSummaryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    filter: MapFilter = Field(default_factory=MapFilter)


class MapPointsBody(MapSummaryBody):
    bbox: list[float] = Field(min_length=4, max_length=4)
    zoom: float = Field(ge=0, le=24)


@router.post("/map/summary")
def phone_map_summary(body: MapSummaryBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The Map phone layer's totals line and what cannot be placed (03 section 13.2)."""
    from services.phone import map as phone_map
    authorize_case(db, body.case_id, user, ("case", "view"))
    return phone_map.summary(db.connection(), body.case_id, body.filter.model_dump())


@router.post("/map/trajectory")
def phone_map_trajectory(body: MapSummaryBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Timed positions in time order for the Map's routes (the frontend splits them per phone and at 2-hour gaps)."""
    from services.phone import map as phone_map
    authorize_case(db, body.case_id, user, ("case", "view"))
    return phone_map.trajectory(db.connection(), body.case_id, body.filter.model_dump())


@router.post("/map/points")
def phone_map_points(body: MapPointsBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Phone positions in a viewport: points up to 5,000, else exact clusters with a limit (03 13.2, G-1)."""
    from services.phone import map as phone_map
    authorize_case(db, body.case_id, user, ("case", "view"))
    w, s, e, n = body.bbox
    if not (-180 <= w <= 180 and -180 <= e <= 180 and -90 <= s <= n <= 90):
        raise HTTPException(status_code=422, detail="The map area is not a valid longitude and latitude box.")
    return phone_map.points(db.connection(), body.case_id, body.bbox, body.zoom, body.filter.model_dump())


@router.get("/map/near")
def phone_map_near(case_id: UUID = Query(...), record_uid: UUID = Query(...), db: Session = Depends(get_db),
                   user: User = Depends(get_current_db_user)):
    """Show on Map from a message (03 section 3.6 item 7): positions on the same phone within 1 hour of it, or the
    nearest one and how far it is in time."""
    from services.phone import map as phone_map
    authorize_case(db, case_id, user, ("case", "view"))
    out = phone_map.near_record(db.connection(), case_id, record_uid)
    if out is None:
        raise HTTPException(status_code=404, detail="This record is not a message, call or email in this case.")
    return out


class MapAreaBody(MapSummaryBody):
    ring: list[list[float]] = Field(min_length=3, max_length=501)


@router.post("/map/area")
def phone_map_area(body: MapAreaBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Phones seen in a drawn area, with their positions there counted exactly (03 13.3, 07 J-10, XF-6)."""
    from services.phone import map as phone_map
    authorize_case(db, body.case_id, user, ("case", "view"))
    if any(len(v) != 2 for v in body.ring):
        raise HTTPException(status_code=422, detail="Each corner of the area is a longitude and a latitude.")
    try:
        return phone_map.area(db.connection(), body.case_id, body.ring, body.filter.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/graph/flow-partners")
def phone_graph_flow_partners(case_id: UUID = Query(...), anchor: str = Query(..., max_length=512),
                              db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Everyone one identity was in contact with, busiest first (03 14.3 flow view): the order comes from the case
    graph's stored edges; the screen's counts come from the pair edge, so they match Conversations."""
    from services.phone import graph_projection
    authorize_case(db, case_id, user, ("case", "view"))
    return graph_projection.flow_partners(case_id, anchor)


@router.get("/graph/pair")
def phone_graph_pair(case_id: UUID = Query(...), a: str = Query(..., max_length=512), b: str = Query(..., max_length=512),
                     from_instant: Optional[str] = Query(None, alias="from"), to_instant: Optional[str] = Query(None, alias="to"),
                     db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """A pair edge's counts for a time slice (03 R-3): equal to Conversations' Between A and B in that window."""
    from services.phone import graph_projection
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return graph_projection.pair_counts(db.connection(), case_id, a, b, from_instant, to_instant)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


class EdgeSubject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dossier_id: Optional[UUID] = None
    identity_key: Optional[str] = Field(None, max_length=512)


class LinkEdgesBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    from_instant: Optional[datetime] = None
    to_instant: Optional[datetime] = None
    subjects: list[EdgeSubject] = Field(min_length=2, max_length=20)
    slice: Optional[Literal["day", "week", "month", "year"]] = None
    group_scope: Literal["direct", "include_groups"] = "direct"
    collapse_copies: bool = True


class EdgeRecordsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    a: EdgeSubject
    b: EdgeSubject
    from_instant: Optional[datetime] = None
    to_instant: Optional[datetime] = None
    kind: Literal["messages", "calls", "emails", "payments"]
    cursor: int = Field(0, ge=0)
    limit: int = Field(200, ge=1, le=200)
    group_scope: Literal["direct", "include_groups"] = "direct"
    collapse_copies: bool = True


def _subject(s: EdgeSubject) -> dict:
    if bool(s.dossier_id) == bool(s.identity_key):
        raise HTTPException(status_code=422, detail="Each subject is a person (dossier_id) or one identity (identity_key).")
    return {"dossier_id": str(s.dossier_id)} if s.dossier_id else {"identity_key": s.identity_key}


def _aware(*instants):
    if any(i is not None and i.tzinfo is None for i in instants):
        raise HTTPException(status_code=422, detail="Dates are sent as instants with an offset.")


@router.post("/link-analysis/edges")
def phone_link_edges(body: LinkEdgesBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Combined communication and money edges (02 section 11.2, 05 section 17.8)."""
    from services.phone import link_edges
    authorize_case(db, body.case_id, user, ("case", "view"))
    _aware(body.from_instant, body.to_instant)
    try:
        return link_edges.edges(db.connection(), body.case_id, [_subject(s) for s in body.subjects],
                                from_instant=body.from_instant, to_instant=body.to_instant, slice_by=body.slice,
                                group_scope=body.group_scope, collapse_copies=body.collapse_copies)
    except link_edges.NotInCase as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/link-analysis/edge-records")
def phone_link_edge_records(body: EdgeRecordsBody, db: Session = Depends(get_db),
                            user: User = Depends(get_current_db_user)):
    """The records behind one edge's count; ``total`` equals the edge count (03 R-1, R-3)."""
    from services.phone import link_edges
    authorize_case(db, body.case_id, user, ("case", "view"))
    _aware(body.from_instant, body.to_instant)
    try:
        return link_edges.edge_records(db.connection(), body.case_id, _subject(body.a), _subject(body.b), body.kind,
                                       from_instant=body.from_instant, to_instant=body.to_instant,
                                       offset=body.cursor, limit=body.limit, group_scope=body.group_scope,
                                       collapse_copies=body.collapse_copies)
    except link_edges.NotInCase as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


class MediaScope(BaseModel):
    """What the Media screen narrows by, one definition for every route that takes it: a batch reading offered under
    a filter must take that filter (unknown keys are refused, never ignored)."""
    model_config = ConfigDict(extra="forbid")
    phones: list[UUID] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    verification: list[str] = Field(default_factory=list)
    linked_to_message: Optional[bool] = None
    thread_key: Optional[str] = Field(None, max_length=512)  # Media opened from a thread's Attachments (N)
    apps: list[str] = Field(default_factory=list, max_length=200)
    participants: list[str] = Field(default_factory=list, max_length=200)
    from_instant: Optional[datetime] = None
    to_instant: Optional[datetime] = None
    significant_only: bool = False
    has_position: Optional[bool] = None
    deleted: Optional[bool] = None  # True: only files the report marks deleted (pd-facts' deleted counts open these)
    # where it came from (pd-media): carried by a message, or what the file's path on the phone says
    sources: list[Literal["camera", "chats", "screenshot", "web", "system", "other"]] = Field(default_factory=list,
                                                                                              max_length=6)
    words: Optional[str] = Field(None, max_length=200)  # words seen in a picture or said in audio (the reading in use)


class MediaFilter(MediaScope):
    case_id: UUID
    months: bool = False  # the index also counts files per month, in the viewer's zone (pd-media)


class MediaDownloadBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: MediaFilter
    file_uids: list[UUID] = Field(default_factory=list, max_length=200_000)
    check_only: bool = False
    scope_words: str = Field(default="Selected files", max_length=300)


@router.post("/media/facets")
def phone_media_facets(f: MediaFilter, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The apps and people whose messages carried the files in scope, with file counts (03 8.3 filters)."""
    from services.phone import media
    authorize_case(db, f.case_id, user, ("case", "view"))
    return media.facets(db.connection(), f.case_id, f.model_dump(exclude={"case_id"}))


def _originals_log(db, user, action, case_id, bundle):
    from services.system_log_service import LogOrigin, LogType, system_log_service
    system_log_service.log(log_type=LogType.CASE_OPERATION, origin=LogOrigin.BACKEND, action=action,
                           details={"case_id": str(case_id), "bundle_id": bundle["bundle_id"],
                                    "files": bundle["files_total"], "bytes": bundle["bytes_total"],
                                    "scope": bundle["scope_words"], "mismatched": bundle["mismatched"],
                                    "not_included": bundle["not_included"],
                                    "sha256": (bundle["file"] or {}).get("sha256")},
                           user=user.email, success=True, db=db)


@router.post("/media/download")
def phone_media_download(body: MediaDownloadBody, db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    """Download originals (03 8.3): the chosen files (or every file the filter shows), frozen and queued as a job that
    draws a zip with a manifest of hashes. ``check_only`` answers what the zip would hold, or the refusal with its
    numbers, before anything is made. Recorded in the audit log when asked for and when fetched."""
    from services.phone import media, originals
    f = body.filter
    authorize_case(db, f.case_id, user, ("case", "view"))
    if (f.from_instant and f.from_instant.tzinfo is None) or (f.to_instant and f.to_instant.tzinfo is None):
        raise HTTPException(status_code=422, detail="Dates are sent as instants with an offset.")
    conn = db.connection()
    try:
        plan = media.download_plan(conn, f.case_id, f.model_dump(exclude={"case_id"}), body.file_uids or None)
    except media.DownloadRefused as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    refusal = plan["refusal"] or originals.count_refusal(plan["count"]) or originals.space_refusal(plan["bytes"])
    if body.check_only:
        return {**{k: plan[k] for k in ("count", "held", "not_in_production", "bytes")}, "refusal": refusal}
    if refusal:
        raise HTTPException(status_code=413, detail=refusal)
    try:
        out = originals.create(conn, case_id=f.case_id, user_id=user.id,
                               file_uids=[r["file_uid"] for r in plan["files"]], scope_words=body.scope_words)
    except originals.BundleError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    _originals_log(db, user, "Asked for phone originals", f.case_id, out)
    db.commit()
    return out


@router.get("/media/originals")
def list_originals(case_id: UUID = Query(...), db: Session = Depends(get_db),
                   user: User = Depends(get_current_db_user)):
    from services.phone import originals
    authorize_case(db, case_id, user, ("case", "view"))
    return {"case_id": str(case_id), "items": originals.recent(db.connection(), case_id)}


@router.post("/media/originals/{bundle_id}/cancel")
def cancel_originals(bundle_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                     user: User = Depends(get_current_db_user)):
    from services.phone import originals
    authorize_case(db, case_id, user, ("case", "view"))
    if not originals.cancel(db.connection(), case_id, bundle_id, user.id):
        raise HTTPException(status_code=409, detail="This download is finished, or it is someone else's.")
    out = originals.get(db.connection(), case_id, bundle_id)
    _originals_log(db, user, "Cancelled phone originals", case_id, out)
    db.commit()
    return out


@router.get("/media/originals/{bundle_id}/file")
def originals_file(bundle_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                   user: User = Depends(get_current_db_user)):
    from fastapi.responses import FileResponse

    from services.phone import originals
    authorize_case(db, case_id, user, ("case", "view"))
    r = originals.file_of(db.connection(), case_id, bundle_id)
    if r is None or not r.storage_path or not os.path.exists(r.storage_path):
        raise HTTPException(status_code=404, detail="That download has no finished file.")
    _originals_log(db, user, "Fetched phone originals", case_id, originals.get(db.connection(), case_id, bundle_id))
    db.commit()
    return FileResponse(r.storage_path, media_type="application/zip", filename=r.filename,
                        headers={"X-Content-SHA256": r.sha256 or "", "X-Content-Type-Options": "nosniff"})


class MediaWindowBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: MediaFilter
    offset: int = Field(0, ge=0)
    limit: int = Field(200, ge=1, le=500)


@router.get("/threads/attachments")
def phone_thread_attachments(case_id: UUID = Query(...), thread_key: str = Query(..., max_length=512),
                             db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The thread header's attachment counts: "14 attachments referenced, 3 not in the report" (03 section 6.7)."""
    from services.phone import media
    authorize_case(db, case_id, user, ("case", "view"))
    return media.thread_attachments(db.connection(), case_id, thread_key)


@router.post("/media/index")
def phone_media_index(body: MediaFilter, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Media totals (03 section 8.2): the grid total equals the phone summary's file count (M-4)."""
    from services.phone import media
    authorize_case(db, body.case_id, user, ("case", "view"))
    return media.index(db.connection(), body.case_id, body.model_dump(exclude={"case_id"}))


@router.post("/media/window")
def phone_media_window(body: MediaWindowBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    from services.phone import media
    authorize_case(db, body.filter.case_id, user, ("case", "view"))
    return media.window(db.connection(), body.filter.case_id, body.filter.model_dump(exclude={"case_id"}),
                        body.offset, body.limit)


# phone media types Python's table gets wrong or does not know (03 20.5 groups): .ts is MPEG-TS video, not a Qt
# translation file; without these the viewer is sent an attachment and never tries to play the file
PHONE_MEDIA_TYPES = {".ts": "video/mp2t", ".amr": "audio/amr", ".caf": "audio/x-caf", ".3gp": "video/3gpp",
                     ".3g2": "video/3gpp2", ".aif": "audio/aiff", ".aiff": "audio/aiff", ".m4a": "audio/mp4",
                     ".opus": "audio/ogg", ".mov": "video/quicktime", ".m4v": "video/mp4", ".mts": "video/mp2t"}


def media_type_of(name):
    import mimetypes
    import posixpath
    ext = posixpath.splitext((name or "").lower())[1]
    return PHONE_MEDIA_TYPES.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"


@router.get("/media-spread/index")
def phone_media_spread_index(case_id: UUID = Query(...), db: Session = Depends(get_db),
                             user: User = Depends(get_current_db_user)):
    """Media spread across phones, exact tier (05 section 11): true totals, by phone and by pair of phones."""
    from services.phone import media_spread
    authorize_case(db, case_id, user, ("case", "view"))
    return media_spread.index(db.connection(), case_id)


@router.get("/media-spread/window")
def phone_media_spread_window(case_id: UUID = Query(...), phones: list[UUID] = Query(default_factory=list),
                              common: Literal["all", "hide", "only"] = Query("all"), offset: int = Query(0, ge=0),
                              limit: int = Query(50, ge=1, le=100), db: Session = Depends(get_db),
                              user: User = Depends(get_current_db_user)):
    """One page of spread groups with their copies; ``phones`` keeps groups every listed phone holds. The page
    states the total under the filter."""
    from services.phone import media_spread
    authorize_case(db, case_id, user, ("case", "view"))
    return media_spread.window(db.connection(), case_id, {"phones": phones, "common": common}, offset, limit)


@router.get("/media-spread/perceptual")
def phone_media_spread_perceptual(case_id: UUID = Query(...),
                                  strength: Literal["strong", "moderate", "weak", "faint"] | None = Query(None),
                                  offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                                  db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Near-identical pictures across phones (05 section 11.3 step 3): one page of pairs graded strong to faint, the
    total under the filter, counts by strength and the hashing counts."""
    from services.phone import media_spread
    authorize_case(db, case_id, user, ("case", "view"))
    return media_spread.perceptual(db.connection(), case_id, strength, offset, limit)


@router.get("/media/{file_uid}/content")
def phone_media_content(file_uid: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                        user: User = Depends(get_current_db_user), range_header: Optional[str] = Header(
                            None, alias="Range")):
    """One phone file's bytes, read in place from its container (03 8.3 viewer). Nothing is fetched elsewhere.
    A byte range is answered with 206, so audio and video can be seeked and Safari plays them."""
    from services.phone import media
    from services.ranged_stream import ranged_response
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        name, size, opener = media.content(db.connection(), case_id, file_uid)
    except media.ContentRefused as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    # evidence never runs in the app's origin: only passive types are shown inline, and nothing may script
    return ranged_response(range_header, opener, size, *_passive(name))


@router.get("/media-entry/content")
def phone_media_entry_content(case_id: UUID = Query(...), extraction_id: UUID = Query(...), relpath: str = Query(
                                  ..., max_length=4096), db: Session = Depends(get_db),
                              user: User = Depends(get_current_db_user), range_header: Optional[str] = Header(
                                  None, alias="Range")):
    """A file a message names that is in the production's folders but not in the report's list of files, read in
    place from its container like any phone file (the same headers: only passive types inline, nothing may script)."""
    from services.phone import media
    from services.ranged_stream import ranged_response
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        name, size, opener = media.entry_content(db.connection(), case_id, extraction_id, relpath)
    except media.ContentRefused as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return ranged_response(range_header, opener, size, *_passive(name))


@router.get("/media-entry/thumbnail")
def phone_media_entry_thumbnail(case_id: UUID = Query(...), extraction_id: UUID = Query(...), relpath: str = Query(
                                    ..., max_length=4096), db: Session = Depends(get_db),
                                user: User = Depends(get_current_db_user)):
    """A small JPEG preview of such a file; a small file, or one no preview can be made of, is sent whole."""
    from fastapi.responses import Response
    from services.phone import media
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        made = media.entry_thumbnail(db.connection(), case_id, extraction_id, relpath)
    except media.ContentRefused as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if made is None:
        return phone_media_entry_content(case_id, extraction_id, relpath, db, user, None)
    body, kind = made
    return Response(body, media_type=kind, headers={
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300",
        "Content-Security-Policy": "default-src 'none'; img-src 'self'; sandbox"})


def _passive(name):
    """(media type, headers) for sending a phone file: only passive types inline, nothing may script."""
    from urllib.parse import quote
    kind = media_type_of(name)
    inline = (kind.startswith(("image/", "audio/", "video/")) and kind != "image/svg+xml") or kind in (
        "application/pdf", "text/plain")
    if not inline:
        kind = "application/octet-stream"
    return kind, {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; img-src 'self'; media-src 'self'; sandbox",
        "Content-Disposition": "%s; filename*=UTF-8''%s" % ("inline" if inline else "attachment", quote(name))}


@router.get("/media/{file_uid}/converted")
def phone_media_converted(file_uid: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                          user: User = Depends(get_current_db_user), range_header: Optional[str] = Header(
                              None, alias="Range")):
    """A converted copy of a phone file the browsers cannot play (03 8.3, 03 20.5): H.264/AAC in MP4, or AAC in
    M4A, made on demand and kept beside the case's files. The original is never changed; /content still sends it."""
    from pathlib import Path

    from config import EVIDENCE_DATA_ROOT
    from services.phone import media, media_convert
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        _name, size, opener = media.content(db.connection(), case_id, file_uid)
    except media.ContentRefused as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    try:
        path, kind = media_convert.converted(Path(EVIDENCE_DATA_ROOT) / str(case_id), file_uid, size, opener)
    except media_convert.NotConvertible as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    from services.ranged_stream import ranged_response
    return ranged_response(range_header, lambda: open(path, "rb"), path.stat().st_size, kind, {
        "X-Content-Type-Options": "nosniff", "X-Converted-Copy": "1", "Cache-Control": "private, max-age=300",
        "Content-Security-Policy": "default-src 'none'; media-src 'self'; sandbox",
        "Content-Disposition": "inline"})


@router.get("/media/{file_uid}/thumbnail")
def phone_media_thumbnail(file_uid: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                          user: User = Depends(get_current_db_user)):
    """A small JPEG preview of one phone image for the Media grid, made in memory; the original is unchanged. A
    small file, or one no preview can be made of, is sent whole exactly as /content sends it."""
    from fastapi.responses import Response
    from services.phone import media
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        made = media.thumbnail(db.connection(), case_id, file_uid)
    except media.ContentRefused as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if made is None:
        return phone_media_content(file_uid, case_id, db, user, None)
    body, kind = made
    return Response(body, media_type=kind, headers={
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300",
        "Content-Security-Policy": "default-src 'none'; img-src 'self'; sandbox"})


class DeriveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    kind: Literal["ocr", "transcript"]


@router.post("/media/{file_uid}/derive")
def phone_media_derive(file_uid: UUID, body: DeriveBody, db: Session = Depends(get_db),
                       user: User = Depends(get_current_db_user)):
    """Ask for a photo's text to be read or an audio file to be transcribed (03 8.3, M-3), by a model on this
    server. The result is machine-generated text stored beside the original; the original is never changed."""
    from services.phone import derive
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = derive.request(db.connection(), body.case_id, file_uid, body.kind, user_id=user.id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except derive.DeriveError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return out


class TranslateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    # the language the person asking names (one with a model here); otherwise the identifier reads it
    language: Optional[str] = Field(default=None, pattern=r"^[a-z]{2,3}$")


class TranslateThreadBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    thread_key: str = Field(min_length=1, max_length=2000)


class TranslationsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    source_type: Literal["message", "derived_text"] = "message"
    keys: list[UUID] = Field(max_length=1000)


def _translate_call(db, fn):
    from services.phone import translate
    try:
        out = fn()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except translate.TranslateError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return out


@router.post("/messages/{event_uid}/translate")
def phone_message_translate(event_uid: UUID, body: TranslateBody, db: Session = Depends(get_db),
                            user: User = Depends(get_current_db_user)):
    """Ask for one message to be translated to English on this server (05 17.5). The translation is machine-generated
    and stored beside the message, never replacing it; nothing is sent anywhere."""
    from services.phone import translate
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _translate_call(db, lambda: translate.request(db.connection(), body.case_id, "message", event_uid,
                                                         user_id=user.id, language=body.language))


@router.post("/media/derived/{derived_id}/translate")
def phone_derived_translate(derived_id: UUID, body: TranslateBody, db: Session = Depends(get_db),
                            user: User = Depends(get_current_db_user)):
    """Ask for a finished transcript (or text read from an image) to be translated, segment by segment (05 17.5)."""
    from services.phone import translate
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _translate_call(db, lambda: translate.request(db.connection(), body.case_id, "derived_text", derived_id,
                                                         user_id=user.id, language=body.language))


@router.get("/translations/languages")
def phone_translation_languages(user: User = Depends(get_current_db_user)):
    """The languages a person can name when asking for a translation: those with a translation model on this
    server. For a language the identifier does not know (Haitian Creole) or read wrongly."""
    from services.phone import translate
    return {"languages": translate.chosen_languages()}


@router.post("/threads/translate")
def phone_thread_translate(body: TranslateThreadBody, db: Session = Depends(get_db),
                           user: User = Depends(get_current_db_user)):
    """Translate this conversation: every message with text, one translation each. Returns true counts, queued and
    left out by reason."""
    from services.phone import translate
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _translate_call(db, lambda: translate.request_thread(db.connection(), body.case_id, body.thread_key,
                                                                user_id=user.id))


@router.post("/translations")
def phone_translations(body: TranslationsBody, db: Session = Depends(get_db),
                       user: User = Depends(get_current_db_user)):
    """The translation to show for each of a set of messages (or machine texts): open, else the latest finished
    (marked stale when the text has been corrected since), else the latest failed."""
    from services.phone import translate
    authorize_case(db, body.case_id, user, ("case", "view"))
    got = translate.latest_for(db.connection(), body.case_id, body.source_type, body.keys)
    return {"case_id": str(body.case_id), "items": got}


@router.get("/media/derived/{derived_id}/translations")
def phone_derived_translations(derived_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                               user: User = Depends(get_current_db_user)):
    from services.phone import translate
    authorize_case(db, case_id, user, ("case", "view"))
    return {"items": translate.list_for(db.connection(), case_id, "derived_text", derived_id)}


class CorrectBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    text: str
    reason: str


class ConfirmBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    note: str = ""


def _machine_text_call(db, fn):
    from services.phone import machine_text
    try:
        out = fn()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except machine_text.MachineTextError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return out


@router.post("/media/derived/{derived_id}/correct")
def phone_media_derived_correct(derived_id: UUID, body: CorrectBody, db: Session = Depends(get_db),
                                user: User = Depends(get_current_db_user)):
    """A person corrects machine-generated text (07 4.6): the machine text stays and stays visible; the corrected
    text is the one searched, quoted and exported. One decision in the case ledger per save."""
    from services.phone import machine_text
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _machine_text_call(db, lambda: machine_text.correct(db, case_id=body.case_id, derived_id=derived_id,
                                                               text=body.text, reason=body.reason, user=user))


@router.post("/media/derived/{derived_id}/confirm")
def phone_media_derived_confirm(derived_id: UUID, body: ConfirmBody, db: Session = Depends(get_db),
                                user: User = Depends(get_current_db_user)):
    """A person checked machine-generated text against the original and it stands (07 4.6, M-7)."""
    from services.phone import machine_text
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _machine_text_call(db, lambda: machine_text.confirm(db, case_id=body.case_id, derived_id=derived_id,
                                                               user=user, note=body.note))


class AcceptBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    dossier_id: UUID
    category: str = Field(min_length=1, max_length=128)


@router.post("/media/derived/{derived_id}/accept-into-assessment", status_code=201)
def phone_media_derived_accept(derived_id: UUID, body: AcceptBody, db: Session = Depends(get_db),
                               user: User = Depends(get_current_db_user)):
    """CO-18: accept machine text into a dossier assessment, stored ai_assisted with "Read by <model>, accepted by
    <name>". The text keeps its own mark until a person confirms it."""
    from services.dossier_service import DossierNotFound
    from services.phone import machine_text
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        return _machine_text_call(db, lambda: machine_text.accept_into_assessment(
            db, case_id=body.case_id, derived_id=derived_id, dossier_id=body.dossier_id, category=body.category,
            user=user))
    except DossierNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


class BatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    kind: Literal["ocr", "transcript"]
    filter: MediaScope = Field(default_factory=MediaScope)
    scope_words: str = Field(default="", max_length=500)


def _batch_scope(case_id, body_filter: MediaScope):
    return body_filter.model_dump(mode="json", exclude_defaults=True)


@router.post("/media/derive-batches/describe")
def phone_media_batch_describe(body: BatchBody, db: Session = Depends(get_db),
                               user: User = Depends(get_current_db_user)):
    """How many files a batch reading of this Media scope would read, and what it leaves out and why (M-5)."""
    from services.phone import derive_batch
    authorize_case(db, body.case_id, user, ("case", "view"))
    try:
        return derive_batch.describe(db.connection(), body.case_id, body.kind, _batch_scope(body.case_id, body.filter))
    except derive_batch.BatchError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/media/derive-batches", status_code=201)
def phone_media_batch_create(body: BatchBody, db: Session = Depends(get_db),
                             user: User = Depends(get_current_db_user)):
    """Queue a reading of every eligible file of one kind in a Media scope, on this server (M-5)."""
    from services.phone import derive_batch
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = derive_batch.create(db.connection(), case_id=body.case_id, kind=body.kind,
                                  scope=_batch_scope(body.case_id, body.filter), scope_words=body.scope_words or None,
                                  user_id=user.id)
    except derive_batch.BatchError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return out


@router.get("/media/automatic")
def phone_media_automatic(case_id: UUID = Query(...), db: Session = Depends(get_db),
                          user: User = Depends(get_current_db_user)):
    """The automatic pass for one case (lx-mediaauto): voice notes and videos transcribed by themselves, and texts
    not in English translated by themselves. True counts, the pace over the last hour and the time left at it, and
    each language found with its count (a language with no model on this server is named with its count)."""
    from services.phone import languages, media_auto
    authorize_case(db, case_id, user, ("case", "view"))
    conn = db.connection()
    return {"case_id": str(case_id), "transcription": media_auto.transcription_progress(conn, case_id),
            "translation": languages.summary(conn, case_id)}


def _translation_review_call(db, fn):
    from services.phone import translate
    try:
        out = fn()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except translate.TranslationReviewError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return out


@router.post("/translations/{translation_id}/correct")
def phone_translation_correct(translation_id: UUID, body: CorrectBody, db: Session = Depends(get_db),
                              user: User = Depends(get_current_db_user)):
    """A person corrects a machine translation (07 4.6): the machine translation stays and stays visible; the
    corrected text is the one searched. One decision in the case ledger per save."""
    from services.phone import translate
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _translation_review_call(db, lambda: translate.correct(db, case_id=body.case_id,
                                                                  translation_id=translation_id, text=body.text,
                                                                  reason=body.reason, user=user))


@router.post("/translations/{translation_id}/confirm")
def phone_translation_confirm(translation_id: UUID, body: ConfirmBody, db: Session = Depends(get_db),
                              user: User = Depends(get_current_db_user)):
    """A person checked a machine translation against the original and it stands."""
    from services.phone import translate
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _translation_review_call(db, lambda: translate.confirm(db, case_id=body.case_id,
                                                                  translation_id=translation_id, user=user,
                                                                  note=body.note))


class TranslationViewBody(BaseModel):
    """Show English beside the conversations: one conversation for this person (null: follow the case)."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    thread_key: str = Field(min_length=1, max_length=2000)
    shown: Optional[bool] = None
    mode: Optional[Literal["beside", "off", "only"]] = None


class TranslationCaseBody(BaseModel):
    """The case's default for everyone who has not chosen for themselves: ``mode`` (beside, off, only), or the older
    ``shown`` (true: beside)."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    shown: Optional[bool] = None
    mode: Optional[Literal["beside", "off", "only"]] = None


class TranslationMineBody(BaseModel):
    """One person's own English for every conversation of the case (null: follow the case's default)."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    mode: Optional[Literal["beside", "off", "only"]] = None


@router.get("/translations/view")
def phone_translation_view(case_id: UUID = Query(...), thread_key: str = Query("", max_length=2000),
                           db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Whether English is shown beside this conversation for this person, and why (their own switch, or the case)."""
    from services.phone import translation_view as TV
    authorize_case(db, case_id, user, ("case", "view"))
    return TV.view(db.connection(), case_id, thread_key, user.id)


@router.put("/translations/view")
def phone_translation_view_set(body: TranslationViewBody, db: Session = Depends(get_db),
                               user: User = Depends(get_current_db_user)):
    """A person turns English on or off for one conversation, for themselves (viewing the case is enough)."""
    from services.phone import translation_view as TV
    authorize_case(db, body.case_id, user, ("case", "view"))
    try:
        TV.set_own(db.connection(), body.case_id, body.thread_key, body.shown, user.id, mode=body.mode)
    except TV.ViewError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return TV.view(db.connection(), body.case_id, body.thread_key, user.id)


@router.put("/translations/view/case")
def phone_translation_case_set(body: TranslationCaseBody, db: Session = Depends(get_db),
                               user: User = Depends(get_current_db_user)):
    """Turn English on or off for every conversation of the case. Translating goes on in the background either way.
    Written to the audit log with the old and new values."""
    from services.phone import translation_view as TV
    from services.system_log_service import LogOrigin, LogType, system_log_service
    authorize_case(db, body.case_id, user, ("case", "edit"))
    if body.mode is None and body.shown is None:
        raise HTTPException(status_code=422, detail="Choose English beside, off or only.")
    conn = db.connection()
    old = TV.case_setting(conn, body.case_id)
    TV.set_case(conn, body.case_id, body.shown, user.id, mode=body.mode)
    new = TV.case_setting(conn, body.case_id)
    system_log_service.log(log_type=LogType.CASE_OPERATION, origin=LogOrigin.BACKEND,
                           action="Set English translations shown",
                           details={"case_id": str(body.case_id),
                                    "changes": {"shown": {"from": old["shown"], "to": new["shown"]},
                                                "mode": {"from": old["mode"], "to": new["mode"]}}},
                           user=user.email, success=True, db=db)
    db.commit()
    return TV.case_setting(db.connection(), body.case_id)


@router.put("/translations/view/mine")
def phone_translation_mine_set(body: TranslationMineBody, db: Session = Depends(get_db),
                               user: User = Depends(get_current_db_user)):
    """One person chooses English beside, off or only in every conversation of the case, for themselves (viewing the
    case is enough). Nobody else's view changes; null follows the case's default again."""
    from services.phone import translation_view as TV
    authorize_case(db, body.case_id, user, ("case", "view"))
    try:
        cleared = TV.set_mine(db.connection(), body.case_id, body.mode, user.id)
    except TV.ViewError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return {**TV.view(db.connection(), body.case_id, "", user.id), "cleared": cleared}


class TranslationEditBody(BaseModel):
    """A correction typed in place in the English panel: the reason is optional there (one is recorded for it)."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    text: str = Field(max_length=20000)
    reason: str = Field(default="", max_length=2000)


@router.post("/translations/{translation_id}/edit")
def phone_translation_edit(translation_id: UUID, body: TranslationEditBody, db: Session = Depends(get_db),
                           user: User = Depends(get_current_db_user)):
    """Save one line edited in place in the English panel, with no dialog. The machine translation stays as made."""
    from services.phone import translate
    from services.phone import translation_view as TV
    authorize_case(db, body.case_id, user, ("case", "edit"))
    typed = body.reason.strip()
    return _translation_review_call(db, lambda: translate.correct(
        db, case_id=body.case_id, translation_id=translation_id, text=body.text, reason=typed or TV.EDIT_REASON,
        user=user, reason_kind="typed" if typed else "standard"))


class TranslationReplaceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    thread_key: str = Field(min_length=1, max_length=2000)
    find: str = Field(min_length=1, max_length=200)
    replacement: str = Field(default="", max_length=2000)
    match_case: bool = False
    whole_words: bool = True
    reason: str = Field(default="", max_length=2000)
    apply: bool = False


@router.post("/threads/translations/replace")
def phone_translation_replace(body: TranslationReplaceBody, db: Session = Depends(get_db),
                              user: User = Depends(get_current_db_user)):
    """Find and replace across one conversation's English: first every change, then (apply) each saved as a
    correction, the machine translation kept."""
    from services.phone import translation_view as TV
    authorize_case(db, body.case_id, user, ("case", "edit" if body.apply else "view"))
    try:
        out = TV.replace(db, case_id=body.case_id, thread_key=body.thread_key, find=body.find,
                         replacement=body.replacement, match_case=body.match_case, user=user, apply=body.apply,
                         reason=body.reason, whole_words=body.whole_words)
    except TV.ViewError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if body.apply:
        db.commit()
    return out


class TranslationReviewedBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    translation_ids: list[UUID] = Field(default_factory=list, max_length=5000)
    thread_key: str = Field(default="", max_length=2000)  # every translation shown in it, when no ids are given


@router.post("/translations/reviewed")
def phone_translations_reviewed(body: TranslationReviewedBody, db: Session = Depends(get_db),
                                user: User = Depends(get_current_db_user)):
    """Mark a stretch of translations reviewed: each checked against its original and it stands."""
    from services.phone import translation_view as TV
    authorize_case(db, body.case_id, user, ("case", "edit"))
    if not body.translation_ids and not body.thread_key:
        raise HTTPException(status_code=422, detail="Choose the messages whose English you checked.")

    def run():
        ids = body.translation_ids or [m["translation"]["id"] for m in TV.thread_translations(
            db.connection(), body.case_id, body.thread_key) if m["translation"]]
        return TV.confirm_many(db, case_id=body.case_id, translation_ids=ids, user=user)
    return _translation_review_call(db, run)


# ---- fixing translations for counsel (pd-trans) ---------------------------------------------------------------------

def _fix_call(db, fn, commit=True):
    from services.phone import translate
    from services.phone import translation_fix as TF
    try:
        out = fn()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (TF.FixError, translate.TranslationReviewError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if commit:
        db.commit()
    return out


class TranslationLineBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    text: str = Field(default="", max_length=20000)


class TranslationCaseOnlyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID


class TranslationRuleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    source_word: str = Field(min_length=1, max_length=60)
    machine_english: str = Field(min_length=1, max_length=60)
    english: str = Field(min_length=1, max_length=200)
    apply: bool = False


class TranslationSettingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    mode: Literal["every", "asked"]


@router.post("/translations/{translation_id}/line")
def phone_translation_line(translation_id: UUID, body: TranslationLineBody, db: Session = Depends(get_db),
                           user: User = Depends(get_current_db_user)):
    """A person's English for one line, saved in place. The machine's English stays as made and stays shown."""
    from services.phone import translation_fix as TF
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _fix_call(db, lambda: TF.correct_line(db, case_id=body.case_id, translation_id=translation_id,
                                                 value=body.text, user=user))


@router.post("/translations/{translation_id}/undo")
def phone_translation_undo(translation_id: UUID, body: TranslationCaseOnlyBody, db: Session = Depends(get_db),
                           user: User = Depends(get_current_db_user)):
    """Undo the latest change to one line's English (a correction or a rule's change)."""
    from services.phone import translation_fix as TF
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _fix_call(db, lambda: TF.undo_line(db, case_id=body.case_id, translation_id=translation_id, user=user))


@router.post("/translations/{translation_id}/right")
def phone_translation_right(translation_id: UUID, body: TranslationCaseOnlyBody, db: Session = Depends(get_db),
                            user: User = Depends(get_current_db_user)):
    """"It is right": a person checked the machine's English against the original."""
    from services.phone import translation_fix as TF
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _fix_call(db, lambda: TF.confirm_line(db, case_id=body.case_id, translation_id=translation_id, user=user))


@router.post("/translation-rules")
def phone_translation_rule(body: TranslationRuleBody, db: Session = Depends(get_db),
                           user: User = Depends(get_current_db_user)):
    """A word rule for the case: without ``apply``, every line it would change, before and after; with ``apply``,
    saved and applied, each change undoable."""
    from services.phone import translation_fix as TF
    authorize_case(db, body.case_id, user, ("case", "edit" if body.apply else "view"))
    if not body.apply:
        return _fix_call(db, lambda: TF.rule_preview(db.connection(), case_id=body.case_id,
                                                     source_word=body.source_word,
                                                     machine_english=body.machine_english, english=body.english),
                         commit=False)
    return _fix_call(db, lambda: TF.make_rule(db, case_id=body.case_id, source_word=body.source_word,
                                              machine_english=body.machine_english, english=body.english, user=user))


@router.post("/translation-rules/{rule_id}/undo")
def phone_translation_rule_undo(rule_id: UUID, body: TranslationCaseOnlyBody, db: Session = Depends(get_db),
                                user: User = Depends(get_current_db_user)):
    """Undo a word rule: each line it changed goes back, unless someone changed that line since."""
    from services.phone import translation_fix as TF
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _fix_call(db, lambda: TF.undo_rule(db, case_id=body.case_id, rule_id=rule_id, user=user))


@router.get("/translation-review")
def phone_translation_review(case_id: UUID = Query(...), offset: int = Query(0, ge=0), limit: int = Query(4, ge=1, le=200),
                             thread_key: Optional[str] = Query(None, max_length=2000), db: Session = Depends(get_db),
                             user: User = Depends(get_current_db_user)):
    """The Translations page: counts, words to check with the word rules in force, and lines the machine was unsure
    of (a page of them; ``total`` is the count)."""
    from services.phone import translation_fix as TF
    authorize_case(db, case_id, user, ("case", "view"))
    conn = db.connection()
    return {"case_id": str(case_id), "counts": TF.counts(conn, case_id), "words": TF.words_to_check(conn, case_id),
            "unsure": TF.unsure_lines(conn, case_id, offset=offset, limit=limit, thread_key=thread_key),
            "setting": TF.setting(conn, case_id), "chats": TF.translated_chats(conn, case_id)}


@router.get("/threads/translate/preview")
def phone_thread_translate_preview(case_id: UUID = Query(...), thread_key: str = Query(..., min_length=1, max_length=2000),
                                   db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Before translating the rest of a conversation: how many messages have English, how many would be translated,
    how long that takes on this server and what it costs. Nothing starts."""
    from services.phone import translation_fix as TF
    authorize_case(db, case_id, user, ("case", "view"))
    return _fix_call(db, lambda: TF.rest_of_thread(db.connection(), case_id, thread_key), commit=False)


@router.get("/translations/setting")
def phone_translation_setting(case_id: UUID = Query(...), db: Session = Depends(get_db),
                              user: User = Depends(get_current_db_user)):
    """Whether this case translates every Spanish message as each phone is read, or only when someone asks, with the
    time and cost of the messages not yet translated."""
    from services.phone import translation_fix as TF
    authorize_case(db, case_id, user, ("case", "view"))
    return TF.setting(db.connection(), case_id)


@router.put("/translations/setting")
def phone_translation_setting_set(body: TranslationSettingBody, db: Session = Depends(get_db),
                                  user: User = Depends(get_current_db_user)):
    """Set the case's translation setting. Written to the audit log with the old and new values."""
    from services.phone import translation_fix as TF
    from services.system_log_service import LogOrigin, LogType, system_log_service
    authorize_case(db, body.case_id, user, ("case", "edit"))
    conn = db.connection()
    old = TF.mode(conn, body.case_id)
    TF.set_mode(conn, body.case_id, body.mode, user)
    system_log_service.log(log_type=LogType.CASE_OPERATION, origin=LogOrigin.BACKEND,
                           action="Set when Spanish is translated",
                           details={"case_id": str(body.case_id), "changes": {"mode": {"from": old, "to": body.mode}}},
                           user=user.email, success=True, db=db)
    db.commit()
    return TF.setting(db.connection(), body.case_id)


@router.get("/media/derive-batches")
def phone_media_batch_status(case_id: UUID = Query(...), db: Session = Depends(get_db),
                             user: User = Depends(get_current_db_user)):
    """This case's batch readings with true counts by state, newest first (the job tray polls this every second)."""
    from services.phone import derive_batch
    authorize_case(db, case_id, user, ("case", "view"))
    return {"case_id": str(case_id), "items": derive_batch.status(db.connection(), case_id)}


@router.post("/media/derive-batches/{batch_id}/cancel")
def phone_media_batch_cancel(batch_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                             user: User = Depends(get_current_db_user)):
    """Stop a batch: readings not yet started are removed; every finished reading is kept."""
    from services.phone import derive_batch
    authorize_case(db, case_id, user, ("case", "edit"))
    try:
        out = derive_batch.cancel(db.connection(), case_id, batch_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    db.commit()
    return out


class ImageIndexBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID


class ImageSearchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    query: str = Field(min_length=1, max_length=300)
    limit: int = Field(24, ge=1, le=200)


def _image_search_call(fn, db=None):
    from services.phone import image_search
    try:
        out = fn()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except image_search.ImageSearchBusy as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except image_search.ImageSearchError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if db is not None:
        db.commit()
    return out


@router.post("/media/image-index/describe")
def phone_image_index_describe(body: ImageIndexBody, db: Session = Depends(get_db),
                               user: User = Depends(get_current_db_user)):
    """True counts for indexing this case's images for search by description (05 17.6): the images it would index
    and every image it leaves out, by reason; whether the model is installed on this server."""
    from services.phone import image_search
    authorize_case(db, body.case_id, user, ("case", "view"))
    return _image_search_call(lambda: image_search.describe(db.connection(), body.case_id))


@router.post("/media/image-index", status_code=201)
def phone_image_index_create(body: ImageIndexBody, db: Session = Depends(get_db),
                             user: User = Depends(get_current_db_user)):
    """Index this case's images for search, on this server: one row per eligible image, drawn by the media worker."""
    from services.phone import image_search
    authorize_case(db, body.case_id, user, ("case", "edit"))
    return _image_search_call(lambda: image_search.create(db.connection(), case_id=body.case_id, user_id=user.id), db)


@router.get("/media/image-index")
def phone_image_index_status(case_id: UUID = Query(...), db: Session = Depends(get_db),
                             user: User = Depends(get_current_db_user)):
    """This case's indexing jobs with true counts by state and failures by reason, newest first."""
    from services.phone import image_search
    authorize_case(db, case_id, user, ("case", "view"))
    return {"case_id": str(case_id), "items": image_search.status(db.connection(), case_id)}


@router.post("/media/image-index/{job_id}/cancel")
def phone_image_index_cancel(job_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                             user: User = Depends(get_current_db_user)):
    """Stop indexing: images not yet started are removed from the job; every indexed image is kept."""
    from services.phone import image_search
    authorize_case(db, case_id, user, ("case", "edit"))
    return _image_search_call(lambda: image_search.cancel(db.connection(), case_id, job_id), db)


@router.post("/media/image-search")
def phone_image_search(body: ImageSearchBody, db: Session = Depends(get_db),
                       user: User = Depends(get_current_db_user)):
    """Find images by description (05 17.6): the case's indexed images ranked by a model on this server. A result
    points to an image; it does not describe it. The description is not stored and is not sent anywhere."""
    from services.phone import image_search
    authorize_case(db, body.case_id, user, ("case", "view"))
    return _image_search_call(lambda: image_search.search(db.connection(), body.case_id, body.query, body.limit))


@router.get("/media/{file_uid}/derived")
def phone_media_derived(file_uid: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                        user: User = Depends(get_current_db_user)):
    from services.phone import derive
    authorize_case(db, case_id, user, ("case", "view"))
    return {"file_uid": str(file_uid), "items": derive.list_for(db.connection(), case_id, file_uid)}


@router.get("/media/{file_uid}")
def phone_media_detail(file_uid: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                       user: User = Depends(get_current_db_user)):
    """One file: hashes, state, and every message that carried it with the mechanism that found it (M-1, M-2)."""
    from services.phone import media
    authorize_case(db, case_id, user, ("case", "view"))
    out = media.detail(db.connection(), case_id, file_uid)
    if out is None:
        raise HTTPException(status_code=404, detail="This file is not in this case.")
    return out


@router.get("/registry/flags")
def list_registry_flags(state: Optional[FlagState] = None, limit: int = Query(100, ge=1, le=200),
                        offset: int = Query(0, ge=0), db: Session = Depends(get_db),
                        _: User = Depends(require_admin)):
    """One page of the registry review queue (3.4): ``total`` is the full count for the state on every page and
    ``counts`` holds every state's count, so a page is never shown as the whole list."""
    return registry.list_flags_page(db.connection(), state, limit, offset)


@router.post("/registry/flags/{flag_id}/transition")
def transition_registry_flag(flag_id: int, body: FlagTransition, db: Session = Depends(get_db),
                             user: User = Depends(require_admin)):
    try:
        out = registry.transition_flag(db, flag_id, body.to, body.reason, actor_name=user.name,
                                       actor_email=user.email, actor_user_id=user.id)
    except registry.TransitionRefused as exc:
        db.rollback()
        raise HTTPException(status_code=409 if "cannot become" in str(exc) else 422, detail=str(exc))
    db.commit()
    return out


ProposalState = Literal["draft", "rejected", "exported"]
ProposalOrigin = Literal["ai_draft", "case_correction"]


class ProposalReject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=4000)


@router.get("/registry/proposals")
def list_mapping_proposals(state: Optional[ProposalState] = None, origin: Optional[ProposalOrigin] = None,
                           limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                           db: Session = Depends(get_db), _: User = Depends(require_admin)):
    """Mapping proposals waiting for an admin (02 6.8 step 5): case corrections beside their original reading, the
    person who decided, and the case. Paged; ``total`` on every page."""
    from services.phone import proposals
    return proposals.list_proposals(db.connection(), state, origin, limit, offset)


@router.post("/registry/proposals/{proposal_id}/reject")
def reject_mapping_proposal(proposal_id: UUID, body: ProposalReject, db: Session = Depends(get_db),
                            user: User = Depends(require_admin)):
    """Reject with a reason; the event is written before the state changes. No mapping or registry row changes."""
    from services.phone import proposals
    try:
        out = proposals.reject(db.connection(), proposal_id, body.reason, actor_name=user.name,
                               actor_email=user.email, actor_user_id=user.id)
    except proposals.ProposalRefused as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=str(exc))
    db.commit()
    return out


@router.get("/registry/proposals/{proposal_id}/export")
def export_mapping_proposal(proposal_id: UUID, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """The mapping file a person edits, reviews and commits (02 6.8 steps 2 and 3), ``status: draft`` so it is never
    applied as downloaded. The first download records ``exported`` (event first)."""
    from fastapi import Response
    from services.phone import proposals
    try:
        out = proposals.export(db.connection(), proposal_id, actor_name=user.name, actor_email=user.email,
                               actor_user_id=user.id)
    except proposals.ProposalRefused as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=str(exc))
    db.commit()
    return Response(content=out["text"], media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="%s"' % out["filename"],
                             "X-Mapping-Path": out["path"]})


class MappingDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type_name: str = Field(min_length=1, max_length=128)


@router.get("/registry/mapping-drafts")
def list_mapping_drafts(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db),
                        _: User = Depends(require_admin)):
    """Recent AI draft runs (newest first, ``total`` stated) and what can be drafted (every registry type and named
    set). Admin only: the registry is global."""
    from services.phone import mapping_drafts
    conn = db.connection()
    if mapping_drafts.close_stale(conn):
        db.commit()
        conn = db.connection()
    return dict(mapping_drafts.list_runs(conn, limit), draftable=mapping_drafts.draftable(conn))


@router.post("/registry/mapping-drafts", status_code=202)
def create_mapping_draft(body: MappingDraftRequest, db: Session = Depends(get_db),
                         user: User = Depends(require_admin)):
    """02 6.8 step 2: ask the ``phone_mapping_draft`` workload's model for a mapping of one registry type (or named
    set) from the registry's structure only. Runs in the background (the model thinks for minutes); the answer is
    stored as an ``ai_draft`` proposal, ``draft`` when it is a valid mapping, ``rejected`` with the reason when not."""
    from services.phone import mapping_drafts
    from postgres.session import _get_background_session_local
    try:
        rid = mapping_drafts.create_run(db.connection(), body.type_name, actor_name=user.name,
                                        actor_email=user.email, actor_user_id=user.id)
    except mapping_drafts.DraftRefused as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=str(exc))
    db.commit()
    mapping_drafts.run_in_background(lambda: _get_background_session_local()(), rid)
    return mapping_drafts.read_run(db.connection(), rid)


@router.get("/registry/mapping-drafts/{run_id}")
def read_mapping_draft(run_id: UUID, db: Session = Depends(get_db), _: User = Depends(require_admin)):
    from services.phone import mapping_drafts
    out = mapping_drafts.read_run(db.connection(), run_id)
    if out is None:
        raise HTTPException(status_code=404, detail="No such draft run.")
    return out


@router.get("/{extraction_id}/coverage")
def extraction_coverage(extraction_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                        user: User = Depends(get_current_db_user)):
    """What Loupe reads of one phone, per type and field, beside the production's own selection statement."""
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return coverage.compute(db.connection(), extraction_id, case_id)
    except coverage.NotFound:
        raise HTTPException(status_code=404, detail="Phone extraction not found in this case")


class ConfirmReading(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    viewed: list[str] = Field(default_factory=list, max_length=200)
    opened: Optional[list[str]] = Field(default=None, max_length=200)
    note: Optional[str] = Field(default=None, max_length=4000)
    expected_status: Literal["open", "confirmed", "corrected"] = "open"


class CorrectReading(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    choice: str = Field(min_length=1, max_length=300)
    reason: str = Field(min_length=1, max_length=4000)
    scope: Literal["this_phone", "same_format"] = "this_phone"
    note: Optional[str] = Field(default=None, max_length=4000)
    expected_status: Literal["open", "confirmed", "corrected"] = "open"
    expected_empty: int = Field(default=0, ge=0)


class ConfirmKindRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    viewed: list[str] = Field(default_factory=list, max_length=200)


class ConfirmKind(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    rows: list[ConfirmKindRow] = Field(min_length=1, max_length=1000)
    note: Optional[str] = Field(default=None, max_length=4000)


class CorrectionPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    choice: str = Field(min_length=1, max_length=300)
    scope: Literal["this_phone", "same_format"] = "this_phone"


class RecheckDraw(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    reviewer: UUID
    percent: int = Field(default=5, ge=1, le=100)
    seed: Optional[int] = Field(default=None, ge=0, le=2147483647)


class RecheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    task_id: UUID
    confirmation_id: UUID
    agrees: bool
    note: Optional[str] = Field(default=None, max_length=4000)


def _actor(user):
    try:
        return actor_from_user(user)
    except ActorError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _reading_error(db, exc):
    db.rollback()
    raise HTTPException(status_code=exc.status, detail=str(exc))


@router.get("/readings")
def list_readings(case_id: UUID = Query(...), db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The system's readings of the case's phones as plain sentences, most records first (07 J-8)."""
    authorize_case(db, case_id, user, ("case", "view"))
    return readings.queue(db.connection(), case_id)


class CollectStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    target_words: str = Field(min_length=1, max_length=300)
    noun: str = Field(min_length=1, max_length=60)
    total: int = Field(gt=0)


class CollectReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    sent: int = Field(ge=0)
    added: int = Field(ge=0)
    skipped: int = Field(ge=0)
    refused: int = Field(ge=0)
    refused_reason: Optional[str] = Field(default=None, max_length=1000)
    finished: bool = False
    error: Optional[str] = Field(default=None, max_length=1000)


@router.get("/jobs")
def phone_jobs(case_id: UUID = Query(...), db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The header job tray's one list (07 section 4.7): every long phone job of the case, in words and true counts."""
    from services.phone import job_list
    authorize_case(db, case_id, user, ("case", "view"))
    return job_list.read(db.connection(), case_id, user)


@router.post("/jobs/collect", status_code=201)
def phone_collect_start(body: CollectStart, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """A bulk add in parts begins: its row keeps the true counts through a reload. The links go through the dossier
    and Workspace routes, which check their own permission; this row adds nothing to the case."""
    from services.phone import job_list
    authorize_case(db, body.case_id, user, ("case", "view"))
    run = job_list.start_collect(db.connection(), case_id=body.case_id, user_id=user.id,
                                 target_words=body.target_words, noun=body.noun, total=body.total)
    db.commit()
    return {"id": run}


@router.post("/jobs/collect/{run_id}")
def phone_collect_report(run_id: UUID, body: CollectReport, db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    """One sent part's true counts, from the person's own page."""
    from services.phone import job_list
    authorize_case(db, body.case_id, user, ("case", "view"))
    if not job_list.report_collect(db.connection(), run_id=run_id, case_id=body.case_id, user_id=user.id,
                                   **body.model_dump(exclude={"case_id"})):
        raise HTTPException(status_code=404, detail="That bulk add is not running.")
    db.commit()
    return {"ok": True}


@router.get("/my-marks")
def phone_my_marks(db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """What this person has already seen of the phone screens (07 section 9): it follows them to any browser."""
    from services.phone import job_list
    return {"marks": job_list.marks(db.connection(), user.id)}


@router.put("/my-marks/{mark}")
def phone_set_my_mark(mark: Literal["phones_new_hidden", "first_phone_card_seen"], db: Session = Depends(get_db),
                      user: User = Depends(get_current_db_user)):
    from services.phone import job_list
    out = job_list.set_mark(db.connection(), user.id, mark)
    db.commit()
    return {"marks": out}


@router.get("/readings/progress")
def readings_progress(case_id: UUID = Query(...), db: Session = Depends(get_db),
                      user: User = Depends(get_current_db_user)):
    authorize_case(db, case_id, user, ("case", "view"))
    return {"phones": readings.progress(db.connection(), case_id)}


@router.get("/readings/{judgement_id}/examples")
def reading_examples(judgement_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                     user: User = Depends(get_current_db_user)):
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return readings.examples(db.connection(), case_id, judgement_id)
    except readings.ReadingError as exc:
        _reading_error(db, exc)


@router.post("/readings/{judgement_id}/confirm")
def confirm_reading(judgement_id: UUID, body: ConfirmReading, db: Session = Depends(get_db),
                    user: User = Depends(get_current_db_user)):
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = readings.confirm(db, body.case_id, judgement_id, viewed=body.viewed, opened=body.opened,
                               note=body.note, actor=_actor(user), expected_status=body.expected_status)
    except readings.ReadingError as exc:
        _reading_error(db, exc)
    db.commit()
    return out


@router.post("/readings/{judgement_id}/correct")
def correct_reading(judgement_id: UUID, body: CorrectReading, db: Session = Depends(get_db),
                    user: User = Depends(get_current_db_user)):
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = readings.correct(db, body.case_id, judgement_id, choice_id=body.choice, reason=body.reason,
                               scope=body.scope, note=body.note, actor=_actor(user),
                               expected_status=body.expected_status, expected_empty=body.expected_empty)
    except readings.ReadingError as exc:
        _reading_error(db, exc)
    db.commit()
    return out


@router.post("/readings/confirm-kind")
def confirm_reading_kind(body: ConfirmKind, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Looks right for the rows of one kind on one phone that were listed, each a decision of its own (07 J-8 step 6)."""
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = readings.confirm_kind(db, body.case_id, [r.model_dump(mode="json") for r in body.rows], note=body.note,
                                    actor=_actor(user))
    except readings.ReadingError as exc:
        _reading_error(db, exc)
    db.commit()
    return out


@router.post("/readings/{judgement_id}/correct/preview")
def preview_reading_correction(judgement_id: UUID, body: CorrectionPreview, db: Session = Depends(get_db),
                               user: User = Depends(get_current_db_user)):
    """The true count of what a correction would leave empty; nothing is written (07 J-8 failure state)."""
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        return readings.correction_preview(db.connection(), body.case_id, judgement_id, choice_id=body.choice,
                                           scope=body.scope)
    except readings.ReadingError as exc:
        _reading_error(db, exc)


@router.get("/readings/rechecks")
def reading_rechecks(case_id: UUID = Query(...), db: Session = Depends(get_db),
                     user: User = Depends(get_current_db_user)):
    """The second person's re-check of confirmations and its disagreement counts (07 J-8 quality measure)."""
    from services.phone import reading_recheck
    authorize_case(db, case_id, user, ("case", "view"))
    return reading_recheck.summary(db.connection(), case_id, user)


@router.post("/readings/rechecks")
def draw_reading_recheck(body: RecheckDraw, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    from services.phone import reading_recheck, review_share
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        return reading_recheck.draw(db, body.case_id, reviewer_id=str(body.reviewer), user=user, percent=body.percent,
                                    seed=body.seed)
    except review_share.ReviewShareError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/readings/rechecks/result")
def record_reading_recheck(body: RecheckResult, db: Session = Depends(get_db),
                           user: User = Depends(get_current_db_user)):
    from services.phone import reading_recheck, review_share
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        return reading_recheck.record_result(db, body.case_id, task_id=body.task_id,
                                             confirmation_id=str(body.confirmation_id), user=user, agrees=body.agrees,
                                             note=body.note)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except review_share.ReviewShareError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


class IdentityDecision(BaseModel):
    """02 section 8.8 endpoint (spec 03 section 10.4)."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    decision: Literal["link_phone_identity", "unlink_phone_identity", "split", "reject_phone_identity_link",
                      "restore_phone_identity_link"]
    identity_keys: list[str] = Field(min_length=1, max_length=500)
    dossier_id: Optional[UUID] = None
    new_person_name: Optional[str] = Field(default=None, max_length=255)
    target_identity_key: Optional[str] = Field(default=None, max_length=600)
    reason: Optional[str] = Field(default=None, max_length=4000)
    note: Optional[str] = Field(default=None, max_length=4000)
    reasons_shown: Optional[list[dict]] = Field(default=None, max_length=20)
    origin: Optional[Literal["review", "dossier", "number_switching"]] = None
    expected_revision: Optional[str] = Field(default=None, max_length=64)


@router.get("/identity-suggestions")
def identity_suggestions(case_id: UUID = Query(...), db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    """Suggested links, recomputed from the current sightings, links and dossier contacts (8.7)."""
    authorize_case(db, case_id, user, ("case", "view"))
    conn = db.connection()
    identity_decisions.compute_suggestions(conn, case_id)
    out = identity_decisions.suggestions(conn, case_id)
    decided = identity_decisions.decided_count(conn, case_id)
    db.commit()
    # "12 of 36 decided" (07 J-7): decided suggestions against decided plus open
    from services.match_strength import SCALE_WORDS, counts
    return {"case_id": str(case_id), "total": len(out), "decided": decided, "suggestions": out,
            "by_level": counts(out), "scale": SCALE_WORDS}


@router.get("/set-up-page")
def phones_set_up_page(case_id: UUID = Query(...), db: Session = Depends(get_db),
                       user: User = Depends(get_current_db_user)):
    """Set up the phones (pd-trust D): decisions for investigators, counted, and the system owner's real problems
    (services.phone.setup_page). Recomputes the same-person suggestions as /identity-suggestions does."""
    from services.phone import setup_page
    authorize_case(db, case_id, user, ("case", "view"))
    out = setup_page.page(db.connection(), case_id)
    db.commit()
    return out


@router.get("/identity-pair")
def identity_pair(case_id: UUID = Query(...), keys: list[str] = Query(..., min_length=1, max_length=2),
                  db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The sides of a possible number change that are identities (05 16c.4): each one's link, and the one revision a
    decision on them together must name, so a change made meanwhile is refused and shown."""
    authorize_case(db, case_id, user, ("case", "view"))
    from sqlalchemy import text as sql
    conn = db.connection()
    rows = conn.execute(sql(
        "SELECT i.id, i.identity_key, i.kind, i.subkind, i.value_display, l.dossier_id, p.display_name FROM "
        "phone_identities i LEFT JOIN phone_identity_links l ON l.identity_id = i.id LEFT JOIN case_profiles p ON "
        "p.id = l.dossier_id WHERE i.case_id = :c AND i.identity_key = ANY(:k)"), {"c": case_id, "k": keys}).fetchall()
    if len(rows) != len(set(keys)):
        raise HTTPException(status_code=404, detail="An identity is not in this case")
    return {"items": [{"identity_key": r.identity_key, "value_display": r.value_display,
                       "linked_dossier": {"id": str(r.dossier_id), "name": r.display_name} if r.dossier_id else None,
                       "can_be_a_person": not (r.kind == "other" and r.subkind == "group")} for r in rows],
            "expected_revision": identity_decisions.links_revision(conn, [r.id for r in rows])}


@router.get("/identities/{identity_key:path}")
def identity_detail(identity_key: str, case_id: UUID = Query(...), db: Session = Depends(get_db),
                    user: User = Depends(get_current_db_user)):
    """One identity: its value, each phone's names, its link and the revision a decision must name."""
    authorize_case(db, case_id, user, ("case", "view"))
    from sqlalchemy import text as sql
    conn = db.connection()
    row = conn.execute(sql("SELECT id, identity_key, kind, subkind, value_display, sighting_count, phone_count FROM "
                           "phone_identities WHERE case_id = :c AND identity_key = :k"),
                       {"c": case_id, "k": identity_key}).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="This identity is not in this case")
    labels = readings.phone_labels(conn, case_id)
    names = [{"phone": labels.get(str(n.extraction_id)), "name": n.name, "basis": n.basis,
              "occurrences": n.occurrences, "is_phone_name": n.is_phone_name}
             for n in conn.execute(sql("SELECT extraction_id, name, basis, occurrences, is_phone_name FROM "
                                       "pv_identity_name WHERE identity_id = :i ORDER BY is_phone_name DESC, "
                                       "occurrences DESC, name"), {"i": row.id})]
    link = conn.execute(sql("SELECT l.dossier_id, p.display_name FROM phone_identity_links l LEFT JOIN case_profiles p "
                            "ON p.id = l.dossier_id WHERE l.identity_id = :i"), {"i": row.id}).one_or_none()
    return {"id": str(row.id), "identity_key": row.identity_key, "kind": row.kind, "subkind": row.subkind,
            "value_display": row.value_display, "sightings": row.sighting_count, "phones": row.phone_count,
            "names": names, "linked_dossier": {"id": str(link[0]), "name": link[1]} if link else None,
            "can_be_a_person": not (row.kind == "other" and row.subkind == "group"),
            "expected_revision": identity_decisions.links_revision(conn, [row.id])}


@router.post("/identity-decisions")
def identity_decision(body: IdentityDecision, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = identity_decisions.decide(
            db, case_id=body.case_id, decision=body.decision, identity_keys=body.identity_keys, actor=_actor(user),
            user=user, dossier_id=body.dossier_id, new_person_name=body.new_person_name, reason=body.reason,
            note=body.note, reasons_shown=body.reasons_shown, origin=body.origin, expected_revision=body.expected_revision,
            target_identity_key=body.target_identity_key)
    except identity_decisions.IdentityDecisionError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=str(exc))
    db.commit()
    return out


# The last profile built per phone, kept per process and keyed by its change stamp, so polling the route costs the
# stamp reads alone while nothing changes. Bounded; entries are correct for as long as their stamp still matches.
_PROFILE_CACHE: dict = {}
_PROFILE_CACHE_LIMIT = 32


@router.get("/{extraction_id}/overview")
def phone_overview(extraction_id: UUID, case_id: UUID = Query(...), counts: bool = Query(True),
                   db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """What a person needs first on opening a phone (lx-phoneopen): its name, whose it is with the clues, the device
    and extraction, and counts by kind, each with the list it opens (``counts=false`` leaves them out; the screen
    reads them from /overview/counts). A phone of another case is 404."""
    from services.phone import overview as phone_overview_service
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return phone_overview_service.build(db.connection(), case_id, extraction_id, with_counts=counts)
    except LookupError:
        raise HTTPException(status_code=404, detail="This phone is not in this case.")


@router.get("/{extraction_id}/overview/counts")
def phone_overview_counts(extraction_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                          user: User = Depends(get_current_db_user)):
    """The overview's counts by kind on their own: counting a large phone takes seconds the first time, so the
    screen shows the name, owner and device at once and fills in the counts when they arrive."""
    from services.phone import overview as phone_overview_service
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return {"counts": phone_overview_service.counts(db.connection(), case_id, extraction_id)}
    except LookupError:
        raise HTTPException(status_code=404, detail="This phone is not in this case.")


@router.get("/{extraction_id}/profile")
def phone_profile(request: Request, response: Response, extraction_id: UUID, case_id: UUID = Query(...),
                  db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Phone summary (03 section 7): every number a count over the read views, each with the list it opens. A phone
    of another case is 404. Answers 304 to a matching ``If-None-Match``: the ETag is a stamp over every table the
    summary is built from, read for a few milliseconds, so repeat reads skip the full build while nothing changed."""
    from services.phone import profile as phone_profile_service
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        stamp = phone_profile_service.change_stamp(db.connection(), case_id, extraction_id)
    except phone_profile_service.NotFound:
        raise HTTPException(status_code=404, detail="This phone is not in this case.")
    etag = '"%s"' % stamp
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if etag in (request.headers.get("if-none-match") or ""):
        return Response(status_code=304, headers=headers)
    key = (str(case_id), str(extraction_id))
    hit = _PROFILE_CACHE.get(key)
    if hit is None or hit[0] != stamp:
        try:
            body = phone_profile_service.profile(db.connection(), case_id, extraction_id)
        except phone_profile_service.NotFound:
            raise HTTPException(status_code=404, detail="This phone is not in this case.")
        while len(_PROFILE_CACHE) >= _PROFILE_CACHE_LIMIT:
            _PROFILE_CACHE.pop(next(iter(_PROFILE_CACHE)))
        _PROFILE_CACHE[key] = hit = (stamp, body)
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = headers["Cache-Control"]
    return hit[1]


@router.get("/{extraction_id}/facts/{section}")
def phone_facts(extraction_id: UUID, section: str, case_id: UUID = Query(...), db: Session = Depends(get_db),
                user: User = Depends(get_current_db_user)):
    """One section of a phone's facts (pd-facts; headless/phones-design/FACTS.md): counts, shape, people,
    completeness or owner. Every count is the length of the list it opens. A phone of another case is 404."""
    from services.phone import facts
    from services.phone import profile as phone_profile_service
    authorize_case(db, case_id, user, ("case", "view"))
    if section not in facts.SECTIONS:
        raise HTTPException(status_code=404, detail="No such part: choose %s." % ", ".join(facts.SECTIONS))
    conn = db.connection()
    try:
        # the summary's change stamp moves whenever any table these sections read changes; a section is built again
        # only then (the largest live phone took 5 to 19 s a section cold, 3 Dec)
        # the asker's own view zone decides the days (view_zone), so one person's answer is never another's: the
        # stamp carries the zone, and the disk copy (shared by both workers, filled ahead by the phone sweep) too
        from services.phone import facts_memo
        stamp = facts_memo.stamp(conn, case_id, extraction_id)
        key = (str(case_id), str(extraction_id), section, stamp.rsplit("|", 1)[1])
        hit = _FACTS_CACHE.get(key)
        if hit is None or hit[0] != stamp:
            body = facts_memo.build(conn, case_id, extraction_id, section, stamp)
            while len(_FACTS_CACHE) >= _FACTS_CACHE_LIMIT:
                _FACTS_CACHE.pop(next(iter(_FACTS_CACHE)))
            _FACTS_CACHE[key] = hit = (stamp, body)
        return hit[1]
    except (facts.NotFound, phone_profile_service.NotFound):
        raise HTTPException(status_code=404, detail="This phone is not in this case.")


_FACTS_CACHE: dict = {}
_FACTS_CACHE_LIMIT = 160


@router.get("/{extraction_id}/record-check")
def phone_record_check(extraction_id: UUID, case_id: UUID = Query(...), q: str = Query("", max_length=500),
                       category: Optional[str] = Query(None, max_length=128), db: Session = Depends(get_db),
                       user: User = Depends(get_current_db_user)):
    """Check a record yourself (pd-trust B): words, a record id or an entry number from Cellebrite Reader, found on
    this phone or said why not (services.phone.record_check)."""
    from services.phone import record_check
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return record_check.check(db.connection(), case_id, extraction_id, q, model_type=category or None)
    except record_check.NotFound:
        raise HTTPException(status_code=404, detail="This phone is not in this case.")


@router.get("/{extraction_id}/since")
def phone_since(extraction_id: UUID, case_id: UUID = Query(...), since: datetime = Query(...),
                db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Since you last looked (03 section 7.3, 07 J-15): counts per change kind after the viewer's last visit."""
    from services.phone import profile as phone_profile_service
    authorize_case(db, case_id, user, ("case", "view"))
    if since.tzinfo is None:
        raise HTTPException(status_code=422, detail="The time of the last visit needs its offset from UTC.")
    return phone_profile_service.since_last_looked(db.connection(), case_id, extraction_id, since, user.id)


@router.get("/{extraction_id}/owner")
def extraction_owner(extraction_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                     user: User = Depends(get_current_db_user)):
    """The owner of one phone: computed with every candidate, and a person's decision when there is one (8.6)."""
    authorize_case(db, case_id, user, ("case", "view"))
    from sqlalchemy import text as sql
    if not db.connection().execute(sql("SELECT 1 FROM phone_extractions WHERE id = :e AND case_id = :c"),
                                   {"e": extraction_id, "c": case_id}).scalar():
        raise HTTPException(status_code=404, detail="Phone extraction not found in this case")
    out = identities.owner(db.connection(), extraction_id)
    for cnd in out["candidates"]:
        cnd["identity_id"] = str(cnd["identity_id"]) if cnd["identity_id"] else None
    return out


class ExternalProcessingDecision(BaseModel):
    """02 sections 8.8, 9.8: embeddings, transcription, translation, image search and geocoding of one phone."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    allow: bool
    reason: str = Field(min_length=1, max_length=4000)


@router.get("/{extraction_id}/external-processing")
def get_external_processing(extraction_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                            user: User = Depends(get_current_db_user)):
    authorize_case(db, case_id, user, ("case", "view"))
    return external_processing.state(db.connection(), case_id, extraction_id)


@router.post("/{extraction_id}/external-processing")
def set_external_processing(extraction_id: UUID, body: ExternalProcessingDecision, db: Session = Depends(get_db),
                            user: User = Depends(require_super_admin)):
    """Sending a phone's material to a third-party service is decided by the system owner for a case (9.8)."""
    authorize_case(db, body.case_id, user, ("case", "view"))
    try:
        out = external_processing.decide(db, case_id=body.case_id, extraction_id=extraction_id, allow=body.allow,
                                         reason=body.reason, actor=_actor(user))
    except external_processing.ExternalProcessingError as exc:
        db.rollback()
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    db.commit()
    return out


class ProjectionRebuild(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID


@router.post("/projection/rebuild")
def rebuild_projection(body: ProjectionRebuild, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Rebuild the case graph's phone layer from Postgres now (02 section 9.5)."""
    authorize_case(db, body.case_id, user, ("case", "edit"))  # derived data only; anyone who can edit the case
    from postgres.session import _get_engine
    from services.phone import graph_projection
    out = graph_projection.project_case(_get_engine(), body.case_id)
    return {"case_id": str(body.case_id), **{k: v for k, v in out.items()}}


class ValueCorrection(BaseModel):
    """02 section 10.4: one captured value, corrected with the person's own reason; the original stays visible."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    field_path: str = Field(min_length=1, max_length=400)
    value_index: int = Field(default=0, ge=0)
    corrected_text: str = Field(max_length=200000)
    reason: str = Field(min_length=1, max_length=4000)
    expected_revision: Optional[str] = Field(default=None, max_length=64)


def _correction_error(db, exc):
    db.rollback()
    raise HTTPException(status_code=exc.status, detail=str(exc))


@router.post("/records/{record_uid}/corrections")
def correct_value(record_uid: UUID, body: ValueCorrection, db: Session = Depends(get_db),
                  user: User = Depends(get_current_db_user)):
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = corrections.correct_value(db, case_id=body.case_id, record_uid=record_uid, field_path=body.field_path,
                                        value_index=body.value_index, corrected_text=body.corrected_text,
                                        reason=body.reason, actor=_actor(user),
                                        expected_revision=body.expected_revision)
    except corrections.CorrectionError as exc:
        _correction_error(db, exc)
    db.commit()
    return out


@router.get("/records/{record_uid}/corrections")
def value_corrections(record_uid: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                      user: User = Depends(get_current_db_user)):
    """Every correction of a record's values, oldest first: the machine value, each correction, who and why."""
    authorize_case(db, case_id, user, ("case", "view"))
    rows = [c for c in corrections.chain(db.connection(), record_uid)]
    from sqlalchemy import text as sql
    if rows and not db.connection().execute(sql("SELECT 1 FROM phone_value_corrections WHERE record_uid = :r AND "
                                                "case_id = :c LIMIT 1"), {"r": record_uid, "c": case_id}).scalar():
        raise HTTPException(status_code=404, detail="This record is not in this case")
    return {"record_uid": str(record_uid), "corrections": rows}


class ClockOffset(BaseModel):
    """02 section 10.1: the device clock was off by ``offset_seconds`` (added to the recorded time) in a period."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    offset_seconds: int
    start: Optional[str] = Field(default=None, max_length=64)
    end: Optional[str] = Field(default=None, max_length=64)
    reason: str = Field(min_length=1, max_length=4000)


@router.post("/{extraction_id}/clock-offset")
def set_clock_offset(extraction_id: UUID, body: ClockOffset, db: Session = Depends(get_db),
                     user: User = Depends(get_current_db_user)):
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = corrections.set_clock_offset(db, case_id=body.case_id, extraction_id=extraction_id,
                                           offset_seconds=body.offset_seconds, start=body.start, end=body.end,
                                           reason=body.reason, actor=_actor(user))
    except corrections.CorrectionError as exc:
        _correction_error(db, exc)
    db.commit()
    return out


@router.get("/{extraction_id}/setup")
def phone_setup_state(extraction_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                      user: User = Depends(get_current_db_user)):
    """The region, device zone, zone for times with no offset and clock offsets of one phone, each with its basis and
    the true counts the Needs a decision box states (03 section 7.3, 02 section 8.3)."""
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return phone_setup.state(db.connection(), case_id, extraction_id)
    except corrections.CorrectionError:
        raise HTTPException(status_code=404, detail="Phone extraction not found in this case")


class SetupDescribe(BaseModel):
    """What one proposed setting would change, counted on this phone's rows. Nothing is saved."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    kind: Literal["region", "device_zone", "offsetless_zone", "clock_offset"]
    value: Optional[str] = Field(default=None, max_length=64)
    offset_seconds: Optional[int] = None
    start: Optional[str] = Field(default=None, max_length=64)
    end: Optional[str] = Field(default=None, max_length=64)


@router.post("/{extraction_id}/setup/describe")
def phone_setup_describe(extraction_id: UUID, body: SetupDescribe, db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    authorize_case(db, body.case_id, user, ("case", "view"))
    conn = db.connection()
    try:
        phone_setup.state_exists(conn, body.case_id, extraction_id)
        if body.kind == "region":
            return phone_setup.describe_region(conn, extraction_id, (body.value or "").upper())
        if body.kind == "device_zone":
            return phone_setup.describe_device_zone(conn, extraction_id, body.value)
        if body.kind == "offsetless_zone":
            return phone_setup.describe_offsetless(conn, extraction_id, body.value)
        return phone_setup.describe_clock(conn, extraction_id, body.offset_seconds, body.start, body.end)
    except corrections.CorrectionError as exc:
        _correction_error(db, exc)


class PhoneSetting(BaseModel):
    """A value, or null to clear the decision; the reason is required either way (02 section 8.8)."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    value: Optional[str] = Field(default=None, min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=4000)


def _setting_call(db, user, fn, body, extraction_id, key):
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = fn(db, case_id=body.case_id, extraction_id=extraction_id, reason=body.reason, actor=_actor(user),
                 **{key: body.value})
    except corrections.CorrectionError as exc:
        _correction_error(db, exc)
    db.commit()
    return out


@router.post("/{extraction_id}/default-region")
def set_default_region(extraction_id: UUID, body: PhoneSetting, db: Session = Depends(get_db),
                       user: User = Depends(get_current_db_user)):
    """A ``set_phone_default_region`` decision; the phone is read again (02 sections 8.3, 8.8)."""
    return _setting_call(db, user, corrections.set_default_region, body, extraction_id, "region")


@router.post("/{extraction_id}/device-zone")
def set_device_zone(extraction_id: UUID, body: PhoneSetting, db: Session = Depends(get_db),
                    user: User = Depends(get_current_db_user)):
    """A ``set_phone_device_zone`` decision; the phone is read again (02 section 4.2)."""
    return _setting_call(db, user, corrections.set_device_zone, body, extraction_id, "zone")


@router.post("/{extraction_id}/offsetless-zone")
def apply_offsetless_zone(extraction_id: UUID, body: PhoneSetting, db: Session = Depends(get_db),
                          user: User = Depends(get_current_db_user)):
    """An ``apply_phone_zone_to_offsetless`` decision; the phone is read again (02 section 4.1 rule 2)."""
    return _setting_call(db, user, corrections.apply_zone_to_offsetless, body, extraction_id, "zone")


class OwnerDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    identity_key: Optional[str] = Field(default=None, max_length=512)
    owner_name: Optional[str] = Field(default=None, max_length=200)
    reason: str = Field(min_length=1, max_length=4000)


@router.post("/{extraction_id}/owner")
def set_owner(extraction_id: UUID, body: OwnerDecision, db: Session = Depends(get_db),
              user: User = Depends(get_current_db_user)):
    """Set whose phone this is (03 section 7.3); written as a ``set_phone_owner`` decision with its reason."""
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = corrections.set_owner(db, case_id=body.case_id, extraction_id=extraction_id,
                                    identity_key=body.identity_key, owner_name=body.owner_name, reason=body.reason,
                                    actor=_actor(user))
    except corrections.CorrectionError as exc:
        _correction_error(db, exc)
    db.commit()
    return out


class LabelDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    label: str = Field(min_length=1, max_length=200)
    reason: str = Field(default="", max_length=4000)


@router.post("/{extraction_id}/label")
def set_label(extraction_id: UUID, body: LabelDecision, db: Session = Depends(get_db),
              user: User = Depends(get_current_db_user)):
    """Name a phone (02 section 12.3); written as a ``set_phone_label`` decision with its reason."""
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = corrections.set_label(db, case_id=body.case_id, extraction_id=extraction_id, label=body.label,
                                    reason=body.reason, actor=_actor(user))
    except corrections.CorrectionError as exc:
        _correction_error(db, exc)
    db.commit()
    return out


class AcceptDifference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    reason: str = Field(min_length=1, max_length=4000)


RESTART_FAILED = ("The difference is accepted and recorded, but reading could not be restarted: %s Choose Resume on "
                  "this phone's evidence item to continue.")


def _resume_capture(job_id, case_id) -> dict:
    """Resume the phone's capture job through the engine's own Resume (01 section 10.4) after an acceptance."""
    if not job_id:
        return {"state": "not_restarted", "words": RESTART_FAILED % "this phone has no reading job on record."}
    import anyio.from_thread

    from services import evidence_engine_client
    try:
        out = anyio.from_thread.run(evidence_engine_client.control_job, job_id, str(case_id), "resume")
    except Exception as exc:  # the decision stands; the person is told the restart did not happen and why
        detail = getattr(getattr(exc, "response", None), "text", None) or exc.__class__.__name__
        return {"state": "not_restarted", "words": RESTART_FAILED % ("the reading service answered: %s." % detail[:300])}
    return {"state": out.get("state") or "queued",
            "words": "The difference is accepted. Reading continues from the check; the phone summary updates as it goes."}


@router.post("/{extraction_id}/reconciliation/accept")
def accept_reconciliation_difference(extraction_id: UUID, body: AcceptDifference, db: Session = Depends(get_db),
                                     user: User = Depends(get_current_db_user)):
    """Accept the difference (07 J-1, 03 section 7.3): an ``accept_phone_reconciliation_difference`` decision with a
    typed reason, then the held capture resumes and passes exactly the accepted differences (02 decision 37)."""
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        out = corrections.accept_reconciliation_difference(db, case_id=body.case_id, extraction_id=extraction_id,
                                                           reason=body.reason, actor=_actor(user))
    except corrections.CorrectionError as exc:
        _correction_error(db, exc)
    db.commit()
    out["restart"] = _resume_capture(out.pop("engine_job_id"), body.case_id)
    return out


# ---- screens: phone list, settings, streams, threads, record panel (03 sections 4 to 6) ----------------------------

import logging as _logging  # noqa: E402
import uuid as _uuid  # noqa: E402

from pydantic import ValidationError  # noqa: E402

from services.phone import records as phone_records  # noqa: E402
from services.phone import streams  # noqa: E402
from services.phone import time_display  # noqa: E402
from services.phone.filters import StreamFilter  # noqa: E402

_log = _logging.getLogger(__name__)
LIST_FAILED = "The message list could not be loaded."


def _failure(message: str, exc: Exception) -> HTTPException:
    """3.8: an unexpected failure says what failed and gives a reference to quote, never 'unknown error'."""
    ref = _uuid.uuid4().hex[:10]
    _log.exception("phone screen request failed, reference %s", ref, exc_info=exc)
    return HTTPException(status_code=500, detail={"message": message, "reference": ref,
                                                  "text": "%s Reference: %s." % (message, ref)})


def _filter(body: dict, db, user, permission=("case", "view")) -> StreamFilter:
    try:
        f = StreamFilter.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=[{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()])
    authorize_case(db, UUID(f.case_id), user, permission)
    return f


@router.get("")
def list_phones(case_id: UUID = Query(...), db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """``{"phones": [PhoneSummary]}`` (03 section 4.4). An empty list means the case has no phone; the sidebar's
    Phones group shows only when it is not empty (5.2)."""
    authorize_case(db, case_id, user, ("case", "view"))
    out = phone_records.phones(db.connection(), case_id)
    return {"case_id": str(case_id), "phones": out, "total": len(out),
            "case_zone": streams.case_zone(db.connection(), case_id)}


class DisplaySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    time_zone: str = Field(min_length=1, max_length=64)


def _own_blur(conn, case_id, user):
    """This person's own blur choice in this case (03 section 8.3, 07 section 4.11); None when they made none."""
    from sqlalchemy import text as sql
    return conn.execute(sql("SELECT media_blur FROM phone_person_settings WHERE case_id = :c AND user_id = :u"),
                        {"c": case_id, "u": user.id}).scalar()


class OwnBlur(BaseModel):
    """A person's own choice in this case; null goes back to the case default."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    blur: Optional[bool] = None


@router.get("/settings")
def get_settings(case_id: UUID = Query(...), db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The case time zone for phone data (4.6): the setting if one is saved, else the default and why."""
    authorize_case(db, case_id, user, ("case", "view"))
    from sqlalchemy import text as sql
    row = db.connection().execute(sql(
        "SELECT s.time_zone, s.updated_at, u.name FROM case_display_settings s LEFT JOIN users u ON u.id = s.updated_by "
        "WHERE s.case_id = :c"), {"c": case_id}).first()
    zone = streams.case_zone(db.connection(), case_id)
    # ``effective`` is the zone this person's screens show (their own view zone when they chose one);
    # ``case_effective`` is the case's, which exports use and only someone who can edit the case changes.
    return {"case_id": str(case_id), "time_zone": row.time_zone if row else None, "effective": zone,
            "case_effective": streams.the_case_zone(db.connection(), case_id),
            "own_zone": view_zone.own_zone(db.connection(), case_id, user.id),
            "updated_at": time_display.iso(row.updated_at) if row else None, "updated_by": row.name if row else None,
            "media_blur": media_blur_default(db.connection(), case_id),
            "own_media_blur": _own_blur(db.connection(), case_id, user),
            **phone_setup.case_state(db.connection(), case_id)}


def media_blur_default(conn, case_id) -> dict:
    """The case default for blurring media thumbnails (03 8.3, 07 4.11): the case setting when a person set one,
    else on in a criminal case (case context template ``criminal_defense``), else off (07 UXD-26)."""
    from sqlalchemy import text as sql
    row = conn.execute(sql("SELECT s.media_blur_default, s.updated_at, u.name FROM case_phone_settings s LEFT JOIN "
                           "users u ON u.id = s.updated_by WHERE s.case_id = :c"), {"c": case_id}).first()
    if row is not None and row.media_blur_default is not None:
        return {"default_on": bool(row.media_blur_default), "basis": "case_setting",
                "words": "Set for this case by %s." % (row.name or "a person"), "set": bool(row.media_blur_default)}
    criminal = conn.execute(sql("SELECT active_template_key = 'criminal_defense' FROM case_contexts WHERE case_id = :c "
                                "ORDER BY updated_at DESC LIMIT 1"), {"c": case_id}).scalar()
    if criminal:
        return {"default_on": True, "basis": "criminal_case", "words": "On by default in a criminal case.", "set": None}
    return {"default_on": False, "basis": "not_criminal", "words": "Off by default: this is not a criminal case.",
            "set": None}


class MediaBlurSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    default_on: Optional[bool] = None


@router.put("/settings/media-blur")
def put_media_blur(body: MediaBlurSetting, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Set (true or false) or clear (null: follow the case kind) the case default for blurring media thumbnails."""
    authorize_case(db, body.case_id, user, ("case", "edit"))
    from sqlalchemy import text as sql
    from services.system_log_service import LogOrigin, LogType, system_log_service
    conn = db.connection()
    old = media_blur_default(conn, body.case_id)
    conn.execute(sql(
        "INSERT INTO case_phone_settings (case_id, media_blur_default, updated_by, updated_at) VALUES (:c, :b, :u, "
        "now()) ON CONFLICT (case_id) DO UPDATE SET media_blur_default = EXCLUDED.media_blur_default, updated_by = "
        "EXCLUDED.updated_by, updated_at = now()"), {"c": body.case_id, "b": body.default_on, "u": user.id})
    system_log_service.log(log_type=LogType.CASE_OPERATION, origin=LogOrigin.BACKEND,
                           action="Set phone media blur default",
                           details={"case_id": str(body.case_id), "changes": {"media_blur_default": {
                               "from": old["set"], "to": body.default_on}}}, user=user.email, success=True, db=db)
    db.commit()
    return media_blur_default(db.connection(), body.case_id)


@router.put("/settings")
def put_settings(body: DisplaySettings, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Save the case time zone; the change is written to the audit log with the old and new values (4.6)."""
    authorize_case(db, body.case_id, user, ("case", "edit"))
    if not time_display.valid_zone(body.time_zone):
        raise HTTPException(status_code=422, detail="Not a time zone name Loupe knows (for example America/New_York).")
    from sqlalchemy import text as sql
    from services.system_log_service import LogOrigin, LogType, system_log_service
    conn = db.connection()
    old = conn.execute(sql("SELECT time_zone FROM case_display_settings WHERE case_id = :c"),
                       {"c": body.case_id}).scalar()
    conn.execute(sql(
        "INSERT INTO case_display_settings (case_id, time_zone, updated_by, updated_at) VALUES (:c, :z, :u, now()) "
        "ON CONFLICT (case_id) DO UPDATE SET time_zone = EXCLUDED.time_zone, updated_by = EXCLUDED.updated_by, "
        "updated_at = now()"), {"c": body.case_id, "z": body.time_zone, "u": user.id})
    system_log_service.log(log_type=LogType.CASE_OPERATION, origin=LogOrigin.BACKEND,
                           action="Set phone data time zone",
                           details={"case_id": str(body.case_id), "changes": {"time_zone": {"from": old,
                                                                                            "to": body.time_zone}}},
                           user=user.email, success=True, db=db)
    db.commit()
    return get_settings(case_id=body.case_id, db=db, user=user)


class CaseSetting(BaseModel):
    """A value, or null to clear it; the reason is required either way."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    value: Optional[str] = Field(default=None, min_length=1, max_length=64)
    reason: str = Field(min_length=1, max_length=4000)


@router.put("/settings/default-region")
def put_case_region(body: CaseSetting, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The case default region (02 section 8.3): phones with no country of their own are read again."""
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        phone_setup.set_case_region(db, case_id=body.case_id, region=body.value, reason=body.reason, actor=_actor(user))
    except corrections.CorrectionError as exc:
        _correction_error(db, exc)
    db.commit()
    return get_settings(case_id=body.case_id, db=db, user=user)


@router.put("/settings/tower-reference")
def put_tower_reference(body: CaseSetting, db: Session = Depends(get_db), user: User = Depends(require_admin)):
    """Administrators: the tower reference this case uses (04 section 6.4). The case's phones are read again."""
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        phone_setup.set_case_tower_reference(db, case_id=body.case_id, dataset_id=body.value, reason=body.reason,
                                             actor=_actor(user))
    except corrections.CorrectionError as exc:
        _correction_error(db, exc)
    db.commit()
    return get_settings(case_id=body.case_id, db=db, user=user)


@router.put("/settings/my-blur")
def put_own_blur(body: OwnBlur, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """One person's own choice (07 section 4.11: each person can turn blur off): anyone who can view the case."""
    authorize_case(db, body.case_id, user, ("case", "view"))
    from sqlalchemy import text as sql
    db.connection().execute(sql(
        "INSERT INTO phone_person_settings (case_id, user_id, media_blur, updated_at) VALUES (:c, :u, :b, now()) "
        "ON CONFLICT (case_id, user_id) DO UPDATE SET media_blur = EXCLUDED.media_blur, updated_at = now()"),
        {"c": body.case_id, "u": user.id, "b": body.blur})
    db.commit()
    return get_settings(case_id=body.case_id, db=db, user=user)


class OwnZone(BaseModel):
    """A person's own view zone in this case ("just for me"); null follows the case's zone again."""
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    time_zone: Optional[str] = Field(default=None, min_length=1, max_length=64)


@router.put("/settings/my-zone")
def put_own_zone(body: OwnZone, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """One person's own zone for reading this case's times: anyone who can view the case, viewers included. It
    changes only what this person sees; the case's zone, and every export, stay as the case set them."""
    authorize_case(db, body.case_id, user, ("case", "view"))
    if body.time_zone is not None and not time_display.valid_zone(body.time_zone):
        raise HTTPException(status_code=422, detail="Not a time zone name Loupe knows (for example America/New_York).")
    from sqlalchemy import text as sql
    db.connection().execute(sql(
        "INSERT INTO phone_person_settings (case_id, user_id, view_zone, updated_at) VALUES (:c, :u, :z, now()) "
        "ON CONFLICT (case_id, user_id) DO UPDATE SET view_zone = EXCLUDED.view_zone, updated_at = now()"),
        {"c": body.case_id, "u": user.id, "z": body.time_zone})
    db.commit()
    view_zone.remember(body.case_id, body.time_zone)
    return get_settings(case_id=body.case_id, db=db, user=user)


STREAM_DENSITIES = ("comfortable", "compact")


class ReaderSettings(BaseModel):
    """A person's own way of reading the stream (07 section 4.4). It follows them across cases and browsers."""
    model_config = ConfigDict(extra="forbid")
    stream_density: Literal["comfortable", "compact"]


@router.get("/reader-settings")
def get_reader_settings(db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Comfortable until the person chooses otherwise (07 section 4.4)."""
    from sqlalchemy import text as sql
    saved = db.connection().execute(sql("SELECT stream_density FROM phone_reader_settings WHERE user_id = :u"),
                                    {"u": user.id}).scalar()
    return {"stream_density": saved or STREAM_DENSITIES[0]}


@router.put("/reader-settings")
def put_reader_settings(body: ReaderSettings, db: Session = Depends(get_db),
                        user: User = Depends(get_current_db_user)):
    """The person's own setting, in no case, so a view-only member can keep theirs."""
    from sqlalchemy import text as sql
    db.connection().execute(sql(
        "INSERT INTO phone_reader_settings (user_id, stream_density, updated_at) VALUES (:u, :d, now()) "
        "ON CONFLICT (user_id) DO UPDATE SET stream_density = EXCLUDED.stream_density, updated_at = now()"),
        {"u": user.id, "d": body.stream_density})
    db.commit()
    return {"stream_density": body.stream_density}


@router.get("/significant")
def phone_significant(case_id: UUID = Query(...), db: Session = Depends(get_db),
                      user: User = Depends(get_current_db_user)):
    """The Significant sentence's counts (07 XF-11), from the set the ``significant_only`` filter narrows by."""
    from services.phone import significant
    authorize_case(db, case_id, user, ("case", "view"))
    return significant.summary(db.connection(), case_id)


@router.post("/streams/index")
def stream_index(body: dict, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """03 section 4.5: exact total, per-day counts in the display zone, the no-time count and a snapshot."""
    f = _filter(body, db, user)
    try:
        out = streams.index_comm_events(db.connection(), f)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - 3.8 error wording with a reference
        raise _failure(LIST_FAILED, exc)
    if (f.text.query or "").strip():  # searches run, for the review coverage summary (07 J-13 step 6)
        from services.phone import review_share
        # the thread list records a Conversations search; here only a search inside open threads (find in
        # thread) and other screens' streams, so one search is not counted twice
        review_share.record_search(db, f.case_id, user, f.text.query, exact=f.text.exact_characters,
                                   surface="thread" if f.threads else "stream",
                                   hits=(out.get("counts") or {}).get("events"))
    return out


@router.post("/streams/apps")
def stream_apps(body: dict, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The apps in scope with their counts (03 section 6.4), for the Conversations filter."""
    f = _filter(body, db, user)
    try:
        return streams.app_counts(db.connection(), f)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - 3.8 error wording with a reference
        raise _failure(LIST_FAILED, exc)


class WindowBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: dict
    snapshot: str = Field(min_length=1, max_length=64)
    day: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=200, ge=1, le=streams.WINDOW_MAX)
    until_day: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


@router.post("/streams/window")
def stream_window(body: WindowBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Rows of one day (or the no-time group, ``day`` null) by offset; 409 ``stale_snapshot`` when the data moved."""
    f = _filter(body.filter, db, user)
    try:
        return streams.window_comm_events(db.connection(), f, snapshot_token=body.snapshot, day=body.day,
                                          offset=body.offset, limit=body.limit, until_day=body.until_day)
    except streams.StaleSnapshot:
        raise HTTPException(status_code=409, detail="stale_snapshot")
    except Exception as exc:  # noqa: BLE001
        raise _failure("These messages could not be loaded.", exc)


class LocateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: dict
    snapshot: str = Field(min_length=1, max_length=64)
    event_uid: UUID


@router.post("/streams/locate")
def stream_locate(body: LocateBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    f = _filter(body.filter, db, user)
    try:
        return streams.locate_comm_event(db.connection(), f, snapshot_token=body.snapshot,
                                         event_uid=str(body.event_uid))
    except streams.StaleSnapshot:
        raise HTTPException(status_code=409, detail="stale_snapshot")
    except streams.NotInCase:
        raise HTTPException(status_code=404, detail="This message is not in the current list.")


class FindBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: dict
    snapshot: str = Field(min_length=1, max_length=64)
    query: str = Field(min_length=1, max_length=2000)
    exact: bool = False


@router.post("/streams/find")
def stream_find(body: FindBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Find in these results (03 section 3.1 rule 4, 07 section 4.8): every match in the whole result, in list order,
    with the true total ("Match 3 of 214"). Too many matches is refused with the count, never cut."""
    f = _filter(body.filter, db, user)
    if not body.query.strip():
        raise HTTPException(status_code=422, detail="Type something to find.")
    try:
        return streams.find_in_results(db.connection(), f, snapshot_token=body.snapshot, query=body.query,
                                       exact=body.exact)
    except streams.StaleSnapshot:
        raise HTTPException(status_code=409, detail="stale_snapshot")
    except streams.FindTooLarge as exc:
        raise HTTPException(status_code=422, detail=str(exc))


# The browser stops waiting for a request after 300 s (frontend api-client), so no lens read may run longer: the
# database does not notice that the caller has gone. Measured on live, 4 Dec: one lens list query ran 8 h 51 min
# after its request ended and held the oldest transaction, so releases skipped CREATE INDEX CONCURRENTLY; the slowest
# lens request that finished in the 14 days before took 27.9 s.
LENS_READ_TIMEOUT_MS = 300_000


def _lens_filter(body: dict, db, user):
    """The Timeline phone lens filter of a request, after the case check; every statement of the request's
    transaction is then stopped after LENS_READ_TIMEOUT_MS."""
    from sqlalchemy import text as _text
    from services.phone.timeline_lens import TimelineLensFilter
    try:
        f = TimelineLensFilter.model_validate(body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=[{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()])
    authorize_case(db, UUID(f.case_id), user, ("case", "view"))
    db.execute(_text("SET LOCAL statement_timeout = %d" % int(LENS_READ_TIMEOUT_MS)))
    return f


@router.post("/timeline/index")
def timeline_lens_index(body: dict, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """03 section 9.3: the phone lens's exact total, per-day counts by lane, the no-time count, the lanes and the
    hidden device and sensor count (T-7)."""
    from services.phone import timeline_lens
    f = _lens_filter(body, db, user)
    try:
        return timeline_lens.index(db.connection(), f)
    except Exception as exc:  # noqa: BLE001
        raise _failure("The phone entries could not be loaded.", exc)


class LensWindowBody(WindowBody):
    # the last day of a run of whole days asked for at once (``day`` the first); the list splits it by the index's counts
    until_day: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


@router.post("/timeline/window")
def timeline_lens_window(body: LensWindowBody, db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    from services.phone import timeline_lens
    f = _lens_filter(body.filter, db, user)
    try:
        return timeline_lens.window(db.connection(), f, snapshot_token=body.snapshot, day=body.day,
                                    offset=body.offset, limit=body.limit, until_day=body.until_day)
    except streams.StaleSnapshot:
        raise HTTPException(status_code=409, detail="stale_snapshot")
    except Exception as exc:  # noqa: BLE001
        raise _failure("The phone entries could not be loaded.", exc)


class LensLocateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: dict
    snapshot: str = Field(min_length=1, max_length=64)
    record_uid: UUID


class LensMoneyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: dict
    start: datetime
    end: datetime
    bucket: Literal["hour", "day", "week"] = "day"
    items: bool = False


@router.post("/timeline/money")
def timeline_money(body: LensMoneyBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Phone money readings for the Timeline's money lane (05 4.4): counts of p4 readings per bucket, or one mark's
    readings. Asked for apart, so they are in no total of the lens."""
    from services.phone import timeline_money as TM
    f = _lens_filter(body.filter, db, user)
    if body.end <= body.start:
        raise HTTPException(status_code=422, detail="The end of the span must be after its start.")
    conn = db.connection()
    if body.items:
        return TM.items(conn, f, start=body.start, end=body.end)
    return TM.lane(conn, f, start=body.start, end=body.end, bucket=body.bucket)


@router.post("/timeline/locate")
def timeline_lens_locate(body: LensLocateBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Show on Timeline (03 section 3.6): the day and offset of a record's entry in the lens."""
    from services.phone import timeline_lens
    f = _lens_filter(body.filter, db, user)
    try:
        return timeline_lens.locate_record(db.connection(), f, snapshot_token=body.snapshot,
                                           record_uid=str(body.record_uid))
    except streams.StaleSnapshot:
        raise HTTPException(status_code=409, detail="stale_snapshot")
    except streams.NotInCase:
        raise HTTPException(status_code=404, detail="This record has no entry in the phone lens with the kinds shown.")


class LensBucketsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: dict
    snapshot: str = Field(min_length=1, max_length=64)
    start: datetime
    end: datetime
    bucket: Literal["hour", "day", "week"] = "day"


@router.post("/timeline/buckets")
def timeline_lens_buckets(body: LensBucketsBody, db: Session = Depends(get_db),
                          user: User = Depends(get_current_db_user)):
    """03 section 9.6: counts per lane per hour or day for the Lanes view; a phone's periods with no data are marked
    (T-6)."""
    from services.phone import timeline_lens
    f = _lens_filter(body.filter, db, user)
    if body.start.tzinfo is None or body.end.tzinfo is None:
        raise HTTPException(status_code=422, detail="The span needs times with a zone.")
    try:
        return timeline_lens.buckets(db.connection(), f, snapshot_token=body.snapshot, start=body.start,
                                     end=body.end, bucket=body.bucket)
    except streams.StaleSnapshot:
        raise HTTPException(status_code=409, detail="stale_snapshot")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:  # noqa: BLE001
        raise _failure("The lanes could not be loaded.", exc)


@router.post("/home/facets")
def phone_home_facets(body: dict, part: Optional[str] = Query(None, pattern="^(kinds|people|states|phones|apps)$"),
                      db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The Phones page's What, Who and State counts (screen 1), each exact and equal to the list it opens; ``part``
    asks for one group, so the page shows each as it arrives."""
    from services.phone import phone_home
    f = _lens_filter(body, db, user)
    try:
        return phone_home.facets(db.connection(), f, part)
    except Exception as exc:  # noqa: BLE001
        raise _failure("The counts beside the filters could not be loaded.", exc)


@router.post("/conversations/threads")
def conversation_threads(body: dict, sort: str = Query("recent", pattern="^(recent|first|volume|unreviewed|name)$"),
                         db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Every thread with events under the filter, in one response (6.3, C-5), with its review mark."""
    f = _filter(body, db, user)
    try:
        out = streams.thread_list(db.connection(), f, sort=sort)
    except Exception as exc:  # noqa: BLE001
        raise _failure("The conversation list could not be loaded.", exc)
    if (f.text.query or "").strip():  # a Conversations search starts here (07 J-13 step 6, searches run)
        from services.phone import review_share
        review_share.record_search(db, f.case_id, user, f.text.query, exact=f.text.exact_characters,
                                   surface="conversations", hits=sum(int(t.get("event_count") or 0)
                                                                     for t in out.get("items") or []))
    return out


@router.post("/conversations/participants")
def conversation_participants(body: dict, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """People mode (6.3): every participant under the filter with counts, phones and apps, in one response."""
    f = _filter(body, db, user)
    try:
        return streams.participant_list(db.connection(), f)
    except Exception as exc:  # noqa: BLE001
        raise _failure("The list of people could not be loaded.", exc)


@router.get("/people/linked")
def person_linked_identities(case_id: UUID = Query(...), key: str = Query(..., min_length=1, max_length=512),
                             db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The other numbers and accounts linked to the same person as ``key`` (07 J-3 step 3), for the switch that
    takes them in. A key with no person has none."""
    authorize_case(db, case_id, user, ("case", "view"))
    keys = streams._person_keys(db.connection(), str(case_id), [key])[key]
    others = [k for k in keys if k != key]
    numbers = sum(1 for k in others if k.startswith("phone:"))
    return {"case_id": str(case_id), "identity_key": key, "others": others, "numbers": numbers,
            "accounts": len(others) - numbers}


@router.get("/people/{dossier_id}/phones")
def person_on_the_phones(dossier_id: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    """A dossier's "On the phones" panel (03 10.2, 07 XF-5): every count equals the Conversations total it opens."""
    from services.phone import people
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return people.dossier_phones(db.connection(), case_id, dossier_id)
    except people.NotInCase as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/scope-presets")
def scope_presets(case_id: UUID = Query(...), db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Who a scope can start from (07 4.5): each linked person's own phones and the phones they appear on."""
    from services.phone import people
    authorize_case(db, case_id, user, ("case", "view"))
    return people.scope_presets(db.connection(), case_id)


@router.get("/scope-identities")
def scope_identities(case_id: UUID = Query(...), phones: str = Query("", max_length=4000), db: Session = Depends(get_db),
                     user: User = Depends(get_current_db_user)):
    """How many identities a scope's phones hold, stated beside what the Graph draws of them (07 4.5)."""
    from services.phone import people
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        ids = [str(UUID(p)) for p in phones.split(",") if p]
    except ValueError:
        raise HTTPException(status_code=422, detail="phones holds something that is not a phone id")
    return {"case_id": str(case_id), "total": people.scope_identities(db.connection(), case_id, ids)}


class SelectionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: dict
    words: str = Field(min_length=1, max_length=2000)


class EntryExportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    entry_id: UUID


class SourceExportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    source: Literal["analysis_result", "statement_check", "incident_window", "collection", "dossier"]
    ref: dict = Field(default_factory=dict)


@router.post("/exports/source")
def prepare_source_export(body: SourceExportBody, db: Session = Depends(get_db),
                          user: User = Depends(get_current_db_user)):
    """The records behind an analysis result, a statement check or an incident window, or collected in a collection
    (``ref.selection_id``) or a dossier (``ref.dossier_id``), frozen as one selection for the export dialog (07 J-14b,
    6.4 item 14): the filter, the count frozen (the export's total), and what is not in the export."""
    from services.phone import source_export
    authorize_case(db, body.case_id, user, ("case", "view"))
    try:
        return source_export.freeze_source(db, body.case_id, body.source, body.ref, user)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except source_export.SourceExportError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/exports/entry")
def prepare_entry_export(body: EntryExportBody, db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    """A finding, theory or note's phone records frozen as one selection for the export dialog (07 XF-7, CO-12): the
    filter to draw, the collected count (the export's total) and what of the entry is not in the export. Needs view
    access, as an export does."""
    from services.phone import entry_export
    authorize_case(db, body.case_id, user, ("case", "view"))
    try:
        return entry_export.freeze_entry(db, body.case_id, body.entry_id, user)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except entry_export.EntryExportError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/selections")
def freeze_selection(body: SelectionBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Freeze every record the filter matches now as one ``phone_selection`` (07 section 6.1), for Add to… on a whole
    result. Needs edit access, because it is made to be added somewhere."""
    from services.phone import selections
    f = _filter(body.filter, db, user, ("case", "edit"))
    try:
        return selections.freeze(db, f, user, body.words)
    except selections.SelectionError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/selections/{selection_id}")
def get_selection(selection_id: str, case_id: UUID = Query(...), db: Session = Depends(get_db),
                  user: User = Depends(get_current_db_user)):
    """A saved selection's sentence and counts, for the screen a saved link opens (07 6.1)."""
    authorize_case(db, case_id, user, ("case", "view"))
    from services.phone import selections
    try:
        out = selections.describe(db, case_id, selection_id)
    except (ValueError, TypeError):
        out = None
    if out is None:
        raise HTTPException(status_code=404, detail="This selection is not in this case.")
    return out


class SaveViewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: dict
    location: str = Field(min_length=1, max_length=4000)
    words: str = Field("", max_length=1000)
    title: Optional[str] = Field(None, max_length=300)


@router.post("/views")
def save_view(body: SaveViewBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Save this view (07 section 6): the filter as a ``phone_view`` held by a new Workspace note. Needs edit access."""
    from services.phone import views
    f = _filter(body.filter, db, user, ("case", "edit"))
    try:
        return views.save(db, f, user, location=body.location, words=body.words, title=body.title)
    except views.ViewError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/views/{view_id}")
def get_view(view_id: str, case_id: UUID = Query(...), db: Session = Depends(get_db),
             user: User = Depends(get_current_db_user)):
    """A saved view re-run live: the count when saved and now, and the screen it opens (07 section 6)."""
    authorize_case(db, case_id, user, ("case", "view"))
    from services.phone import views
    out = views.describe(db, case_id, view_id)
    if out is None:
        raise HTTPException(status_code=404, detail="This saved view is not in this case.")
    return out


class ReviewMarkBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    thread_key: str = Field(min_length=1, max_length=512)
    scope: dict = Field(default_factory=dict)
    position: Optional[dict] = None


@router.post("/conversations/review")
def mark_thread_reviewed(body: ReviewMarkBody, db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    """Mark a thread reviewed (07 section 6.1, J-13). Needs edit access to the case."""
    from services.phone import review_marks
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        return {"thread_key": body.thread_key,
                "review": review_marks.mark(db, body.case_id, body.thread_key, user, scope=body.scope,
                                            position=body.position)}
    except review_marks.ReviewMarkError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/conversations/review/undo")
def undo_thread_review(body: ReviewMarkBody, db: Session = Depends(get_db),
                       user: User = Depends(get_current_db_user)):
    """Undo the latest review mark on a thread; an earlier mark, if any, is current again."""
    from services.phone import review_marks
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        prev = review_marks.undo(db, body.case_id, body.thread_key, user)
    except review_marks.ReviewMarkError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    return {"thread_key": body.thread_key, "restored": bool(prev)}


class SplitBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filter: dict
    by: str = Field(pattern="^(thread|person)$")
    reviewers: List[UUID] = Field(min_length=1, max_length=50)
    only_not_reviewed: bool = True
    expect_threads: Optional[int] = Field(default=None, ge=0)
    scope_words: Optional[str] = Field(default=None, max_length=1000)


@router.post("/conversations/review/split/preview")
def preview_review_split(body: SplitBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The counts "Split for review" makes, before anything is made (07 J-13 step 1)."""
    from services.phone import review_share
    f = _filter(body.filter, db, user, ("case", "edit"))
    try:
        plan = review_share.plan_split(db.connection(), f, by=body.by, reviewers=[str(r) for r in body.reviewers],
                                       only_not_reviewed=body.only_not_reviewed)
    except review_share.ReviewShareError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    plan.pop("_threads", None)
    for p in plan["parts"]:
        p.pop("thread_keys", None)
    return plan


@router.post("/conversations/review/split")
def make_review_split(body: SplitBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Make one Workspace task per reviewer, each linking its threads; 409 when the threads changed since the
    counts were shown (nothing is made)."""
    from services.phone import review_share
    f = _filter(body.filter, db, user, ("case", "edit"))
    if body.expect_threads is None:
        raise HTTPException(status_code=422, detail="Show the counts first: the split needs the thread count seen.")
    try:
        return review_share.create_split(db, f, by=body.by, reviewers=[str(r) for r in body.reviewers], user=user,
                                         expect_threads=body.expect_threads, only_not_reviewed=body.only_not_reviewed,
                                         scope_words=body.scope_words)
    except review_share.SplitChanged as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc))
    except review_share.ReviewShareError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


class SecondPassBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    reviewer: UUID
    percent: int = Field(default=10, ge=1, le=100)
    seed: Optional[int] = Field(default=None, ge=0, le=2**31 - 1)


@router.post("/conversations/review/second-pass")
def start_second_pass(body: SecondPassBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Draw a second-pass sample of reviewed threads for a different person (07 J-13 step 5); the seed is kept."""
    from services.phone import review_share
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        return review_share.start_second_pass(db, body.case_id, reviewer_id=str(body.reviewer), user=user,
                                              percent=body.percent, seed=body.seed)
    except review_share.ReviewShareError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


class SecondPassResultBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    task_id: UUID
    thread_key: str = Field(min_length=1, max_length=512)
    agrees: bool
    note: Optional[str] = Field(default=None, max_length=4000)


@router.post("/conversations/review/second-pass/result")
def record_second_pass(body: SecondPassResultBody, db: Session = Depends(get_db),
                       user: User = Depends(get_current_db_user)):
    """The second reviewer's result, recorded beside the first mark; the first mark is never changed."""
    from services.phone import review_share
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        return review_share.record_second_pass(db, body.case_id, task_id=body.task_id, thread_key=body.thread_key,
                                               user=user, agrees=body.agrees, note=body.note)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except review_share.ReviewShareError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


class ReviewPositionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_uid: str = Field(min_length=1, max_length=128)
    instant: Optional[str] = Field(default=None, max_length=64)


class SavePositionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    thread_key: str = Field(min_length=1, max_length=512)
    position: ReviewPositionBody


@router.post("/conversations/review/position")
def save_review_position(body: SavePositionBody, db: Session = Depends(get_db),
                         user: User = Depends(get_current_db_user)):
    """The reading position of an assigned review, kept on the review task's link (07 J-15 step 2). Only the
    assigned person's own reading moves it; ``saved`` is 0 for anyone else."""
    from services.phone import review_resume
    authorize_case(db, body.case_id, user, ("case", "view"))
    return review_resume.save_position(db, body.case_id, body.thread_key, user, body.position.model_dump())


class ContinueThread(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread: str = Field(min_length=1, max_length=512)
    record: Optional[str] = Field(default=None, max_length=128)


class ContinueBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    threads: list[ContinueThread] = Field(default_factory=list, max_length=50)


@router.post("/conversations/review/continue")
def continue_reading(body: ContinueBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Continue reading (07 J-15 step 1): this person's assigned reviews with their positions, and the casual threads
    their browser names (record ids only) that are not finished."""
    from services.phone import review_resume
    authorize_case(db, body.case_id, user, ("case", "view"))
    return review_resume.continue_work(db.connection(), body.case_id, user, [t.model_dump() for t in body.threads])


class HandOverBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    to_user: UUID
    note: Optional[str] = Field(default=None, max_length=4000)


@router.post("/conversations/review/tasks/{task_id}/hand-over")
def hand_over_review(task_id: UUID, body: HandOverBody, db: Session = Depends(get_db),
                     user: User = Depends(get_current_db_user)):
    """Reassign a review task and attach a Workspace note listing positions and open items (07 J-15 step 4)."""
    from services.phone import review_resume, review_share
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        return review_resume.hand_over(db, body.case_id, task_id, to_user=str(body.to_user), user=user, note=body.note)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except review_share.ReviewShareError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/conversations/review/thread")
def thread_review_state(case_id: UUID = Query(...), thread_key: str = Query(..., min_length=1, max_length=512),
                        db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The open thread's review task and second-pass samples, for its header."""
    from services.phone import review_share
    authorize_case(db, case_id, user, ("case", "view"))
    return review_share.thread_review_state(db.connection(), case_id, thread_key, user.id)


class PresenceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    thread_key: str = Field(min_length=1, max_length=512)
    leaving: bool = False


@router.post("/conversations/presence")
def thread_presence(body: PresenceBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """"[name] is also reviewing this thread." One beat per open thread every 45 s; a person is gone after 100 s."""
    from services.phone import review_share
    authorize_case(db, body.case_id, user, ("case", "view"))
    return review_share.heartbeat(db, body.case_id, body.thread_key, user, leaving=body.leaving)


@router.get("/conversations/review/coverage")
def review_coverage(case_id: UUID = Query(...), phones: Optional[str] = None, db: Session = Depends(get_db),
                    user: User = Depends(get_current_db_user)):
    """The review coverage summary (07 J-13 step 6), whole: counts equal to the marks, who reviewed what, every
    thread not yet reviewed, the splits, the second-pass results, the searches run and the terms used."""
    from services.phone import review_share
    authorize_case(db, case_id, user, ("case", "view"))
    out = review_share.coverage(db.connection(), case_id, phones=[p for p in (phones or "").split(",") if p] or None)
    out["cover"] = review_share.cover_lines(out)
    return out


class CopyDecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    reason: str = Field(min_length=1, max_length=4000)
    restore: bool = False


@router.post("/records/{record_uid}/not-a-copy")
def record_not_a_copy(record_uid: UUID, body: CopyDecisionBody, db: Session = Depends(get_db),
                      user: User = Depends(get_current_db_user)):
    """A person's Not a copy decision (03 section 3.4, C-13); ``restore`` puts the record back in its group."""
    from services.phone import copies
    authorize_case(db, body.case_id, user, ("case", "edit"))
    try:
        return copies.mark_not_a_copy(db, case_id=body.case_id, record_uid=record_uid, reason=body.reason,
                                      actor=_actor(user), restore=body.restore)
    except copies.CopyDecisionError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/record-lists/{model_type}")
def record_list(model_type: str, case_id: UUID = Query(...), phones: List[UUID] = Query(default=[]),
                placement: Literal["all", "top", "nested"] = Query("all"),
                deleted: Literal["any", "only", "hide"] = Query("any"), copies: Literal["any", "only", "hide"] = Query("any"),
                day_from: Optional[date] = Query(None, alias="from"), day_to: Optional[date] = Query(None, alias="to"),
                sort: Literal["time", "report", "title", "deleted"] = Query("time"),
                direction: Literal["asc", "desc"] = Query("asc"), cursor: Optional[str] = Query(None, max_length=512),
                limit: int = Query(200, ge=1, le=500), zone: Optional[str] = Query(None, max_length=64),
                q: Optional[str] = Query(None, max_length=200),  # type_lists.MAX_QUERY
                db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """One window of the list for a record type (03 section 7.5): the exact total for the filters, keyset paging, and
    the columns the type's mapping or field names give. No phone chosen means every active phone of the case. ``q``
    keeps the records holding those words or that number in any text of theirs (``type_lists.matching``)."""
    from services.phone import type_lists
    authorize_case(db, case_id, user, ("case", "view"))
    if day_from and day_to and day_from > day_to:
        raise HTTPException(status_code=422, detail="The start date is after the end date.")
    conn = db.connection()
    z = zone if zone and time_display.valid_zone(zone) else streams.case_zone(conn, case_id)["name"]
    try:
        return type_lists.page(conn, case_id, model_type, extraction_ids=phones, placement=placement, deleted=deleted,
                               copies=copies, day_from=day_from, day_to=day_to, sort=sort, direction=direction,
                               cursor=cursor, limit=limit, zone=z, q=q)
    except type_lists.NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (type_lists.BadCursor, type_lists.NotSearchable) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except type_lists.StaleWindow:
        raise HTTPException(status_code=409, detail={"code": "stale_snapshot", "text": (
            "This list changed because the phone was read again. It starts again from the top.")})


@router.get("/activity")
def phone_activity_counts(case_id: UUID = Query(...), phone: UUID = Query(...), db: Session = Depends(get_db),
                          user: User = Depends(get_current_db_user)):
    """How many records a phone's App use, Navigation, Accounts and Saved passwords lists hold (cf-phoneapps F)."""
    from services.phone import app_activity
    authorize_case(db, case_id, user, ("case", "view"))
    try:
        return app_activity.counts(db.connection(), case_id, phone)
    except app_activity.NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/activity/{name}")
def phone_activity(name: Literal["app_use", "navigation", "accounts", "passwords"], case_id: UUID = Query(...),
                   phone: UUID = Query(...), start: Optional[str] = Query(None, alias="from", max_length=40),
                   end: Optional[str] = Query(None, alias="to", max_length=40), screen: bool = Query(True),
                   q: Optional[str] = Query(None, max_length=200), cursor: Optional[str] = Query(None, max_length=512),
                   limit: int = Query(200, ge=1, le=500), zone: Optional[str] = Query(None, max_length=64),
                   db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """One window of a phone's App use or Navigation (time order, ``from``/``to`` in the screen's zone), or of its
    Accounts and user names or Saved passwords (by app; ``q`` searches them). Saved secrets come masked; Show goes
    through ``/records/{uid}/reveal``, which records who showed which (cf-phoneapps B to E)."""
    from services.phone import app_activity
    authorize_case(db, case_id, user, ("case", "view"))
    conn = db.connection()
    z = zone if zone and time_display.valid_zone(zone) else streams.case_zone(conn, case_id)["name"]
    try:
        if name in ("app_use", "navigation"):
            return app_activity.timed(conn, case_id, phone, name, start=start, end=end, screen=screen, cursor=cursor,
                                      limit=limit, zone=z)
        fn = app_activity.accounts if name == "accounts" else app_activity.passwords
        return fn(conn, case_id, phone, q=q, cursor=cursor, limit=limit, zone=z)
    except app_activity.NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except app_activity.BadRequest as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except app_activity.StaleWindow as exc:
        raise HTTPException(status_code=409, detail={"code": "stale_snapshot", "text": str(exc)})


@router.get("/records/{record_uid}")
def record_detail(record_uid: UUID, case_id: UUID = Query(...), zone: Optional[str] = Query(None, max_length=64),
                  db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The record panel (3.6). A record of another case is 404, never 403 (3.11)."""
    authorize_case(db, case_id, user, ("case", "view"))
    z = zone if zone and time_display.valid_zone(zone) else streams.case_zone(db.connection(), case_id)["name"]
    try:
        out = phone_records.record_detail(db.connection(), case_id, record_uid, zone=z)
    except phone_records.NotFound:
        raise HTTPException(status_code=404, detail="This record is not in this case.")
    out["as_text"] = phone_records.record_text(out)
    return out


@router.get("/records/{record_uid}/source-database")
async def record_source_database(record_uid: UUID, case_id: UUID = Query(...), source: int = Query(0, ge=0),
                                 browse: Optional[str] = Query(None, max_length=256), page: int = Query(1, ge=1),
                                 db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """05 section 17.2: the app database the report names as this record's source, opened read-only from a copy.
    ``source`` is the index into the record panel's ``sources``. Only a file tagged Database, present and verified
    is opened; anything else is answered with the reason, never opened."""
    from starlette.concurrency import run_in_threadpool

    from services import evidence_engine_client as engine
    from services.phone import source_db

    def resolve():
        authorize_case(db, case_id, user, ("case", "view"))
        loc = phone_records._locate(db.connection(), case_id, record_uid)
        if loc is None:
            return None, None
        return loc, source_db.record_sources(db.connection(), loc.extraction_id, loc.document_index, loc.ordinal)

    loc, sources = await run_in_threadpool(resolve)
    if loc is None:
        raise HTTPException(status_code=404, detail="This record is not in this case.")
    if source >= len(sources):
        raise HTTPException(status_code=404, detail="This record has no such source.")
    s = sources[source]
    base = {"record_uid": str(record_uid), "source": s,
            "read_by": "Read from the app database file by Loupe's read-only viewer; not the report's record."}
    if not s["file"] or not s["file"]["is_database"] or s["state"] != "verified":
        return dict(base, refused=s["state_words"] if s["file"] else source_db.STATE_WORDS["unresolved"],
                    view=None)
    f = s["file"]
    out = await engine.source_database(str(case_id), str(loc.extraction_id), f["document_index"], f["ordinal"],
                                       {"table": s["table_name"], "offset": s["offset"], "browse": browse,
                                        "page": page})
    if "refused" in out:
        return dict(base, refused=out["refused"], view=None)
    if not s["table_name"]:
        out["named_row"] = {"found": False, "reason": source_db.NO_ROW_NAMED}
    return dict(base, refused=None, view=out)


class ReparseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    extraction_id: UUID


def _os_family(os_text) -> Optional[str]:
    t = (os_text or "").casefold()
    if "android" in t:
        return "Android"
    if t.startswith("ios") or " ios" in t or "iphone" in t:
        return "iOS"
    return None


@router.get("/reparse/runs")
def reparse_runs(case_id: UUID = Query(...), db: Session = Depends(get_db),
                 user: User = Depends(get_current_db_user)):
    """05 section 17.3: each active phone with its operating system and its re-parse runs, newest first."""
    from sqlalchemy import text
    authorize_case(db, case_id, user, ("case", "view"))
    conn = db.connection()
    labels = readings.phone_labels(conn, case_id)
    phones = []
    for (ext,) in conn.execute(text("SELECT id::text FROM phone_extractions WHERE case_id = :c AND standing = 'active' "
                                    "ORDER BY created_at"), {"c": str(case_id)}):
        os_text = phone_records._device(conn, ext).get("os")
        runs = [dict(r._mapping) for r in conn.execute(text(
            "SELECT id::text, tool, tool_version, tool_commit, tool_licence, status, tree, exit_code, stopped, seconds, "
            "peak_rss_mb, artefact_counts, error, requested_by, created_at, started_at, finished_at FROM "
            "phone_reparse_runs WHERE extraction_id = :e ORDER BY created_at DESC LIMIT 20"), {"e": ext})]
        for r in runs:
            for k in ("created_at", "started_at", "finished_at"):
                r[k] = r[k].isoformat() if r[k] else None
        phones.append({"extraction_id": ext, "label": labels.get(ext, "A phone"), "os": os_text,
                       "os_family": _os_family(os_text), "runs": runs})
    return {"phones": phones, "total": len(phones)}


@router.post("/reparse", status_code=202)
async def request_reparse(body: ReparseBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """Queue an independent re-parse of one phone (05 section 17.3). The tool's rows are stored apart from the
    report's records and are compared by the analysis "Read again by an independent tool"."""
    from starlette.concurrency import run_in_threadpool

    from services import evidence_engine_client as engine

    from sqlalchemy import text

    def resolve():
        authorize_case(db, body.case_id, user, ("case", "edit"))
        conn = db.connection()
        ok = conn.execute(text("SELECT 1 FROM phone_extractions WHERE id = :e AND case_id = :c AND standing = 'active'"),
                          {"e": str(body.extraction_id), "c": str(body.case_id)}).first()
        return ok, _os_family(phone_records._device(conn, str(body.extraction_id)).get("os")) if ok else None
    ok, family = await run_in_threadpool(resolve)
    if not ok:
        raise HTTPException(status_code=404, detail="This phone is not in this case.")
    if family is None:
        raise HTTPException(status_code=409, detail="The report does not say which operating system this phone ran, "
                                                    "so no re-parse tool can be chosen.")
    out = await engine.request_reparse(str(body.case_id), str(body.extraction_id), family, _actor(user).email)
    if "refused" in out:
        raise HTTPException(status_code=409, detail=out["refused"])
    return out


class RevealBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: UUID
    field_path: str = Field(min_length=1, max_length=512)
    value_index: int = Field(0, ge=0)


@router.post("/records/{record_uid}/reveal")
def reveal_sensitive(record_uid: UUID, body: RevealBody, db: Session = Depends(get_db),
                     user: User = Depends(get_current_db_user)):
    """Reveal one sensitive value (05 section 3.8); the reveal is logged (actor, time, locator, field) first."""
    from services.phone import sensitive
    authorize_case(db, body.case_id, user, ("case", "view"))
    try:
        out = sensitive.reveal(db, body.case_id, record_uid, body.field_path, body.value_index, _actor(user))
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc))
    except sensitive.RevealError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))
    db.commit()
    return out


@router.get("/identities")
def identity_registry(case_id: UUID = Query(...), q: str = Query("", max_length=200), limit: int = Query(50, ge=1, le=200),
                      cursor: int = Query(0, ge=0), phone: Optional[UUID] = Query(None), linked: Optional[bool] = Query(None),
                      db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """The Phone identities list and the identity picker (03 10.4, 4.4): search over every identity by value or any
    phone's name, with each phone's names, events per phone and the linked person; ``total`` is exact."""
    from services.phone import people
    authorize_case(db, case_id, user, ("case", "view"))
    return people.registry(db.connection(), case_id, q=q, phone=phone, linked=linked, cursor=cursor, limit=limit)


class ThreadFilesBody(BaseModel):
    filter: StreamFilter
    thread_key: str = Field(..., max_length=512)


@router.post("/threads/files")
def phone_thread_files(body: ThreadFilesBody, db: Session = Depends(get_db), user: User = Depends(get_current_db_user)):
    """A chat's files for the panel beside it (pd-chat C): each file with the message that carried it."""
    from services.phone import thread_files
    authorize_case(db, body.filter.case_id, user, ("case", "view"))
    return thread_files.thread_files(db.connection(), body.filter, body.thread_key)


@router.get("/records/{record_uid}/place")
def phone_record_place(record_uid: UUID, case_id: UUID = Query(...), db: Session = Depends(get_db),
                       user: User = Depends(get_current_db_user)):
    """The thread and message a record sits in, so a link to a message opens it inside its chat (pd-chat E)."""
    from services.phone import thread_files
    authorize_case(db, case_id, user, ("case", "view"))
    got = thread_files.place(db.connection(), case_id, record_uid)
    if got is None:
        raise HTTPException(status_code=404, detail="No conversation holds this record.")
    return got
