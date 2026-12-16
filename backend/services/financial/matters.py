"""Whose money a case is about (fraud plan U1): matters a person builds, replayed from the case decision ledger.

A matter records, as a person's entries:

* the investigator's brief, every version kept (services.financial.matter_brief reads it into suggestions);
* roles: whose money it was (owner), who was trusted with it (trusted), who else benefited (beneficiary);
* a kind per account (the owner's; the trusted person's own; under the trusted person's control; held in several
  names; holds several people's money);
* authority items entered from a produced document with its file and page, or marked "not in the production";
* connections a person confirmed from Loupe's suggestions (a shared address, a name on credit lines);
* the points of the brief a person confirmed, changed or dropped;
* the lines of a loss figure or schedule someone else stated, exactly as stated, with its document (``stated``).

There is no kind of case. The main checks run on every case; a fact entered from a document (agreed pay, allowed
gifts, an approval limit, the date access ended, an event in the owner's life) or an account kind a person set (held
in several names, holds several people's money) switches on the rest (``case_checks``).

Each change is one ``adjudications`` row on the matter (decision ``set_matter``) holding the part before and after,
written before anything else; the state is their replay, so nothing is overwritten and the history is the ledger.
Only a person writes a matter: a model's or the System's actor is refused (services.financial.model_work), so no
role or authority item exists that a person did not set. Loupe's suggestions live in
services.financial.matter_suggestions and enter a matter only through ``confirm_suggestion`` here.

Later units (leads, money reaching the trusted circle, paid for the trusted person, before and after, several
owners' money) read ``matter_view`` and ``case_checks``; nothing here computes a lead or a total.
"""
from __future__ import annotations

import datetime as _dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select

from postgres.models.enums import AdjudicationDecision, AdjudicationSubject
from postgres.models.financial_matters import FinancialMatter

PARTS = ('title', 'relationship', 'roles', 'accounts', 'authority', 'connections', 'brief', 'brief_points', 'owed', 'stated')
# Parts kept only as history: replayed so the history stays whole, never shown as state or read by a check.
HISTORY_ONLY = ('relationship',)
LIMIT_ITEMS = 200
LIMIT_EVENTS = 5000
BRIEF_MAX = 20000

# A relationship (kind of case) was chosen per matter until 14 Dec 2026. It is gone: the main checks run on every
# case and a fact from a document switches on the rest. Matters that stored one keep it in their history; nothing
# reads it (test_financial_matters: test_no_code_path_reads_the_relationship).
ROLES = {
    'owner': 'Whose money it was',
    'trusted': 'Trusted with it',
    'beneficiary': 'Who else benefited',
}
ACCOUNT_KINDS = {
    'owner': "The owner's account",
    'trusted_own': "The trusted person's own account",
    'trusted_control': "Under the trusted person's control",
    'joint': 'Held in several names',
    'pooled': "Holds several people's money",
}
AUTHORITY_KINDS = {
    'dates': 'Dates of authority',
    'allowed_pay': 'Agreed pay to the trusted person',
    'allowed_gifts': 'Gifts allowed',
    'approval_limit': 'Approval limit',
    'expected_receipts': 'Expected receipts (dues, fees)',
    'life_event': "An event in the owner's life",
}
LIFE_EVENTS = {
    'moved_into_care': 'Moved into care',
    'hospitalised': 'Went into hospital',
    'died': 'Died',
    'other': 'Other event',
}
CADENCES = {'once': 'once', 'weekly': 'a week', 'fortnightly': 'every two weeks', 'monthly': 'a month', 'quarterly': 'a quarter',
            'yearly': 'a year'}

# What each check needs from the matter. The main checks run on every case; ``needs`` are the parts of the matter
# without which a check has nothing to read. Nothing here says a check has run or found anything.
NEEDS = {
    'owner': 'whose money it was',
    'trusted': 'who was trusted with it',
    'owner_account': "the owner's accounts",
    'trusted_account': "the trusted person's own accounts",
    'dates': 'the date the access began',
    'owed': 'what is owed to each person',
}
CORE_TESTS = [
    ('reaching', 'Money reaching the trusted person and others who benefited', ('owner', 'trusted', 'owner_account')),
    ('paid_for', 'Payments from the owner that paid for the trusted person', ('owner_account', 'trusted_account')),
    ('before_after', 'Before and after the date the access began', ('owner_account', 'dates')),
    ('cash', "Cash taken out of the owner's accounts", ('owner_account',)),
    ('no_source', "Deposits into the trusted person's accounts with no source in the records", ('trusted_account',)),
    ('balances', "The owner's balance beside the trusted person's", ('owner_account', 'trusted_account')),
    ('other_names', "Credits paid under another person's name", ('owner_account',)),
    ('counted_once', 'Each sum counted once', ('owner_account',)),
    # U6 screening checks (services.financial.screening_checks): no fact needed; weekend and personal-type spending read
    # only accounts whose printed holder names a business or organisation, and say so when there is none.
    ('round_amounts', 'Round amounts to people', ('owner_account',)),
    ('same_amount', 'The same payee paid the same amount within days', ('owner_account',)),
    ('check_numbers', 'Check numbers: repeated, outside the run, or missing', ('owner_account',)),
    ('weekend', 'Weekend card spending on a business or organisation account', ('owner_account',)),
    ('personal_type', 'Personal-type spending on a business or organisation account', ('owner_account',)),
    ('cash_share', 'Cash share of deposits before, during and after the access', ('owner_account', 'dates')),
]
# Checks a fact switches on: (key, label, what switches it on, needs). A fact is an authority item entered from a
# document (an item marked "not in the production" is no fact) or an account kind a person set.
FACT_TESTS = [
    ('under_limit', 'Payments just under the approval limit, and split payments', ('authority', 'approval_limit'), ('owner_account',)),
    ('agreed_pay', 'Payments to the trusted person against the agreed pay', ('authority', 'allowed_pay'), ('trusted',)),
    ('gifts', "Gifts against the owner's habit before the date", ('authority', 'allowed_gifts'), ('owner_account', 'dates')),
    ('collections', 'Collections against deposits', ('authority', 'expected_receipts'), ('owner_account',)),
    ('after_end', 'Activity after the access ended', ('authority_end', 'dates'), ('owner_account',)),
    ('after_event', "Spending and cash after the event in the owner's life", ('authority', 'life_event'), ('owner_account',)),
    ('contribution', "Each holder's net contribution to an account held in several names", ('account', 'joint'), ()),
    ('owed', "What is owed to each person whose money an account holds, and any shortfall", ('account', 'pooled'), ('owed',)),
]
FACT_WORDS = {
    ('authority', 'approval_limit'): 'an approval limit',
    ('authority', 'allowed_pay'): 'agreed pay',
    ('authority', 'expected_receipts'): 'expected receipts',
    ('authority', 'allowed_gifts'): 'the gifts allowed',
    ('authority_end', 'dates'): 'the date the access ended',
    ('authority', 'life_event'): "an event in the owner's life",
    ('account', 'joint'): 'an account held in several names',
    ('account', 'pooled'): "an account that holds several people's money",
}


