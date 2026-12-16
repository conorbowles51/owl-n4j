"""The investigator's brief on a matter (fraud plan U1B): a paragraph in their own words, read by a model into
suggestions a person confirms, changes or drops.

* **Versions.** The brief is a part of the matter (``brief``); each save is a matter decision, so every version is
  kept with who wrote it and when (services.financial.matters).
* **The reading.** Only the brief's words go to the model, never case data. The model lists whose money it was, who
  was trusted, who else benefited, dates, figures, and questions statements cannot answer (consent, permission,
  capacity). Each item must quote the brief: an item whose words are not in the brief, a name the brief does not
  write so, or an amount the brief does not state is left out and counted on screen, never dropped silently. A figure
  or date is kept exactly as the brief states it, so a wrong figure stays wrong and can be tested against the records.
* **Names in the production.** Loupe's own matching (not the model) finds the account holders and people in the
  case whose name holds every word of a name in the brief, with the statement lines that print it. Several matches
  are all shown; none is merged.
* **Nothing counts until a person decides.** A reading is stored as the model's work (its own table, with the model
  named). A person's Confirm, Change or Drop is a matter decision (part ``brief_points``); a confirmed person also
  becomes a role on the matter, recorded as that person's decision.
* **The brief never limits the work.** No check, suggestion or total reads the brief or its points
  (test_financial_matter_brief: the checks and suggestions are identical with and without a brief).
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import uuid
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from postgres.models.financial_matters import FinancialMatterBriefReading
from services.financial import matters as M

# What a date of the brief marks. Only access_start places a date the payments are tested against.
DATE_ROLES = ('access_start', 'access_end', 'as_of', 'period', 'event')
KINDS = ('owner', 'trusted', 'beneficiary', 'date', 'figure', 'cannot_answer')
PERSON_KINDS = ('owner', 'trusted', 'beneficiary')
KIND_LABELS = {
    'owner': 'Whose money it was',
    'trusted': 'Trusted with it',
    'beneficiary': 'Who else benefited',
    'date': 'A date to fix from a document',
    'figure': 'A figure to test',
    'cannot_answer': 'Statements cannot answer this',
}
MAX_ITEMS = 60
MAX_READINGS_PER_VERSION = 20
MAX_LINES_SHOWN = 10
MODEL_TIMEOUT_S = 180

READING_RULES = (
    "You read an investigator's brief about money that may have been taken by someone trusted with it. List what "
    "the brief says, in the brief's own words. Never correct, complete or guess anything: if the brief gives a first "
    "name only, give the first name only; if it gives a month without a year, give the month only; if it says "
    "\"about $120,000\", the amount is 120000.00. Answer with JSON: {\"items\": [...]}. Every item has \"kind\" and "
    "\"quote\": the exact words of the brief the item comes from, copied character for character. Kinds and their "
    "fields:\n"
    "- \"owner\": whose money it was. \"name\"; \"described_as\" if the brief says (aunt, employer, client).\n"
    "- \"trusted\": who was trusted with the money or had access to it. \"name\"; \"described_as\".\n"
    "- \"beneficiary\": any other person or business the brief says gained from the money, or that money went to "
    "or through (a firm, a company, a relative). \"name\"; \"described_as\".\n"
    "- \"date\": a date or period the brief states. \"what\": what happened then; \"date_text\": the brief's words "
    "for the date; \"role\": what the date marks, one of \"access_start\" (the trusted person's access or control "
    "began, such as a power of attorney given or a job started), \"access_end\" (that access or control ended), "
    "\"as_of\" (a date something is measured on, such as how much was short on that day), \"period\" (a span of "
    "time the brief is about) or \"event\" (anything else that happened then).\n"
    "- \"figure\": an amount of money the brief states. \"what\": what the amount is; \"amount\": digits with a "
    "decimal point, such as \"120000.00\"; \"currency\": three letters, USD when the brief writes $.\n"
    "- \"cannot_answer\": something the brief turns on that bank statements cannot show. \"topic\" is one of "
    "\"consent\" (did the owner agree), \"permission\" (was a use allowed by a power of attorney, an agreement, a "
    "policy or a court), \"capacity\" (could the owner decide for themselves), \"intent\" (what the trusted person "
    "meant to do); \"quote\": the words that raise it; \"why\": the document or witness that could answer it. Never "
    "use it for where money went, how much or when: statements show those.\n"
    "Give each person once. Leave out anything the brief does not say."
)
LIMITATION = ("Read by the model from your brief, not confirmed. Nothing here counts until you confirm or change it, "
              "and your brief never narrows the checks: every check runs on the whole production.")
CANNOT_ANSWER_NOTE = ("Statements show where money went. They never show whether the owner agreed, whether a use was "
                      "allowed, or whether the owner could decide; those need documents or witnesses.")


TOPICS = {
    'consent': ('Did {owner} agree to how the money was used?', 'The owner, or witnesses'),
    'permission': ('Was each use of the money by {trusted} allowed?',
                   'The document that sets what was allowed: a power of attorney, an agreement, a policy or a court order'),
    'capacity': ('Could {owner} decide for themselves at the time?', 'Medical records or witnesses'),
    'intent': ('What did {trusted} mean to do with the money?', 'Messages, interviews or witnesses'),
}


class BriefError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


class ItemDecision(BaseModel):
    """A person's decision on one item of a reading. ``change`` carries the person's value; the brief's own words stay
    beside it."""
    model_config = ConfigDict(extra='forbid')
    reading_id: uuid.UUID
    item_id: str = Field(min_length=1, max_length=16)
    decision: Literal['confirm', 'change', 'drop']
    expected_revision: int = Field(ge=0, strict=True)
    reason: str = Field(default='', max_length=4000)
    role: Literal['owner', 'trusted', 'beneficiary'] | None = None
    party_id: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=255)
    amount_minor: int | None = Field(default=None, ge=0, le=10 ** 15, strict=True)
    currency: str | None = Field(default=None, pattern=r'^[A-Z]{3}$')
    date: _dt.date | None = None
    text: str | None = Field(default=None, max_length=2000)


# ---------------------------------------------------------------------------
# Reading the model's answer (pure)
# ---------------------------------------------------------------------------

def _norm(text):
    return ' '.join(str(text or '').split())


_AMOUNT = re.compile(r'(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?\s*(k|thousand|m|million|mn)?\b', re.I)
_MULT = {'k': 1000, 'thousand': 1000, 'm': 1000000, 'million': 1000000, 'mn': 1000000}


def stated_amounts(text):
    """Every amount the words state, in minor units ("about $120,000" -> {12000000}; "$55k" -> {5500000})."""
    found = set()
    for whole, part, unit in _AMOUNT.findall(str(text or '')):
        try:
            value = Decimal(whole.replace(',', '') + ('.' + part if part else ''))
        except InvalidOperation:
            continue
        if unit:
            value *= _MULT[unit.lower()]
        found.add(int(value * 100))
    return found


def _amount_minor(value):
    try:
        number = Decimal(str(value).replace(',', '').replace('$', '').strip())
    except (InvalidOperation, ValueError):
        return None
    if number < 0 or number != number.quantize(Decimal('0.01')):
        return None
    return int(number * 100)


_MONTHS = {m: i + 1 for i, m in enumerate(('january february march april may june july august september october '
                                           'november december').split())}
_MONTHS.update({m[:3]: i for m, i in list(_MONTHS.items())})
_MONTHS['sept'] = 9


def exact_date(text):
    """A full day the words state (14 March 2025, March 14, 2025, 2025-03-14, 3/14/2025), or None. A month or a year
    alone is no exact date."""
    t = _norm(text).lower().replace(',', ' ')
    tries = []
    m = re.search(r'\b(\d{4})-(\d{1,2})-(\d{1,2})\b', t)
    if m:
        tries.append((int(m[1]), int(m[2]), int(m[3])))
    m = re.search(r'\b(\d{1,2})/(\d{1,2})/(\d{4})\b', t)
    if m:
        tries.append((int(m[3]), int(m[1]), int(m[2])))
    m = re.search(r'\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?([a-z]+)\.?\s+(\d{4})\b', t)
    if m and m[2] in _MONTHS:
        tries.append((int(m[3]), _MONTHS[m[2]], int(m[1])))
    m = re.search(r'\b([a-z]+)\.?\s+(\d{1,2})(?:st|nd|rd|th)?\s+(\d{4})\b', t)
    if m and m[1] in _MONTHS:
        tries.append((int(m[3]), _MONTHS[m[1]], int(m[2])))
    for year, month, day in tries:
        try:
            return _dt.date(year, month, day).isoformat()
        except ValueError:
            continue
    return None


def month_start(text):
    """The first day of a month the words state with its year (September 2025, Sept. 2025, 2025-09), or None. A
    month alone or a year alone fixes no month."""
    t = _norm(text).lower().replace(',', ' ')
    m = re.search(r'\b([a-z]+)\.?\s+(?:of\s+)?(\d{4})\b', t)
    if m and m[1] in _MONTHS:
        return _dt.date(int(m[2]), _MONTHS[m[1]], 1).isoformat()
    m = re.search(r'\b(\d{4})-(\d{1,2})\b(?!-)', t)
    if m and 1 <= int(m[2]) <= 12:
        return _dt.date(int(m[1]), int(m[2]), 1).isoformat()
    return None


def date_value(date_text, exact=None):
    """What a date point fixes: a full day (precision "day"), the first of a stated month (precision "month"), or no
    date (a month alone, a year alone, a season). The brief's words are kept beside it."""
    day = exact or exact_date(date_text or '')
    if day:
        return dict(date=day, precision='day', date_text=date_text)
    month = month_start(date_text or '')
    return dict(date=month, precision='month' if month else None, date_text=date_text)


