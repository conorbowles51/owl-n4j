"""Client report: the case work a person chooses, printed for a client with the source of every item (cf-casereport).

A person picks timeline entries, people and other entities, dossiers, findings, theories, notes and evidence
summaries, orders the sections and the items, and gives the report a title and a client name. The PDF (and a Word
copy) prints a cover, a contents page and the sections in that order. Every item names its source: the file, the page
(or a phone record's time), the production numbers where the case has them, and who wrote any note or finding. Text a
model wrote (an entity's summary, a file's summary, a timeline entry read from a document) is marked as the model's.
Quotes from the evidence print as written. The report adds no words of its own beyond headings and source lines.

The stored report holds only the choice (``postgres.models.client_report``). What each item says is read from the
case when the report is shown or printed (``resolve``), so a correction in the case reaches the report. An item that
can no longer be read stays in the report with a line saying so; nothing is dropped silently.
"""
from __future__ import annotations

import html
import re
import uuid
from datetime import date, datetime, timezone
from typing import Any, Callable

from postgres.models.client_report import ClientReport
from loupe_licence.points import exports as licence_exports

SECTION_KINDS = ["timeline", "entities", "dossiers", "findings", "theories", "notes", "evidence"]
SECTION_TITLES = {
    "timeline": "Timeline entries",
    "entities": "People and other entities",
    "dossiers": "Dossiers",
    "findings": "Findings",
    "theories": "Theories",
    "notes": "Notes",
    "evidence": "Evidence summaries",
}
ITEM_TYPES = ("timeline_event", "graph_entity", "dossier", "entry", "evidence")
_TYPE_SECTION = {"timeline_event": "timeline", "graph_entity": "entities", "dossier": "dossiers", "evidence": "evidence"}
_ENTRY_SECTION = {"finding": "findings", "theory": "theories", "note": "notes"}
MAX_ITEMS = 500
DEFAULT_TITLE = "Client report"
MODEL_WORDS = "Written by Loupe's model, not confirmed by a person"
NOT_READ = "This item could not be read from the case when the report was made."


class ClientReportError(ValueError):
    """The request cannot be done as asked; nothing was changed."""


class ClientReportNotFound(ClientReportError):
    pass


class ClientReportConflict(ClientReportError):
    pass


# --- the stored choice -------------------------------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _who(user: Any) -> str:
    return str(getattr(user, "name", None) or getattr(user, "email", None) or "a person")


def _clean(value: Any, limit: int = 300) -> str:
    return " ".join(str(value or "").split())[:limit]


def _empty_sections() -> list[dict[str, Any]]:
    return [{"kind": kind, "items": []} for kind in SECTION_KINDS]


def _normalise_sections(raw: Any) -> list[dict[str, Any]]:
    """Every kind once, in the stored order, then any kind missing from it in the default order."""
    out, seen = [], set()
    for section in raw or []:
        kind = (section or {}).get("kind")
        if kind in SECTION_KINDS and kind not in seen:
            seen.add(kind)
            out.append({"kind": kind, "items": [dict(i) for i in section.get("items") or []]})
    out += [{"kind": kind, "items": []} for kind in SECTION_KINDS if kind not in seen]
    return out


def report_view(report: ClientReport) -> dict[str, Any]:
    sections = _normalise_sections(report.sections)
    return {
        "id": str(report.id), "case_id": str(report.case_id), "title": report.title,
        "client_name": report.client_name or "", "privilege_marking": report.privilege_marking,
        "sections": sections, "item_count": sum(len(s["items"]) for s in sections), "version": report.version,
        "created_by": report.created_by_name, "updated_by": report.updated_by_name,
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "updated_at": report.updated_at.isoformat() if report.updated_at else None,
    }


def _load(db, case_id, report_id, *, lock: bool = False) -> ClientReport:
    query = db.query(ClientReport).filter(ClientReport.case_id == case_id, ClientReport.id == report_id,
                                          ClientReport.deleted_at.is_(None))
    if lock:
        query = query.with_for_update()
    report = query.first()
    if report is None:
        raise ClientReportNotFound("This client report is not in this case.")
    return report


def list_reports(db, case_id) -> list[dict[str, Any]]:
    rows = db.query(ClientReport).filter(ClientReport.case_id == case_id, ClientReport.deleted_at.is_(None)).order_by(
        ClientReport.updated_at.desc(), ClientReport.id).all()
    return [report_view(row) for row in rows]


def _check_marking(value: str) -> str:
    from services.snapshot_report import PRIVILEGE_LABELS
    if value not in PRIVILEGE_LABELS:
        raise ClientReportError("Choose a marking: none, confidential, or privileged and confidential.")
    return value


def create_report(db, case_id, user, *, title: str | None = None, client_name: str | None = None) -> dict[str, Any]:
    now = _now()
    report = ClientReport(id=uuid.uuid4(), case_id=case_id, title=_clean(title) or DEFAULT_TITLE,
                          client_name=_clean(client_name), privilege_marking="unmarked", sections=_empty_sections(),
                          version=1, created_by_user_id=getattr(user, "id", None), created_by_name=_who(user),
                          updated_by_name=_who(user), created_at=now, updated_at=now)
    db.add(report)
    db.commit()
    return report_view(report)


def get_report(db, case_id, report_id) -> dict[str, Any]:
    return report_view(_load(db, case_id, report_id))


def _save(db, report: ClientReport, user, sections: list[dict[str, Any]]) -> dict[str, Any]:
    report.sections = sections
    report.version = (report.version or 1) + 1
    report.updated_by_name = _who(user)
    report.updated_at = _now()
    db.commit()
    return report_view(report)


