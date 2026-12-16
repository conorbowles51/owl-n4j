"""The schedule (fraud plan U8): the payments a person marked unexplained, each sum counted once, at the point it
left the owner's money.

What it reads: the matter's roles and account kinds as a person set them, the case's current payments (a corrected
payment is read as its replacement, so only corrected values are summed) and the decisions people recorded in Review
(services.financial.leads, FinancialLeadDecision). A decision is about payments, so the schedule is a list of
payments, not of leads: a payment listed by six overlapping leads is one line here.

Counting (``classify``), by where the payment sits:

* a payment out of an owner's account, or out of an account held in several names, counts where it left;
* a move to another of the owner's accounts, or into an account held in several names, is still the owner's money: it
  adds 0 and counts when it leaves that account;
* an arrival in someone else's account whose payment out of the owner's money is in the case is the same money: 0;
* a payment out of an account of the trusted person, or one under their control, is the same money moving on: 0;
* a deposit into their accounts that no payment in the case explains never appears leaving the owner's accounts, so
  it counts where it arrived. Cash is first set against the cash withdrawals already counted before it, since the
  deposit may be that cash;
* a payment on an account with no role on Who's who cannot be placed: 0, and the reason says what to set.

Every payment that adds 0 is listed with its reason. Proof classes p0 to p2 are summed; p3 is listed beside, never
added. Money put back from the trusted person's accounts is shown, not subtracted. For an account holding several
people's money, the payments, the money put back and the shortfall (services.financial.several_owners) are shown
together.

The brief is never read here. Whether any payment was authorised is outside the statements, and the schedule says so.
"""
from __future__ import annotations

import datetime as _dt
import io
import re
import uuid
from collections import defaultdict
from decimal import Decimal

from sqlalchemy import select

from services.financial import money_reaching as R

AUTHORISED = 'Whether any payment was authorised is outside the statements.'
CHECK_KEY = 'schedule'         # the check a decision made on the schedule itself is recorded under
MAX_LINES = 500                # payments shown per schedule line on the screen; the download holds every one
MAX_FOUND = 50                 # payments per page when looking for one to add
MAX_DECIDE = 5000
EXPORT_ROWS = 20000            # more is refused with words, never clipped

SECTIONS = {
    'reached': 'Reached {people}',
    'paid': 'Paid to others from {whose} money',
    'cash': 'Cash withdrawn',
    'no_source': 'Deposits with no source in the records',
}
OWNER_KINDS = ('owner', 'pooled')
CIRCLE_KINDS = ('trusted_own', 'trusted_control')
_REVERSED = re.compile(r'\b(RETURN(?:ED)?|REVERS(?:AL|ED)|VOID(?:ED)?)\b')
_MASKED_TAIL = re.compile(r'(?:X{2,}|\*{2,})(\d{4})\b')


class ScheduleError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Words
# ---------------------------------------------------------------------------

def _money(minor, currency):
    from services.financial.judgements import money
    return money(int(minor), currency or '')


def _day_words(iso):
    if not iso:
        return 'an unknown date'
    day = _dt.date.fromisoformat(iso[:10])
    return f'{day.day} {day.strftime("%b %Y")}'


def _bare(name):
    return ' '.join(re.sub(r'\([^)]*\)', ' ', name or '').split())


def _first(name):
    from services.financial.several_owners import short_name
    return short_name(_bare(name))


def _label(text):
    return ' '.join(re.sub(r'\(synthetic\)', ' ', text or '', flags=re.I).split()) or 'An account'


def _and(names):
    names = [n for n in names if n]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1] if names else ''


def title_of(state):
    """What the schedule counts: "Payments reaching Dale Prentiss or paid for them from Edith's money"."""
    trusted = [_bare((r.get('party') or {}).get('name')) for r in state.get('roles') or [] if r.get('role') == 'trusted']
    others = any(r.get('role') == 'beneficiary' for r in state.get('roles') or [])
    who = _and(trusted) or 'the trusted person'
    whose = R.whose_money(R._owner_names(state), state.get('accounts'))
    return (f'Payments reaching {who}{" and others who benefited" if others else ""}, or paid for them, from {whose} money')


# ---------------------------------------------------------------------------
# Counting (pure)
# ---------------------------------------------------------------------------