class MatterError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------

class PageSource(BaseModel):
    """A page of a produced file in the case: a statement, a power of attorney, a court order, a letter."""
    model_config = ConfigDict(extra='forbid')
    evidence_file_id: uuid.UUID
    page: int = Field(ge=1, le=100000, strict=True)
    note: str | None = Field(default=None, max_length=500)


class PartyChoice(BaseModel):
    model_config = ConfigDict(extra='forbid')
    party_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode='after')
    def one(self):
        if (self.party_id is None) == (self.name is None or not self.name.strip()):
            raise ValueError('Choose a person or business from the list, or type a name.')
        return self


class RoleInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    role: Literal['owner', 'trusted', 'beneficiary']
    party: PartyChoice
    label: str | None = Field(default=None, max_length=120)
    effective_from: _dt.date | None = None
    effective_to: _dt.date | None = None
    sources: list[PageSource] = Field(default_factory=list, max_length=20)

    @model_validator(mode='after')
    def dates(self):
        if self.effective_from and self.effective_to and self.effective_from > self.effective_to:
            raise ValueError('The end date must follow the start date.')
        return self


class AccountKindInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    account_id: uuid.UUID
    kind: Literal['owner', 'trusted_own', 'trusted_control', 'joint', 'pooled'] | None


class AuthorityInput(BaseModel):
    """One authority item. Every item names its document page, or says the document is not in the production."""
    model_config = ConfigDict(extra='forbid')
    kind: Literal['dates', 'allowed_pay', 'allowed_gifts', 'approval_limit', 'life_event', 'expected_receipts']
    source: PageSource | None = None
    not_in_production: bool = False
    note: str | None = Field(default=None, max_length=2000)
    # dates
    date_from: _dt.date | None = None
    date_to: _dt.date | None = None
    what: str | None = Field(default=None, max_length=200)
    # allowed_pay, approval_limit, allowed_gifts (cap): integer minor units, never a float
    amount_minor: int | None = Field(default=None, ge=0, le=10 ** 15, strict=True)
    currency: str | None = Field(default=None, pattern=r'^[A-Z]{3}$')
    cadence: Literal['once', 'weekly', 'fortnightly', 'monthly', 'quarterly', 'yearly'] | None = None
    # allowed_gifts
    habit_before_date: bool = False
    # life_event
    event: Literal['moved_into_care', 'hospitalised', 'died', 'other'] | None = None

    @model_validator(mode='after')
    def complete(self):
        if self.source is None and not self.not_in_production:
            raise ValueError('Name the document and page this comes from, or mark it as not in the production.')
        if self.source is not None and self.not_in_production:
            raise ValueError('Choose a document page or "not in the production", not both.')
        if self.kind == 'dates':
            if not (self.date_from or self.date_to):
                raise ValueError('Enter the date the authority began, ended, or both.')
            if self.date_from and self.date_to and self.date_from > self.date_to:
                raise ValueError('The end date must follow the start date.')
        if self.kind in ('allowed_pay', 'approval_limit', 'expected_receipts'):
            if self.amount_minor is None or not self.currency:
                raise ValueError('Enter the amount and its currency.')
        if self.kind == 'expected_receipts' and self.cadence not in ('monthly', 'quarterly', 'yearly'):
            raise ValueError('Say whether the receipts are expected each month, quarter or year.')
        if self.kind == 'expected_receipts' and self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError('The end date must follow the start date.')
        if self.kind == 'allowed_pay' and not self.cadence:
            raise ValueError('Say how often the pay is due.')
        if self.kind == 'allowed_gifts' and self.amount_minor is None and not self.habit_before_date:
            raise ValueError("Enter the cap on gifts, or choose gifts of the kind the owner made before the date.")
        if self.kind == 'allowed_gifts' and self.amount_minor is not None and not self.currency:
            raise ValueError('Enter the currency of the cap.')
        if self.kind == 'life_event' and (not self.event or not self.date_from):
            raise ValueError('Choose the event and its date.')
        return self


