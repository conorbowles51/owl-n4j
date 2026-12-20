"""Money reaching the trusted circle (fraud plan U3): every route by which money left the owner's accounts for a
trusted person or someone else who benefited, each sum counted once where it left the owner's money.

What it reads, and nothing else:

* the matter's roles and account kinds, as a person set them (services.financial.matters). A Loupe suggestion that
  no person confirmed enters no total: an account counts here only once a person gave it a kind;
* the case's current payments (matter_suggestions.current_payments): a corrected row is replaced by its correction
  and a set-aside row is out, so only corrected values are summed;
* each account's statement periods, for opening and closing balances (tracing through an account under a trusted
  person's control, and the balances the brief's figures are tested against).

Routes, per person (plan U3 A):

1. **Direct**: an owner's account pays their own account.
2. **Through an account under their control**: an owner's account pays it; what goes on from it to their own
   account is listed as the next step and never added. Where the onward amounts differ, the amount that reached
   them is shown under each tracing rule side by side (services.financial.tracing), none chosen.
3. **By check**: a check from an owner's account paired with a deposit of the same amount into their account
   within the check window, before or after. The credit must read as a deposit (never a Zelle, wire or transfer).
4. **Payroll or a credit under another name**: the line names someone else and the money lands in their account.
5. **Out of an account held in several names**: only what leaves that account for them counts. Moving the owner's
   money into it is shown and never counted as reaching anyone.
6. **Their own pay, or a fee the line names**: payroll naming the person themselves, and payments into an account
   under their control whose line names a fee, costs or a bill. Kept as their own group; nothing checks here
   whether the fee was earned.

Pairing is exact: the same amount in the same currency, within the window shown on the screen. A rounded or merged
onward amount is left to tracing, never matched by loosening the amount.

Moves between the owner's own accounts are shown as such and never counted.

The brief (plan U3 F) never changes a route, a pair or a total: ``build`` computes the routes first and only then,
when the matter has brief points a person confirmed or changed, places each route in one of three groups (from the
brief, found outside it, against it) and adds the coverage line. A test proves the routes are identical with and
without a brief.

Nothing here says money was taken: these are payments and the rules that paired them.
"""
from __future__ import annotations

import datetime as _dt
import re
import uuid
from collections import defaultdict

from sqlalchemy import select

MAX_LINES = 500
TRANSFER_WINDOW_DAYS = 3
CHECK_WINDOW_DAYS = 10
REST_PAYEES = 12

ROUTES = {
    'direct': 'Direct',
    'control': 'Through an account under their control',
    'check': 'By check, deposited into their account',
    'other_name': 'Payroll or a credit under another name',
    'joint': 'Out of an account held in several names',
    'own_pay': 'Their own pay, or a fee or costs the line names',
}
ROUTE_ORDER = tuple(ROUTES)
DOCTRINE_WORDS = {
    'lowest_intermediate_balance': 'Lowest balance rule',
    'pro_rata': 'Shared in proportion',
    'first_in_first_out': 'First in, first out',
    'last_in_first_out': 'Last in, first out',
    'direct': 'One-to-one match only',
}
LIMITATION = ('These are payments and the rules that paired them. They do not say that any payment was not allowed: '
              'statements show where money went, never whether a use was permitted.')

_CHECK = re.compile(r'\b(?:CHECK|CHEQUE|CHK)\s*(?:NO\.?|#)?\s*\d{3,}\b')
_PAYROLL = re.compile(r'\bPAYROLL\b')
_PAYROLL_NAME = re.compile(r'\bPAYROLL\s+(?:INDN\s+)?([A-Z][A-Z\'-]*(?:\s+[A-Z][A-Z\'-]*){0,3})\s*$')
# A fee or costs the line itself names (case 3: "TRANSFER TO OPERATING XXXX2207 FEE HADDAD"). An invoice or bill is
# not enough: a shell company's invoice reads the same as an honest one, so those stay in the route and are counted
# beside it ("the line names an invoice or bill").
_FEE_WORDS = re.compile(r'\b(?:FEES?|COSTS?)\b')
_BILL_WORDS = re.compile(r'\b(?:INV|INVOICE|BILL(?:ED)?|RETAINER)\b')
_CASH = re.compile(r'\b(?:ATM|CASH)\b.*\bWITHDRAW|\bWITHDRAW\w*\b.*\b(?:ATM|CASH)\b|\bATM\b')


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _plain(text):
    from services.financial.matter_suggestions import plain
    return plain(text)


def _forms(name):
    from services.financial.matter_suggestions import name_forms
    return [f for f, _ in name_forms(name)[1]]


def _names(text, forms):
    words = f' {_plain(text)} '
    return any(f' {form} ' in words for form in forms)


def _day(row):
    value = row.get('chronology_date')
    return _dt.date.fromisoformat(value[:10]) if value else None


def _line(row):
    locator = row.get('locator') or {}
    return dict(id=str(row['key']), date=row.get('chronology_date'), amount_minor=abs(int(row.get('amount_minor') or 0)),
                currency=row.get('currency') or '', direction=row.get('direction'), description=row.get('description') or '',
                account_id=row.get('account_id'), account_label=row.get('account_label'),
                source_document_id=row.get('source_document_id'),
                page=locator.get('page') if isinstance(locator, dict) else None, proof_class=row.get('proof_class'))


def _is_p3(line):
    return str(line.get('proof_class') or '').lower() == 'p3'


def totals(lines):
    """{'counted': {currency: minor}, 'count': n, 'p3': {'count': n, 'totals': {...}}}: p0-p2 lines are summed; p3
    lines are counted beside, never added (proof class is computed, never raised by a person)."""
    counted, p3, p3_count = defaultdict(int), defaultdict(int), 0
    for line in lines:
        if _is_p3(line):
            p3[line['currency']] += line['amount_minor']
            p3_count += 1
        else:
            counted[line['currency']] += line['amount_minor']
    return dict(count=len(lines), counted=dict(counted), p3=dict(count=p3_count, totals=dict(p3)))