class Ledger:
    """The case's current payments with the matter's account kinds and the pairs between its accounts, the same
    pairs Follow the money shows (exact amount, within its windows, one payment to one arrival)."""

    def __init__(self, state, accounts, rows, paid_to_owner=None):
        self.state, self.rows = state, rows
        self.index = {r['key']: r for r in rows}
        self.people = R._people(state)
        self.accts = R.classify_accounts(state, accounts, self.people)
        self.kind = {a: v['kind'] for a, v in self.accts.items()}
        self.labels = {a['id']: _label(a.get('label')) for a in accounts}
        self.whose = R.whose_money(R._owner_names(state), state.get('accounts'))
        self.paid_to_owner = dict(paid_to_owner or {})
        marked = set(self.kind)
        self.to, self.back = {}, {}
        for debit, credit, _gap in R.pair_payments(rows, marked, marked):
            self.to[debit['key']] = credit
            self.back[credit['key']] = debit
        self.reversed = self._reversals()

    def _reversals(self):
        """{debit id: credit}: a payment the same account's own statement shows coming back within 10 days."""
        credits = defaultdict(list)
        for r in self.rows:
            if r['direction'] == 'credit' and r['key'] not in self.back and _REVERSED.search((r['description'] or '').upper()):
                credits[(r['account_id'], r['currency'], r['amount_minor'])].append(r)
        out, used = {}, set()
        if not credits:
            return out
        for d in self.rows:
            if d['direction'] != 'debit' or d['key'] in self.to:
                continue
            for c in credits.get((d['account_id'], d['currency'], d['amount_minor']), ()):
                if c['key'] in used or not R._day(c) or not R._day(d):
                    continue
                if 0 <= (R._day(c) - R._day(d)).days <= 10:
                    used.add(c['key'])
                    out[d['key']] = c
                    break
        return out

    def account(self, account_id):
        return self.labels.get(account_id) or 'An account'

    def person(self, account_id):
        """First name of the person an account in the circle belongs to."""
        at = (self.accts.get(account_id) or {}).get('person')
        return _first(self.people[at]['name']) if at is not None else 'the trusted person'

    def person_whose(self, account_id):
        name = self.person(account_id)
        return f"{name}'" if name.endswith('s') else f"{name}'s"


def _payee(row):
    """(key, name) of who a payment went to, as Paid for reads it; else the printed words without numbers."""
    from services.financial import before_after as B, paid_for as P
    text = P._first_entry(row.get('description'))[0]
    if R._CHECK.search(R._plain(text)):
        return 'check', None
    clean = dict(row, description=text)
    key, name, _rule = P._payee(clean)
    if not key:
        name = B.payee_of(clean)
        key = name
    return key, name


def classify(ledger, ids):
    """{payment id: dict(counted_minor, group, why, ...)} for the payments in ``ids``. ``counted_minor`` is the part
    that counts; ``group`` is the schedule line's key when any of it counts, and ``why`` is the reason when some or
    all of it does not."""
    from services.financial.before_after import is_cash_in, is_cash_out
    L = ledger
    out, cash_out, deposits = {}, [], []
    ids = [i for i in ids if i in L.index]

    def skip(row, code, why, **kw):
        out[row['key']] = dict(counted_minor=0, group=None, code=code, why=why, **kw)

    def count(row, group, title, section, **kw):
        out[row['key']] = dict(counted_minor=int(row['amount_minor']), group=group, title=title, section=section,
                               code=None, why=None, **kw)

    for key in ids:
        row = L.index[key]
        kind = L.kind.get(row['account_id'])
        if kind is None:
            skip(row, 'no_role', f'{L.account(row["account_id"])} has no role on Who\'s who, so Loupe cannot say whose '
                                 'money this was. Set the account\'s role there to place it.')
        elif row['direction'] == 'debit' and kind in OWNER_KINDS + ('joint',):
            _leaves(L, row, kind, skip, count, is_cash_out, cash_out)
        elif row['direction'] == 'debit':
            into = L.to.get(key)
            if into is not None and L.kind.get(into['account_id']) in OWNER_KINDS + ('joint',):
                skip(row, 'put_back', f'Money paid back into {L.account(into["account_id"])}. It is shown as put back, '
                                      'not added.', pair_id=into['key'])
            else:
                skip(row, 'moved_on', f'This leaves {L.account(row["account_id"])}, after the money left '
                                      f'{L.whose} accounts. Each sum is counted once, where it left.',
                     via=row['account_id'])
        elif kind in OWNER_KINDS + ('joint',):
            source = L.back.get(key)
            if source is not None and L.kind.get(source['account_id']) in CIRCLE_KINDS:
                skip(row, 'put_back', f'Money paid back from {L.person_whose(source["account_id"])} account. It is shown '
                                      'as put back, not added.', pair_id=source['key'])
            else:
                skip(row, 'money_in', f'Money coming into {L.account(row["account_id"])}, not leaving it.')
        else:
            source = L.back.get(key)
            if source is None:
                deposits.append(row)
            elif L.kind.get(source['account_id']) in CIRCLE_KINDS:
                skip(row, 'moved_on', f'This came from {L.account(source["account_id"])}, after the money left {L.whose} '
                                      'accounts. Each sum is counted once, where it left.', via=source['account_id'])
            else:
                skip(row, 'arrival', '', pair_id=source['key'])

    _deposits(L, deposits, cash_out, out, is_cash_in)
    return out