def _words(text):
    from services.financial.matter_suggestions import plain
    return plain(text).split()


def clean_items(brief, raw):
    """(items, left_out): the model's items that quote the brief and state only what it states. Everything left out
    is listed with why."""
    text = _norm(brief).casefold()
    brief_words = set(_words(brief))
    items, left = [], []
    listed = raw.get('items') if isinstance(raw, dict) else None
    if not isinstance(listed, list):
        return [], [dict(item=_norm(json.dumps(raw, default=str))[:300], why='The answer held no list of items.')]
    seen = {}
    for position, item in enumerate(listed):
        shown = _norm(json.dumps(item, default=str))[:300]
        if not isinstance(item, dict):
            left.append(dict(item=shown, why='Not an item.'))
            continue
        kind, quote = item.get('kind'), _norm(item.get('quote'))
        if kind not in KINDS:
            left.append(dict(item=shown, why='Not a kind of point Loupe reads from a brief.'))
            continue
        if not quote or quote.casefold() not in text:
            left.append(dict(item=shown, why='Its words are not in the brief.'))
            continue
        out = dict(id=f'i{position + 1}', kind=kind, quote=quote)
        if kind in PERSON_KINDS:
            name = _norm(item.get('name'))
            words = _words(name)
            if not words or not set(words) <= set(_words(quote)):
                left.append(dict(item=shown, why='The name is not written so in the brief.'))
                continue
            described = _norm(item.get('described_as'))
            out.update(name=name, described_as=described if described and set(_words(described)) <= brief_words else None)
            same = (kind, ' '.join(words))
            if same in seen:
                left.append(dict(item=shown, why=f'The same person as point {seen[same]}.'))
                continue
            seen[same] = out['id']
        elif kind == 'date':
            date_text = _norm(item.get('date_text'))
            if not date_text or date_text.casefold() not in quote.casefold():
                left.append(dict(item=shown, why='The date is not written so in the brief.'))
                continue
            role = _norm(item.get('role')).lower() or None
            out.update(what=_norm(item.get('what')) or None, date_text=date_text, exact_date=exact_date(date_text),
                       role=role if role in DATE_ROLES else None)
        elif kind == 'figure':
            minor = _amount_minor(item.get('amount'))
            if minor is None or minor not in stated_amounts(quote):
                left.append(dict(item=shown, why='The amount is not one the brief states.'))
                continue
            currency = str(item.get('currency') or '').upper()
            if not re.fullmatch(r'[A-Z]{3}', currency):
                currency = 'USD' if '$' in quote else None
            out.update(what=_norm(item.get('what')) or None, amount_minor=minor, currency=currency)
        else:
            topic = str(item.get('topic') or '').strip().lower()
            if topic not in TOPICS:
                left.append(dict(item=shown, why='Statements can show this: the money checks answer it.'))
                continue
            same = ('topic', topic)
            if same in seen:
                left.append(dict(item=shown, why=f'The same question as point {seen[same]}.'))
                continue
            seen[same] = out['id']
            out.update(topic=topic, why=_norm(item.get('why')) or TOPICS[topic][1])
        if len(items) >= MAX_ITEMS:
            left.append(dict(item=shown, why=f'More than {MAX_ITEMS} points; the rest were not kept.'))
            continue
        items.append(out)
    owner_item = next((i for i in items if i['kind'] == 'owner'), None)
    trusted_item = next((i for i in items if i['kind'] == 'trusted'), None)
    # A name the brief writes in lower case is a description ("paralegal", "clients"): it reads as "the paralegal".
    # One that already says whose ("her clients") keeps its own words.
    whose = re.compile(r'(?:the|his|her|their|my|our|its|an?)\s', re.I)
    called = lambda item, default: default if not item else (
        item['name'] if item['name'][:1].isupper() or whose.match(item['name']) else 'the ' + item['name'])
    owner = called(owner_item, 'the owner')
    trusted = called(trusted_item, 'the trusted person')
    # Every brief about trusted money turns on permission and agreement, which statements never show: Loupe adds those
    # two questions itself (marked as Loupe's, not the model's) when the model did not list them.
    topics = {i['topic'] for i in items if i['kind'] == 'cannot_answer'}
    for topic, anchor in (('permission', trusted_item), ('consent', owner_item)):
        if topic not in topics and anchor:
            items.append(dict(id=f'l{topic[0]}', kind='cannot_answer', quote=anchor['quote'], topic=topic,
                              why=TOPICS[topic][1], added_by='loupe'))
    for i in items:
        if i['kind'] == 'cannot_answer':
            i['question'] = TOPICS[i['topic']][0].format(owner=owner, trusted=trusted)
    return items, left