def update_report(db, case_id, report_id, user, *, expected_version: int, title: str | None = None,
                  client_name: str | None = None, privilege_marking: str | None = None,
                  sections: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Title, client, marking, the order of sections and of items, and removals. Items are added only through
    ``add_item``, which checks them against the case; here the items must be the report's own."""
    report = _load(db, case_id, report_id, lock=True)
    if report.version != expected_version:
        raise ClientReportConflict("Someone else changed this report. Reload it and make your change again.")
    if title is not None:
        report.title = _clean(title) or DEFAULT_TITLE
    if client_name is not None:
        report.client_name = _clean(client_name)
    if privilege_marking is not None:
        report.privilege_marking = _check_marking(privilege_marking)
    current = _normalise_sections(report.sections)
    if sections is not None:
        held = {(s["kind"], i.get("type"), str(i.get("id"))): i for s in current for i in s["items"]}
        new = []
        for section in _normalise_sections(sections):
            items = []
            for item in section["items"]:
                key = (section["kind"], item.get("type"), str(item.get("id")))
                if key not in held:
                    raise ClientReportError("An item can only be moved or removed here; add items with Add.")
                if held[key] not in items:
                    items.append(held[key])
            new.append({"kind": section["kind"], "items": items})
        current = new
    return _save(db, report, user, current)


def delete_report(db, case_id, report_id, user) -> None:
    report = _load(db, case_id, report_id, lock=True)
    report.deleted_at = _now()
    report.updated_by_name = _who(user)
    db.commit()


def _entry_section(db, case_id, entry_id: str) -> tuple[str, str]:
    from postgres.models.workspace_entry import WorkspaceEntry
    row = db.query(WorkspaceEntry.entry_type, WorkspaceEntry.title, WorkspaceEntry.body).filter(
        WorkspaceEntry.case_id == case_id, WorkspaceEntry.id == _uuid(entry_id),
        WorkspaceEntry.deleted_at.is_(None)).first()
    if row is None:
        raise ClientReportError("That note, finding or theory is not in this case.")
    return _ENTRY_SECTION[row.entry_type], _clean(row.title or row.body, 120) or "Untitled note"


def _item_label(db, case_id, item_type: str, item_id: str) -> tuple[str, str]:
    """The section an item goes in and its name now, checked against the case."""
    if item_type == "entry":
        return _entry_section(db, case_id, item_id)
    if item_type == "dossier":
        from postgres.models.case_profile import CaseProfile
        row = db.query(CaseProfile.display_name).filter(CaseProfile.case_id == case_id,
                                                        CaseProfile.id == _uuid(item_id)).first()
        if row is None:
            raise ClientReportError("That dossier is not in this case.")
        return "dossiers", row.display_name
    if item_type == "evidence":
        from postgres.models.evidence import EvidenceFile
        row = db.query(EvidenceFile.original_filename).filter(EvidenceFile.case_id == case_id,
                                                              EvidenceFile.id == _uuid(item_id)).first()
        if row is None:
            raise ClientReportError("That file is not in this case.")
        return "evidence", row.original_filename
    if item_type == "graph_entity":
        node = _graph_node(case_id, item_id)
        if not node:
            raise ClientReportError("That entity is not in this case.")
        return "entities", str(node.get("name") or item_id)
    if item_type == "timeline_event":
        events = _timeline_events(db, case_id, [item_id])
        if not events:
            raise ClientReportError("That timeline entry is not in this case.")
        return "timeline", str(events[0].get("name") or item_id)
    raise ClientReportError("Only timeline entries, entities, dossiers, notes, findings, theories and files can be added.")


def add_item(db, case_id, user, *, item_type: str, item_id: str, report_id=None) -> dict[str, Any]:
    """Adds one item to the report named, or to the case's most recently changed report (a new one when there is
    none). An item already in the report is not added twice."""
    if item_type not in ITEM_TYPES or not str(item_id or "").strip():
        raise ClientReportError("Only timeline entries, entities, dossiers, notes, findings, theories and files can be added.")
    item_id = str(item_id).strip()
    section, label = _item_label(db, case_id, item_type, item_id)
    if report_id is None:
        latest = db.query(ClientReport.id).filter(ClientReport.case_id == case_id, ClientReport.deleted_at.is_(None)).order_by(
            ClientReport.updated_at.desc(), ClientReport.id).first()
        report_id = latest.id if latest else uuid.UUID(create_report(db, case_id, user)["id"])
    report = _load(db, case_id, report_id, lock=True)
    sections = _normalise_sections(report.sections)
    if any(i.get("type") == item_type and str(i.get("id")) == item_id for s in sections for i in s["items"]):
        return {"report": report_view(report), "added": False, "section": section, "label": label}
    if sum(len(s["items"]) for s in sections) >= MAX_ITEMS:
        raise ClientReportError(f"A client report holds up to {MAX_ITEMS} items. Remove some or start another report.")
    for s in sections:
        if s["kind"] == section:
            s["items"].append({"type": item_type, "id": item_id, "label": label, "added_by": _who(user),
                               "added_at": _now().isoformat()})
    return {"report": _save(db, report, user, sections), "added": True, "section": section, "label": label}


# --- options for the Add search ----------------------------------------------------------------------------------------

def options(db, case_id, kind: str, query: str = "", limit: int = 50) -> list[dict[str, Any]]:
    """Items of one section kind in the case whose name holds the words typed, for the builder's Add search."""
    q = query.strip().lower()
    out: list[dict[str, Any]] = []

    def keep(item_type, item_id, label, detail=""):
        if (not q or q in str(label or "").lower() or q in str(detail or "").lower()) and len(out) < limit:
            out.append({"type": item_type, "id": str(item_id), "label": str(label or ""), "detail": str(detail or "")})

    if kind in ("findings", "theories", "notes"):
        from postgres.models.workspace_entry import WorkspaceEntry
        entry_type = {v: k for k, v in _ENTRY_SECTION.items()}[kind]
        rows = db.query(WorkspaceEntry.id, WorkspaceEntry.title, WorkspaceEntry.body, WorkspaceEntry.author_name).filter(
            WorkspaceEntry.case_id == case_id, WorkspaceEntry.entry_type == entry_type,
            WorkspaceEntry.deleted_at.is_(None)).order_by(WorkspaceEntry.updated_at.desc()).all()
        for row in rows:
            keep("entry", row.id, _clean(row.title or row.body, 120) or "Untitled note", row.author_name or "")
    elif kind == "dossiers":
        from postgres.models.case_profile import CaseProfile
        for row in db.query(CaseProfile.id, CaseProfile.display_name, CaseProfile.profile_type).filter(
                CaseProfile.case_id == case_id, CaseProfile.archived_at.is_(None)).order_by(CaseProfile.display_name):
            keep("dossier", row.id, row.display_name, row.profile_type)
    elif kind == "evidence":
        from postgres.models.evidence import EvidenceFile
        for row in db.query(EvidenceFile.id, EvidenceFile.original_filename, EvidenceFile.summary).filter(
                EvidenceFile.case_id == case_id).order_by(EvidenceFile.original_filename):
            keep("evidence", row.id, row.original_filename, "" if row.summary else "no summary")
    elif kind == "timeline":
        from services.neo4j_service import neo4j_service
        page = neo4j_service.get_timeline_page(case_id=str(case_id), limit=2000, cursor=None, event_types=None,
                                               start_date=None, end_date=None)
        for event in page.get("events") or []:
            keep("timeline_event", event.get("key"), event.get("name"),
                 " ".join(str(v) for v in (event.get("date"), _type_words(event.get("type"))) if v))
    elif kind == "entities":
        for node in _graph_entities(case_id, q, limit):
            keep("graph_entity", node["key"], node["name"], _type_words(node["type"]))
    else:
        raise ClientReportError("Unknown section.")
    return out


ENTITY_LEFT_OUT = ("Transaction", "FinancialTransaction", "FinancialStatementPeriod", "Document", "Event",
                   "LegalAction", "Intelligence", "PhoneExtraction", "Communication", "Payment")


def _graph_entities(case_id, q: str, limit: int) -> list[dict[str, Any]]:
    from services.neo4j.driver import driver
    with driver.session() as session:
        rows = session.run(
            "MATCH (n) WHERE n.case_id = $case_id AND n.name IS NOT NULL AND NOT any(l IN labels(n) WHERE l IN $left) "
            "AND ($q = '' OR toLower(n.name) CONTAINS $q) "
            "RETURN n.key AS key, n.name AS name, labels(n)[0] AS type ORDER BY toLower(n.name) LIMIT $limit",
            case_id=str(case_id), left=list(ENTITY_LEFT_OUT), q=q, limit=limit)
        return [dict(r) for r in rows if r["key"]]


# --- reading each item from the case -------------------------------------------------------------------------------------

def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except (TypeError, ValueError, AttributeError):
        return None


def _type_words(value: Any) -> str:
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(value or "")).strip()
    return text[:1].upper() + text[1:].lower() if text else ""