def _leaves(L, row, kind, skip, count, is_cash_out, cash_out):
    key, into = row['key'], L.to.get(row['key'])
    target = L.kind.get(into['account_id']) if into is not None else None
    if key in L.paid_to_owner:
        return skip(row, 'to_owner', f'Paid to {L.paid_to_owner[key]}, whose money it was (entered on Follow the money). '
                                     'A late payment to its owner is not added.')
    if key in L.reversed:
        back = L.reversed[key]
        return skip(row, 'returned', f'The statement shows it returned to the account on {_day_words(back["chronology_date"])}, '
                                     'so the money did not leave.', pair_id=back['key'])
    if target in OWNER_KINDS:
        return skip(row, 'own_move', f'Moved to {L.account(into["account_id"])}, which holds the owner\'s money. It is '
                                     'counted when it leaves that account.', pair_id=into['key'])
    if target == 'joint':
        return skip(row, 'own_move', f'Moved into {L.account(into["account_id"])}, held in several names. It is still the '
                                     'owner\'s money there and is counted when it leaves that account.', pair_id=into['key'])
    if into is None:
        # A printed account number of one of the owner's own or shared accounts with no arrival on a statement: the
        # money is not seen leaving for anyone until that account's statements are in the case.
        for tail in _MASKED_TAIL.findall((row['description'] or '').upper()):
            held = [a for a, k in L.kind.items() if k in OWNER_KINDS + ('joint',) and a != row['account_id']
                    and re.search(rf'\b{tail}\b', L.account(a))]
            if held:
                return skip(row, 'waits', f'Moved toward {L.account(held[0])}, but no statement in the case shows it '
                                          'arriving. It waits for that account\'s statements and is counted when they '
                                          'show it leaving.')
    if target in CIRCLE_KINDS:
        person = L.accts[into['account_id']]['person']
        who = L.people[person] if person is not None else dict(forms=[])
        route = R._route(row, into, kind, target, who)
        acct, whose = L.account(into['account_id']), L.person_whose(into['account_id'])
        words = {'direct': f'Transfers into {whose} account, {acct}',
                 'check': f'Checks deposited into {whose} account, {acct}',
                 'other_name': f'Payroll or credits under another name into {whose} account, {acct}',
                 'control': f'Payments into {acct}, an account under {whose} control',
                 'joint': f'Out of {L.account(row["account_id"])}, held in several names, into {whose} account, {acct}',
                 'own_pay': f'Pay, fees or costs into {whose} account, {acct}'}[route]
        return count(row, ('reached', route, into['account_id'], row['account_id'] if route == 'joint' else ''), words,
                     'reached', arrival_id=into['key'], to=into['account_id'])
    if is_cash_out(row):
        cash_out.append(row)
        return count(row, ('cash', row['account_id']), f'Cash withdrawn from {L.account(row["account_id"])}', 'cash',
                     note='Who took the cash is not on the statement.')
    payee, name = _payee(row)
    if name is None:
        return count(row, ('paid', 'check', row['account_id']), f'Checks from {L.account(row["account_id"])}, payee not '
                                                               'printed on the statement', 'paid')
    return count(row, ('paid', payee, row['account_id'] if kind == 'joint' else ''),
                 f'Paid to {name}' + (f' out of {L.account(row["account_id"])}' if kind == 'joint' else ''), 'paid')


def _deposits(L, deposits, cash_out, out, is_cash_in):
    """Deposits no payment in the case explains. Cash is set, oldest first, against the cash withdrawals already
    counted on or before its date: that part adds 0, since the deposit may be that cash."""
    pool = [[r, int(r['amount_minor'])] for r in sorted(cash_out, key=lambda r: (r['chronology_date'] or '9', r['key']))]
    for row in sorted(deposits, key=lambda r: (r['chronology_date'] or '9', r['key'])):
        left, used = int(row['amount_minor']), []
        if is_cash_in(row) and row['chronology_date']:
            for item in pool:
                if not left:
                    break
                r, have = item
                if not have or r['currency'] != row['currency'] or not r['chronology_date'] \
                        or r['chronology_date'] > row['chronology_date']:
                    continue
                take = min(left, have)
                item[1] -= take
                left -= take
                used.append(r)
        why = None
        if used:
            days = [_day_words(used[0]['chronology_date'])] + ([_day_words(used[-1]['chronology_date'])] if len(used) > 1 else [])
            part = '' if not left else f'{_money(int(row["amount_minor"]) - left, row["currency"])} of it '
            why = (f'{part or "It "}may be cash already counted where it was withdrawn from {L.whose} accounts '
                   f'({" to ".join(dict.fromkeys(days))}), so {"that part" if part else "it"} is not added again.')
        acct = L.account(row['account_id'])
        cash = is_cash_in(row)
        out[row['key']] = dict(
            counted_minor=left, group=('no_source', cash, row['account_id']) if left else None, section='no_source',
            title=f'{"Cash deposits" if cash else "Deposits"} into {L.person_whose(row["account_id"])} account, {acct}',
            code='cash_counted' if used else None, why=why, cash_ids=[r['key'] for r in used],
            note=f'No statement shows this money leaving {L.whose} accounts, so it is counted where it arrived.')


# ---------------------------------------------------------------------------
# The schedule (pure)
# ---------------------------------------------------------------------------

def _amounts(items):
    """(p0 to p2 sums, p3 sums, p3 count) of counted parts."""
    counted, weak, n = defaultdict(int), defaultdict(int), 0
    for row, minor in items:
        if str(row.get('proof_class') or '').lower() == 'p3':
            weak[row['currency']] += minor
            n += 1
        else:
            counted[row['currency']] += minor
    return dict(counted), dict(weak), n


