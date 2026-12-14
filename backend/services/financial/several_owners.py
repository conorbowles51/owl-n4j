"""Accounts holding several owners' money (fraud plan U7): what is owed to each owner against the bank balance.

An account a person marked "holds several people's money" (a client trust account, an escrow account, a pooled fund)
or "held in several names" (a joint account) hides who owns what: the bank shows one balance. What each owner is owed
comes from documents (settlement statements, client ledgers, retainer letters), so a person enters it on the matter
(``owed`` part, services.financial.matters):

* ``owner``: an owner of the account (a client, a matter, a member, a joint holder), with words printed on its lines;
* ``opening``: an amount already held for an owner on a date, from a document;
* ``entitlement``: a fee or cost the trusted person was entitled to take from an owner's money, from a document, with
  the payment that took it where there is one;
* ``line``: a statement line attributed to an owner, as money received for them or paid to or for them.

Loupe suggests the owner of a line from words printed on it (an owner's name or reference) and a joint holder's
deposits from the account the money came from. A suggestion enters no figure until a person confirms it.

From those entries and the account's current payments (corrections applied; a corrected line's replacement, never the
original) this works out, per account:

* what is owed to each owner over time: money held at the start and received for them, less what was paid to or for
  them, less the fees and costs entered from a document;
* the sum owed against the bank balance, day by day and at each month end, and the shortfall;
* leads: the balance below what is owed; an owner below zero; an owner paid only after another owner's money arrived
  while the balance was short (lapping); transfers to the trusted person's accounts with no fee or cost entered for
  them; interest credited and paid on, closed as pairs by a rule the screen states; the trusted person's own money
  entering the account;
* for a joint account, each holder's net contribution, which is a contribution, never a ruling on ownership;
* how what is left would be shared among the owners still owed under four named rules, every rule's figure shown and
  none chosen.

Nothing here is a finding. Headline figures count proof classes p0 to p2; p3 lines are counted beside.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import date, timedelta

from services.financial.before_after import (
    TOTAL_CLASSES, _BANK, _names_trusted, _upper, current_rows, day_words, exact_pairs, money, short_name,
    statement_balances,
)

SCHEMA = 'loupe.financial.several_owners/1'
INTEREST_PAIR_DAYS = 5
POOL_KINDS = ('pooled', 'joint')
TRUSTED_SIDE = ('trusted_own', 'trusted_control')
OWNER_KINDS = ('owner', 'joint', 'pooled')

LEAD_LIMIT = 'A lead to ask about, not a finding. The statements show where money went, never whether a use was allowed.'
OWED_LIMIT = ('What is owed comes only from the amounts entered from documents. A deposit not attributed to anyone, '
              'or an owner not entered, changes these figures. ' + LEAD_LIMIT)
CONTRIBUTION_WORDS = ('A contribution is what each holder put in less what was paid out to them. It is not a ruling '
                      'on who owns the money.')

RULES = [
    ('pro_rata', 'Shared in proportion to what each put in',
     "Each owner still owed gets a share of what is left in proportion to the money held or received for them, less "
     "fees and costs, and never more than they are owed."),
    ('lowest_balance', 'Capped at the lowest balance since their money arrived',
     "Each owner's claim is capped at the lowest balance the account reached after their money first arrived, because "
     "money paid out cannot be refilled by later deposits. Each owner gets their capped claim; where the capped claims "
     "come to more than is left, it is shared in proportion to them; anything above them goes to no owner under this rule."),
    ('net_loss', 'The same share of each net loss',
     "Each owner still owed gets the same fraction of what they are owed: money held or received for them, less fees, "
     "costs and what was paid to them."),
    ('rising_tide', 'Earlier payments count toward each share',
     "Payments an owner already received count toward their share, so what is left goes first to the owners who got "
     "back the smallest part of their money, until every owner has the same part back."),
]


class SeveralOwnersError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _d(value):
    return date.fromisoformat(value) if isinstance(value, str) else value


def _line(row):
    return dict(id=row['key'], date=row['chronology_date'], description=row.get('description') or '',
                amount_minor=str(row['amount_minor']), direction=row['direction'], currency=row['currency'],
                account_id=row['_account'], proof_class=row.get('proof_class'))


def _figure(rows):
    counted = [r for r in rows if r.get('proof_class') in TOTAL_CLASSES]
    return dict(count=len(rows), total_minor=str(sum(int(r['amount_minor']) for r in counted)),
                not_counted=len(rows) - len(counted), ids=sorted(r['key'] for r in rows))


def _lead(kind, check, title, reason, rows, *, account, limitation=LEAD_LIMIT, extra=None):
    keys = sorted(r['key'] for r in rows)
    digest = hashlib.sha256(json.dumps(['several_owners', kind, account, keys]).encode()).hexdigest()
    ordered = sorted(rows, key=lambda r: (r['chronology_date'], r['key']))
    lead = dict(id=digest, kind=kind, check=check, title=title, reason=reason, limitation=limitation,
                account_id=account, figure=_figure(rows), transaction_ids=keys, lines=[_line(r) for r in ordered])
    if extra:
        lead.update(extra)
    return lead


def _words_of(text):
    return re.findall(r'[A-Z0-9][A-Z0-9\-]*', (text or '').upper())


_DROP = {'SYNTHETIC', 'THE', 'AND', 'OF', 'MR', 'MRS', 'MS', 'DR', 'LLC', 'INC', 'PLLC', 'ESTATE', 'CLIENT', 'MATTER'}


def _name_tokens(name):
    """The words of an owner's name that identify them on a line: the surname and any word of four or more letters."""
    bare = re.sub(r'\([^)]*\)', ' ', name or '')
    words = [w for w in _words_of(bare) if w not in _DROP]
    return {w for w in words if len(w) >= 4 or w == (words[-1] if words else None)}