OWED_KINDS = ('owner', 'opening', 'entitlement', 'line')
ENTITLEMENT_WHAT = {'fee': 'Fee', 'costs': 'Costs repaid', 'other': 'Other entitlement'}


class OwedInput(BaseModel):
    """One entry of what is owed on an account holding several people's money or held in several names (fraud plan
    U7): an owner, an amount held for an owner at a date, a fee or cost from a document, or a statement line
    attributed to an owner. Amounts are integer minor units, never a float."""
    model_config = ConfigDict(extra='forbid')
    kind: Literal['owner', 'opening', 'entitlement', 'line']
    account_id: uuid.UUID
    owner_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    reference: str | None = Field(default=None, max_length=200)
    amount_minor: int | None = Field(default=None, gt=0, le=10 ** 15, strict=True)
    currency: str | None = Field(default=None, pattern=r'^[A-Z]{3}$')
    date: _dt.date | None = None
    what: Literal['fee', 'costs', 'other'] | None = None
    transaction_id: uuid.UUID | None = None
    role: Literal['received', 'paid'] | None = None
    source: PageSource | None = None
    not_in_production: bool = False
    note: str | None = Field(default=None, max_length=2000)
    suggestion_id: str | None = Field(default=None, max_length=64)

    @model_validator(mode='after')
    def complete(self):
        if self.source is not None and self.not_in_production:
            raise ValueError('Choose a document page or "not in the production", not both.')
        if self.kind == 'owner':
            if not (self.name and self.name.strip()):
                raise ValueError('Enter the owner\'s name.')
        elif self.owner_id is None:
            raise ValueError('Choose the owner.')
        if self.kind in ('opening', 'entitlement'):
            if self.amount_minor is None or not self.currency or self.date is None:
                raise ValueError('Enter the amount, its currency and its date.')
            if self.source is None and not self.not_in_production:
                raise ValueError('Name the document and page this comes from, or mark it as not in the production.')
        if self.kind == 'entitlement' and not self.what:
            raise ValueError('Say whether this is a fee, costs repaid or another entitlement.')
        if self.kind == 'line' and (self.transaction_id is None or self.role is None):
            raise ValueError('Choose the statement line and whether it was received for the owner or paid to them.')
        return self


class StatedInput(BaseModel):
    """One line of a loss figure or schedule someone else stated (fraud plan U1B H), kept exactly as stated: nothing
    rounds, corrects or splits it. Its test against the records is services.financial.stated_loss (U9)."""
    model_config = ConfigDict(extra='forbid')
    text: str = Field(min_length=1, max_length=500)
    amount_minor: int = Field(gt=0, le=10 ** 15, strict=True)
    currency: str = Field(pattern=r'^[A-Z]{3}$')
    date_from: _dt.date | None = None
    date_to: _dt.date | None = None
    source: PageSource | None = None
    not_in_production: bool = False

    @model_validator(mode='after')
    def complete(self):
        if not self.text.strip():
            raise ValueError('Say what the figure is for.')
        if self.source is None and not self.not_in_production:
            raise ValueError('Name the document and page the figure comes from, or mark it as not in the production.')
        if self.source is not None and self.not_in_production:
            raise ValueError('Choose a document page or "not in the production", not both.')
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError('The end date must follow the start date.')
        return self


class MatterChange(BaseModel):
    """One change to one part of a matter, against the revision the person saw."""
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0, strict=True)
    reason: str = Field(min_length=1, max_length=4000)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    brief: str | None = Field(default=None, min_length=1, max_length=BRIEF_MAX)
    add_role: RoleInput | None = None
    remove_role: uuid.UUID | None = None
    account_kind: AccountKindInput | None = None
    add_authority: AuthorityInput | None = None
    remove_authority: uuid.UUID | None = None
    remove_connection: uuid.UUID | None = None
    # What is owed on an account holding several people's money (fraud plan U7). ``add_owed_many`` writes several
    # entries as one decision (a person confirming several of Loupe's suggestions at once).
    add_owed: OwedInput | None = None
    add_owed_many: list[OwedInput] | None = Field(default=None, min_length=1, max_length=200)
    remove_owed: uuid.UUID | None = None
    link_owed: tuple[uuid.UUID, uuid.UUID] | None = None  # (entitlement entry, the payment that took it)
    # The lines of a stated figure or loss schedule (fraud plan U1B H), several as one decision.
    add_stated: list[StatedInput] | None = Field(default=None, min_length=1, max_length=LIMIT_ITEMS)
    remove_stated: uuid.UUID | None = None

    @model_validator(mode='after')
    def one_change(self):
        chosen = [k for k in ('title', 'brief', 'add_role', 'remove_role', 'account_kind', 'add_authority',
                              'remove_authority', 'remove_connection', 'add_owed', 'add_owed_many', 'remove_owed',
                              'link_owed', 'add_stated', 'remove_stated') if getattr(self, k) is not None]
        if len(chosen) != 1:
            raise ValueError('Make one change at a time.')
        if not self.reason.strip():
            raise ValueError('Say why.')
        return self