def _line(L, row, verdict, decision):
    return dict(R._line(row), account_label=L.account(row['account_id']), counted_minor=verdict['counted_minor'],
                code=verdict.get('code'), why=verdict.get('why') or None, decision=decision)


def _reasons(lines):
    """Each reason a person gave, with who and how many payments, most used first."""
    seen = {}
    for line in lines:
        d = line['decision'] or {}
        item = seen.setdefault((d.get('reason'), d.get('set_by')), dict(reason=d.get('reason'), set_by=d.get('set_by'),
                                                                        set_at=d.get('set_at'), payments=0))
        item['payments'] += 1
        item['set_at'] = max(item['set_at'] or '', d.get('set_at') or '') or None
    return sorted(seen.values(), key=lambda r: (-r['payments'], r['reason'] or ''))


def build(state, accounts, rows, decided, *, paid_to_owner=None, pooled=(), max_lines=MAX_LINES):
    """The schedule from the matter, its accounts, the case's current payments and {payment id: decision view}.
    Nothing is stored."""
    from services.financial.before_after import is_cash_in, is_cash_out
    L = Ledger(state, accounts, rows, paid_to_owner)
    by = defaultdict(list)
    for key, decision in decided.items():
        if decision and key in L.index:
            by[decision['decision']].append(key)
    order = {r['key']: i for i, r in enumerate(rows)}
    verdicts = classify(L, sorted(by['unexplained'], key=order.get))

    groups = defaultdict(list)
    for key, v in verdicts.items():
        if v['group'] is not None:
            groups[v['group']].append(key)
    ranked = sorted(groups, key=lambda g: (list(SECTIONS).index(g[0]), -sum(verdicts[k]['counted_minor'] for k in groups[g]),
                                           str(g)))
    people = _and([_first(p['name']) for p in L.people]) or 'the trusted person'
    number_of, lines = {}, []
    for number, group in enumerate(ranked, 1):
        keys = sorted(groups[group], key=lambda k: (L.index[k]['chronology_date'] or '9', order[k]))
        number_of.update({k: number for k in keys})
        counted, weak, weak_count = _amounts([(L.index[k], verdicts[k]['counted_minor']) for k in keys])
        first = verdicts[keys[0]]
        payments = [_line(L, L.index[k], verdicts[k], decided[k]) for k in keys]
        lines.append(dict(number=number, section=first['section'], title=first['title'], note=first.get('note'),
                          count=len(keys), counted=counted, p3=dict(count=weak_count, totals=weak), reasons=_reasons(payments),
                          first_date=payments[0]['date'], last_date=payments[-1]['date'],
                          changed=sum(1 for p in payments if (p['decision'] or {}).get('lines_changed')),
                          ids=keys, payments=payments[:max_lines], shown=min(len(payments), max_lines)))
    # Read once for the whole schedule: money the circle put into a joint account, the counted payments that reached
    # each account, and the cash withdrawals nobody explained or marked.
    own_into, feeds_of, loose_cash = defaultdict(list), defaultdict(list), []
    for c, d in L.back.items():
        credit = L.index[c]
        if L.kind.get(credit['account_id']) == 'joint' and L.kind.get(d['account_id']) in CIRCLE_KINDS:
            own_into[credit['account_id']].append(credit)
        if d['key'] in number_of:
            feeds_of[credit['account_id']].append((d['chronology_date'] or '', number_of[d['key']]))
    if any(line['section'] == 'no_source' for line in lines):
        loose_cash = [r for r in rows if r['direction'] == 'debit' and L.kind.get(r['account_id']) in OWNER_KINDS + ('joint',)
                      and r['key'] not in number_of and (decided.get(r['key']) or {}).get('decision') != 'explained'
                      and is_cash_out(r)]
    for line in lines:
        # Money of the trusted person's own in an account held in several names makes whose money left it a question.
        own = [r for a in sorted({L.index[i]['account_id'] for i in line['ids']}) for r in own_into.get(a, ())]
        if own:
            total = _amounts([(r, int(r['amount_minor'])) for r in own])[0]
            line['doubt'] = (f'{_words(total)} of the trusted person\'s own money also went into this account, so how much '
                             'of this was the owner\'s is not settled by the statements.')

        if line['section'] == 'no_source' and any(is_cash_in(L.index[i]) for i in line['ids']):
            earlier = sum(1 for r in loose_cash if (r['chronology_date'] or '9') <= (line['last_date'] or ''))
            if earlier:
                line['doubt'] = (f'{earlier} cash withdrawal{"s" if earlier != 1 else ""} from {L.whose} accounts before these '
                                 'deposits are not in the schedule. If one is added, the deposit it may explain stops '
                                 'counting here.')

    not_added = []
    for key in sorted((k for k, v in verdicts.items() if v['code'] and (v['counted_minor'] == 0)),
                      key=lambda k: (L.index[k]['chronology_date'] or '9', order[k])):
        v = verdicts[key]
        line = _line(L, L.index[key], v, decided[key])
        if v['code'] == 'arrival':
            source = L.index[v['pair_id']]
            number = number_of.get(source['key'])
            state_words = (decided.get(source['key']) or {}).get('decision')
            line['in_line'] = number
            if number:
                line['why'] = (f'Already counted in line {number}: the same money, when it left {L.account(source["account_id"])} '
                               f'on {_day_words(source["chronology_date"])}.')
            else:
                line['why'] = (f'This is money that left {L.account(source["account_id"])} on '
                               f'{_day_words(source["chronology_date"])}. It is counted only where it left, and that payment is '
                               + {'explained': 'explained.', 'needs_record': 'waiting for a record.'}.get(
                                   state_words, 'marked unexplained but not added: see its own entry here.' if state_words
                                   else 'not marked unexplained.'))
        elif v['code'] == 'moved_on':
            feeds = sorted({n for day, n in feeds_of.get(v['via'], ()) if day <= (L.index[key]['chronology_date'] or '9')})
            line['in_line'] = feeds[0] if len(feeds) == 1 else None
            if feeds:
                line['why'] += f' The payments into that account are in line{"s" if len(feeds) > 1 else ""} {_and([str(n) for n in feeds])}.'
            else:
                line['why'] += ' No payment into that account from the owner\'s money is in the schedule.'
        elif v['code'] == 'cash_counted':
            numbers = sorted({number_of[i] for i in v['cash_ids'] if i in number_of})
            line['in_line'] = numbers[0] if len(numbers) == 1 else None
        not_added.append(line)

    every = [(L.index[k], v['counted_minor']) for k, v in verdicts.items() if v['counted_minor']]
    counted, weak, weak_count = _amounts(every)
    left_owner = _amounts([x for x in every if verdicts[x[0]['key']]['section'] != 'no_source'])[0]
    arrived = _amounts([x for x in every if verdicts[x[0]['key']]['section'] == 'no_source'])[0]
    first_day = min((r['chronology_date'] for r, _ in every if r['chronology_date']), default=None)
    put_back = _put_back(L, first_day)

    others = {}
    for status in ('explained', 'needs_record'):
        found = classify(L, by[status])
        sums, weak_, _n = _amounts([(L.index[k], v['counted_minor']) for k, v in found.items() if v['counted_minor']])
        others[status] = dict(payments=sum(1 for v in found.values() if v['counted_minor']), marked=len(found),
                              totals={c: sums.get(c, 0) + weak_.get(c, 0) for c in {**sums, **weak_}})
    return dict(
        title=title_of(state), authorised=AUTHORISED,
        rule='Each sum is counted once, where it left the owner\'s money. A payment that adds 0 is listed below with the reason.',
        ready=bool(L.kind), sections=[dict(key=k, label=v.format(people=people, whose=L.whose)) for k, v in SECTIONS.items()],
        lines=lines, total=counted, p3=dict(count=weak_count, totals=weak), payments=len(every),
        left_owner=left_owner, arrived=arrived, marked=len(verdicts),
        counted_parts={r['key']: minor for r, minor in every},
        not_added=not_added[:max_lines], not_added_count=len(not_added), put_back=put_back,
        explained=others['explained'], needs_record=others['needs_record'],
        pooled=_pooled(L, verdicts, put_back, pooled),
        coverage=('Only payments marked unexplained are in this total. Payments still open in Review are not.'))


