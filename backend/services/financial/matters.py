"""Whose money a case is about (fraud plan U1): matters a person builds, replayed from the case decision ledger.

A matter records, as a person's entries:

* the kind of relationship (an employer; an elderly or vulnerable person; a trust or an estate; a lawyer's or
  adviser's clients; a club, church, union or charity; partners and family; the public; other);
* roles: whose money it was (owner), who was trusted with it (trusted), who else benefited (beneficiary);
* a kind per account (the owner's; the trusted person's own; under the trusted person's control; holds several
  owners' money);
* authority items entered from a produced document with its file and page, or marked "not in the production";
* connections a person confirmed from Loupe's suggestions (a shared address, a name on credit lines).

Each change is one ``adjudications`` row on the matter (decision ``set_matter``) holding the part before and after,
written before anything else; the state is their replay, so nothing is overwritten and the history is the ledger.
Only a person writes a matter: a model's or the System's actor is refused (services.financial.model_work), so no
role or authority item exists that a person did not set. Loupe's suggestions live in
services.financial.matter_suggestions and enter a matter only through ``confirm_suggestion`` here.

Later units (leads, money reaching the trusted circle, paid for the trusted person, before and after, several
owners' money) read ``matter_view`` and ``RELATIONSHIP_TESTS``; nothing here computes a lead or a total.
"""
from __future__ import annotations

import datetime as _dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select

from postgres.models.enums import AdjudicationDecision, AdjudicationSubject
from postgres.models.financial_matters import FinancialMatter

PARTS = ('title', 'relationship', 'roles', 'accounts', 'authority', 'connections')
LIMIT_ITEMS = 200
LIMIT_EVENTS = 5000