def _shown(lines):
    lines = sorted(lines, key=lambda l: (l['date'] or '', l['id']))
    return dict(lines=lines[:MAX_LINES], lines_shown=min(len(lines), MAX_LINES), **totals(lines))


def _add(a, b):
    out = defaultdict(int, a)
    for k, v in b.items():
        out[k] += v
    return dict(out)


# ---------------------------------------------------------------------------
# Accounts and people
# ---------------------------------------------------------------------------

def _people(state):
    """The trusted circle: every trusted person and other beneficiary, with the forms of their name."""
    out = []
    for role in state.get('roles') or []:
        if role.get('role') not in ('trusted', 'beneficiary'):
            continue
        name = ((role.get('party') or {}).get('name') or '').strip()
        if not name:
            continue
        out.append(dict(role_id=role.get('id'), role=role['role'], name=name, label=role.get('label'),
                        forms=_forms(name), brief_point_id=role.get('brief_point_id')))
    return out


def _owner_names(state):
    return [((r.get('party') or {}).get('name') or '').strip() for r in state.get('roles') or [] if r.get('role') == 'owner']


def classify_accounts(state, accounts, people):
    """{account id: dict(kind, person index or None, basis)} for every account a person gave a kind. An account
    under a trusted person's control or their own account belongs to the person whose name its holder prints; with
    one person in the circle and no name match, to that person (the kind itself says whose control it is under)."""
    by_id = {a['id']: a for a in accounts}
    kinds = {str(a['account_id']): a['kind'] for a in state.get('accounts') or [] if a.get('kind')}
    trusted = [i for i, p in enumerate(people) if p['role'] == 'trusted']
    out = {}
    for account_id, kind in kinds.items():
        account = by_id.get(account_id) or dict(id=account_id, label='Account', holders=[])
        person, basis = None, None
        if kind in ('trusted_own', 'trusted_control'):
            holders = ' ; '.join(account.get('holders') or [])
            hits = [i for i, p in enumerate(people) if p['forms'] and _names(holders, p['forms'])]
            if len(hits) == 1:
                person, basis = hits[0], 'held in their name'
            elif not hits and len(trusted) == 1:
                person, basis = trusted[0], 'the only trusted person on the matter'
            elif not hits and len(people) == 1:
                person, basis = 0, 'the only person in the circle on the matter'
        out[account_id] = dict(kind=kind, person=person, basis=basis, label=account.get('label') or 'Account')
    return out


# ---------------------------------------------------------------------------
# Pairing
# ---------------------------------------------------------------------------

def pair_payments(rows, sources, targets, *, transfer_days=TRANSFER_WINDOW_DAYS, check_days=CHECK_WINDOW_DAYS):
    """One-to-one pairs (debit, credit) of the same amount and currency between two different accounts, the debit on
    a ``sources`` account and the credit on a ``targets`` account, within ``transfer_days`` either side (a check:
    ``check_days`` either side, since a check can be deposited before the payer's bank debits it). The nearest
    dates pair first, then statement order; a row is used once."""
    debits = [r for r in rows if r.get('direction') == 'debit' and r['account_id'] in sources and _day(r)]
    credits = defaultdict(list)
    for r in rows:
        if r.get('direction') == 'credit' and r['account_id'] in targets and _day(r):
            credits[(r.get('currency'), abs(int(r['amount_minor'])))].append(r)
    candidates = []
    order = {r['key']: i for i, r in enumerate(rows)}
    from services.financial.matter_suggestions import names_other_means, reads_as_check_deposit
    for d in debits:
        is_check = bool(_CHECK.search(_plain(d['description'])))
        window = check_days if is_check else transfer_days
        # "TRANSFER TO CHK 4400" names a checking account, not check 4400: it is a transfer, paired as before
        is_check = is_check and not names_other_means(d['description'])
        for c in credits.get((d.get('currency'), abs(int(d['amount_minor']))), ()):
            if c['account_id'] == d['account_id']:
                continue
            if is_check and not reads_as_check_deposit(c['description']):
                continue        # a check arrives as a deposit, never as a Zelle, wire or transfer
            gap = (_day(c) - _day(d)).days
            if abs(gap) <= window:
                candidates.append((abs(gap), gap < 0, order[d['key']], order[c['key']], d, c, gap))
    used, pairs = set(), []
    for _, _, _, _, d, c, gap in sorted(candidates, key=lambda x: x[:4]):
        if d['key'] in used or c['key'] in used:
            continue
        used.add(d['key'])
        used.add(c['key'])
        pairs.append((d, c, gap))
    return pairs


def _route(debit, credit, source_kind, target_kind, person):
    d, c = _plain(debit['description']), _plain(credit['description'])
    if source_kind == 'joint':
        return 'joint'
    if target_kind == 'trusted_control':
        return 'own_pay' if _FEE_WORDS.search(d) else 'control'
    if _CHECK.search(d):
        return 'check'
    named = None
    from services.financial.matter_suggestions import receiver_name
    found = _PAYROLL_NAME.search(d)
    named = (found.group(1) if found else None) or receiver_name(credit['description'])
    if named:
        if _names(named, person['forms']) or any(f' {form} ' in f' {_plain(named)} ' for form in person['forms']):
            return 'own_pay' if (_PAYROLL.search(d) or _PAYROLL.search(c)) else 'direct'
        return 'other_name'
    return 'direct'


# ---------------------------------------------------------------------------
# Tracing through an account under a person's control
# ---------------------------------------------------------------------------