def _words(totals):
    return ' and '.join(_money(v, c) + (f' {c}' if len(totals) > 1 else '') for c, v in sorted(totals.items())) or '0.00'


def _put_back(L, first_day):
    """Payments from the trusted person's accounts into the owner's accounts on or after the first payment in the
    schedule. Shown beside the total, never subtracted from it."""
    if first_day is None:
        return dict(lines=[], totals={}, count=0)
    found = []
    for credit_id, debit in L.back.items():
        credit = L.index[credit_id]
        if L.kind.get(credit['account_id']) in OWNER_KINDS and L.kind.get(debit['account_id']) in CIRCLE_KINDS \
                and (credit['chronology_date'] or '') >= first_day:
            found.append(dict(R._line(credit), account_label=L.account(credit['account_id']),
                              from_id=debit['key'], from_label=L.account(debit['account_id'])))
    found.sort(key=lambda l: (l['date'] or '', l['id']))
    return dict(lines=found, count=len(found), totals=_amounts([(l, l['amount_minor']) for l in found])[0])


def _pooled(L, verdicts, put_back, pooled):
    """Per account holding several people's money: the schedule's payments out of it, the money put back into it and
    the shortfall against what is owed, side by side."""
    out = []
    for a in pooled:
        if not a.get('last'):
            continue
        currency = a.get('currency')
        paid = _amounts([(L.index[k], v['counted_minor']) for k, v in verdicts.items()
                         if v['counted_minor'] and L.index[k]['account_id'] == a['account_id']])[0].get(currency, 0)
        back = sum(l['amount_minor'] for l in put_back['lines'] if l['account_id'] == a['account_id'] and l['currency'] == currency
                   and str(l.get('proof_class') or '').lower() != 'p3')
        short = int(a['last']['short_minor'])
        gap = short - (paid - back)
        if a.get('status') == 'incomplete':
            words = 'The shortfall is incomplete: some deposits are attributed to no one.'
        elif gap == 0:
            words = 'The payments in the schedule, less the money put back, equal the shortfall.'
        else:
            words = (f'The payments in the schedule, less the money put back, come to {_money(paid - back, currency)}, '
                     f'{_money(abs(gap), currency)} {"less" if gap > 0 else "more"} than the shortfall.')
        out.append(dict(account_id=a['account_id'], label=L.account(a['account_id']), currency=currency,
                        owners=[o['name'] for o in a.get('owners') or [] if int(o.get('owed_minor') or 0) > 0],
                        payments_minor=paid, put_back_minor=back, short_minor=short, date=a['last']['date'],
                        status=a.get('status'), agrees=gap == 0 and a.get('status') != 'incomplete', words=words))
    return out