WORKLOAD = 'chat'


def model_read(brief, session):
    """(answer, meta): the model's reading of the brief's words alone, through the model policy's chat workload (the
    model chat and Ask use) with Loupe's writing standard. The call's cost is recorded by the model path."""
    from services import writing_standard
    from services.ai_model_policy import get_workload_model
    from services.ai_provider_credentials import get_provider_api_key
    from services.llm_service import LLMExecutionContext
    provider, model_id = get_workload_model(session, WORKLOAD)
    context = LLMExecutionContext(provider, model_id, api_key=get_provider_api_key(session, provider))
    context.system_context = writing_standard.system_prompt(READING_RULES, 'data')
    raw = context.call('Brief:\n' + brief, temperature=0, json_mode=True, timeout=MODEL_TIMEOUT_S)
    return json.loads(raw), dict(provider=provider, model=model_id, usage=context.last_usage)


# ---------------------------------------------------------------------------
# Names in the production
# ---------------------------------------------------------------------------

def _candidates(session, case_id):
    """(names, accounts, rows): every person or business the case names (account holders as printed, identities set
    on payments), the accounts, and the current payments."""
    from services.financial.account_parties import _account_party_state
    from services.financial.matter_suggestions import account_label, current_payments, split_holders
    state = _account_party_state(session, case_id=case_id)
    names = {}
    for account in state['accounts']:
        for holder in split_holders(account.get('holder_as_recorded')):
            names.setdefault(holder, dict(name=holder, party_id=None, accounts=[]))['accounts'].append(account_label(account))
    try:
        parties = M._parties(session, case_id)[0]['parties']
    except Exception:  # noqa: BLE001 - a directory that cannot be read leaves the holders, and the screen says so
        parties = None
    for party in parties or []:
        entry = names.setdefault(party['name'], dict(name=party['name'], party_id=None, accounts=[]))
        entry['party_id'] = party['id']
    return list(names.values()), parties is None, current_payments(session, case_id)