def trace_control(account_id, rows, periods, paid_in, onward_ids):
    """The amount of the owner's money that went on to the person, under each tracing rule, through one account
    under their control. ``paid_in``: credit row ids on this account that came from the owner's accounts.
    ``onward_ids``: debit row ids on this account that went to the person's own accounts. Stops with words when the
    account's statements leave a gap or have no printed opening balance (services.financial.continuity)."""
    from services.financial.money import Money
    from services.financial.tracing import Attribution, Doctrine, DOCTRINE_ORDER, Movement, TracingError, compare_doctrines
    from postgres.models.enums import ProofClass, TransactionDirection
    periods = sorted(periods, key=lambda p: (p['start'], p['end']))
    if not periods:
        return dict(stopped='No statement periods are saved for this account, so the money cannot be traced through it.')
    for earlier, later in zip(periods, periods[1:]):
        if (later['start'] - earlier['end']).days > 1:
            return dict(stopped=f"No statement covers {(earlier['end'] + _dt.timedelta(days=1)).isoformat()} to "
                                f"{(later['start'] - _dt.timedelta(days=1)).isoformat()}, so the money cannot be traced "
                                'through this account.')
    first = periods[0]
    if first.get('opening') is None:
        return dict(stopped='The first statement prints no opening balance, so the money cannot be traced through this '
                            'account.')
    mine = [r for r in rows if r['account_id'] == account_id]
    currencies = {r.get('currency') for r in mine} | {first.get('currency')}
    currencies.discard(None)
    currencies.discard('')
    if len(currencies) != 1:
        return dict(stopped='The account holds more than one currency, so the money cannot be traced through it.')
    currency = currencies.pop()
    order, movements, attributions = {}, [], []
    for i, r in enumerate(mine):
        tid = uuid.UUID(r['key'])
        order[r['key']] = i
        movements.append(Movement(transaction_id=tid, ordering_date=_day(r), row_index=i,
                                  amount=Money(abs(int(r['amount_minor'])), currency),
                                  direction=TransactionDirection(r['direction']),
                                  proof_class=ProofClass(str(r.get('proof_class') or 'p0').lower()),
                                  description=r.get('description')))
        if r['key'] in paid_in:
            attributions.append(Attribution(transaction_id=tid, claim_id='owner', amount=Money(abs(int(r['amount_minor'])), currency),
                                            basis="paid in from the owner's account"))
    if not attributions:
        return dict(stopped=None, rules=[])
    try:
        comparison = compare_doctrines(movements, attributions, opening_balance=Money(int(first['opening']), currency),
                                       doctrines=DOCTRINE_ORDER)
    except TracingError as exc:
        return dict(stopped=f'The money cannot be traced through this account: {exc}')
    rules = []
    for doctrine in DOCTRINE_ORDER:
        result = comparison.results[doctrine]
        reached = sum(int(d.by_claim.get('owner', Money(0, currency)).minor_units) for d in result.draws
                      if str(d.transaction_id) in onward_ids)
        rules.append(dict(rule=doctrine.value, label=DOCTRINE_WORDS.get(doctrine.value, doctrine.value),
                          reached_minor=reached, currency=currency, notes=list(result.notes)))
    return dict(stopped=None, rules=rules)


# ---------------------------------------------------------------------------
# The routes
# ---------------------------------------------------------------------------