def _day(value: Any) -> str:
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text).strftime("%b %d, %Y").replace(" 0", " ")
    except ValueError:
        return text


def _graph_node(case_id, key: str) -> dict[str, Any] | None:
    from services.neo4j_service import neo4j_service
    return neo4j_service.get_node_details(key, case_id=str(case_id))


def _timeline_events(db, case_id, keys: list[str]) -> list[dict[str, Any]]:
    from services.timeline_view_service import _fetch_current_events
    return _fetch_current_events(db, case_id, keys, require_all=False)


_MD_LINK = re.compile(r"\[([^\]]*)\]\(\s*<?evidence://[^)>]*>?\s*\)")
_SOURCE_REFS = re.compile(r"\n#+\s*Source References\s*\n(?:\s*[-*].*\n?)*\s*$", re.IGNORECASE)


def plain_model_text(text: Any) -> str:
    """A model's Markdown as reading text: heading marks and bold marks go, an ``evidence://`` link keeps its words,
    and a closing "Source References" list (the files, printed again as this item's sources) is left out. doc://,
    txn:// and rec:// citations stay, to be printed with their file and page."""
    out = _SOURCE_REFS.sub("\n", str(text or "") + "\n")
    out = _MD_LINK.sub(lambda m: m.group(1), out)
    out = re.sub(r"(?m)^#+\s*", "", out)
    out = out.replace("**", "")
    return re.sub(r"\n{3,}", "\n\n", out).strip()


class _Sources:
    """Every source an item cites, resolved against the case at once: its words (file, page, production numbers)
    and the place it opens in Loupe."""

    def __init__(self, db, case_id):
        self.db, self.case_id = db, case_id

    def resolve(self, hrefs: list[str]) -> dict[str, dict[str, Any]]:
        from services import case_citations as C
        from services.production_numbers import reference_words
        cites = [c for c in (C.parse_citation(h) for h in dict.fromkeys(hrefs)) if c is not None]
        if not cites:
            return {}
        resolutions = C.resolve_citations(self.db, self.case_id, cites)
        names = self._file_names({r.evidence_file_id for r in resolutions if r.evidence_file_id and not r.filename})
        out = {}
        for r in resolutions:
            filename = r.filename or names.get(str(r.evidence_file_id or ""))
            if r.status != "ok":
                words = r.reason or C.NOT_IN_CASE
            elif r.scheme in ("doc", "txn"):
                words = (filename or "a file with no name on record") + ", " + (
                    f"page {r.page}" if r.page_given else "page not given")
                if r.scheme == "txn":
                    words = "Bank statement " + words
                numbers = reference_words(r.production_numbers)
                if numbers:
                    words += f" · Production numbers: {numbers}"
            else:
                words = ""
            out[r.href] = {"href": r.href, "words": words, "ok": r.status == "ok",
                           "evidence_file_id": r.evidence_file_id, "page": r.page}
        return out

    def _file_names(self, ids: set[str]) -> dict[str, str]:
        if not ids:
            return {}
        from services.casework_report_facts import link_names
        return link_names(self.db, self.case_id, "evidence", ids)