def match_name(name, candidates, rows, plain_rows=None):
    """The people and businesses whose name holds every word of ``name``, each with its accounts and the statement
    lines that print it (full name, or initial and surname), counted; the lines shown are the first few by date."""
    from services.financial.matter_suggestions import _line, _totals, find_form, holder_key, name_forms
    words = set(_words(name)) - {'MR', 'MRS', 'MS', 'MISS', 'DR'}
    if not words:
        return []
    plain_rows = plain_rows if plain_rows is not None else [' '.join(_words(r['description'])) for r in rows]
    found, keys = [], set()
    for candidate in sorted(candidates, key=lambda c: (c['name'].casefold(), c['name'])):
        if not words <= set(_words(candidate['name'])):
            continue
        key = holder_key(candidate['name'])
        if key in keys:
            continue
        keys.add(key)
        forms = name_forms(candidate['name'])[1]
        lines = [_line(r) for r, p in zip(rows, plain_rows) if forms and find_form(forms, p)]
        lines.sort(key=lambda l: (l['date'] or '', l['id']))
        found.append(dict(name=candidate['name'], party_id=candidate['party_id'], accounts=sorted(set(candidate['accounts'])),
                          line_count=len(lines), totals=_totals(lines), lines=lines[:MAX_LINES_SHOWN]))
    return found