def routes(state, accounts, rows, periods):
    """Everything that does not depend on the brief: the routes per person, the moves between the owner's accounts
    and into accounts held in several names, and what left the owner's accounts in the period."""
    people = _people(state)
    accts = classify_accounts(state, accounts, people)
    kind_of = {a: v['kind'] for a, v in accts.items()}
    owner = {a for a, k in kind_of.items() if k in ('owner', 'pooled')}
    joint = {a for a, k in kind_of.items() if k == 'joint'}
    own = {a for a, k in kind_of.items() if k == 'trusted_own'}
    control = {a for a, k in kind_of.items() if k == 'trusted_control'}
    circle = own | control
    person_of = {a: v['person'] for a, v in accts.items()}

    pairs = pair_payments(rows, owner | joint | control | own, owner | joint | circle)
    per = [dict(routes={k: [] for k in ROUTE_ORDER}, hops=[], returned=[], named_unpaired=[]) for _ in people]
    unassigned, moves_own, into_joint, out_of_joint_back = [], [], [], []
    paired_debits = {}
    for d, c, gap in pairs:
        s, t = d['account_id'], c['account_id']
        pair = dict(out=_line(d), into=_line(c), days=gap)
        if s in owner and t in owner:
            moves_own.append(pair)
        elif s in owner and t in joint:
            into_joint.append(pair)
        elif s in joint and t in owner:
            out_of_joint_back.append(pair)
        elif s in (owner | joint) and t in circle:
            p = person_of.get(t)
            if p is None:
                unassigned.append(dict(pair, account=accts[t]['label']))
                continue
            route = _route(d, c, kind_of[s], kind_of[t], people[p])
            per[p]['routes'][route].append(pair)
        elif s in control and t in own:
            # The next step belongs with the account it leaves, so tracing through that account sees it even when
            # the account is tied to someone else in the circle (a company named in its own right).
            p = person_of.get(s) if person_of.get(s) is not None else person_of.get(t)
            if p is not None:
                to = person_of.get(t)
                per[p]['hops'].append(dict(pair, to=people[to]['name'] if to is not None else accts[t]['label']))
            else:
                unassigned.append(dict(pair, account=accts[t]['label']))
            continue
        elif s in circle and t in (owner | joint):
            p = person_of.get(s)
            if p is not None:
                per[p]['returned'].append(pair)
            continue
        else:
            continue
        paired_debits[d['key']] = pair

    # A line from an owner's account that names a person in the circle but whose money is not seen arriving in an
    # account in the case: listed under Direct with that said, never paired by guesswork.
    for r in rows:
        if r.get('direction') != 'debit' or r['account_id'] not in (owner | joint) or r['key'] in paired_debits:
            continue
        hits = [i for i, p in enumerate(people) if p['forms'] and _names(r['description'], p['forms'])]
        if len(hits) == 1:
            per[hits[0]]['named_unpaired'].append(dict(out=_line(r), into=None, days=None))

    # Tracing through each account under a person's control.
    by_period = defaultdict(list)
    for p in periods:
        by_period[p['account_id']].append(p)
    out_people = []
    for i, person in enumerate(people):
        data = per[i]
        # The onward step: a transfer from an account under their control to their own account of the same amount as
        # one the owner's money paid in, within the transfer window, is "the same money passed on"; every other
        # transfer from that account to them is listed apart (their draws, which tracing apportions).
        fed = [x['into'] for k in ('control', 'own_pay') for x in data['routes'][k] if x['into']]
        onward_same, onward_other, taken = [], [], set()
        for h in sorted(data['hops'], key=lambda h: (h['out']['date'] or '', h['out']['id'])):
            match = next((f for f in fed if f['id'] not in taken and f['account_id'] == h['out']['account_id']
                          and f['amount_minor'] == h['out']['amount_minor'] and f['currency'] == h['out']['currency']
                          and f['date'] and h['out']['date'] and 0 <= (_dt.date.fromisoformat(h['out']['date'][:10])
                          - _dt.date.fromisoformat(f['date'][:10])).days <= TRANSFER_WINDOW_DAYS), None)
            if match:
                taken.add(match['id'])
                onward_same.append(dict(h, paid_in=match))
            else:
                onward_other.append(h)
        same_paid_in = {h['paid_in']['id'] for h in onward_same}
        route_list = []
        for key in ROUTE_ORDER:
            items = list(data['routes'][key])
            if key == 'direct':
                items += data['named_unpaired']
            if not items:
                continue
            outs = [x['out'] for x in items]
            entry = dict(key=key, label=ROUTES[key], pairs=sorted(items, key=lambda x: (x['out']['date'] or '', x['out']['id']))[:MAX_LINES],
                         pairs_shown=min(len(items), MAX_LINES), not_seen_arriving=sum(1 for x in items if x['into'] is None),
                         **totals(outs))
            if key == 'control':
                entry['through'] = []
                for account_id in sorted({x['into']['account_id'] for x in items}):
                    paid_in = {x['into']['id'] for x in items if x['into']['account_id'] == account_id}
                    fee_in = {x['into']['id'] for x in data['routes']['own_pay'] if x['into'] and x['into']['account_id'] == account_id}
                    hops = [h for h in data['hops'] if h['out']['account_id'] == account_id]
                    onward = {h['out']['id'] for h in hops}
                    same = sum(1 for x in items if x['into']['account_id'] == account_id and x['into']['id'] in same_paid_in)
                    entry['through'].append(dict(
                        account_id=account_id, account=accts[account_id]['label'],
                        names_a_bill=sum(1 for x in items if x['into']['account_id'] == account_id
                                         and _BILL_WORDS.search(_plain(x['out']['description']))),
                        same_amount_onward=same, differs_onward=len(paid_in) - same,
                        tracing=trace_control(account_id, rows, by_period.get(account_id, []), paid_in | fee_in, onward)))
            route_list.append(entry)
        own_accounts = [dict(account_id=a, label=v['label'], kind=v['kind'], basis=v['basis'])
                        for a, v in sorted(accts.items()) if v['person'] == i]
        counted = [x['out'] for k in ROUTE_ORDER for x in (data['routes'][k] + (data['named_unpaired'] if k == 'direct' else []))]
        out_people.append(dict(role_id=person['role_id'], role=person['role'], name=person['name'], label=person['label'],
                               brief_point_id=person['brief_point_id'], accounts=own_accounts, routes=route_list,
                               total=totals(counted),
                               next_step=_shown([h['out'] for h in onward_same]) | dict(pairs=onward_same[:MAX_LINES]),
                               other_from_control=_shown([h['out'] for h in onward_other]) | dict(pairs=onward_other[:MAX_LINES]),
                               returned=_shown([h['out'] for h in data['returned']]) | dict(pairs=data['returned'][:MAX_LINES])))

    # What left the owner's accounts in the period: every debit on an owner's account, less moves to another owner's
    # account. A move into an account held in several names is in it once; what later leaves that account is not
    # added again.
    own_move_ids = {m['out']['id'] for m in moves_own}
    left = [_line(r) for r in rows if r.get('direction') == 'debit' and r['account_id'] in owner and r['key'] not in own_move_ids]
    days = sorted(r['chronology_date'] for r in rows if r['account_id'] in owner and r.get('chronology_date'))
    types = {a['id']: a.get('account_type') for a in accounts}
    return dict(people=out_people, accounts=accts, types=types, owner_accounts=sorted(owner), joint_accounts=sorted(joint),
                moves_own=moves_own, into_joint=into_joint, joint_back=out_of_joint_back, unassigned=unassigned,
                left=left, period=dict(start=days[0][:10] if days else None, end=days[-1][:10] if days else None),
                rows=rows)


# ---------------------------------------------------------------------------
# The brief: three groups and the coverage line
# ---------------------------------------------------------------------------

_MONTHS = {m: i for i, m in enumerate(['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
                                       'september', 'october', 'november', 'december'], 1)}