def _reference_tokens(reference):
    words = [w for w in _words_of(reference) if w not in _DROP]
    return [w for w in words if any(c.isdigit() for c in w) or len(w) >= 4]


def _allocate(total, weights):
    """Split ``total`` minor units in proportion to ``weights`` by largest remainder; the parts sum to the total."""
    weights = {k: max(0, int(v)) for k, v in weights.items()}
    whole = sum(weights.values())
    if total <= 0 or whole <= 0:
        return {k: 0 for k in weights}
    raw = {k: total * w for k, w in weights.items()}
    parts = {k: v // whole for k, v in raw.items()}
    left = total - sum(parts.values())
    for k in sorted(weights, key=lambda k: (-(raw[k] % whole), k))[:left]:
        parts[k] += 1
    return parts


def _fill(total, weights, caps):
    """Share ``total`` in proportion to ``weights``, never giving anyone more than their cap; what a capped owner
    cannot take is shared among the rest the same way."""
    out = {k: 0 for k in weights}
    left, open_ = total, {k for k in weights if caps.get(k, 0) > 0 and weights[k] > 0}
    while left > 0 and open_:
        parts = _allocate(left, {k: weights[k] for k in open_})
        over = {k for k in open_ if out[k] + parts[k] >= caps[k]}
        if not over:
            for k in open_:
                out[k] += parts[k]
            left = 0
            break
        for k in over:
            left -= caps[k] - out[k]
            out[k] = caps[k]
        open_ -= over
    return out


def _rising_tide(total, contributed, withdrawn, caps):
    """Earlier payments count toward each share: every owner still taking a share ends with the same part of what
    they put in (paid back before plus share now), as far as ``total`` reaches. An owner already above that level
    takes nothing, and nobody takes more than their cap. Whole minor units; the shares sum to what is shared."""
    active = {k for k in contributed if contributed[k] > 0 and caps.get(k, 0) > 0}
    out = {k: 0 for k in contributed}
    fixed = {}
    while active:
        pot = total - sum(fixed.values()) + sum(withdrawn[k] for k in active)
        level = _allocate(pot, {k: contributed[k] for k in active})
        share = {k: level[k] - withdrawn[k] for k in active}
        below = {k for k in active if share[k] < 0}
        over = {k for k in active if share[k] > caps[k]}
        if below:
            active -= below
            continue
        if over:
            for k in over:
                fixed[k] = caps[k]
            active -= over
            continue
        out.update(share)
        break
    out.update(fixed)
    return out


# ---------------------------------------------------------------------------
# The matter's entries
# ---------------------------------------------------------------------------

def entries_by_account(matter, canonical):
    """{account: {'owners': [...], 'openings': [...], 'entitlements': [...], 'lines': [...]}} from the matter's
    ``owed`` part, with each account id consolidated as the ledger does."""
    out = defaultdict(lambda: dict(owners=[], openings=[], entitlements=[], lines=[]))
    for item in (matter or {}).get('owed') or []:
        account = canonical.get(item['account_id'], item['account_id'])
        bucket = dict(owner='owners', opening='openings', entitlement='entitlements', line='lines')[item['kind']]
        out[account][bucket].append(item)
    return out


def counts_as_document(item):
    """An amount counts only when it cites a produced document (Who's who's own rule for authority items)."""
    return bool(item.get('source')) and not item.get('not_in_production')


# ---------------------------------------------------------------------------
# The analysis (pure: tests call it with rows)
# ---------------------------------------------------------------------------

def analyse(rows, *, matter, accounts=None, canonical=None, identifiers=None, balances=(), transfer_pairs=(),
            superseded=None, paid_for_ids=None):
    """``rows``: the case's current payments (before_after.current_rows). ``accounts``: {account id: label}.
    ``identifiers``: {account id: printed number}. ``balances``: before_after.statement_balances groups.
    ``superseded``: {original payment id: its current replacement id} for attributions made before a correction.
    ``paid_for_ids``: {payment id: words} of payments U4 reads as paid for the trusted person. Nothing is stored."""
    canonical = dict(canonical or {})
    accounts = dict(accounts or {})
    identifiers = dict(identifiers or {})
    superseded = dict(superseded or {})
    paid_for_ids = dict(paid_for_ids or {})
    kinds = {}
    for item in (matter or {}).get('accounts') or []:
        kinds[canonical.get(item['account_id'], item['account_id'])] = item.get('kind')
    dated, undated = [], []
    for row in rows:
        row = dict(row)
        row['_account'] = canonical.get(row['account_id'], row['account_id'])
        accounts.setdefault(row['_account'], row.get('account_label') or 'Account')
        (undated if row.get('chronology_basis') == 'statement_end_ordering_only' else dated).append(row)
    by_key = {r['key']: r for r in dated}
    by_account = defaultdict(list)
    for row in dated:
        by_account[row['_account']].append(row)
    for group in by_account.values():
        group.sort(key=lambda r: (r['chronology_date'], r['key']))
    partner = defaultdict(list)
    for pair in transfer_pairs:
        debit, credit = by_key.get(pair['debit_id']), by_key.get(pair['credit_id'])
        if debit and credit and debit['_account'] != credit['_account']:
            partner[debit['key']].append(credit)
            partner[credit['key']].append(debit)
    roles = (matter or {}).get('roles') or []
    trusted_names = [(r.get('party') or {}).get('name') for r in roles if r.get('role') == 'trusted']
    owner_names = [(r.get('party') or {}).get('name') for r in roles if r.get('role') == 'owner']
    trusted_short = ' and '.join(short_name(n) for n in trusted_names if n) or 'the trusted person'
    trusted_accounts = sorted(a for a, k in kinds.items() if k in TRUSTED_SIDE)
    trusted_tails = {a: re.sub(r'\D', '', identifiers.get(a) or '')[-4:] for a in trusted_accounts}
    trusted_tails = {a: t for a, t in trusted_tails.items() if len(t) == 4}
    entries = entries_by_account(matter, canonical)

    def to_trusted(row):
        """A payment between this account and the trusted person's accounts: paired with a line there, or printing
        the last four digits of one of their account numbers."""
        if any(kinds.get(p['_account']) in TRUSTED_SIDE for p in partner.get(row['key'], [])):
            return True
        text = _upper(row)
        return any(re.search(r'(X{2,}|\*+|\b)' + tail + r'\b', text) for tail in trusted_tails.values())

    results, leads = [], []
    for account in sorted(a for a, k in kinds.items() if k in POOL_KINDS):
        result, found = _account(account, kinds[account], by_account.get(account, []), entries.get(account) or
                                 dict(owners=[], openings=[], entitlements=[], lines=[]), accounts=accounts,
                                 balances=balances, canonical=canonical, partner=partner, kinds=kinds,
                                 to_trusted=to_trusted, trusted_names=trusted_names, owner_names=owner_names,
                                 trusted_short=trusted_short, superseded=superseded, paid_for_ids=paid_for_ids,
                                 undated=[r for r in undated if r['_account'] == account])
        results.append(result)
        leads.extend(found)
    return dict(schema=SCHEMA, accounts=results, leads=leads, rules=[dict(key=k, label=l, words=w) for k, l, w in RULES],
                words=None if results else
                "No account is marked as holding several people's money or held in several names. Mark one on "
                "Who's who to see what is owed to each owner.")


def _opening_balance(account, balances, canonical):
    periods = []
    for group in balances or []:
        if canonical.get(group['account_id'], group['account_id']) == account and group.get('balance_kind') == 'asset':
            periods.extend(p for p in group['periods'] if p.get('start'))
    periods.sort(key=lambda p: (p['start'], p.get('end') or ''))
    return periods


def _account(account, kind, arows, entry, *, accounts, balances, canonical, partner, kinds, to_trusted, trusted_names,
             owner_names, trusted_short, superseded, paid_for_ids, undated):
    label = accounts.get(account) or 'Account'
    currencies = sorted({r['currency'] for r in arows})
    currency = currencies[0] if len(currencies) == 1 else (currencies[0] if currencies else None)
    by_key = {r['key']: r for r in arows}
    owners = {o['id']: o for o in entry['owners']}
    owner_name = {o['id']: o.get('name') or 'Owner' for o in entry['owners']}

    # Attributions a person made, followed through corrections to the current line.
    attributed, stale, changed = {}, [], []
    for item in entry['lines']:
        key = item.get('transaction_id')
        current = key
        seen = set()
        while current not in by_key and current in superseded and current not in seen:
            seen.add(current)
            current = superseded[current]
        if current not in by_key or item.get('owner_id') not in owners:
            stale.append(item)
            continue
        if current != key:
            changed.append(dict(entry_id=item['id'], was=key, now=current))
        attributed[current] = item
    entitled_rows = {}
    for item in entry['entitlements']:
        key = item.get('transaction_id')
        while key and key not in by_key and key in superseded:
            key = superseded[key]
        if key in by_key:
            entitled_rows.setdefault(key, []).append(item)

    # Interest credited and paid on: an interest credit and a payment out of the same amount within a few days.
    interest_pairs, paired = [], set()
    credits = [r for r in arows if r['direction'] == 'credit' and _BANK.search(_upper(r)) and r['key'] not in attributed]
    for credit in credits:
        when = _d(credit['chronology_date'])
        match = next((r for r in arows if r['direction'] == 'debit' and r['key'] not in paired
                      and r['key'] not in attributed and r['amount_minor'] == credit['amount_minor']
                      and r['currency'] == credit['currency']
                      and 0 <= (_d(r['chronology_date']) - when).days <= INTEREST_PAIR_DAYS), None)
        if match:
            paired.update((credit['key'], match['key']))
            interest_pairs.append(dict(credit=_line(credit), debit=_line(match)))
    interest_unpaired = [r for r in credits if r['key'] not in paired]

    def classify(row):
        if row['key'] in attributed:
            return 'received' if attributed[row['key']].get('role') == 'received' else 'paid'
        if row['key'] in paired:
            return 'interest'
        if row['direction'] == 'credit':
            if to_trusted(row) or _names_trusted(row, trusted_names):
                return 'trusted_in'
            if row in interest_unpaired:
                return 'interest_kept'
            return 'unattributed_in'
        if kind == 'pooled' and to_trusted(row):
            return 'to_trusted_entitled' if row['key'] in entitled_rows else 'to_trusted'
        if kind == 'joint' and (to_trusted(row) or row['key'] in paid_for_ids):
            return 'left_for_trusted'
        return 'unattributed_out'

    classes = defaultdict(list)
    for row in arows:
        classes[classify(row)].append(row)

    # Each owner's events: held at the start, received, paid, fees and costs. Amounts entered with no document are
    # listed and not counted.
    events = defaultdict(list)  # owner id -> [(date, delta, what, ref)]
    not_counted = []
    for item in entry['openings']:
        if item.get('owner_id') not in owners:
            continue
        if not counts_as_document(item):
            not_counted.append(dict(entry_id=item['id'], why='No document is cited for this amount.'))
            continue
        events[item['owner_id']].append((item['date'], int(item['amount_minor']), 'opening', item['id']))
    for item in entry['entitlements']:
        if item.get('owner_id') not in owners:
            continue
        if not counts_as_document(item):
            not_counted.append(dict(entry_id=item['id'], why='No document is cited for this fee or cost.'))
            continue
        events[item['owner_id']].append((item['date'], -int(item['amount_minor']), 'entitlement', item['id']))
    p3_attributed = []
    for key, item in attributed.items():
        row = by_key[key]
        if row.get('proof_class') not in TOTAL_CLASSES:
            p3_attributed.append(row)
            continue
        sign = 1 if item.get('role') == 'received' else -1
        events[item['owner_id']].append((row['chronology_date'], sign * int(row['amount_minor']), item.get('role'), key))
    for owner in events:
        events[owner].sort(key=lambda e: (e[0], e[1] < 0, e[3]))

    # The bank balance, from the first statement's printed opening balance and every current line after it.
    periods = _opening_balance(account, balances, canonical)
    opening_minor = int(periods[0]['opening_minor']) if periods and periods[0].get('opening_minor') is not None else None
    opening_date = periods[0]['start'] if periods else (arows[0]['chronology_date'] if arows else None)
    delta_by_day = defaultdict(int)
    for row in arows:
        sign = 1 if row['direction'] == 'credit' else -1
        delta_by_day[row['chronology_date']] += sign * int(row['amount_minor'])
    owner_delta = defaultdict(lambda: defaultdict(int))
    for owner, items in events.items():
        for when, delta, _what, _ref in items:
            owner_delta[when][owner] += delta
    days = sorted(set(delta_by_day) | set(owner_delta) | ({opening_date} if opening_date else set()))
    series, bank, owed_each, first_short, worst, below_zero = [], opening_minor or 0, defaultdict(int), None, None, {}
    for day in days:
        bank += delta_by_day.get(day, 0)
        for owner, delta in owner_delta.get(day, {}).items():
            owed_each[owner] += delta
            if owed_each[owner] < 0 and owner not in below_zero:
                below_zero[owner] = dict(date=day, owed_minor=owed_each[owner])
        owed = sum(v for v in owed_each.values() if v > 0)
        short = max(0, owed - bank)
        if short and first_short is None:
            first_short = day
        if short and (worst is None or short > worst['short_minor']):
            worst = dict(date=day, short_minor=short)
        series.append(dict(date=day, bank_minor=bank, owed_minor=owed, short_minor=short,
                           each={k: v for k, v in owed_each.items() if v}))

    def at(day):
        last = None
        for point in series:
            if point['date'] > day:
                break
            last = point
        return last

    month_ends = []
    if series:
        first, last = _d(series[0]['date']), _d(series[-1]['date'])
        if periods and periods[-1].get('end'):
            last = max(last, _d(periods[-1]['end']))
        cursor = date(first.year, first.month, 1)
        while cursor <= last:
            nxt = date(cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1)
            end = nxt - timedelta(days=1)
            point = at(end.isoformat())
            if point:
                notes = []
                for row in classes['trusted_in']:
                    if cursor.isoformat() <= row['chronology_date'] <= end.isoformat():
                        notes.append(f"{day_words(row['chronology_date'])}: {money(row['amount_minor'])} in from "
                                     f"{trusted_short}'s own money")
                month_ends.append(dict(month=end.isoformat()[:7], date=end.isoformat(), owed_minor=point['owed_minor'],
                                       bank_minor=point['bank_minor'], short_minor=point['short_minor'], notes=notes))
            cursor = nxt

    # The printed closing balances against the lines: where they differ, the figures above are off by that much.
    mismatches = []
    for period in periods:
        if period.get('end') and period.get('closing_minor') is not None:
            point = at(period['end'])
            computed = point['bank_minor'] if point else (opening_minor or 0)
            if computed != int(period['closing_minor']):
                mismatches.append(dict(date=period['end'], printed_minor=int(period['closing_minor']),
                                       from_lines_minor=computed))

    unattributed_in = classes['unattributed_in']
    status = 'complete'
    if not owners:
        status = 'no_owners'
    elif unattributed_in or stale:
        status = 'incomplete'
    last_point = series[-1] if series else None

    owner_rows = []
    for oid, owner in owners.items():
        mine = events.get(oid, [])
        contributed = sum(d for _w, d, what, _r in mine if what in ('opening', 'received', 'entitlement'))
        withdrawn = -sum(d for _w, d, what, _r in mine if what == 'paid')
        held = sum(d for _w, d, what, _r in mine if what in ('opening', 'received'))
        fees = -sum(d for _w, d, what, _r in mine if what == 'entitlement')
        first_in = min((w for w, d, what, _r in mine if what in ('opening', 'received')), default=None)
        owner_rows.append(dict(id=oid, name=owner.get('name'), reference=owner.get('reference'),
                               held_minor=held, fees_minor=fees, paid_minor=withdrawn,
                               contributed_minor=contributed, owed_minor=owed_each.get(oid, 0), first_in=first_in,
                               below_zero=below_zero.get(oid),
                               lines=sorted([k for k, it in attributed.items() if it['owner_id'] == oid]),
                               source=owner.get('source'), set_by=owner.get('set_by'), set_at=owner.get('set_at')))
    owner_rows.sort(key=lambda o: (-o['owed_minor'], (o['name'] or '').casefold()))

    leads = []
    check = 'owed' if kind == 'pooled' else 'contribution'
    unexplained_out = classes['unattributed_out'] + (classes['to_trusted'] if kind == 'pooled' else [])
    if kind == 'pooled' and owners and worst:
        leads.append(_lead('pooled_short', check,
                           f"Balance below what is owed to its owners (from the amounts you entered): {label}",
                           f"From {day_words(first_short)} the balance is below what is owed to the owners you entered. "
                           f"The largest gap is {money(worst['short_minor'])} on {day_words(worst['date'])}; on "
                           f"{day_words(last_point['date'])} it is {money(last_point['short_minor'])}. The "
                           f"{len(unexplained_out)} payments listed are attributed to no owner and to no fee or cost "
                           f"you entered." + (f" {len(unattributed_in)} deposits are attributed to no one, so the gap "
                                              f"may be larger." if unattributed_in else ''),
                           unexplained_out, account=account, limitation=OWED_LIMIT,
                           extra=dict(short_minor=str(last_point['short_minor']), first_short=first_short,
                                      worst=worst)))
    for oid, info in below_zero.items():
        paid_rows = [by_key[k] for k, it in attributed.items() if it['owner_id'] == oid and it.get('role') == 'paid']
        leads.append(_lead('owner_below_zero', check, f"{owner_name[oid]}: paid more than was held for them",
                           f"On {day_words(info['date'])} what is owed to {owner_name[oid]} falls to "
                           f"{money(info['owed_minor'])}: more was paid to or for them than was held for them, so "
                           f"another owner's money paid the difference.", paid_rows, account=account,
                           limitation=OWED_LIMIT))
    # Lapping: an owner paid after another owner's money arrived, when the balance just before that deposit was
    # short of what was owed and could not have covered the payment.
    received_rows = sorted(((by_key[k], it) for k, it in attributed.items() if it.get('role') == 'received'),
                           key=lambda p: (p[0]['chronology_date'], p[0]['key']))
    for key, item in sorted(attributed.items(), key=lambda p: (by_key[p[0]]['chronology_date'], p[0])):
        if item.get('role') != 'paid':
            continue
        row, oid = by_key[key], item['owner_id']
        mine = [w for w, d, what, _r in events.get(oid, []) if what in ('opening', 'received')]
        if not mine:
            continue
        since, paid_on = min(mine), row['chronology_date']
        lapping = None
        for other, other_item in reversed(received_rows):
            when = other['chronology_date']
            if other_item['owner_id'] == oid or not (since < when <= paid_on):
                continue
            before = at((_d(when) - timedelta(days=1)).isoformat())
            if before and before['short_minor'] > 0 and before['bank_minor'] < int(row['amount_minor']):
                lapping = (other, other_item, before)
                break
        if lapping:
            other, other_item, before = lapping
            gap = (_d(paid_on) - _d(other['chronology_date'])).days
            leads.append(_lead('lapping', check,
                               f"{owner_name[oid]} paid {gap} day{'s' if gap != 1 else ''} after "
                               f"{owner_name[other_item['owner_id']]}'s money arrived",
                               f"{owner_name[oid]} is owed from {day_words(since)} and is paid "
                               f"{money(row['amount_minor'])} on {day_words(paid_on)}. Just before "
                               f"{owner_name[other_item['owner_id']]}'s {money(other['amount_minor'])} arrived on "
                               f"{day_words(other['chronology_date'])}, the balance was {money(before['bank_minor'])}, "
                               f"{money(before['short_minor'])} below what was owed, and could not have covered the "
                               f"payment.", [row, other], account=account, limitation=OWED_LIMIT,
                               extra=dict(owner_id=oid, other_owner_id=other_item['owner_id'])))
    if kind == 'pooled' and classes['to_trusted']:
        leads.append(_lead('to_trusted_no_entitlement', check,
                           f"Transfers to {trusted_short}'s accounts with no fee or cost entered: {label}",
                           f"{len(classes['to_trusted'])} transfers from this account reach accounts marked as "
                           f"{trusted_short}'s own or under their control, and no fee or cost entered from a document "
                           f"names them.", classes['to_trusted'], account=account,
                           limitation='A fee earned under a document not in the production would explain a transfer. '
                                      + LEAD_LIMIT))

    # A joint account: each holder's net contribution, and what left it for the trusted circle.
    contribution = None
    if kind == 'joint':
        in_total = sum(o['held_minor'] for o in owner_rows)
        shares = _allocate(10000, {o['id']: o['held_minor'] for o in owner_rows}) if in_total > 0 else {}
        left = _figure(classes['left_for_trusted'])
        contribution = dict(words=CONTRIBUTION_WORDS, holders=[dict(id=o['id'], name=o['name'], put_in_minor=o['held_minor'],
                                                                     paid_to_minor=o['paid_minor'],
                                                                     net_minor=o['held_minor'] - o['paid_minor'],
                                                                     share_basis_points=shares.get(o['id']))
                                                                for o in owner_rows],
                            left_for_trusted=left, left_lines=[_line(r) for r in classes['left_for_trusted']],
                            trusted=trusted_short)
        trusted_ids = {o['id'] for o in owner_rows if any(_same_person(o['name'], n) for n in trusted_names)}
        put_in = sum(o['held_minor'] for o in owner_rows if o['id'] in trusted_ids)
        if classes['left_for_trusted'] and int(left['total_minor']) > put_in:
            leads.append(_lead('joint_beyond_contribution', check,
                               f"More left {label} for {trusted_short} than {trusted_short} put in",
                               f"{money(left['total_minor'])} left this account for {trusted_short} (to their own "
                               f"accounts, or paying for them); {trusted_short}'s attributed deposits come to "
                               f"{money(put_in)}.", classes['left_for_trusted'], account=account,
                               limitation=CONTRIBUTION_WORDS + ' ' + LEAD_LIMIT))

    tracing = _tracing(owner_rows, last_point, series) if kind == 'pooled' and owners else None
    suggestions = _suggestions(kind, arows, attributed, paired, entry, owners, partner, kinds, owner_names,
                               trusted_names, classes)
    return dict(
        account_id=account, label=label, kind=kind, currency=currency, status=status,
        opening=dict(minor=opening_minor, date=opening_date, printed=opening_minor is not None),
        owners=owner_rows, month_ends=month_ends, series=series[-400:] if len(series) > 400 else series,
        series_total=len(series), last=last_point, first_short=first_short, worst=worst,
        mismatches=mismatches, not_counted=not_counted, stale=[dict(entry_id=s['id'], transaction_id=s.get('transaction_id'))
                                                            for s in stale],
        changed_since_decision=changed,
        figures=dict(
            received=_figure(classes['received']), paid=_figure(classes['paid']),
            unattributed_in=_figure(unattributed_in), unattributed_out=_figure(classes['unattributed_out']),
            to_trusted=_figure(classes['to_trusted']), to_trusted_entitled=_figure(classes['to_trusted_entitled']),
            trusted_in=_figure(classes['trusted_in']), interest_kept=_figure(classes['interest_kept']),
            left_for_trusted=_figure(classes['left_for_trusted']), p3_attributed=_figure(p3_attributed)),
        lines=dict(unattributed_in=[_line(r) for r in unattributed_in],
                   unattributed_out=[_line(r) for r in classes['unattributed_out']],
                   to_trusted=[_line(r) for r in classes['to_trusted']],
                   to_trusted_entitled=[_line(r) for r in classes['to_trusted_entitled']],
                   trusted_in=[_line(r) for r in classes['trusted_in']],
                   received=[dict(_line(r), owner_id=attributed[r['key']]['owner_id'], entry_id=attributed[r['key']]['id'])
                             for r in classes['received']],
                   paid=[dict(_line(r), owner_id=attributed[r['key']]['owner_id'], entry_id=attributed[r['key']]['id'])
                         for r in classes['paid']]),
        interest=dict(pairs=interest_pairs, count=len(interest_pairs),
                      rule=f"An interest credit and a payment out of the same amount within {INTEREST_PAIR_DAYS} days "
                           f"are interest paid on, and are not counted for any owner."),
        undated=_figure(undated), contribution=contribution, tracing=tracing, suggestions=suggestions,
        entries=dict(openings=entry['openings'], entitlements=entry['entitlements']),
    ), leads


def _same_person(a, b):
    ta, tb = _name_tokens(a), _name_tokens(b)
    return bool(ta and tb and (ta & tb))


def _tracing(owner_rows, last_point, series):
    """How what is left would be shared among the owners still owed, under each rule. Every figure is shown."""
    if not last_point:
        return None
    pool = max(0, last_point['bank_minor'])
    owed = {o['id']: o['owed_minor'] for o in owner_rows if o['owed_minor'] > 0}
    if not owed:
        return dict(pool_minor=pool, date=last_point['date'], owners=[], words='No owner is owed anything on this date.')
    contributed = {o['id']: max(0, o['contributed_minor']) for o in owner_rows if o['id'] in owed}
    withdrawn = {o['id']: o['paid_minor'] for o in owner_rows if o['id'] in owed}
    caps = dict(owed)
    lowest = {}
    for o in owner_rows:
        if o['id'] not in owed:
            continue
        since = o['first_in']
        points = [p['bank_minor'] for p in series if since and p['date'] >= since]
        lowest[o['id']] = max(0, min(points)) if points else 0
    libr_caps = {k: min(owed[k], lowest[k]) for k in owed}
    shares = dict(
        pro_rata=_fill(pool, contributed, caps),
        lowest_balance=(libr_caps if sum(libr_caps.values()) <= pool else _fill(pool, libr_caps, libr_caps)),
        net_loss=_fill(pool, owed, caps),
        rising_tide=_rising_tide(pool, contributed, withdrawn, caps),
    )
    names = {o['id']: o['name'] for o in owner_rows}
    rows = [dict(id=k, name=names[k], owed_minor=owed[k], lowest_balance_minor=lowest[k],
                 shares={rule: shares[rule][k] for rule in shares}) for k in sorted(owed, key=lambda k: (-owed[k], names[k] or ''))]
    totals = {rule: sum(v.values()) for rule, v in shares.items()}
    same = len({tuple(shares[r][k] for k in owed) for r in shares}) < len(shares)
    return dict(pool_minor=pool, owed_minor=sum(owed.values()), date=last_point['date'], owners=rows, totals=totals,
                words=('Some rules give the same figures here, because no owner still owed was paid anything before.'
                       if same and not any(withdrawn.values()) else None))


def _suggestions(kind, arows, attributed, paired, entry, owners, partner, kinds, owner_names, trusted_names, classes):
    """Loupe's suggestions for lines no person attributed: an owner's name or reference printed on the line, or, on a
    joint account, the account the deposit came from. Each suggestion is a reading; nothing counts until confirmed."""
    out = []
    owner_list = list(owners.values())
    tokens = {o['id']: (_name_tokens(o.get('name')), _reference_tokens(o.get('reference'))) for o in owner_list}
    entitlements = [e for e in entry['entitlements'] if not e.get('transaction_id')]
    for row in arows:
        if row['key'] in attributed or row['key'] in paired or row in (classes.get('to_trusted_entitled') or []):
            continue
        words = set(_words_of(row.get('description')))
        text = _upper(row)
        hits = []
        for o in owner_list:
            names, refs = tokens[o['id']]
            why = None
            ref_hit = next((r for r in refs if r in text), None)
            if ref_hit:
                why = f'the line prints {ref_hit}, from the reference {o["reference"]} you entered for {o["name"]}'
            elif names & words:
                why = f'the line prints {sorted(names & words)[0]}, from the name {o["name"]}'
            if why:
                hits.append((o, why))
        if kind == 'joint' and not hits and row['direction'] == 'credit':
            for p in partner.get(row['key'], []):
                source_kind = kinds.get(p['_account'])
                names = owner_names if source_kind == 'owner' else trusted_names if source_kind in TRUSTED_SIDE else []
                for o in owner_list:
                    if any(_same_person(o.get('name'), n) for n in names if n):
                        hits.append((o, f"the same amount left {p.get('account_label') or 'an account'} "
                                        f"({day_words(p['chronology_date'])}), an account of {o['name']}"))
        if len(hits) != 1:
            continue
        owner, why = hits[0]
        is_fee = row['direction'] == 'debit' and row in (classes.get('to_trusted') or [])
        if kind == 'pooled' and row['direction'] == 'debit' and not is_fee and row not in (classes.get('unattributed_out') or []):
            continue
        if is_fee:
            match = next((e for e in entitlements if e.get('owner_id') == owner['id']
                          and int(e['amount_minor']) == int(row['amount_minor'])), None)
            if not match:
                continue
            suggestion = dict(kind='link_entitlement', entitlement_id=match['id'], owner_id=owner['id'])
            why = f"{why}, and its amount is the fee or cost you entered for {owner['name']}"
        else:
            suggestion = dict(kind='line', owner_id=owner['id'],
                              role='received' if row['direction'] == 'credit' else 'paid')
        sid = hashlib.sha256(json.dumps(['owed', row['key'], suggestion]).encode()).hexdigest()[:24]
        out.append(dict(id=sid, line=_line(row), reason=why, owner_name=owner['name'], **suggestion))
    return out


# ---------------------------------------------------------------------------
# Reading the case
# ---------------------------------------------------------------------------

def _identifiers(session, case_id):
    from sqlalchemy import select
    from postgres.models.financial import FinancialAccount
    return {str(i): p for i, p in session.execute(select(FinancialAccount.id, FinancialAccount.identifier_as_printed)
                                                  .where(FinancialAccount.case_id == case_id))}


def _superseded(session, case_id, keys):
    """{original payment id: its replacement id} for attributed payments no longer current (a correction)."""
    from sqlalchemy import select
    from postgres.models.financial import FinancialTransaction as T
    out, todo, seen = {}, {str(k) for k in keys}, set()
    while todo:
        batch = sorted(todo - seen)[:500]
        if not batch:
            break
        seen.update(batch)
        todo -= set(batch)
        for pid, nxt in session.execute(select(T.id, T.superseded_by_id).where(T.case_id == case_id, T.id.in_(batch),
                                                                               T.superseded_by_id.is_not(None))):
            out[str(pid)] = str(nxt)
            todo.add(str(nxt))
    return out


def owed_view(session, *, case_id, matter_id, matter=None):
    """The screen's figures for every account the matter marks as holding several people's money or held in
    several names. Read-only."""
    from services.financial.account_consolidation import canonical_map
    from services.financial.matters import MatterError, _matter, matter_view
    if matter is None:
        try:
            matter = matter_view(session, case_id, _matter(session, case_id, matter_id))
        except MatterError as exc:
            raise SeveralOwnersError(str(exc), exc.status_code) from exc
    canonical = {str(k): str(v) for k, v in canonical_map(session, case_id).items()}
    rows, labels = current_rows(session, case_id)
    current = {r['key'] for r in rows}
    wanted = [i.get('transaction_id') for i in matter.get('owed') or [] if i.get('transaction_id')]
    superseded = _superseded(session, case_id, [k for k in wanted if k not in current]) if wanted else {}
    paid_for_ids = {}
    if any(a.get('kind') == 'joint' for a in matter.get('accounts') or []):
        from services.financial.paid_for import registry_leads
        try:
            for lead in registry_leads(session, case_id, matter).get('leads') or []:
                for key in lead['transaction_ids']:
                    paid_for_ids[key] = lead['title']
        except Exception:  # the joint view still shows transfers; it says the other part could not be read
            paid_for_ids = None
    result = analyse(rows, matter=matter, accounts=labels, canonical=canonical, identifiers=_identifiers(session, case_id),
                     balances=statement_balances(session, case_id), transfer_pairs=exact_pairs(rows, canonical),
                     superseded=superseded, paid_for_ids=paid_for_ids or {})
    if paid_for_ids is None:
        result['paid_for_words'] = ('Payments from the joint account that paid for the trusted person could not be '
                                    'read just now, so only transfers to their accounts are counted as leaving for them.')
    result.update(case_id=str(case_id), matter_id=matter['id'], matter_revision=matter.get('revision'))
    return result


def suggestions_now(session, case_id, matter):
    """{suggestion id: suggestion} as Loupe makes them now, so a stale screen cannot confirm one Loupe no longer
    makes."""
    view = owed_view(session, case_id=case_id, matter_id=matter['id'], matter=matter)
    return {s['id']: s for account in view['accounts'] for s in account['suggestions']}


# ---------------------------------------------------------------------------
# Leads for the Review step (services.financial.lead_checks)
# ---------------------------------------------------------------------------

_MEMO = {}


def _for_review(session, case_id, matter):
    key = (id(session), str(case_id), matter.get('id'), matter.get('revision'))
    if key not in _MEMO:
        _MEMO.clear()
        _MEMO[key] = owed_view(session, case_id=case_id, matter_id=matter['id'], matter=matter)
    return _MEMO[key]


def review_leads(check):
    def run(session, case_id, matter):
        from services.financial.ledger_summary import LedgerSummaryError
        try:
            result = _for_review(session, case_id, matter)
        except (LedgerSummaryError, SeveralOwnersError) as exc:
            return dict(leads=[], words=f'This check could not read the ledger: {exc}')
        leads = []
        for lead in result['leads']:
            if lead['check'] != check:
                continue
            lines = lead['lines']
            currencies = sorted({l['currency'] for l in lines})
            leads.append(dict(id=lead['id'], kind=lead['kind'], title=lead['title'], transaction_ids=lead['transaction_ids'],
                              amount_minor=lead['figure']['total_minor'], currency=currencies[0] if currencies else None,
                              explanation=lead['reason'], limitation=lead['limitation'], to_account_ids=[], to_names=[],
                              account_ids=[lead['account_id']], first_date=lines[0]['date'] if lines else None,
                              last_date=lines[-1]['date'] if lines else None))
        words = None
        kind = 'pooled' if check == 'owed' else 'joint'
        mine = [a for a in result['accounts'] if a['kind'] == kind]
        if any(a['status'] == 'no_owners' for a in mine):
            words = "Enter whose money the account holds (on Follow the money) to work out what is owed to each."
        elif any(a['status'] == 'incomplete' for a in mine):
            count = sum(a['figures']['unattributed_in']['count'] for a in mine)
            words = (f"{count} deposit{'s' if count != 1 else ''} attributed to no one: the figures are incomplete "
                     f"until each is attributed.")
        return dict(leads=leads, words=words)
    return run


check_owed = review_leads('owed')
check_contribution = review_leads('contribution')