# ---------------------------------------------------------------------------
# Views and writes
# ---------------------------------------------------------------------------

def _state(session, case_id, matter_id, lock=False):
    matter = M._matter(session, case_id, matter_id, lock=lock)
    state, history, revision = M._replay(matter, M._events(session, case_id, [matter.id]))
    return matter, state, revision


def _reading_dict(row):
    return dict(id=str(row.id), brief_version=row.brief_version, brief_text=row.brief_text, status=row.status,
                provider=row.provider, model=row.model, items=row.items or [], left_out=row.left_out or [],
                error=row.error, requested_by=row.requested_by_name,
                created_at=row.created_at.isoformat() if row.created_at else None)


def brief_view(session, *, case_id, matter_id, with_matches=True):
    """The matter's brief, its versions, the latest reading with each item's decision, and for each person the
    names in the production that match."""
    matter, state, revision = _state(session, case_id, matter_id)
    readings = list(session.scalars(select(FinancialMatterBriefReading).where(
        FinancialMatterBriefReading.case_id == case_id, FinancialMatterBriefReading.matter_id == matter.id)
        .order_by(FinancialMatterBriefReading.created_at.desc(), FinancialMatterBriefReading.id).limit(1)))
    count = session.scalar(select(func.count()).select_from(FinancialMatterBriefReading).where(
        FinancialMatterBriefReading.case_id == case_id, FinancialMatterBriefReading.matter_id == matter.id))
    brief = state['brief']
    reading = _reading_dict(readings[0]) if readings else None
    decided = {(p['reading_id'], p['item_id']): p for p in state['brief_points']}
    matching_note = None
    if reading:
        people = [i for i in reading['items'] if i['kind'] in PERSON_KINDS]
        if with_matches and people:
            candidates, directory_failed, rows = _candidates(session, case_id)
            plain_rows = [' '.join(_words(r['description'])) for r in rows]
            for item in people:
                item['matches'] = match_name(item['name'], candidates, rows, plain_rows)
            matching_note = (f'Names were matched against {len(candidates):,} account holders and people in the case '
                             f'and {len(rows):,} payments.')
            if directory_failed:
                matching_note += ' The list of people set on payments could not be read, so only account holders were matched.'
        for item in reading['items']:
            point = decided.get((reading['id'], item['id']))
            item['decision'] = point
        reading['current'] = bool(brief) and reading['brief_version'] == brief.get('version')
    return dict(matter_id=str(matter.id), revision=revision, brief=brief, reading=reading, readings=count,
                points=state['brief_points'], kind_labels=KIND_LABELS, limitation=LIMITATION,
                cannot_answer_note=CANNOT_ANSWER_NOTE, matching_note=matching_note)