def _e(value: Any) -> str:
    return html.escape(str(value if value is not None else ""))


def _text_html(text: str, cited: dict[str, dict[str, Any]]) -> str:
    """Text with each citation printed as its words and the place it cites, never as its raw link."""
    from services.casework_report import _body_html
    return _body_html(text, {href: s["words"] for href, s in cited.items() if s.get("words")})


def _block(label: str, body_html: str, *, model: bool = False) -> str:
    cls = "block model" if model else "block"
    head = f'<p class="who">{_e(label)}</p>' if label else ""
    return f'<div class="{cls}">{head}<div class="text">{body_html}</div></div>'


def _sources_html(sources: list[dict[str, Any]]) -> str:
    rows = [s for s in sources if s.get("words")]
    if not rows:
        return '<p class="src">Source: none recorded in the case for this item.</p>'
    label = "Source" if len(rows) == 1 else "Sources"
    return f'<p class="src"><span class="src-head">{label}:</span> ' + "; ".join(_e(s["words"]) for s in rows) + "</p>"


def _item(item: dict[str, Any], **values: Any) -> dict[str, Any]:
    out = {"type": item.get("type"), "id": str(item.get("id")), "label": item.get("label"), "heading": item.get("label"),
           "meta": "", "html": "", "sources": [], "model_written": False, "missing": None,
           "added_by": item.get("added_by"), "added_at": item.get("added_at")}
    out.update(values)
    return out


def _missing(item: dict[str, Any], why: str = NOT_READ) -> dict[str, Any]:
    return _item(item, missing=why, html=f'<p class="muted">{_e(why)}</p>')


_CITE = re.compile(r"\]\(\s*<?((?:doc|txn|rec)://[^)>\s]*)")


def _cites_in(text: str) -> list[str]:
    from services.case_citations import link_bare_citations
    return _CITE.findall(link_bare_citations(text or ""))


def _resolve_timeline(db, case_id, items, sources: _Sources) -> list[dict[str, Any]]:
    try:
        events = {str(e.get("key")): e for e in _timeline_events(db, case_id, [str(i["id"]) for i in items])}
    except Exception:  # noqa: BLE001 - the graph could not be read: each item says so
        db.rollback()
        return [_missing(i, "The timeline could not be read when the report was made.") for i in items]
    out = []
    for item in items:
        event = events.get(str(item["id"]))
        if not event:
            out.append(_missing(item, "This timeline entry is no longer in the case."))
            continue
        when = _day(event.get("date")) + (f", {event['time']}" if event.get("time") else "")
        meta = " · ".join(v for v in (when, _type_words(event.get("type"))) if v)
        amount = event.get("amount")
        if amount not in (None, ""):
            direction = {"credit": "in", "debit": "out"}.get(event.get("direction") or "", "")
            meta += f" · Amount {amount}" + (f" {direction}" if direction else "")
        source = event.get("source") or {}
        summary = str(event.get("summary") or "")
        hrefs: list[str] = []
        body, model = "", False
        if event.get("ledger_transaction_id"):
            hrefs.append(f"txn://{event['ledger_transaction_id']}")
            body = _block("Statement line, as printed", f"“{_e(summary)}”") if summary else ""
        elif source.get("kind"):
            kind, sid = source.get("kind"), str(source.get("id") or "")
            if kind == "transaction":
                hrefs.append(f"txn://{sid}")
            elif kind == "evidence_file":
                hrefs.append(f"doc://{sid}")
            elif kind == "phone_record":
                hrefs.append(f"rec://{sid}")
            body = _block(f"Added to the timeline from: {source.get('label') or _type_words(kind)}", "")
            if summary:
                body = _block(f"Added to the timeline from: {source.get('label') or _type_words(kind)}", _e(summary))
        else:
            text = plain_model_text(summary)
            hrefs += _cites_in(text)
            model = bool(text)
            cited = sources.resolve(hrefs)
            body = _block(MODEL_WORDS + " (read from the documents)", _text_html(text, cited), model=True) if text else ""
        cited = sources.resolve(hrefs)
        found = [cited[h] for h in hrefs if h in cited]
        if not found and not hrefs:
            found = [{"href": None, "words": ", ".join(event.get("source_files") or []) + ", page not given"}] \
                if event.get("source_files") else []
        phone = [h for h in hrefs if h.startswith("rec://")]
        for h in phone:
            words = _phone_words(db, case_id, h[len("rec://"):])
            found = [s for s in found if s.get("href") != h] + [{"href": h, "words": words, "ok": True}]
        out.append(_item(item, heading=str(event.get("name") or item.get("label") or ""), meta=meta,
                         html=body + _sources_html(found), sources=found, model_written=model))
    return out


def _phone_words(db, case_id, record_id: str) -> str:
    from services.casework_report_facts import _phone_record_words
    try:
        return _phone_record_words(db.connection(), case_id, record_id) or "A phone record"
    except Exception:  # noqa: BLE001 - said, never dropped
        db.rollback()
        return "A phone record that could not be read for this report"