# ---------------------------------------------------------------------------
# Reading the case
# ---------------------------------------------------------------------------

def _read(session, case_id, matter_id, max_lines=MAX_LINES):
    from services.financial import leads, matters as M
    from services.financial.matter_suggestions import payments_read_once
    with payments_read_once():
        matter_row = M._matter(session, case_id, matter_id)
        matter = M.matter_view(session, case_id, matter_row)
        state, accounts, rows, _periods = R._inputs(session, case_id, matter)
        decided, _history = leads._decisions(session, case_id, matter_row.id, {r['key'] for r in rows})
        paid_to_owner, pooled, words = _owed(session, case_id, matter)
        view = build(state, accounts, rows, decided, paid_to_owner=paid_to_owner, pooled=pooled, max_lines=max_lines)
        view['corrected_hold'] = _corrected_hold(session, rows, view)
        del view['counted_parts']
    view.update(case_id=str(case_id), matter_id=str(matter_row.id), matter_title=matter.get('title'),
                revision=matter.get('revision'), pooled_words=words)
    return view, rows


def _corrected_hold(session, rows, view):
    """Schedule payments left out of the total because a person corrected an amount on their statement, or None.

    Recording a correction holds the whole statement at p3 until it is checked again, so the total falls by every
    payment on it. That is said here with the sum including them, which moves by exactly the correction."""
    if not view['p3']['count']:
        return None
    from postgres.models.financial import FinancialSourceDocument
    ids = {i for line in view['lines'] if line['p3']['count'] for i in line['ids']}
    weak = [r for r in rows if r['key'] in ids and str(r.get('proof_class') or '').lower() == 'p3']
    documents = {uuid.UUID(str(r['source_document_id'])) for r in weak if r.get('source_document_id')}
    held = {str(i) for i, metadata in session.execute(select(FinancialSourceDocument.id, FinancialSourceDocument.metadata_).where(
        FinancialSourceDocument.id.in_(documents)))
        if any(str(x).startswith('Corrected ledger reading') for x in ((metadata or {}).get('admissibility_reservations') or []))}
    if not held:
        return None
    parts = view['counted_parts']
    totals, count = defaultdict(int), 0
    for r in weak:
        if str(r['source_document_id']) in held and parts.get(r['key']):
            totals[r['currency']] += parts[r['key']]
            count += 1
    both = {c: view['total'].get(c, 0) + totals.get(c, 0) for c in {**view['total'], **totals}}
    one = count == 1
    return dict(count=count, totals=dict(totals), with_them=both, statements=len(held), words=(
        f'{count} payment{"" if one else "s"}, {_words(totals)}, {"is" if one else "are"} on '
        f'{"a statement" if len(held) == 1 else f"{len(held)} statements"} where a person corrected an amount. A corrected statement is '
        f'listed beside the total, not added, because it still has to be checked against its printed balances. '
        f'With {"it" if one else "them"} the total would be {_words(both)}.'))


def _owed(session, case_id, matter):
    """({payment id: owner paid}, pooled accounts, words) from the amounts a person entered on Follow the money."""
    if not any(a.get('kind') == 'pooled' for a in matter.get('accounts') or []):
        return {}, [], None
    from services.financial import several_owners as S
    from services.financial.ledger_summary import LedgerSummaryError
    # The joint part reads the paid-for check, which this does not need.
    only = dict(matter, accounts=[a if a.get('kind') != 'joint' else dict(a, kind=None) for a in matter['accounts']])
    try:
        view = S.owed_view(session, case_id=case_id, matter_id=matter['id'], matter=only)
    except (LedgerSummaryError, S.SeveralOwnersError) as exc:
        return {}, [], f'What is owed to each owner could not be read, so the shortfall is not shown: {exc}'
    pooled = [a for a in view['accounts'] if a['kind'] == 'pooled' and a['status'] != 'no_owners']
    paid = {}
    for a in pooled:
        names = {o['id']: o['name'] for o in a['owners']}
        paid.update({l['id']: names.get(l['owner_id'], 'its owner') for l in a['lines']['paid']})
    return paid, pooled, None