def read_brief(session, *, case_id, matter_id, actor, reader=None):
    """Ask the model to read the current brief. Stored as the model's reading (or its failure, with why); nothing in
    the matter changes."""
    M._person(actor, 'ask for a reading of the brief')
    matter, state, _ = _state(session, case_id, matter_id)
    brief = state['brief']
    if not brief or not brief.get('text'):
        raise BriefError('Write the brief first.')
    done = session.scalar(select(func.count()).select_from(FinancialMatterBriefReading).where(
        FinancialMatterBriefReading.matter_id == matter.id, FinancialMatterBriefReading.brief_version == brief['version']))
    if done >= MAX_READINGS_PER_VERSION:
        raise BriefError(f'This version of the brief has been read {done} times. Change the brief to read it again.', 429)
    row = FinancialMatterBriefReading(id=uuid.uuid4(), case_id=case_id, matter_id=matter.id, brief_version=brief['version'],
                                      brief_text=brief['text'], requested_by_name=actor.name, requested_by_email=actor.email)
    from postgres.models.cost_record import CostJobType
    from services.ai_costs_service import ai_cost_context
    try:
        # The call's cost is this case's (the AI costs page and any per-case limit count it), asked for by this person.
        with ai_cost_context(job_type=CostJobType.AI_ASSISTANT, case_id=case_id, user_id=actor.user_id,
                             description='Reading of the brief', meter_calls=True):
            answer, meta = reader(brief['text']) if reader else model_read(brief['text'], session)
        items, left = clean_items(brief['text'], answer)
        row.status, row.items, row.left_out = 'read', items, left
        row.provider, row.model, row.usage = meta.get('provider'), meta.get('model'), meta.get('usage')
    except Exception as exc:  # noqa: BLE001 - a failed reading is stored and shown with why; the brief is unchanged
        row.status, row.items, row.left_out = 'failed', [], []
        row.error = ('The model could not read the brief: ' + _norm(str(exc)))[:500]
    session.add(row)
    session.commit()
    return brief_view(session, case_id=case_id, matter_id=matter_id)


def _as_written(item):
    keep = ('quote', 'name', 'described_as', 'what', 'date_text', 'exact_date', 'role', 'amount_minor', 'currency', 'question',
            'why')
    return {k: item[k] for k in keep if item.get(k) is not None}