def _resolve_entities(db, case_id, items, sources: _Sources) -> list[dict[str, Any]]:
    out = []
    for item in items:
        try:
            node = _graph_node(case_id, str(item["id"]))
        except Exception:  # noqa: BLE001
            node = None
        if not node:
            out.append(_missing(item, "This entity is no longer in the case, or the graph could not be read."))
            continue
        facts = [f for f in (node.get("verified_facts") or []) if isinstance(f, dict)]
        hrefs = []
        for fact in facts:
            loc = fact.get("source_location") or {}
            file_id = loc.get("source_document_id")
            page = fact.get("page")
            page = int(page) if str(page or "").isdigit() else None
            if _uuid(file_id):
                fact["_href"] = f"doc://{file_id}/{page}" if page else f"doc://{file_id}"
                hrefs.append(fact["_href"])
        summary = plain_model_text(node.get("summary"))
        hrefs += _cites_in(summary)
        cited = sources.resolve(hrefs)
        parts = []
        if facts:
            rows = []
            for fact in facts:
                src = cited.get(fact.get("_href") or "")
                where = src["words"] if src else (
                    f"{fact.get('source_doc') or 'file not recorded'}, " +
                    (f"page {fact['page']}" if fact.get("page") else "page not given"))
                quote = f"<p class=\"quote\">“{_e(fact['quote'])}”</p>" if fact.get("quote") else ""
                reading = _e("Loupe's reading: " + str(fact.get("text") or ""))
                rows.append(f'<li>{quote}<p class="reading">{reading}</p>'
                            f'<p class="src">Source: {_e(where)}</p></li>')
            parts.append(_block("Facts read from the evidence: the quote is the evidence as written; the reading is "
                                "Loupe's model, not confirmed by a person", f"<ul class=\"facts\">{''.join(rows)}</ul>",
                                model=True))
        if summary:
            parts.append(_block(MODEL_WORDS, _text_html(summary, cited), model=True))
        if node.get("notes"):
            parts.append(_block("Notes saved on the entity (the author is not recorded)", _e(node["notes"])))
        found = list({h: cited[h] for h in hrefs if h in cited}.values())
        files = [f for f in ((node.get("properties") or {}).get("source_files") or []) if isinstance(f, str)]
        if not found and files:
            found = [{"href": None, "words": f"{name}, page not given"} for name in files]
        out.append(_item(item, heading=str(node.get("name") or item.get("label")),
                         meta=_type_words(node.get("type")), html="".join(parts) + _sources_html(found),
                         sources=found, model_written=bool(summary or facts)))
    return out


def _user_names(db, ids: set[Any]) -> dict[str, str]:
    from postgres.models.user import User
    wanted = [u for u in (_uuid(i) for i in ids) if u]
    if not wanted:
        return {}
    return {str(u.id): (u.name or u.email) for u in db.query(User).filter(User.id.in_(wanted)).all()}