class NewMatter(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str | None = Field(default=None, min_length=1, max_length=200)
    reason: str = Field(default='Started a matter', min_length=1, max_length=4000)


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------

def _empty(matter):
    return dict(title=matter.title, relationship=None, roles=[], accounts=[], authority=[], connections=[], brief=None,
                brief_points=[], owed=[], stated=[])


def _events(session, case_id, matter_ids):
    from postgres.models.financial import AdjudicationEvent as E
    if not matter_ids:
        return []
    rows = list(session.scalars(select(E).where(
        E.case_id == case_id, E.subject_type == AdjudicationSubject.matter.value, E.subject_id.in_(matter_ids))
        .order_by(E.subject_id, E.subject_sequence).limit(LIMIT_EVENTS + 1)))
    if len(rows) > LIMIT_EVENTS:
        raise MatterError(f'More than {LIMIT_EVENTS:,} matter decisions; no incomplete history was returned.', 409)
    return rows


def _replay(matter, events):
    """(state, history, revision). A history that does not replay (a before that disagrees with the state) is
    refused rather than shown, as account party history is."""
    state, history = _empty(matter), []
    for event in events:
        if event.decision != AdjudicationDecision.set_matter.value:
            continue
        before, after = event.before or {}, event.after or {}
        if set(before) != set(after) or len(after) != 1 or next(iter(after)) not in PARTS:
            raise MatterError('Matter history is malformed.', 409)
        part = next(iter(after))
        if before[part] != state[part]:
            raise MatterError('Matter history cannot be replayed consistently.', 409)
        state[part] = after[part]
        history.append(dict(id=str(event.id), sequence=event.subject_sequence, part=part, before=before[part],
                            after=after[part], reason=event.reason, reason_kind=event.reason_kind,
                            actor=event.actor_name, actor_email=event.actor_email,
                            recorded_at=event.created_at.isoformat() if event.created_at else None))
    return state, history, len(history)


def _person(actor, what):
    from services.financial.model_work import ModelWorkError, require_person
    try:
        require_person(actor, what)
    except ModelWorkError as exc:
        raise MatterError(str(exc), exc.status_code) from exc
    origin = getattr(actor, 'origin', None)
    if origin:
        raise MatterError('Only a person can ' + what + '.', 403)


def _matter(session, case_id, matter_id, lock=False):
    query = select(FinancialMatter).where(FinancialMatter.id == matter_id, FinancialMatter.case_id == case_id)
    matter = session.scalar(query.with_for_update() if lock else query)
    if matter is None:
        raise MatterError('Matter not found in this case.', 404)
    return matter


def _check_source(session, case_id, source):
    if source is None:
        return None
    from postgres.models.evidence import EvidenceFile
    found = session.scalar(select(EvidenceFile).where(EvidenceFile.id == source.evidence_file_id,
                                                      EvidenceFile.case_id == case_id))
    if found is None:
        raise MatterError('That document is not in this case.', 404)
    pages = getattr(found, 'page_count', None)
    if isinstance(pages, int) and pages > 0 and source.page > pages:
        raise MatterError(f'That document has {pages} pages.')
    return dict(evidence_file_id=str(found.id), page=source.page, file=found.original_filename or 'File',
                note=(source.note or '').strip() or None)


def _parties(session, case_id):
    """The case's people and businesses: account holders and identities set on payments. Read without the
    directory's ownership review and source lists, which take minutes on a large case and are not needed here."""
    from services.financial.account_parties import _account_party_state
    from services.financial.counterparty_parties import payment_party_choices
    parties = payment_party_choices(session, case_id=case_id, known_parties=_account_party_state(session, case_id=case_id)['parties'])
    listed = sorted(parties.values(), key=lambda p: (p['name'].casefold(), p['id']))
    return dict(parties=listed), {p['id']: p for p in listed}


def list_parties(session, *, case_id):
    """People and businesses of the case to choose from when adding a role (id and name)."""
    listed = _parties(session, case_id)[0]['parties']
    return dict(case_id=str(case_id), parties=[dict(id=p['id'], name=p['name']) for p in listed])


MAX_LISTED_ACCOUNTS = 1000


def case_accounts(session, case_id):
    """The case's saved accounts (id and label: holder, bank, number as printed), for giving each a kind."""
    from postgres.models.financial import FinancialAccount
    rows = session.execute(select(FinancialAccount.id, FinancialAccount.holder_name, FinancialAccount.institution_name,
                                  FinancialAccount.identifier_as_printed)
                           .where(FinancialAccount.case_id == case_id)
                           .order_by(FinancialAccount.holder_name, FinancialAccount.institution_name,
                                     FinancialAccount.identifier_as_printed, FinancialAccount.id)
                           .limit(MAX_LISTED_ACCOUNTS + 1)).all()
    listed = [dict(id=str(r.id), label=' · '.join(v for v in (r.holder_name, r.institution_name, r.identifier_as_printed) if v) or 'Account')
              for r in rows[:MAX_LISTED_ACCOUNTS]]
    total = len(rows) if len(rows) <= MAX_LISTED_ACCOUNTS else session.scalar(
        select(func.count()).select_from(FinancialAccount).where(FinancialAccount.case_id == case_id))
    return dict(accounts=listed, total=total, shown=len(listed))


def _stamp(actor):
    return dict(set_by=actor.name, set_by_email=actor.email, set_at=_dt.datetime.now(_dt.timezone.utc).isoformat())


def _write(session, *, case_id, matter, part, before, after, actor, reason, reason_kind='typed'):
    from services.financial.decisions import record
    if before == after:
        raise MatterError('Nothing changed.')
    if isinstance(after, list) and len(after) > LIMIT_ITEMS:
        raise MatterError(f'A matter holds at most {LIMIT_ITEMS} entries of one kind.')
    return record(session, case_id=case_id, subject=matter, subject_type=AdjudicationSubject.matter,
                  decision=AdjudicationDecision.set_matter, reason=reason.strip(), actor=actor,
                  before={part: before}, after={part: after}, reason_kind=reason_kind)


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

def _needs_met(state):
    kinds = {a['kind'] for a in state['accounts']}
    roles = {r['role'] for r in state['roles']}
    starts = [a for a in state['authority'] if a['kind'] == 'dates' and a.get('date_from') and not a.get('not_in_production')]
    owed = any(o.get('kind') == 'owner' for o in state.get('owed') or [])
    return dict(owner='owner' in roles, trusted='trusted' in roles, owner_account=bool(kinds & {'owner', 'joint', 'pooled'}),
                trusted_account='trusted_own' in kinds, dates=bool(starts), owed=owed)


def _authority_fact(item, kind):
    """The words for one authority item a check reads, with its document."""
    money = lambda m: _money_text(m, item.get('currency'))
    if kind == 'approval_limit':
        text = 'Approval limit ' + money(item.get('amount_minor'))
    elif kind == 'expected_receipts':
        text = (f"Expected receipts {money(item.get('amount_minor'))} {CADENCES.get(item.get('cadence') or '', '')}".strip()
                + (f" ({item['what']})" if item.get('what') else ''))
    elif kind == 'allowed_pay':
        text = f"Agreed pay {money(item.get('amount_minor'))} {CADENCES.get(item.get('cadence') or '', '')}".strip()
    elif kind == 'allowed_gifts':
        parts = []
        if item.get('amount_minor') is not None:
            parts.append('up to ' + money(item['amount_minor']))
        if item.get('habit_before_date'):
            parts.append('of the kind the owner made before the date')
        text = 'Gifts allowed ' + ', '.join(parts)
    elif kind == 'dates':
        text = f"Access ended {item.get('date_to')}" + (f" ({item['what']})" if item.get('what') else '')
    else:
        text = f"{LIFE_EVENTS.get(item.get('event') or '', 'Event')} on {item.get('date_from')}"
    return dict(text=text, source=item.get('source'), authority_id=item.get('id'))


def _money_text(minor, currency):
    if minor is None:
        return ''
    from services.financial.judgements import money
    return money(int(minor), currency or '')


def _facts(state, switch, accounts=None):
    """The facts in the matter that switch a check on: entered from a document, or an account kind a person set."""
    where, kind = switch
    if where in ('authority', 'authority_end'):
        found = [a for a in state['authority'] if a['kind'] == kind and not a.get('not_in_production')
                 and (where == 'authority' or a.get('date_to'))]
        return [_authority_fact(a, kind) for a in found]
    labels = {a['id']: a['label'] for a in (accounts or [])}
    return [dict(text=f"{labels.get(a['account_id'], 'An account')}: {ACCOUNT_KINDS[kind].lower()}", source=None,
                 account_id=a['account_id'], set_by=a.get('set_by'))
            for a in state['accounts'] if a['kind'] == kind]


def case_checks(state, accounts=None):
    """The checks on every case, and the checks a fact switches on, each with the fact and its document or "none in
    the documents". Only the matter's facts decide; a brief never adds or removes a check."""
    met = _needs_met(state)
    every = []
    for key, label, needs in CORE_TESTS:
        missing = [NEEDS[n] for n in needs if not met.get(n)]
        every.append(dict(key=key, label=label, group='every', on=True, needs=[NEEDS[n] for n in needs],
                          missing=missing, ready=not missing, facts=[], switched_by=None))
    by_fact = []
    for key, label, switch, needs in FACT_TESTS:
        facts = _facts(state, switch, accounts)
        missing = [NEEDS[n] for n in needs if not met.get(n)]
        by_fact.append(dict(key=key, label=label, group='fact', on=bool(facts), needs=[NEEDS[n] for n in needs],
                            missing=missing, ready=bool(facts) and not missing, facts=facts,
                            switched_by=FACT_WORDS[switch]))
    return dict(tests=every + by_fact,
                note='The checks on every case run whatever the brief says. A check below the line switches on only '
                     'from a fact entered from a document or an account kind you set. Nothing on this list is a finding.')


def _mark_brief_roles(state):
    """A role a person confirmed from a point of an earlier version of the brief stays (a person decided it) and says
    so, with the version, so it can be removed where the brief changed. A date point stored before dates kept their
    month gets the same reading a new one gets (the stored words are unchanged). Copies only: the replayed dicts are
    the stored history's."""
    from services.financial.matter_brief import date_value
    current = (state.get('brief') or {}).get('version')
    points = []
    for point in state.get('brief_points') or []:
        value = point.get('value') or {}
        if point.get('kind') == 'date' and value and 'precision' not in value:
            point = {**point, 'value': {**value, **date_value(value.get('date_text'), value.get('date'))}}
        points.append(point)
    by_id = {p['id']: p for p in points}
    roles = []
    for role in state.get('roles') or []:
        point = by_id.get(role.get('brief_point_id')) if role.get('basis') == 'brief' else None
        roles.append({**role, 'brief_version': point.get('brief_version') if point else None,
                      'from_earlier_brief': bool(point and current and point.get('brief_version') != current)})
    state['brief_points'], state['roles'] = points, roles


def matter_view(session, case_id, matter, events=None, accounts=None):
    events = _events(session, case_id, [matter.id]) if events is None else events
    state, history, revision = _replay(matter, events)
    for part in HISTORY_ONLY:
        state.pop(part, None)
    if accounts is None:
        accounts = case_accounts(session, case_id)['accounts']
    _mark_brief_roles(state)
    versions = [dict(version=i + 1, text=(h['after'] or {}).get('text'), set_by=h['actor'], set_by_email=h['actor_email'],
                     set_at=h['recorded_at'], reason=h['reason'])
                for i, h in enumerate(x for x in history if x['part'] == 'brief' and x['after'])]
    return dict(id=str(matter.id), case_id=str(case_id), revision=revision, created_at=matter.created_at.isoformat()
                if matter.created_at else None, created_by=matter.created_by_name, **state,
                brief_versions=versions, tests=case_checks(state, accounts), history=history)


def list_matters(session, *, case_id):
    matters = list(session.scalars(select(FinancialMatter).where(FinancialMatter.case_id == case_id)
                                   .order_by(FinancialMatter.created_at, FinancialMatter.id).limit(101)))
    if len(matters) > 100:
        raise MatterError('More than 100 matters in this case; no incomplete list was returned.', 409)
    events = _events(session, case_id, [m.id for m in matters])
    by = {}
    for event in events:
        by.setdefault(event.subject_id, []).append(event)
    listed = case_accounts(session, case_id)
    return dict(case_id=str(case_id), matters=[matter_view(session, case_id, m, by.get(m.id, []), listed['accounts'])
                                               for m in matters],
                case_accounts=listed,
                choices=dict(roles=ROLES, account_kinds=ACCOUNT_KINDS,
                             authority_kinds=AUTHORITY_KINDS, life_events=LIFE_EVENTS, cadences=CADENCES))


def find_files(session, *, case_id, q='', limit=50):
    """Files of the case whose name contains ``q`` (a document to cite for an authority item), with the total, so a
    clipped list says it is clipped."""
    from postgres.models.evidence import EvidenceFile
    query = select(EvidenceFile.id, EvidenceFile.original_filename).where(EvidenceFile.case_id == case_id)
    words = [w for w in str(q or '').split() if w][:5]
    for word in words:
        query = query.where(EvidenceFile.original_filename.ilike('%' + word.replace('%', '').replace('_', '') + '%'))
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    rows = session.execute(query.order_by(EvidenceFile.original_filename, EvidenceFile.id).limit(limit)).all()
    return dict(files=[dict(id=str(r.id), name=r.original_filename) for r in rows], total=total, shown=len(rows))


# ---------------------------------------------------------------------------
# Writes (a person only)
# ---------------------------------------------------------------------------

def new_matter(session, *, case_id, title, actor):
    """Add a matter's row without committing (create_matter, and services.financial.ways_in.start)."""
    from postgres.models.case import Case
    if session.scalar(select(Case.id).where(Case.id == case_id).with_for_update()) is None:
        raise MatterError('Case not found.', 404)
    count = len(list(session.scalars(select(FinancialMatter.id).where(FinancialMatter.case_id == case_id))))
    if count >= 100:
        raise MatterError('A case holds at most 100 matters.')
    matter = FinancialMatter(id=uuid.uuid4(), case_id=case_id, title=(title or f'Matter {count + 1}').strip(),
                             created_by_name=actor.name, created_by_email=actor.email)
    session.add(matter)
    session.flush()
    return matter


def create_matter(session, *, case_id, request: NewMatter, actor):
    _person(actor, 'start a matter')
    try:
        matter = new_matter(session, case_id=case_id, title=request.title, actor=actor)
        view = matter_view(session, case_id, matter)
        session.commit()
        return view
    except Exception:
        session.rollback()
        raise


def change_matter(session, *, case_id, matter_id, request: MatterChange, actor):
    _person(actor, 'change a matter')
    try:
        matter = _matter(session, case_id, matter_id, lock=True)
        state, _, revision = _replay(matter, _events(session, case_id, [matter.id]))
        if revision != request.expected_revision:
            raise MatterError('This matter changed. Reload before saving.', 409)
        suggestions = None
        items = request.add_owed_many or ([request.add_owed] if request.add_owed is not None else [])
        if any(i.suggestion_id for i in items):
            from services.financial.several_owners import suggestions_now
            suggestions = suggestions_now(session, case_id, matter_view(session, case_id, matter))
        part, after = _apply(session, case_id, state, request, actor, suggestions=suggestions)
        _write(session, case_id=case_id, matter=matter, part=part, before=state[part], after=after, actor=actor,
               reason=request.reason)
        # The row keeps the title it was started with; the current title is the replay (so the history replays).
        session.flush()
        view = matter_view(session, case_id, matter)
        session.commit()
        return view
    except Exception:
        session.rollback()
        raise


def _apply(session, case_id, state, request, actor, suggestions=None):
    stamp = _stamp(actor)
    if request.title is not None:
        return 'title', request.title.strip()
    if request.brief is not None:
        text = request.brief.strip()
        if state['brief'] and state['brief'].get('text') == text:
            raise MatterError('The brief is unchanged.')
        version = (state['brief'] or {}).get('version', 0) + 1
        return 'brief', dict(text=text, version=version, **stamp)
    if request.add_role is not None:
        role = request.add_role
        if role.party.party_id is not None:
            party = _parties(session, case_id)[1].get(str(role.party.party_id))
            if party is None:
                raise MatterError('That person or business is not in this case.', 404)
            party = dict(id=party['id'], name=party['name'])
        else:
            party = dict(id=None, name=' '.join(role.party.name.split()))
        same = [r for r in state['roles'] if r['role'] == role.role and r['party']['name'].casefold() == party['name'].casefold()
                and r['party'].get('id') == party['id']]
        if same:
            raise MatterError('That role is already recorded.')
        sources = [_check_source(session, case_id, s) for s in role.sources]
        item = dict(id=str(uuid.uuid4()), role=role.role, party=party, label=(role.label or '').strip() or None,
                    effective_from=role.effective_from.isoformat() if role.effective_from else None,
                    effective_to=role.effective_to.isoformat() if role.effective_to else None,
                    sources=sources, basis='source' if sources else 'investigator_knowledge', suggestion_id=None, **stamp)
        return 'roles', state['roles'] + [item]
    if request.remove_role is not None:
        kept = [r for r in state['roles'] if r['id'] != str(request.remove_role)]
        if len(kept) == len(state['roles']):
            raise MatterError('That role is no longer recorded.', 409)
        return 'roles', kept
    if request.account_kind is not None:
        from postgres.models.financial import FinancialAccount
        choice = request.account_kind
        account = session.scalar(select(FinancialAccount).where(FinancialAccount.id == choice.account_id,
                                                                FinancialAccount.case_id == case_id))
        if account is None:
            raise MatterError('That account is not in this case.', 404)
        kept = [a for a in state['accounts'] if a['account_id'] != str(account.id)]
        if choice.kind is None:
            if len(kept) == len(state['accounts']):
                raise MatterError('That account has no kind recorded.')
            return 'accounts', kept
        return 'accounts', kept + [dict(account_id=str(account.id), kind=choice.kind, suggestion_id=None, **stamp)]
    if request.add_authority is not None:
        item = request.add_authority
        source = _check_source(session, case_id, item.source)
        data = item.model_dump(mode='json', exclude={'source'})
        data = {k: v for k, v in data.items() if v not in (None, False) or k == 'not_in_production'}
        return 'authority', state['authority'] + [dict(id=str(uuid.uuid4()), source=source, **data, **stamp)]
    if request.add_owed is not None or request.add_owed_many is not None:
        return 'owed', _add_owed(session, case_id, state, request.add_owed_many or [request.add_owed], stamp,
                                 suggestions or {})
    if request.remove_owed is not None:
        target = str(request.remove_owed)
        if not any(o['id'] == target for o in state['owed']):
            raise MatterError('That entry is no longer recorded.', 409)
        if any(o.get('owner_id') == target for o in state['owed']):
            raise MatterError('Remove the amounts and lines of this owner first.', 409)
        return 'owed', [o for o in state['owed'] if o['id'] != target]
    if request.link_owed is not None:
        entitlement, payment = (str(x) for x in request.link_owed)
        found = next((o for o in state['owed'] if o['id'] == entitlement and o['kind'] == 'entitlement'), None)
        if found is None:
            raise MatterError('That fee or cost is no longer recorded.', 409)
        _check_payment(session, case_id, request.link_owed[1])
        if any(o.get('transaction_id') == payment and o['id'] != entitlement for o in state['owed']):
            raise MatterError('That payment is already linked or attributed. Remove that entry first.', 409)
        return 'owed', [dict(o, transaction_id=payment, linked_by=stamp['set_by'], linked_at=stamp['set_at'])
                        if o['id'] == entitlement else o for o in state['owed']]
    if request.add_stated is not None:
        return 'stated', _add_stated(session, case_id, state, request.add_stated, stamp)
    if request.remove_stated is not None:
        kept = [s for s in state['stated'] if s['id'] != str(request.remove_stated)]
        if len(kept) == len(state['stated']):
            raise MatterError('That stated line is no longer recorded.', 409)
        return 'stated', kept
    if request.remove_authority is not None:
        kept = [a for a in state['authority'] if a['id'] != str(request.remove_authority)]
        if len(kept) == len(state['authority']):
            raise MatterError('That authority item is no longer recorded.', 409)
        return 'authority', kept
    kept = [c for c in state['connections'] if c['id'] != str(request.remove_connection)]
    if len(kept) == len(state['connections']):
        raise MatterError('That connection is no longer recorded.', 409)
    return 'connections', kept


def _line_mark(n):
    """0 -> "a", 25 -> "z", 26 -> "aa": how a stated line is referred to."""
    mark = ''
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        mark = chr(97 + r) + mark
    return mark


def _add_stated(session, case_id, state, items, stamp):
    """New stated lines after the ones recorded. A mark is never used twice, even after a line is removed while later
    ones stay, so a mark in a note keeps meaning the same line."""
    stated = list(state['stated'])
    used = [s['position'] for s in stated]
    position = max(used, default=-1) + 1
    for i, item in enumerate(items):
        stated.append(dict(id=str(uuid.uuid4()), position=position + i, line=_line_mark(position + i),
                           text=' '.join(item.text.split()), amount_minor=item.amount_minor, currency=item.currency,
                           date_from=item.date_from.isoformat() if item.date_from else None,
                           date_to=item.date_to.isoformat() if item.date_to else None,
                           source=_check_source(session, case_id, item.source), not_in_production=item.not_in_production, **stamp))
    return stated


def _check_payment(session, case_id, payment_id):
    from postgres.models.financial import FinancialTransaction
    found = session.scalar(select(FinancialTransaction.id).where(FinancialTransaction.id == payment_id,
                                                                 FinancialTransaction.case_id == case_id))
    if found is None:
        raise MatterError('That statement line is not in this case.', 404)


def _add_owed(session, case_id, state, items, stamp, suggestions):
    """New entries of what is owed, checked against the matter: the account holds several people's money or is
    held in several names, an owner belongs to that account, a line is attributed once."""
    from services.financial.account_consolidation import canonical_map
    canonical = {str(k): str(v) for k, v in canonical_map(session, case_id).items()}
    same = lambda a: canonical.get(str(a), str(a))
    marked = {same(a['account_id']) for a in state['accounts'] if a['kind'] in ('pooled', 'joint')}
    owed = list(state['owed'])
    for item in items:
        account = str(item.account_id)
        if same(account) not in marked:
            raise MatterError("Mark the account as holding several people's money or held in several names first.")
        entry = dict(id=str(uuid.uuid4()), kind=item.kind, account_id=account, **stamp)
        if item.suggestion_id:
            # Confirming Loupe's suggestion: it must be one Loupe still makes for this line and owner, and its reason
            # is kept with the person's decision.
            found = suggestions.get(item.suggestion_id)
            if (found is None or found['line']['id'] != str(item.transaction_id) or found['owner_id'] != str(item.owner_id)
                    or found.get('role') != item.role):
                raise MatterError("Loupe no longer makes that suggestion. Reload to see the current ones.", 409)
            entry.update(basis='suggestion', loupe_suggestion_id=item.suggestion_id, suggestion_reason=found['reason'])
        else:
            entry['basis'] = 'person'
        if item.kind == 'owner':
            name = ' '.join(item.name.split())
            if any(o['kind'] == 'owner' and same(o['account_id']) == same(account) and o['name'].casefold() == name.casefold()
                   for o in owed):
                raise MatterError(f'{name} is already an owner of this account.')
            entry.update(name=name, reference=' '.join((item.reference or '').split()) or None)
        else:
            owner = next((o for o in owed if o['id'] == str(item.owner_id) and o['kind'] == 'owner'), None)
            if owner is None or same(owner['account_id']) != same(account):
                raise MatterError('That owner is not recorded for this account.', 404)
            entry['owner_id'] = owner['id']
        if item.kind in ('opening', 'entitlement'):
            entry.update(amount_minor=item.amount_minor, currency=item.currency, date=item.date.isoformat(),
                         source=_check_source(session, case_id, item.source), not_in_production=item.not_in_production)
            if item.kind == 'entitlement':
                entry['what'] = item.what
        if item.transaction_id is not None:
            payment = str(item.transaction_id)
            _check_payment(session, case_id, item.transaction_id)
            if any(o.get('transaction_id') == payment for o in owed):
                raise MatterError('That statement line is already attributed or linked. Remove that entry first.', 409)
            entry['transaction_id'] = payment
        if item.kind == 'line':
            entry['role'] = item.role
            if item.source is not None:
                entry['source'] = _check_source(session, case_id, item.source)
        if item.note and item.note.strip():
            entry['note'] = item.note.strip()
        owed.append(entry)
    return owed


def apply_suggestion(session, *, case_id, matter, suggestion, choice, actor, reason):
    """Write what a confirmed suggestion proposes into the matter, as the person's decision (called by
    services.financial.matter_suggestions.confirm). ``choice``: the role the person chose for a person suggestion
    ('trusted' or 'beneficiary'). Returns the adjudication."""
    state, _, _ = _replay(matter, _events(session, case_id, [matter.id]))
    proposal = (suggestion.evidence or {}).get('proposal') or {}
    stamp = dict(_stamp(actor), suggestion_id=str(suggestion.id))
    kind = proposal.get('kind')
    if kind == 'role':
        role = choice or proposal.get('role') or 'trusted'
        if role not in ('trusted', 'beneficiary', 'owner'):
            raise MatterError('Choose trusted with it, who else benefited, or whose money it was.')
        party = dict(id=proposal.get('party_id'), name=proposal['party_name'])
        if any(r['role'] == role and r['party']['name'].casefold() == party['name'].casefold() for r in state['roles']):
            raise MatterError('That role is already recorded.')
        item = dict(id=str(uuid.uuid4()), role=role, party=party, label=None, effective_from=None, effective_to=None,
                    sources=[], basis='suggestion', **stamp)
        part, after = 'roles', state['roles'] + [item]
    elif kind == 'account_kind':
        kept = [a for a in state['accounts'] if a['account_id'] != proposal['account_id']]
        part, after = 'accounts', kept + [dict(account_id=proposal['account_id'], kind=proposal['account_kind'], **stamp)]
    else:
        if any(c.get('suggestion_id') == str(suggestion.id) for c in state['connections']):
            raise MatterError('That connection is already recorded.')
        part, after = 'connections', state['connections'] + [dict(id=str(uuid.uuid4()), rule_id=suggestion.rule_id,
                                                                  summary=suggestion.summary, **stamp)]
    return _write(session, case_id=case_id, matter=matter, part=part, before=state[part], after=after, actor=actor,
                  reason=reason, reason_kind='standard' if reason.startswith(STANDARD_REASON) else 'typed')


STANDARD_REASON = "Confirmed Loupe's suggestion: "