def decide(session, *, case_id, matter_id, request: ItemDecision, actor):
    """A person's Confirm, Change or Drop on one item. A confirmed or changed person becomes a role on the matter (the
    same person and role already recorded is linked, not added twice). The brief's own words are kept beside any
    change."""
    M._person(actor, 'decide a point of the brief')
    try:
        matter, state, revision = _state(session, case_id, matter_id, lock=True)
        if revision != request.expected_revision:
            raise BriefError('This matter changed. Reload before saving.', 409)
        reading = session.scalar(select(FinancialMatterBriefReading).where(
            FinancialMatterBriefReading.id == request.reading_id, FinancialMatterBriefReading.case_id == case_id,
            FinancialMatterBriefReading.matter_id == matter.id))
        if reading is None:
            raise BriefError('That reading is not on this matter.', 404)
        item = next((i for i in reading.items or [] if i.get('id') == request.item_id), None)
        if item is None:
            raise BriefError('That point is not in the reading.', 404)
        if any(p['reading_id'] == str(reading.id) and p['item_id'] == item['id'] for p in state['brief_points']):
            raise BriefError('That point is already decided.', 409)
        stamp = M._stamp(actor)
        point = dict(id=str(uuid.uuid4()), reading_id=str(reading.id), item_id=item['id'], kind=item['kind'],
                     brief_version=reading.brief_version, decision={'confirm': 'confirmed', 'change': 'changed',
                                                                    'drop': 'dropped'}[request.decision],
                     as_written=_as_written(item), value=None, role_id=None, **stamp)
        words = {'confirm': 'Confirmed', 'change': 'Changed', 'drop': 'Dropped'}[request.decision]
        reason = request.reason.strip() or f'{words} a point of the brief: "{item["quote"][:300]}"'
        reason_kind = 'typed' if request.reason.strip() else 'standard'
        if request.decision != 'drop':
            point['value'] = _value(session, case_id, item, request)
            if item['kind'] in PERSON_KINDS:
                point['role_id'] = _add_role(session, case_id, matter, state, point, actor, reason, reason_kind)
                state = M._replay(matter, M._events(session, case_id, [matter.id]))[0]
        M._write(session, case_id=case_id, matter=matter, part='brief_points', before=state['brief_points'],
                 after=state['brief_points'] + [point], actor=actor, reason=reason, reason_kind=reason_kind)
        session.flush()
        view = M.matter_view(session, case_id, matter)
        session.commit()
        return view
    except Exception:
        session.rollback()
        raise


def _value(session, case_id, item, request):
    kind = item['kind']
    change = request.decision == 'change'
    if kind in PERSON_KINDS:
        role = request.role or kind
        if change and (request.party_id or request.name):
            if request.party_id:
                party = M._parties(session, case_id)[1].get(request.party_id)
                if party is None:
                    raise BriefError('That person or business is not in this case.', 404)
                return dict(role=role, party=dict(id=party['id'], name=party['name']))
            return dict(role=role, party=dict(id=None, name=_norm(request.name)))
        if change and not request.role:
            raise BriefError('Choose the person, or the role, to change.')
        candidates, _, rows = _candidates(session, case_id)
        matches = match_name(item['name'], candidates, rows)
        if len(matches) > 1:
            raise BriefError(f'{len(matches)} names in the production match "{item["name"]}". Choose one with Change.')
        if matches:
            return dict(role=role, party=dict(id=matches[0]['party_id'], name=matches[0]['name']))
        return dict(role=role, party=dict(id=None, name=item['name']))
    if kind == 'figure':
        if change:
            if request.amount_minor is None:
                raise BriefError('Enter the amount.')
            return dict(amount_minor=request.amount_minor, currency=request.currency or item.get('currency'))
        return dict(amount_minor=item['amount_minor'], currency=item.get('currency'))
    if kind == 'date':
        if change:
            if request.date is None and not request.text:
                raise BriefError('Enter the date.')
            if request.date:
                return dict(date=request.date.isoformat(), precision='day', date_text=_norm(request.text) or None)
            return date_value(_norm(request.text) or None)
        return date_value(item['date_text'], item.get('exact_date'))
    if change:
        if not _norm(request.text):
            raise BriefError('Write the question.')
        return dict(question=_norm(request.text))
    return dict(question=item['question'])


def _add_role(session, case_id, matter, state, point, actor, reason, reason_kind):
    value = point['value']
    party = value['party']
    same = next((r for r in state['roles'] if r['role'] == value['role']
                 and r['party']['name'].casefold() == party['name'].casefold()), None)
    if same:
        return same['id']
    role = dict(id=str(uuid.uuid4()), role=value['role'], party=party, label=point['as_written'].get('described_as'),
                effective_from=None, effective_to=None, sources=[], basis='brief', suggestion_id=None,
                brief_point_id=point['id'], **M._stamp(actor))
    M._write(session, case_id=case_id, matter=matter, part='roles', before=state['roles'], after=state['roles'] + [role],
             actor=actor, reason=reason, reason_kind=reason_kind)
    session.flush()
    return role['id']