def _resolve_dossiers(db, case_id, items, sources: _Sources) -> list[dict[str, Any]]:
    from postgres.models.case_profile import CaseProfile
    from services.dossier_service import serialize_dossier
    out = []
    for item in items:
        row = db.query(CaseProfile).filter(CaseProfile.case_id == case_id, CaseProfile.id == _uuid(item["id"])).first()
        if row is None:
            out.append(_missing(item, "This dossier is no longer in the case."))
            continue
        try:
            d = serialize_dossier(db, row, detail=True)
        except Exception:  # noqa: BLE001 - the graph name may be unreadable; the stored dossier still prints
            db.rollback()
            d = serialize_dossier(db, row, detail=False)
        users = _user_names(db, {d.get("created_by_user_id"), d.get("updated_by_user_id")}
                            | {a.get("author_user_id") for a in d.get("assessments") or []}
                            | {c.get("recorded_by_user_id") for c in d.get("contacts") or []})
        hrefs: list[str] = []
        file_hrefs = {}
        for c in d.get("contacts") or []:
            if _uuid(c.get("evidence_file_id")):
                file_hrefs[id(c)] = f"doc://{c['evidence_file_id']}"
        for a in d.get("assessments") or []:
            for link in a.get("supporting_links") or []:
                if link.get("target_type") == "evidence" and _uuid(link.get("target_id")):
                    page = (link.get("source_anchor") or {}).get("page")
                    file_hrefs[id(link)] = f"doc://{link['target_id']}" + (f"/{page}" if str(page or "").isdigit() else "")
        for interview in d.get("interviews") or []:
            for link in interview.get("evidence_links") or []:
                if _uuid(link.get("evidence_file_id")):
                    file_hrefs[id(link)] = f"doc://{link['evidence_file_id']}"
        for link in d.get("links") or []:
            if link.get("target_type") == "evidence" and _uuid(link.get("target_id")):
                file_hrefs[id(link)] = f"doc://{link['target_id']}"
        hrefs = list(dict.fromkeys(file_hrefs.values()))
        cited = sources.resolve(hrefs)

        def src(obj) -> str:
            got = cited.get(file_hrefs.get(id(obj), ""))
            return f' <span class="src">(Source: {_e(got["words"])})</span>' if got and got.get("words") else ""

        editor = users.get(str(d.get("updated_by_user_id") or d.get("created_by_user_id") or ""))
        parts = []
        if d.get("summary"):
            label = "Dossier summary" + (f", dossier last edited by {editor}" if editor else "") + (
                f" on {_day(d.get('updated_at'))}" if d.get("updated_at") else "")
            parts.append(_block(label, _e(d["summary"])))
        if d.get("roles"):
            parts.append(_block("Roles", _e(", ".join(r["name"] for r in d["roles"]))))
        if d.get("contacts"):
            rows = []
            for c in d["contacts"]:
                who = users.get(str(c.get("recorded_by_user_id") or ""))
                recorded = f" · recorded by {_e(who)}" if who else ""
                rows.append(f"<li>{_e(c.get('label') or _type_words(c.get('kind')))}: {_e(c.get('value'))}{recorded}{src(c)}</li>")
            parts.append(_block("Contacts", f"<ul>{''.join(rows)}</ul>"))
        for a in d.get("assessments") or []:
            if a.get("read_by"):
                label, model = a["read_by"], True
            else:
                author = users.get(str(a.get("author_user_id") or ""))
                label, model = f"Assessment by {author or 'a person (name not recorded)'}", False
            label = f"{a.get('category')}: " + label + (f", {_day(a.get('assessment_date'))}" if a.get("assessment_date") else "")
            links = "".join(f"<li>{_e(link.get('label') or _type_words(link.get('target_type')))}{src(link)}</li>"
                            for link in a.get("supporting_links") or [])
            parts.append(_block(label, _e(a.get("content")) + (f"<ul>{links}</ul>" if links else ""), model=model))
        for interview in d.get("interviews") or []:
            head = "Interview" + (f" on {_day(interview.get('date_value'))}" if interview.get("date_value") else "")
            bits = []
            if interview.get("participants"):
                bits.append("Participants: " + _e(", ".join(str(p.get("name") if isinstance(p, dict) else p)
                                                            for p in interview["participants"])))
            if interview.get("working_notes"):
                bits.append("Working notes: " + _e(interview["working_notes"]))
            files = "".join(f"<li>{_e((link.get('evidence') or {}).get('original_filename') or 'a file')}{src(link)}</li>"
                            for link in interview.get("evidence_links") or [])
            parts.append(_block(head, "<br>".join(bits) + (f"<ul>{files}</ul>" if files else "")))
        if d.get("links"):
            from postgres.link_types import type_words
            rows = "".join(f"<li>{_e(type_words(link.get('target_type')))}: {_e(link.get('label') or 'no name on record')}"
                           f"{src(link)}</li>" for link in d["links"])
            parts.append(_block("Linked to", f"<ul>{rows}</ul>"))
        if d.get("media"):
            rows = "".join(f"<li>{_e((m.get('evidence') or {}).get('original_filename'))}"
                           + (f": {_e(m['caption'])}" if m.get("caption") else "") + "</li>" for m in d["media"])
            parts.append(_block("Pictures", f"<ul>{rows}</ul>"))
        found = [cited[h] for h in hrefs if h in cited]
        meta = _type_words(d.get("dossier_type"))
        if d.get("display_name") != d.get("display_name_snapshot"):
            meta += f" · also recorded as {d.get('display_name_snapshot')}"
        out.append(_item(item, heading=d.get("display_name") or item.get("label"), meta=meta,
                         html="".join(parts) + _sources_html(found), sources=found,
                         model_written=any(a.get("read_by") for a in d.get("assessments") or [])))
    return out


def _resolve_evidence(db, case_id, items, sources: _Sources) -> list[dict[str, Any]]:
    from postgres.models.evidence import EvidenceFile
    ids = [u for u in (_uuid(i["id"]) for i in items) if u]
    files = {str(f.id): f for f in db.query(EvidenceFile).filter(EvidenceFile.case_id == case_id,
                                                                 EvidenceFile.id.in_(ids)).all()} if ids else {}
    out = []
    for item in items:
        f = files.get(str(item["id"]))
        if f is None:
            out.append(_missing(item, "This file is no longer in the case."))
            continue
        summary = plain_model_text(f.summary)
        own = f"doc://{f.id}"
        hrefs = [own] + _cites_in(summary)
        cited = sources.resolve(hrefs)
        body = (_block(MODEL_WORDS + " (Loupe's summary of the file)", _text_html(summary, cited), model=True)
                if summary else '<p class="muted">Loupe holds no summary of this file.</p>')
        found = [cited[own]] if own in cited else []
        if found:
            found[0] = dict(found[0], words=found[0]["words"].replace(", page not given", ", whole file"))
        meta = "File"
        if f.created_at:
            meta += f" · added to the case {_day(f.created_at.isoformat())}"
        out.append(_item(item, heading=f.original_filename, meta=meta, html=body + _sources_html(found),
                         sources=found, model_written=bool(summary)))
    return out