def brief_points(state):
    """The points of the current brief a person confirmed or changed. Dropped points, and points on an earlier version
    of the brief, are history (the Review step reads the same: services.financial.leads)."""
    versions = state.get('brief_versions') or []
    current = versions[-1].get('version') if versions else None
    return [p for p in state.get('brief_points') or [] if p.get('decision') in ('confirmed', 'changed')
            and (current is None or p.get('brief_version') in (None, current))]


def _named_by_brief(person, points):
    if person.get('brief_point_id') and any(p.get('id') == person['brief_point_id'] for p in points):
        return True
    for p in points:
        party = ((p.get('value') or {}).get('party') or {})
        if p.get('kind') in ('trusted', 'beneficiary', 'owner') and party.get('name') and \
                party['name'].strip().casefold() == person['name'].casefold():
            return True
    return False


_START_WORDS = re.compile(r'\b(?:since|from|starting|started|start|began|begun|begin|beginning|gave|given|signed|appointed|'
                          r'hired|took over|power of attorney|access)\b', re.I)


def is_start(point):
    """Whether a date point says when the access began ("since March", "gave her nephew power of attorney on 14
    March"). Any other date ("short on 31 December") is shown and not tested against the payments. The role the
    reading gave the date decides; a point read before roles existed falls back to its words."""
    written = point.get('as_written') or {}
    if written.get('role'):
        # The reading says what the date marks; the person confirmed it with the point.
        return written['role'] == 'access_start'
    value = point.get('value') or {}
    words = ' '.join(str(x or '') for x in (written.get('quote'), written.get('what'), written.get('date_text'), value.get('date_text')))
    return bool(_START_WORDS.search(words))


def _date_of(point, period):
    """(date or None, words): the date a confirmed date point gives. A month the brief writes without a year is read
    as the first of that month only when the owner's statements hold a single year, and the words say so."""
    value = point.get('value') or {}
    if value.get('date'):
        return _dt.date.fromisoformat(value['date'][:10]), None
    text = (value.get('date_text') or (point.get('as_written') or {}).get('date_text') or '').strip()
    month = next((n for m, n in _MONTHS.items() if re.search(rf'\b{m}\b', text, re.I)), None)
    year = re.search(r'\b(\d{4})\b', text)
    if month and year:
        day = _dt.date(int(year.group(1)), month, 1)
        return day, f'"{text}" is read as from {day.day} {day.strftime("%B %Y")}, the first day the words allow'
    years = {d[:4] for d in (period.get('start'), period.get('end')) if d}
    if month and len(years) == 1:
        day = _dt.date(int(years.pop()), month, 1)
        return day, f'"{text}" is read as from {day.day} {day.strftime("%B %Y")}, the only {day.strftime("%B")} in the statements'
    return None, f'"{text}" gives no full date, so nothing was tested against it. Change the point to a date to test it.'


def _balances(periods, account_ids, labels, types=None):
    out = []
    by = defaultdict(list)
    for p in periods:
        if p['account_id'] in account_ids:
            by[p['account_id']].append(p)
    for account_id in sorted(by):
        ps = sorted(by[account_id], key=lambda p: (p['start'], p['end']))
        first, last = ps[0], ps[-1]
        opening, closing = first.get('opening'), last.get('closing')
        out.append(dict(account_id=account_id, account=labels.get(account_id, 'Account'), currency=first.get('currency'),
                        account_type=(types or {}).get(account_id),
                        start=first['start'].isoformat(), end=last['end'].isoformat(), opening_minor=opening,
                        closing_minor=closing, fell_by_minor=(opening - closing) if opening is not None and closing is not None else None,
                        source_document_ids=[first.get('source_document_id'), last.get('source_document_id')]))
    return out


def _cash_place(description):
    """Where a cash withdrawal was taken, as the line prints it ("ATM WITHDRAWAL HADLEY PIKE ST" -> "HADLEY PIKE
    ST"); "Place not printed" when the line names none."""
    text = re.sub(r'\b(?:ATM|CASH|WITHDRAWALS?|WITHDRWL|WDL|W/D|AT|NON|BANK|FEE)\b', ' ', _plain(description))
    text = re.sub(r'\b(?:X{2,}\d+|\d[\d/ :-]*)\b', ' ', text)
    return ' '.join(text.split()[:4]) or 'Place not printed'


def _payee(description):
    text = _plain(description)
    text = re.sub(r'\b(?:X{2,}\d+|\d[\d/ -]*)\b', ' ', text)
    return ' '.join(text.split()[:6]) or 'No description'