def schedule_view(session, *, case_id, matter_id, max_lines=MAX_LINES):
    return _read(session, case_id, matter_id, max_lines)[0]


# ---------------------------------------------------------------------------
# Adding a payment, and taking one out
# ---------------------------------------------------------------------------

def find_payments(session, *, case_id, matter_id, q='', offset=0, limit=MAX_FOUND):
    """Payments in the case a person can add: every word must be in the printed line, the account's name, the date or
    the amount. Pages, with the count."""
    from services.financial import leads, matters as M
    matter_row = M._matter(session, case_id, matter_id)
    state, accounts, rows, _periods = R._inputs(session, case_id, M.matter_view(session, case_id, matter_row))
    decided, _history = leads._decisions(session, case_id, matter_row.id, {r['key'] for r in rows})
    labels = {a['id']: _label(a.get('label')) for a in accounts}
    words = [w.casefold() for w in q.split()]
    found = []
    for r in rows:
        text = ' '.join([r['description'] or '', labels.get(r['account_id'], ''), r['chronology_date'] or '',
                         _money(r['amount_minor'], r['currency']), _money(r['amount_minor'], r['currency']).replace(',', '')]).casefold()
        if all(w in text for w in words):
            found.append(r)
    return dict(total=len(found), offset=offset, payments=[
        dict(R._line(r), account_label=labels.get(r['account_id']), decision=decided.get(r['key']))
        for r in found[offset:offset + limit]])


def decide(session, *, case_id, matter_id, line_ids, decision, reason, actor):
    """A person adds payments to the schedule (marks them unexplained) or takes them out (back on the open list).
    Recorded with Review's decisions, so both screens read one history."""
    from postgres.models.financial_matters import FinancialLeadDecision
    from services.financial import leads, matters as M
    from services.financial.matter_suggestions import current_payments
    M._person(actor, 'change the schedule')
    if decision not in ('unexplained', 'reopened'):
        raise ScheduleError('Add payments to the schedule, or put them back on the open list.')
    if not (reason or '').strip():
        raise ScheduleError('Say why.')
    ids = sorted(set(line_ids or []))
    if not ids or len(ids) > MAX_DECIDE:
        raise ScheduleError(f'Choose 1 to {MAX_DECIDE:,} payments.')
    try:
        matter_row = M._matter(session, case_id, matter_id, lock=True)
        current = {r['key'] for r in current_payments(session, case_id)}
        stray = [i for i in ids if i not in current]
        if stray:
            raise ScheduleError(f'{len(stray)} of the payments chosen are not current payments in this case. Reload the '
                                'schedule.', 409)
        row = FinancialLeadDecision(id=uuid.uuid4(), case_id=case_id, matter_id=matter_row.id,
                                    lead_id=leads.lead_id(CHECK_KEY, ids), check_key=CHECK_KEY, transaction_ids=ids,
                                    decision=decision, reason=reason.strip()[:4000], reason_kind='typed', basis=None,
                                    actor_name=actor.name, actor_email=actor.email,
                                    actor_user_id=getattr(actor, 'user_id', None),
                                    recorded_at=_dt.datetime.now(_dt.timezone.utc))
        session.add(row)
        session.commit()
        return leads.decision_view(row)
    except Exception:
        session.rollback()
        raise


# ---------------------------------------------------------------------------
# The download
# ---------------------------------------------------------------------------

def _sources(session, case_id, view):
    """({source document id: file name}, {payment id: what the statement printed before a correction})."""
    from postgres.models.evidence import EvidenceFile as E
    from postgres.models.financial import FinancialSourceDocument as D, FinancialTransaction as T
    lines = [p for l in view['lines'] for p in l['payments']] + view['not_added'] + view['put_back']['lines']
    docs = sorted({l['source_document_id'] for l in lines if l.get('source_document_id')})
    files = {str(i): n for i, n in session.execute(
        select(D.id, E.original_filename).join(E, E.id == D.evidence_file_id)
        .where(D.case_id == case_id, D.id.in_([uuid.UUID(d) for d in docs])))} if docs else {}
    printed, pending = {}, {l['id']: l['id'] for l in lines}
    for _ in range(20):
        if not pending:
            break
        earlier = session.execute(select(T.id, T.superseded_by_id, T.description, T.amount_minor, T.currency).where(
            T.case_id == case_id, T.superseded_by_id.in_([uuid.UUID(i) for i in pending]))).all()
        step = {}
        for r in earlier:
            final = pending[str(r.superseded_by_id)]
            printed[final] = f'{r.description or ""} {_money(r.amount_minor, r.currency)}'.strip()
            step[str(r.id)] = final
        pending = step
    return files, printed