RELATIONSHIPS = {
    'employer': 'An employer',
    'care': 'An elderly or vulnerable person (power of attorney, guardian, carer or payee)',
    'trust_estate': 'A trust or an estate',
    'client_money': "A lawyer's or adviser's clients",
    'organisation': 'A club, church, union or charity',
    'family': 'Partners and family',
    'public': 'The public',
    'other': 'Other',
}
ROLES = {
    'owner': 'Whose money it was',
    'trusted': 'Trusted with it',
    'beneficiary': 'Who else benefited',
}
ACCOUNT_KINDS = {
    'owner': "The owner's account",
    'trusted_own': "The trusted person's own account",
    'trusted_control': "Under the trusted person's control",
    'pooled': "Holds several owners' money",
}
AUTHORITY_KINDS = {
    'dates': 'Dates of authority',
    'allowed_pay': 'Agreed pay to the trusted person',
    'allowed_gifts': 'Gifts allowed',
    'approval_limit': 'Approval limit',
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

# What each test needs from the matter. A test is listed for a relationship when the plan's section 2.5 (every
# relationship) or 2.6 (one relationship) names it; ``needs`` are the parts of the matter without which it cannot
# run. Nothing here says a test has run: the screen shows only what each needs.
NEEDS = {
    'owner': 'whose money it was',
    'trusted': 'who was trusted with it',
    'owner_account': "the owner's accounts",
    'trusted_account': "the trusted person's own accounts",
    'pooled_account': "an account that holds several owners' money",
    'dates': 'the dates of authority',
    'allowed_pay': 'the agreed pay',
    'allowed_gifts': 'the gifts allowed',
    'approval_limit': 'the approval limit',
    'life_event': "the event in the owner's life",
    'owed': 'what is owed to each owner',
    'receipts': 'the expected receipts',
}
CORE_TESTS = [
    ('reaching', 'Money reaching the trusted person and others who benefited', ('owner', 'trusted', 'owner_account')),
    ('paid_for', 'Payments from the owner that paid for the trusted person', ('owner_account', 'trusted_account')),
    ('before_after', 'Before and after the date of authority', ('owner_account', 'dates')),
    ('cash', 'Cash taken out of the owner\'s accounts', ('owner_account',)),
    ('no_source', "Deposits into the trusted person's accounts with no source in the records", ('trusted_account',)),
    ('balances', "The owner's balance beside the trusted person's", ('owner_account', 'trusted_account')),
    ('counted_once', 'Each sum counted once', ('owner_account',)),
    ('explained', 'Payments explained by the authority', ('trusted', 'allowed_pay')),
]
RELATIONSHIP_TESTS_ONLY = {
    'employer': [
        ('under_limit', 'Payments just under the approval limit, and split payments', ('owner_account', 'approval_limit')),
        ('payroll_names', 'Payroll paid under another name', ('owner_account', 'trusted_account')),
        ('personal_spending', 'Personal spending on the business account', ('owner_account',)),
    ],
    'care': [
        ('gifts', "Gifts against the owner's habit before the date", ('owner_account', 'allowed_gifts', 'dates')),
        ('agreed_pay', 'Payments to the trusted person against the agreed pay', ('trusted', 'allowed_pay')),
        ('after_event', "Spending and cash after the event in the owner's life", ('owner_account', 'life_event')),
        ('after_end', 'Activity after the authority ended', ('owner_account', 'dates')),
    ],
    'trust_estate': [
        ('trustee_pay', 'Payments to the trustee or executor against what the instrument allows', ('trusted', 'allowed_pay')),
        ('outside_dates', 'Activity before the appointment or after it ended', ('owner_account', 'dates')),
    ],
    'client_money': [
        ('owed', "What is owed to each client, and any shortfall", ('pooled_account', 'owed')),
        ('firm_transfers', 'Transfers to the firm not tied to a fee', ('pooled_account', 'trusted', 'allowed_pay')),
    ],
    'organisation': [
        ('collections', 'Collections against deposits', ('owner_account', 'receipts')),
        ('officer_pay', 'Payments to officers against agreed pay', ('trusted', 'allowed_pay')),
        ('under_limit', 'Payments just under the approval limit, and split payments', ('owner_account', 'approval_limit')),
    ],
    'public': [
        ('collections', 'Collections against deposits', ('owner_account', 'receipts')),
        ('under_limit', 'Payments just under the approval limit, and split payments', ('owner_account', 'approval_limit')),
    ],
    'family': [
        ('contribution', "Each partner's net contribution to a joint account", ('pooled_account',)),
        ('before_separation', 'Joint to sole transfers before the separation date', ('pooled_account', 'dates')),
    ],
    'other': [],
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
    kind: Literal['owner', 'trusted_own', 'trusted_control', 'pooled'] | None


class AuthorityInput(BaseModel):
    """One authority item. Every item names its document page, or says the document is not in the production."""
    model_config = ConfigDict(extra='forbid')
    kind: Literal['dates', 'allowed_pay', 'allowed_gifts', 'approval_limit', 'life_event']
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
        if self.kind in ('allowed_pay', 'approval_limit'):
            if self.amount_minor is None or not self.currency:
                raise ValueError('Enter the amount and its currency.')
        if self.kind == 'allowed_pay' and not self.cadence:
            raise ValueError('Say how often the pay is due.')
        if self.kind == 'allowed_gifts' and self.amount_minor is None and not self.habit_before_date:
            raise ValueError("Enter the cap on gifts, or choose gifts of the kind the owner made before the date.")
        if self.kind == 'allowed_gifts' and self.amount_minor is not None and not self.currency:
            raise ValueError('Enter the currency of the cap.')
        if self.kind == 'life_event' and (not self.event or not self.date_from):
            raise ValueError('Choose the event and its date.')
        return self


class MatterChange(BaseModel):
    """One change to one part of a matter, against the revision the person saw."""
    model_config = ConfigDict(extra='forbid')
    expected_revision: int = Field(ge=0, strict=True)
    reason: str = Field(min_length=1, max_length=4000)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    relationship: Literal['employer', 'care', 'trust_estate', 'client_money', 'organisation', 'family', 'public', 'other'] | None = None
    add_role: RoleInput | None = None
    remove_role: uuid.UUID | None = None
    account_kind: AccountKindInput | None = None
    add_authority: AuthorityInput | None = None
    remove_authority: uuid.UUID | None = None
    remove_connection: uuid.UUID | None = None

    @model_validator(mode='after')
    def one_change(self):
        chosen = [k for k in ('title', 'relationship', 'add_role', 'remove_role', 'account_kind', 'add_authority',
                              'remove_authority', 'remove_connection') if getattr(self, k) is not None]
        if len(chosen) != 1:
            raise ValueError('Make one change at a time.')
        if not self.reason.strip():
            raise ValueError('Say why.')
        return self


class NewMatter(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: str | None = Field(default=None, min_length=1, max_length=200)
    relationship: Literal['employer', 'care', 'trust_estate', 'client_money', 'organisation', 'family', 'public', 'other'] | None = None
    reason: str = Field(default='Started a matter', min_length=1, max_length=4000)


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------

def _empty(matter):
    return dict(title=matter.title, relationship=None, roles=[], accounts=[], authority=[], connections=[])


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
    authority = {a['kind'] for a in state['authority'] if not a.get('not_in_production')}
    return dict(owner='owner' in roles, trusted='trusted' in roles, owner_account='owner' in kinds,
                trusted_account='trusted_own' in kinds, pooled_account='pooled' in kinds,
                dates='dates' in authority, allowed_pay='allowed_pay' in authority,
                allowed_gifts='allowed_gifts' in authority, approval_limit='approval_limit' in authority,
                life_event='life_event' in authority, owed=False, receipts=False)


def relationship_tests(state):
    """The tests the relationship turns on, each with what it still needs. ``owed`` and ``receipts`` are never met
    here: what is owed to each owner and the expected receipts are entered in later units."""
    kind = state.get('relationship') and state['relationship']['kind']
    met = _needs_met(state)
    out = []
    for group, tests in (('every', CORE_TESTS), ('relationship', RELATIONSHIP_TESTS_ONLY.get(kind or '', []))):
        for key, label, needs in tests:
            missing = [NEEDS[n] for n in needs if not met.get(n)]
            out.append(dict(key=key, label=label, group=group, needs=[NEEDS[n] for n in needs], missing=missing,
                            ready=not missing))
    return dict(relationship=kind, tests=out,
                note='Each test lists what it needs from this matter. A test with everything it needs can run; '
                     'nothing on this list is a finding.')


def matter_view(session, case_id, matter, events=None):
    events = _events(session, case_id, [matter.id]) if events is None else events
    state, history, revision = _replay(matter, events)
    return dict(id=str(matter.id), case_id=str(case_id), revision=revision, created_at=matter.created_at.isoformat()
                if matter.created_at else None, created_by=matter.created_by_name, **state,
                relationship_label=RELATIONSHIPS.get((state['relationship'] or {}).get('kind'), None),
                tests=relationship_tests(state), history=history)


def list_matters(session, *, case_id):
    matters = list(session.scalars(select(FinancialMatter).where(FinancialMatter.case_id == case_id)
                                   .order_by(FinancialMatter.created_at, FinancialMatter.id).limit(101)))
    if len(matters) > 100:
        raise MatterError('More than 100 matters in this case; no incomplete list was returned.', 409)
    events = _events(session, case_id, [m.id for m in matters])
    by = {}
    for event in events:
        by.setdefault(event.subject_id, []).append(event)
    return dict(case_id=str(case_id), matters=[matter_view(session, case_id, m, by.get(m.id, [])) for m in matters],
                case_accounts=case_accounts(session, case_id),
                choices=dict(relationships=RELATIONSHIPS, roles=ROLES, account_kinds=ACCOUNT_KINDS,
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

def create_matter(session, *, case_id, request: NewMatter, actor):
    from postgres.models.case import Case
    _person(actor, 'start a matter')
    try:
        if session.scalar(select(Case.id).where(Case.id == case_id).with_for_update()) is None:
            raise MatterError('Case not found.', 404)
        count = len(list(session.scalars(select(FinancialMatter.id).where(FinancialMatter.case_id == case_id))))
        if count >= 100:
            raise MatterError('A case holds at most 100 matters.')
        matter = FinancialMatter(id=uuid.uuid4(), case_id=case_id, title=(request.title or f'Matter {count + 1}').strip(),
                                 created_by_name=actor.name, created_by_email=actor.email)
        session.add(matter)
        session.flush()
        if request.relationship:
            _write(session, case_id=case_id, matter=matter, part='relationship', before=None,
                   after=dict(kind=request.relationship, **_stamp(actor)), actor=actor, reason=request.reason)
        session.flush()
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
        part, after = _apply(session, case_id, state, request, actor)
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


def _apply(session, case_id, state, request, actor):
    stamp = _stamp(actor)
    if request.title is not None:
        return 'title', request.title.strip()
    if request.relationship is not None:
        if (state['relationship'] or {}).get('kind') == request.relationship:
            raise MatterError('The matter already has that relationship.')
        return 'relationship', dict(kind=request.relationship, **stamp)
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
    if request.remove_authority is not None:
        kept = [a for a in state['authority'] if a['id'] != str(request.remove_authority)]
        if len(kept) == len(state['authority']):
            raise MatterError('That authority item is no longer recorded.', 409)
        return 'authority', kept
    kept = [c for c in state['connections'] if c['id'] != str(request.remove_connection)]
    if len(kept) == len(state['connections']):
        raise MatterError('That connection is no longer recorded.', 409)
    return 'connections', kept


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