def groups(base, state, periods, paid_for_ids=None, paid_for_words=None):
    """The three groups and the coverage line, or None when the matter has no confirmed brief points. Every sum of
    money sits in exactly one group; a test of a figure cites lines and adds no money."""
    points = brief_points(state)
    if not points:
        return None
    labels = {a: v['label'] for a, v in base['accounts'].items()}
    people = base['people']
    named = [p for p in people if _named_by_brief(p, points)]
    unnamed = [p for p in people if p not in named]
    date_points = [p for p in points if p.get('kind') == 'date']
    tested_dates = []
    for point in date_points:
        if not is_start(point):
            written = point.get('as_written') or {}
            tested_dates.append(dict(point_id=point.get('id'), as_written=written, date=None, words=(
                f'"{written.get("quote") or written.get("date_text") or ""}" does not say when the access began, so no '
                'payment was tested against it.')))
            continue
        day, words = _date_of(point, base['period'])
        tested_dates.append(dict(point_id=point.get('id'), as_written=point.get('as_written') or {}, date=day, words=words))
    first_date = min((t['date'] for t in tested_dates if t['date']), default=None)

    from_brief, against, outside = [], [], []
    reached_named = []
    for person in named:
        early, later_routes = [], []
        for route in person['routes']:
            # Their own pay is kept as its own group whatever the date; any other route before the start goes against.
            keep = [x for x in route['pairs'] if route['key'] == 'own_pay'
                    or not (first_date and x['out']['date'] and x['out']['date'][:10] < first_date.isoformat())]
            gone = [x for x in route['pairs'] if x not in keep]
            early += gone
            reached_named += [x['out'] for x in route['pairs']]
            if keep:
                later_routes.append(dict(key=route['key'], label=route['label'], pairs=keep, **totals([x['out'] for x in keep])))
        from_brief.append(dict(kind='person', name=person['name'], role=person['role'], routes=later_routes,
                               **totals([x['out'] for r in later_routes for x in r['pairs']])))
        if early:
            against.append(dict(kind='before_date', name=person['name'], date=first_date.isoformat(),
                                words=next((t['words'] for t in tested_dates if t['date'] == first_date), None),
                                as_written=next((t['as_written'] for t in tested_dates if t['date'] == first_date), {}),
                                pairs=early, **totals([x['out'] for x in early])))
    for t in tested_dates:
        if t['date'] is None:
            against.append(dict(kind='date_not_tested', as_written=t['as_written'], words=t['words'], count=0, counted={},
                                p3=dict(count=0, totals={})))

    for person in unnamed:
        outside.append(dict(kind='person', name=person['name'], role=person['role'], routes=person['routes'],
                            **person['total']))
    if base['into_joint']:
        outside.append(dict(kind='into_joint', pairs=base['into_joint'],
                            accounts=sorted({labels.get(x['into']['account_id'], 'Account') for x in base['into_joint']}),
                            **totals([x['out'] for x in base['into_joint']])))
    # Cash, and everything else that left the owner's accounts that no route above holds: shown by payee, so the rest
    # is shown rather than hidden.
    route_ids = {x['out']['id'] for p in people for r in p['routes'] for x in r['pairs']}
    joint_ids = {x['out']['id'] for x in base['into_joint']}
    owner_side = base['owner_accounts']
    cash = [l for l in base['left'] if l['id'] not in route_ids and _CASH.search(_plain(l['description']))]
    cash += [_line(r) for r in base['rows'] if r.get('direction') == 'debit' and r['account_id'] in base['joint_accounts']
             and _CASH.search(_plain(r['description'])) and r['key'] not in route_ids]
    if cash:
        places = defaultdict(list)
        for l in cash:
            places[_cash_place(l['description'])].append(l)
        outside.append(dict(kind='cash', places=[dict(place=k, **_shown(v)) for k, v in
                                                 sorted(places.items(), key=lambda kv: (-sum(l['amount_minor'] for l in kv[1]), kv[0]))],
                            **_shown(cash)))
    cash_ids = {l['id'] for l in cash}
    # Payments for the trusted person (What changed and Follow the money share that check): the owner's and the joint
    # account's lines its leads name, each once.
    paid = [_line(r) for r in base['rows'] if r['key'] in (paid_for_ids or set()) and r.get('direction') == 'debit'
            and r['account_id'] in set(owner_side) | set(base['joint_accounts']) and r['key'] not in route_ids | cash_ids]
    if paid:
        outside.append(dict(kind='paid_for', **_shown(paid)))
    elif paid_for_words:
        outside.append(dict(kind='paid_for_missing', words=paid_for_words, count=0, counted={}, p3=dict(count=0, totals={})))
    paid_ids = {l['id'] for l in paid}
    rest = [l for l in base['left'] if l['id'] not in route_ids | joint_ids | cash_ids | paid_ids]
    by_payee = defaultdict(list)
    for l in rest:
        by_payee[_payee(l['description'])].append(l)
    ranked = sorted(by_payee.items(), key=lambda kv: (-sum(l['amount_minor'] for l in kv[1]), kv[0]))
    outside.append(dict(kind='rest', payees=[dict(payee=k, **_shown(v)) for k, v in ranked[:REST_PAYEES]],
                        more_payees=max(0, len(ranked) - REST_PAYEES),
                        more=_shown([l for _, v in ranked[REST_PAYEES:] for l in v]), **totals(rest)))

    # Figures as the brief wrote them, beside what the records show. The figure is never replaced.
    balances = _balances(periods, set(owner_side) | set(base['joint_accounts']), labels, base.get('types'))
    for point in [p for p in points if p.get('kind') == 'figure']:
        written = point.get('as_written') or {}
        quote = ' '.join(str(written.get(k) or '') for k in ('quote', 'what')).casefold()
        ranked_bal = sorted(balances, key=lambda b: (not any(w in quote for w in _account_words(b['account'], b.get('account_type'))),
                                                     b['account']))
        against.append(dict(kind='figure', as_written=written, value=point.get('value') or {}, balances=ranked_bal,
                            reached_named=totals(reached_named), count=0, counted={}, p3=dict(count=0, totals={})))
    if base['moves_own']:
        against.append(dict(kind='own_moves', pairs=base['moves_own'], **totals([x['out'] for x in base['moves_own']])))

    left_totals = totals(base['left'])
    coverage = dict(named=totals(reached_named)['counted'], left=left_totals['counted'], left_count=left_totals['count'],
                    left_p3=left_totals['p3'], period=base['period'], named_people=[p['name'] for p in named])
    return dict(coverage=coverage, from_brief=from_brief, outside=outside, against=against)


def _account_words(label, account_type=None):
    words = set(_plain(f'{label} {account_type or ""}').casefold().split())
    return {w for w in words if w in ('savings', 'checking', 'joint', 'trust', 'operating', 'business', 'personal')}


# ---------------------------------------------------------------------------
# The whole answer, and the database
# ---------------------------------------------------------------------------