def _resolve_entries(db, case_id, items, kind: str, sources_reader: "_Sources") -> list[dict[str, Any]]:
    """Notes, findings and theories print as the casework report prints them: author, state, text with its cited
    file and page, every linked item with its file, page and production numbers, and model readings marked."""
    from services import casework_report as cr, casework_report_facts as facts
    from services.workspace_entry_service import get_entry
    entries, by_id = [], {}
    for item in items:
        try:
            entry = get_entry(db, case_id=case_id, entry_id=_uuid(item["id"]))
        except Exception:  # noqa: BLE001 - deleted or not in the case: said in the report
            db.rollback()
            continue
        entries.append(entry)
        by_id[str(item["id"])] = entry
    if entries:
        grouped = {kind: entries}
        cr.fill_missing_link_labels(grouped, lambda t, ids: facts.link_names(db, case_id, t, ids))
        facts.gather(db, case_id, grouped)
    out = []
    for item in items:
        entry = by_id.get(str(item["id"]))
        if entry is None:
            out.append(_missing(item, "This entry is no longer in the case."))
            continue
        hrefs = _cites_in(entry.get("body") or "")
        sources = [{"href": h, "words": w} for h, w in ((entry.get("_report") or {}).get("body_citations") or {}).items()]
        for link in entry.get("links") or []:
            anchor = link.get("source_anchor") or {}
            href = None
            if link.get("target_type") == "evidence" and link.get("target_id"):
                page = anchor.get("page")
                href = f"doc://{link['target_id']}" + (f"/{page}" if str(page or "").isdigit() else "")
            elif link.get("target_type") == "evidence_passage" and anchor.get("evidence_file_id"):
                page = anchor.get("page_number") or anchor.get("page")
                href = f"doc://{anchor['evidence_file_id']}" + (f"/{page}" if str(page or "").isdigit() else "")
            elif link.get("target_type") == "financial_transaction":
                href = f"txn://{link.get('target_id')}"
            elif link.get("target_type") == "phone_record":
                href = f"rec://{link.get('target_id')}"
            if href:
                sources.append({"href": href, "words": link.get("target_label") or "", "link": True})
        del hrefs
        cited = sources_reader.resolve([x["href"] for x in sources if x.get("link")])
        for x in sources:
            if x.get("link") and x["href"].startswith("rec://"):
                x["words"] = _phone_words(db, case_id, x["href"][len("rec://"):])
            elif x.get("link") and cited.get(x["href"], {}).get("words"):
                label = x["words"]
                x["words"] = cited[x["href"]]["words"] + (f" ({label})" if label else "")
        html_text = cr._entry_html(entry).replace("<article class=\"entry\">", "<div class=\"entry\">").replace(
            "</article>", "</div>")
        # The casework heading is replaced by the report's own item heading.
        html_text = re.sub(r"<h3>.*?</h3>", "", html_text, count=1, flags=re.S)
        author = entry.get("origin_label") or ("Written by " + str(entry.get("author_name") or entry.get("author_email"))
                                               if entry.get("author_name") or entry.get("author_email") else "")
        if not [x for x in sources if x.get("words")]:
            html_text += _sources_html([])
        out.append(_item(item, heading=entry.get("title") or "Untitled note", meta=author, html=html_text,
                         sources=sources, model_written=bool(entry.get("origin_label"))))
    return out


def resolve(db, case_id, report: dict[str, Any]) -> list[dict[str, Any]]:
    """Each section in the report's order, with every item read from the case now."""
    sources = _Sources(db, case_id)
    out = []
    for section in report["sections"]:
        items = section["items"]
        kind = section["kind"]
        if not items:
            resolved = []
        elif kind == "timeline":
            resolved = _resolve_timeline(db, case_id, items, sources)
        elif kind == "entities":
            resolved = _resolve_entities(db, case_id, items, sources)
        elif kind == "dossiers":
            resolved = _resolve_dossiers(db, case_id, items, sources)
        elif kind == "evidence":
            resolved = _resolve_evidence(db, case_id, items, sources)
        else:
            resolved = _resolve_entries(db, case_id, items, kind, sources)
        out.append({"kind": kind, "title": SECTION_TITLES[kind], "items": resolved})
    return out


# --- the document --------------------------------------------------------------------------------------------------------

_CSS = """
@page { size: A4 portrait; margin: 1.8cm 1.6cm 1.8cm;
  @bottom-left { content: "%(footer)s"; font-size: 8.5px; color: #475569; }
  @bottom-right { content: "Page " counter(page) " of " counter(pages); font-size: 8.5px; color: #475569; } }
@page :first { @bottom-left { content: none; } @bottom-right { content: none; } }
body { font-family: "DejaVu Serif", Georgia, serif; font-size: 10.5px; color: #1e293b; line-height: 1.45; }
.cover { page-break-after: always; padding-top: 5cm; }
.cover .eyebrow { font-family: sans-serif; font-size: 10px; letter-spacing: 2px; text-transform: uppercase; color: #64748b; }
.cover h1 { font-size: 28px; margin: 10px 0 18px; line-height: 1.2; }
.cover .client { font-size: 15px; margin-bottom: 30px; }
.cover table { font-family: sans-serif; font-size: 10px; border-collapse: collapse; }
.cover td { padding: 3px 14px 3px 0; vertical-align: top; } .cover td.k { color: #64748b; }
.marking { border: 1.5px solid #0f172a; padding: 6px 10px; margin-top: 30px; font-family: sans-serif; font-size: 11px; }
.marking span { display: block; color: #475569; font-size: 9px; }
.how { margin-top: 30px; font-family: sans-serif; font-size: 9px; color: #475569; }
.contents { page-break-after: always; } .contents h2 { border: none; }
.contents ol { list-style: none; padding: 0; font-family: sans-serif; font-size: 11px; }
.contents li { margin: 4px 0; } .contents li.item { margin-left: 18px; font-size: 10px; color: #334155; }
.contents a { color: inherit; text-decoration: none; }
.contents a::after { content: leader('.') target-counter(attr(href), page); }
h2 { font-family: sans-serif; font-size: 16px; border-bottom: 1.5px solid #cbd5e1; padding-bottom: 3px; margin: 0 0 8px; }
section.section { margin-top: 22px; } .keep { break-inside: avoid-page; } h2 { break-after: avoid; } .item { break-inside: avoid-page; }
.item { margin: 12px 0 14px; padding-bottom: 8px; border-bottom: 1px solid #e2e8f0; }
.item h3 { font-family: sans-serif; font-size: 12px; margin: 0 0 2px; }
.meta { font-family: sans-serif; font-size: 9px; color: #475569; margin: 0 0 5px; }
.block { margin: 5px 0; } .block .who { font-family: sans-serif; font-size: 9px; font-weight: bold; color: #334155; margin: 0 0 2px; }
.block .text { white-space: pre-wrap; }
.block.model { border-left: 2.5px solid #8b5cf6; padding-left: 7px; background: #f8f7ff; }
.block ul { margin: 2px 0; padding-left: 16px; white-space: normal; } .block li { margin-bottom: 3px; }
.facts p { margin: 0; } .quote { font-style: italic; } .reading { font-size: 9.5px; color: #334155; }
.src { font-family: sans-serif; font-size: 8.5px; color: #475569; margin: 4px 0 0; } .src-head { font-weight: bold; }
.cite { font-family: sans-serif; font-size: 8.5px; color: #475569; }
.muted { color: #64748b; } .entry .facts { font-family: sans-serif; font-size: 9px; color: #475569; }
.entry .links-head { font-family: sans-serif; font-weight: bold; margin: 4px 0 1px; font-size: 9.5px; }
.entry .links ul { margin: 0; padding-left: 16px; } .entry .sub { display: block; font-size: 8.5px; color: #475569; }
.entry .narrative.model { border-left: 2px solid #a78bfa; padding-left: 5px; } .entry .body { white-space: pre-wrap; }
.bates { color: #334155; }
"""