def export_xlsx(session, *, case_id, matter_id):
    """The schedule as a workbook: the schedule, every statement line behind each of its lines (file, page, printed
    text), and the payments that add 0 with their reasons. The whole schedule or a refusal, never part of it."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter
    from services.financial.money import Money
    view, _rows = _read(session, case_id, matter_id, max_lines=10 ** 9)
    size = sum(l['count'] for l in view['lines']) + view['not_added_count'] + view['put_back']['count']
    if size > EXPORT_ROWS:
        raise ScheduleError(f'The schedule holds {size:,} payments, more than one workbook takes ({EXPORT_ROWS:,}). No '
                            'partial file was made.', 409)
    files, printed = _sources(session, case_id, view)
    book = Workbook()

    def amount(minor, currency):
        return Money(int(minor), currency).as_decimal() if currency else int(minor)

    def add(sheet, values, bold=False):
        sheet.append(['' if v is None else v for v in values])
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = 's'          # printed text that begins with = stays text
            elif isinstance(cell.value, Decimal):
                places = max(0, -cell.value.as_tuple().exponent)
                cell.number_format = '#,##0' + ('.' + '0' * places if places else '')
            cell.alignment = Alignment(wrap_text=True, vertical='top')
            if bold:
                cell.font = Font(bold=True)

    def widths(sheet, sizes):
        for i, w in enumerate(sizes, 1):
            sheet.column_dimensions[get_column_letter(i)].width = w

    def evidence(p):
        return [files.get(p.get('source_document_id'), 'File not found'), p.get('page') or 'No page recorded',
                p['description'], printed.get(p['id'], '')]

    top = book.active
    top.title = 'Schedule'
    add(top, [view['title']], bold=True)
    for words in (view['authorised'], view['rule'], view['coverage']):
        add(top, [words])
    for r in range(1, 5):
        top.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
    add(top, [])
    add(top, ['Line', 'What it is', 'Payments', 'From', 'To', 'Amount', 'Currency', 'Listed, not added (weaker proof)', 'Why, and who marked it'], bold=True)
    for line in view['lines']:
        why = '; '.join(f'{r["reason"]} ({r["set_by"]})' for r in line['reasons'])
        for currency in sorted({**line['counted'], **line['p3']['totals']}):
            add(top, [line['number'], line['title'] + (f'. {line["doubt"]}' if line.get('doubt') else ''), line['count'],
                      line['first_date'], line['last_date'], amount(line['counted'].get(currency, 0), currency), currency,
                      amount(line['p3']['totals'][currency], currency) if currency in line['p3']['totals'] else '', why])
    for currency, minor in sorted(view['total'].items()):
        add(top, ['', 'Total, each sum counted once', view['payments'], '', '', amount(minor, currency), currency], bold=True)
    if view.get('corrected_hold'):
        add(top, ['', view['corrected_hold']['words']])
    for currency, minor in sorted(view['put_back']['totals'].items()):
        add(top, ['', 'Put back from the trusted person\'s accounts (shown, not subtracted)', view['put_back']['count'], '', '',
                  amount(minor, currency), currency])
    for a in view['pooled']:
        add(top, ['', f'Shortfall against what is owed to {_and(a["owners"]) or "its owners"}, {a["label"]}, on {a["date"]}. {a["words"]}',
                  '', '', '', amount(a['short_minor'], a['currency']), a['currency']], bold=True)
    widths(top, [7, 60, 10, 12, 12, 16, 10, 18, 50])

    head = ['Schedule line', 'Date', 'Amount on the statement', 'Amount counted', 'Currency', 'Account', 'File', 'Page',
            'Printed text', 'Before a correction', 'Why, and who marked it']
    detail = book.create_sheet('Statement lines')
    add(detail, head, bold=True)
    for line in view['lines']:
        for p in line['payments']:
            weak = str(p.get('proof_class') or '').lower() == 'p3'
            add(detail, [line['number'], p['date'], amount(p['amount_minor'], p['currency']),
                         'Not added: weaker proof' if weak else amount(p['counted_minor'], p['currency']), p['currency'],
                         p['account_label'], *evidence(p),
                         ' '.join(x for x in (f'{p["decision"]["reason"]} ({p["decision"]["set_by"]})', p['why']) if x)])
    widths(detail, [10, 12, 16, 16, 10, 30, 34, 8, 46, 34, 46])

    rest = book.create_sheet('Adds 0')
    add(rest, ['Date', 'Amount on the statement', 'Amount counted', 'Currency', 'Account', 'File', 'Page', 'Printed text',
               'Before a correction', 'Why it adds 0'], bold=True)
    for p in view['not_added']:
        add(rest, [p['date'], amount(p['amount_minor'], p['currency']), 0, p['currency'], p['account_label'], *evidence(p), p['why']])
    widths(rest, [12, 16, 12, 10, 30, 34, 8, 46, 34, 60])
    if view['put_back']['lines']:
        back = book.create_sheet('Put back')
        add(back, ['Date', 'Amount', 'Currency', 'Into', 'File', 'Page', 'Printed text', 'Before a correction', 'From'], bold=True)
        for p in view['put_back']['lines']:
            add(back, [p['date'], amount(p['amount_minor'], p['currency']), p['currency'], p['account_label'], *evidence(p), p['from_label']])
        widths(back, [12, 16, 10, 30, 34, 8, 46, 34, 30])
    for sheet in book.worksheets[1:]:
        sheet.freeze_panes = 'A2'
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