def build(state, accounts, rows, periods, paid_for_ids=None, paid_for_words=None):
    base = routes(state, accounts, rows, periods)
    marked = base['accounts']
    unmarked = [dict(account_id=a['id'], label=a.get('label')) for a in accounts if a['id'] not in marked]
    for a in accounts:
        if a['id'] in marked:
            marked[a['id']]['account_type'] = a.get('account_type')
    view = dict(
        rules=dict(transfer_window_days=TRANSFER_WINDOW_DAYS, check_window_days=CHECK_WINDOW_DAYS,
                   amount='the same amount to the cent, in the same currency'),
        period=base['period'], owners=_owner_names(state), people=base['people'],
        accounts=[dict(account_id=a, **{k: v for k, v in m.items()}) for a, m in sorted(marked.items())],
        unmarked_accounts=unmarked,
        moves_own=dict(pairs=base['moves_own'][:MAX_LINES], **totals([x['out'] for x in base['moves_own']])),
        into_joint=dict(pairs=base['into_joint'][:MAX_LINES], **totals([x['out'] for x in base['into_joint']])),
        joint_back=dict(pairs=base['joint_back'][:MAX_LINES], **totals([x['out'] for x in base['joint_back']])),
        unassigned=dict(pairs=base['unassigned'][:MAX_LINES], **totals([x['out'] for x in base['unassigned']])),
        left=totals(base['left']),
        limitation=LIMITATION,
    )
    view['brief'] = groups(base, state, periods, paid_for_ids, paid_for_words)
    return view


def _accounts(session, case_id):
    from postgres.models.financial import FinancialAccount as A
    from services.financial.matter_suggestions import _digits, statement_headers, split_holders
    out = {}
    for a in session.scalars(select(A).where(A.case_id == case_id).order_by(A.id).limit(1001)):
        tail = _digits(a.identifier_as_printed)[-4:]
        out[str(a.id)] = dict(id=str(a.id), label=' '.join(x for x in (a.institution_name or 'Account', tail) if x),
                              account_type=a.account_type, holders=split_holders(a.holder_name) if a.holder_name else [])
    if len(out) > 1000:
        from services.financial.matters import MatterError
        raise MatterError('More than 1,000 accounts; no incomplete answer was returned.', 409)
    for statement in statement_headers(session, case_id):
        account = out.get(statement.get('account_id') or '')
        if account:
            for name in split_holders(statement.get('holder')):
                if name not in account['holders']:
                    account['holders'].append(name)
    return list(out.values())


def _periods(session, case_id):
    from postgres.models.financial import FinancialSourceDocument as D, FinancialStatementPeriod as P
    query = (select(P.account_id, P.period_start, P.period_end, P.opening_balance_minor, P.closing_balance_minor,
                    P.currency, P.source_document_id)
             .join(D, D.id == P.source_document_id)
             .where(P.case_id == case_id, D.case_id == case_id, D.status == 'admitted', D.superseded_by_id.is_(None)))
    return [dict(account_id=str(a), start=s, end=e, opening=o, closing=c, currency=cur, source_document_id=str(doc))
            for a, s, e, o, c, cur, doc in session.execute(query) if s and e]


def consolidate(state, accounts, rows, periods, mapping):
    """Read accounts a person consolidated (services.financial.account_consolidation) as one account: rows, periods
    and kinds move to the retained record; holders are joined. A kind set on the retained record wins; otherwise
    the first kind set on any of its records. Returns (state, accounts, rows, periods), copies."""
    root = {str(k): str(v) for k, v in (mapping or {}).items()}
    if all(k == v for k, v in root.items()):
        return state, accounts, rows, periods
    to = lambda a: root.get(str(a), str(a)) if a else a
    merged = {}
    for a in sorted(accounts, key=lambda a: (to(a['id']) != a['id'], a['id'])):
        r = to(a['id'])
        if r not in merged:
            merged[r] = dict(a, id=r, holders=list(a.get('holders') or []))
        else:
            merged[r]['holders'] += [h for h in a.get('holders') or [] if h not in merged[r]['holders']]
    kinds = {}
    for item in sorted(state.get('accounts') or [], key=lambda x: to(x['account_id']) != str(x['account_id'])):
        kinds.setdefault(to(item['account_id']), dict(item, account_id=to(item['account_id'])))
    state = dict(state, accounts=list(kinds.values()))
    rows = [dict(r, account_id=to(r['account_id'])) for r in rows]
    periods = [dict(p, account_id=to(p['account_id'])) for p in periods]
    return state, list(merged.values()), rows, periods


def _inputs(session, case_id, state):
    from services.financial.account_consolidation import canonical_map
    from services.financial.matter_suggestions import current_payments
    return consolidate(state, _accounts(session, case_id), current_payments(session, case_id), _periods(session, case_id),
                       canonical_map(session, case_id))


def reaching_view(session, *, case_id, matter_id):
    from services.financial import matters as M
    matter = M._matter(session, case_id, matter_id)
    state = M.matter_view(session, case_id, matter)
    paid_ids, paid_words = None, None
    if brief_points(state):
        paid_ids, paid_words = _paid_for(session, case_id, state)
    view = build(*_inputs(session, case_id, state), paid_ids, paid_words)
    return dict(case_id=str(case_id), matter_id=str(matter.id), **view)


def _paid_for(session, case_id, matter):
    """(payment ids, words): the lines the paid-for check's leads name, read only when the brief's groups are shown."""
    try:
        from services.financial.paid_for import registry_leads
    except ImportError:
        return None, 'Payments that paid for the trusted person are not in this build.'
    result = registry_leads(session, case_id, matter)
    ids = {i for lead in result.get('leads') or [] for i in lead.get('transaction_ids') or []}
    return ids, result.get('words')


# ---------------------------------------------------------------------------
# For the Review step (fraud plan U2): the coverage line and the routes as leads
# ---------------------------------------------------------------------------