def render_html(report: dict[str, Any], sections: list[dict[str, Any]], *, case_name: str, prepared_by: str,
                prepared_at: datetime | None = None) -> str:
    licence_exports.require()
    from services.snapshot_report import PRIVILEGE_BASIS, privilege_label
    marking = report.get("privilege_marking") or "unmarked"
    label = privilege_label(marking)
    footer = (label + " · " if marking != "unmarked" else "") + (report.get("title") or DEFAULT_TITLE)
    when = (prepared_at or datetime.now()).strftime("%B %d, %Y")
    shown = [s for s in sections if s["items"]]
    contents, body = [], []
    for n, section in enumerate(shown, 1):
        sid = f"s{n}"
        contents.append(f'<li><a href="#{sid}">{n}. {_e(section["title"])}</a></li>')
        items = []
        for m, item in enumerate(section["items"], 1):
            iid = f"{sid}-{m}"
            contents.append(f'<li class="item"><a href="#{iid}">{_e(item["heading"])}</a></li>')
            meta = f'<p class="meta">{_e(item["meta"])}</p>' if item.get("meta") else ""
            items.append(f'<div class="item" id="{iid}"><h3>{_e(item["heading"])}</h3>{meta}{item["html"]}</div>')
        # The heading travels with the first item, so a section never starts at the foot of a page on its own.
        head = f'<div class="keep"><h2>{n}. {_e(section["title"])}</h2>{items[0]}</div>'
        body.append(f'<section class="section" id="{sid}">{head}{"".join(items[1:])}</section>')
    count = sum(len(s["items"]) for s in shown)
    client = report.get("client_name") or ""
    css = _CSS % {"footer": footer.replace("\\", "\\\\").replace('"', '\\"')}
    empty = "" if shown else '<p class="muted">This report has no items yet.</p>'
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{_e(report.get('title'))}</title>
<style>{css}</style></head><body>
<div class="cover">
  <div class="eyebrow">Client report</div>
  <h1>{_e(report.get('title') or DEFAULT_TITLE)}</h1>
  {f'<div class="client">Prepared for {_e(client)}</div>' if client else ''}
  <table>
    <tr><td class="k">Case</td><td>{_e(case_name)}</td></tr>
    <tr><td class="k">Prepared by</td><td>{_e(prepared_by)}</td></tr>
    <tr><td class="k">Date</td><td>{_e(when)}</td></tr>
    <tr><td class="k">Contents</td><td>{count} item{'s' if count != 1 else ''} in {len(shown)} section{'s' if len(shown) != 1 else ''}</td></tr>
  </table>
  <div class="marking"><strong>{_e(label)}</strong> <span>{_e(PRIVILEGE_BASIS)}</span></div>
  <p class="how">Each item ends with its source: the file and page, or a phone record's time, with production numbers
  where the case has them. Text written by Loupe's model is shaded and marked as such; quotes from the evidence are
  printed as written.</p>
</div>
<div class="contents"><h2>Contents</h2><ol>{''.join(contents)}</ol>{empty}</div>
{''.join(body)}
</body></html>"""


def render_pdf(report: dict[str, Any], sections: list[dict[str, Any]], **kwargs: Any) -> bytes:
    licence_exports.require()
    from weasyprint import HTML

    from services.pdf_fetch import deny_all
    return HTML(string=render_html(report, sections, **kwargs),
                url_fetcher=deny_all("Client reports cannot load external or local resources.")).write_pdf()


def render_docx(report: dict[str, Any], sections: list[dict[str, Any]], *, run: Callable | None = None,
                **kwargs: Any) -> bytes:
    """The same document as a Word file, for restyling: LibreOffice converts the report's HTML. The contents page
    lists the items without page numbers (Word numbers pages itself)."""
    licence_exports.require()
    import os
    import subprocess
    import tempfile
    text = render_html(report, sections, **kwargs).replace("content: leader('.') target-counter(attr(href), page);", "")
    run = run or subprocess.run
    with tempfile.TemporaryDirectory(prefix="client-report-") as folder:
        source = os.path.join(folder, "report.html")
        with open(source, "w", encoding="utf-8") as handle:
            handle.write(text)
        profile = "file://" + os.path.join(folder, "profile")
        result = run(["soffice", f"-env:UserInstallation={profile}", "--headless", "--convert-to",
                      "docx:MS Word 2007 XML", "--outdir", folder, source], capture_output=True, timeout=180)
        target = os.path.join(folder, "report.docx")
        if getattr(result, "returncode", 1) != 0 or not os.path.exists(target):
            raise ClientReportError("The Word copy could not be made just now. The PDF is unaffected; try again.")
        with open(target, "rb") as handle:
            return handle.read()