def _load(session, case_id, matter):
    return build(*_inputs(session, case_id, matter))


def _money_words(values):
    from services.financial.judgements import money
    return ' and '.join(money(v, k) for k, v in sorted(values.items())) or '0.00'


_BUSINESS = re.compile(r'\b(?:LLC|INC|PLLC|LTD|LLP|LP|CORP|CO|COMPANY|BANK|TRUST|LAW|CONSULTING|SUPPLY|FUND|CLUB|CHURCH|UNION)\b',
                       re.I)


def whose_money(owners, accounts=None):
    """"Edith's", "Harrow Lane Dental Supply LLC's", or, with no owner named, "the owners'" where the money is held
    for several owners (a pooled account) and "the owner's" otherwise. People give their first name; a business keeps
    its name; a description typed for the owner ('her clients') is kept whole ("her clients'"). The screen uses the same rule (lib/reaching.ts firstName)."""
    owner = next((o for o in owners or [] if o), None)
    if not owner:
        pooled = any(a.get('kind') == 'pooled' for a in accounts or [])
        return "the owners'" if pooled else "the owner's"
    clean = ' '.join(re.sub(r'\([^)]*\)', ' ', owner).split())
    if clean[:1].islower():
        # A description typed for the owner ('her clients'), not a name: kept whole, "her clients'".
        return f"{clean}'" if clean.endswith('s') else f"{clean}'s"
    words = clean.split()
    return f"{words[0] if 2 <= len(words) <= 4 and not _BUSINESS.search(clean) else clean}'s"


def coverage_of(view, owners=None):
    """The coverage line from a built view, or None without confirmed brief points."""
    brief = view.get('brief')
    if not brief:
        return None
    cov = brief['coverage']
    currency = next(iter(sorted(cov['left'])), None) or next(iter(sorted(cov['named'])), None)
    whose = whose_money(owners or view.get('owners'), view.get('accounts'))
    words = (f"Your brief points at {_money_words(cov['named'])} of the {_money_words(cov['left'])} that left {whose} "
             'accounts (moves between them left out). The rest is shown.')
    return dict(points_at_minor=cov['named'].get(currency, 0) if currency else 0,
                left_minor=cov['left'].get(currency, 0) if currency else 0, currency=currency, words=words,
                points_at=cov['named'], left=cov['left'])


def coverage(session, case_id, matter):
    """U2's Review shows the same coverage line as Follow the money. ``matter``: matter_view output."""
    return coverage_of(_load(session, case_id, matter))


def _authority_start(matter):
    days = [a.get('date_from') for a in matter.get('authority') or [] if a.get('kind') == 'dates' and a.get('date_from')
            and not a.get('not_in_production')]
    return min(days) if days else None


def leads_of(view, matter):
    """One lead per person and route, split at the date access began (the matter's dates of authority, when
    entered), so lines before it form their own lead. Leads never read the brief."""
    import hashlib
    import json as _json
    start = _authority_start(matter)
    day = f"{_dt.date.fromisoformat(start[:10]).day} {_dt.date.fromisoformat(start[:10]).strftime('%b %Y')}" if start else ''
    whose = whose_money(view.get('owners'), view.get('accounts'))
    out = []
    roles = {r.get('id'): r for r in matter.get('roles') or []}
    for person in view['people']:
        party = ((roles.get(person['role_id']) or {}).get('party') or {})
        for route in person['routes']:
            parts = [(None, route['pairs'])]
            if start:
                before = [x for x in route['pairs'] if (x['out']['date'] or '')[:10] < start]
                after = [x for x in route['pairs'] if x not in before]
                parts = [(p, xs) for p, xs in (('before', before), ('after', after)) if xs]
            for part, pairs in parts:
                outs = [x['out'] for x in pairs]
                ins = [x['into'] for x in pairs if x['into']]
                ids = sorted({l['id'] for l in outs + ins})
                kind = f"reaching_{route['key']}"
                sums = totals(outs)['counted']
                currency = next(iter(sorted(sums)), outs[0]['currency'] if outs else '')
                when = {'before': f', before {day}', 'after': f', from {day}'}.get(part, '')
                out.append(dict(
                    id=hashlib.sha256(_json.dumps([kind, ids]).encode()).hexdigest(), kind=kind,
                    title=f"Money reaching {person['name']}: {route['label']}{when}",
                    transaction_ids=ids, amount_minor=str(sums.get(currency, 0)), currency=currency,
                    # the lines where these payments arrived: listed with them, never added to them
                    arrival_ids=sorted({l['id'] for l in ins} - {l['id'] for l in outs}),
                    explanation=(f"{len(outs)} {'payment' if len(outs) == 1 else 'payments'} left {whose} accounts and "
                                 "arrived in accounts of "
                                 f"{person['name']}, paired by the same amount within the window shown."),
                    limitation=LIMITATION, party_ids=[party['id']] if party.get('id') else [],
                    to_names=[person['name']], to_account_ids=sorted({l['account_id'] for l in ins if l.get('account_id')}),
                    account_ids=sorted({l['account_id'] for l in outs if l.get('account_id')}),
                    first_date=min((l['date'] or '')[:10] for l in outs), last_date=max((l['date'] or '')[:10] for l in outs),
                    route=route['key'], before_authority=part == 'before'))
    return out


def reaching_leads(session, case_id, matter):
    """U2's lead registry: run(session, case_id, matter) -> dict(leads, words)."""
    view = _load(session, case_id, matter)
    words = None
    if not view['people']:
        words = 'Nobody is marked as trusted with the money or as someone else who benefited.'
    elif not view['accounts']:
        words = "No account has a kind yet, so no route can be followed."
    return dict(leads=leads_of(view, matter), words=words)
