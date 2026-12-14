"""What changed: the owner's money before and after the dates on the matter, cash, deposits with no source, balances.

Every figure here is worked out from the case's current payments (corrections applied, superseded readings left out),
read through the same capture and timeline as the other ledger checks, and every figure carries the keys of the
payments it counts so a person can open each printed line. Nothing here is a finding: each lead says what it counts,
why it was raised and what the statements cannot show.

The checks run on every account in the case whatever the matter's brief says. The matter supplies only what a person
recorded: which accounts are whose (so a deposit can be tested in the trusted person's accounts) and the dates and
events to compare around. With no date recorded, the monthly cash pattern and the other signs are still shown.

Headline totals count proof classes p0 to p2; p3 lines are counted beside each total and listed with the lines.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, timedelta

SCHEMA = 'loupe.financial.before_after/1'
BEFORE_DAYS = 183  # about six months before the date, as the forensic method asks; earlier if statements start later
LARGER_MULTIPLE = 3  # a payment to a payee seen before counts as larger when it is three times the largest before
STOP_GAP_DAYS = 45  # a monthly credit missing for this long before the last statement has stopped
STEP_DROP = 0.2  # a fall of a fifth or more in monthly cash deposits is suggested as a change worth a date
TOTAL_CLASSES = ('p0', 'p1', 'p2')
OWNER_SIDE = ('owner', 'joint', 'pooled', None)  # accounts compared before and after; None = no kind recorded
OWNERS_MONEY = ('owner', 'joint', 'pooled')  # money moved between these stays the owner's (plan rule 6)
TRUSTED_SIDE = ('trusted_own', 'trusted_control')
ORGANISATION_AFTER_END_LIMIT = ("A card payment or cash the former trusted person took is listed only when the line "
                                "names them; check who held the organisation's cards after that date.")

CASH_LIMIT = ('Who took the cash is not on the statement. A place on the line is the bank\'s wording, '
              'not proof of where anyone was.')
LEAD_LIMIT = 'A lead to ask about, not a finding. The statements show where money went, never whether a use was allowed.'

_CASH_OUT = re.compile(r'\b(ATM|CASH)\b.*\b(WITHDRAWAL|WITHDRAW|WDL|W/D)\b|\b(WITHDRAWAL|WDL)\b.*\bCASH\b|^ATM\b|'
                       r'\bCASH\s+(DISBURSEMENT|ADVANCE)\b')
_CASH_IN = re.compile(r'\bCASH\b.*\bDEP(OSIT)?\b|\bDEP(OSIT)?\b.*\bCASH\b|\bCASH\s+IN\b')
_PAY = re.compile(r'\b(PAYROLL|SALARY|WAGES?|DIRECT\s+DEP(OSIT)?|DIR\s+DEP|PENSION|ANNUITY|SOC\s+SEC|SSA\b|BENEFITS?)\b')
_REFUND = re.compile(r'\b(REFUND|REVERSAL|REVERSED|RETURNED|RETURN|CHARGEBACK|CREDIT\s+ADJ|ADJUSTMENT|REBATE)\b')
_BANK = re.compile(r'\b(INTEREST|DIVIDEND)\b')
_HARM = re.compile(r'\bRETURNED\s+(ITEM|CHECK|PAYMENT|ACH)\b|\bRETURN(ED)?\s+ITEM\b|\bNSF\b|\bNON[- ]?SUFFICIENT\b|'
                   r'\bINSUFFICIENT\s+FUNDS\b|\bLATE\s+(FEE|CHARGE|PAYMENT\s+FEE)\b|\bINCL\s+LATE\b|\bOVERDRAFT\b|'
                   r'\bOD\s+FEE\b|\bUNPAID\b')
_PLACE_DROP = {'ATM', 'CASH', 'WITHDRAWAL', 'WITHDRAW', 'WDL', 'W/D', 'DEPOSIT', 'DEP', 'POS', 'DEBIT', 'CARD',
               'PURCHASE', 'AT', 'ON', 'IN', 'TXN', 'TRANSACTION', 'ADVANCE', 'DISBURSEMENT', '#', '-'}
_NUMBERISH = re.compile(r'^[#*X0-9/.:\-]+$')
_DIGITS = re.compile(r'[0-9]')
_BUSINESS = re.compile(r'\b(LLC|L\.L\.C|INC|LTD|PLLC|LLP|LP|CORP|CORPORATION|COMPANY|CO|BANK|TRUST|ACCOUNT|LAW|'
                       r'CLINIC|SUPPLY|GROUP|FUND|FOUNDATION|ASSOCIATION|CHURCH|UNION|CLUB|COUNTY|CITY|SCHOOL|'
                       r'SERVICES?|PARTNERS|HOLDINGS|ESTATE|IOLTA)\b', re.I)
_TRAILING_NOTE = re.compile(r'\s*\([^)]*\)\s*$')
_EVENT_WORDS = dict(moved_into_care='moved into care', hospitalised='went into hospital', died='died',
                    other='an event')


class BeforeAfterError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Words and names
# ---------------------------------------------------------------------------

def short_name(name):
    """A first name where the case gives a person's name; a business keeps its whole name."""
    if not name:
        return name
    bare = _TRAILING_NOTE.sub('', name).strip()
    if _BUSINESS.search(bare) or len(bare.split()) < 2:
        return bare or name
    return bare.split()[0]


def money(minor):
    minor = int(minor)
    sign = '-' if minor < 0 else ''
    minor = abs(minor)
    return f'{sign}{minor // 100:,}.{minor % 100:02d}'


def day_words(value):
    d = date.fromisoformat(value) if isinstance(value, str) else value
    return f'{d.day} {d.strftime("%b")} {d.year}'


def _upper(row):
    return ' '.join(str(row.get('description') or '').upper().split())


def place_of(description):
    """The words a cash line prints besides the cash wording and numbers: the ATM or branch words, read generally.
    A terminal number or a masked account number is left out, so one machine's lines group together."""
    words = [w for w in description.upper().split() if w not in _PLACE_DROP and not _NUMBERISH.match(w)]
    return ' '.join(words) or 'no place printed'


def payee_of(row):
    """The other side as the Transactions table names it (a correction is already applied), else the printed line
    without its numbers. Checks group as one payee: a check's payee is not on the statement."""
    if row.get('category') == 'Checks' or re.match(r'^(CHECK|CHK|CHEQUE)\b', _upper(row)):
        return 'Checks (payee not printed)'
    side = row.get('to_name') if row.get('direction') == 'debit' else row.get('from_name')
    name = row.get('counterparty_raw') or side
    if isinstance(name, str) and name.strip():
        words = name.upper().split()
    else:
        words = _upper(row).split()
    return ' '.join(w for w in words if not _DIGITS.search(w)) or 'no name printed'


def is_cash_out(row):
    return row.get('direction') == 'debit' and (row.get('category') == 'Cash withdrawals' or bool(_CASH_OUT.search(_upper(row))))


def is_cash_in(row):
    return row.get('direction') == 'credit' and bool(_CASH_IN.search(_upper(row)))


# ---------------------------------------------------------------------------
# Lines, totals, leads
# ---------------------------------------------------------------------------

def _line(row):
    return dict(id=row['key'], date=row['chronology_date'], description=row.get('description') or '',
                amount_minor=str(row['amount_minor']), direction=row['direction'], currency=row['currency'],
                account_id=row['_account'], account_label=row['account_label'], proof_class=row.get('proof_class'))


def _figure(rows):
    """A total of p0-p2 lines, the p3 lines counted beside it, and every line's key."""
    counted = [r for r in rows if r.get('proof_class') in TOTAL_CLASSES]
    currencies = sorted({r['currency'] for r in rows})
    return dict(count=len(rows), total_minor=str(sum(int(r['amount_minor']) for r in counted)),
                currency=currencies[0] if len(currencies) == 1 else None, currencies=currencies,
                not_counted=len(rows) - len(counted), ids=[r['key'] for r in rows])


def _lead(kind, check, title, reason, rows, *, limitation=LEAD_LIMIT, anchor=None, account=None, extra=None):
    keys = sorted(r['key'] for r in rows)
    digest = hashlib.sha256(json.dumps([kind, keys, anchor and anchor['key']]).encode()).hexdigest()
    lead = dict(id=digest, kind=kind, check=check, title=title, reason=reason, limitation=limitation,
                anchor=anchor and {k: anchor[k] for k in ('key', 'date', 'label')}, account_id=account,
                figure=_figure(rows), transaction_ids=keys, lines=[_line(r) for r in sorted(rows, key=_order)])
    if extra:
        lead.update(extra)
    return lead


def _order(row):
    return (row['chronology_date'], row['key'])


def _range(rows):
    amounts = sorted(int(r['amount_minor']) for r in rows)
    return dict(smallest_minor=str(amounts[0]), largest_minor=str(amounts[-1])) if amounts else None


def _months(start, end):
    """Calendar months touched by [start, end], at least one."""
    return max(1, (end.year - start.year) * 12 + end.month - start.month + 1)


# ---------------------------------------------------------------------------
# The matter
# ---------------------------------------------------------------------------

def anchors_from_matter(matter):
    """The dates a person recorded on the matter, each with its document or "not in the production"."""
    found = []
    if not matter:
        return found
    for item in matter.get('authority') or []:
        source = dict(source=item.get('source'), not_in_production=bool(item.get('not_in_production')),
                      note=item.get('note'), set_by=item.get('set_by'), set_at=item.get('set_at'))
        if item.get('kind') == 'dates':
            what = (item.get('what') or '').strip()
            if item.get('date_from'):
                found.append(dict(key=f"start:{item['id']}", kind='start', date=item['date_from'],
                                  label=what or 'the authority began', **source))
            if item.get('date_to'):
                found.append(dict(key=f"end:{item['id']}", kind='end', date=item['date_to'],
                                  label='the authority ended', **source))
        elif item.get('kind') == 'life_event' and item.get('date_from'):
            found.append(dict(key=f"event:{item['id']}", kind='event', date=item['date_from'],
                              label=_EVENT_WORDS.get(item.get('event'), 'an event'), event=item.get('event'), **source))
    for role in matter.get('roles') or []:
        if role.get('role') != 'trusted':
            continue
        source = dict(source=(role.get('sources') or [None])[0], not_in_production=False,
                      note=None, set_by=role.get('set_by'), set_at=role.get('set_at'))
        name = short_name((role.get('party') or {}).get('name'))
        if role.get('effective_from'):
            found.append(dict(key=f"start:role:{role['id']}", kind='start', date=role['effective_from'],
                              label=f'{name} was trusted with the money', **source))
        if role.get('effective_to'):
            found.append(dict(key=f"end:role:{role['id']}", kind='end', date=role['effective_to'],
                              label=f"{name}'s access ended", **source))
    # As on Who's who, a date is a fact only when it cites a produced document: one marked "not in the production"
    # is shown, in grey with the reason, and compares nothing.
    for anchor in found:
        anchor['used'] = bool(anchor['source']) and not anchor['not_in_production']
        anchor['why_not_used'] = None if anchor['used'] else (
            'Not used: no document is cited for this date. Cite the page it comes from on Who\'s who to compare '
            'before and after it.')
    unique = {}
    for anchor in sorted(found, key=lambda a: (not a['used'], a['date'], a['kind'], a['key'])):
        unique.setdefault((anchor['kind'], anchor['date']), anchor)
    return sorted(unique.values(), key=lambda a: (a['date'], a['kind'], a['key']))


def account_kinds(matter, canonical):
    kinds = {}
    for item in (matter or {}).get('accounts') or []:
        account = canonical.get(item['account_id'], item['account_id'])
        kinds[account] = item.get('kind')
    return kinds


# ---------------------------------------------------------------------------
# The analysis, over current rows
# ---------------------------------------------------------------------------

def analyse(rows, *, matter=None, accounts=None, canonical=None, transfer_pairs=(), balances=None,
            address_suggestions=(), as_of=None):
    """``rows``: the case's current payments from the ledger timeline (whole case). ``accounts``: {account id:
    label}. ``canonical``: {account id: the account it is consolidated into}. ``transfer_pairs``: candidate pairs
    (debit_id, credit_id) between accounts. ``balances``: account history groups. Returns the screen's figures and
    leads; nothing is stored."""
    canonical = canonical or {}
    accounts = dict(accounts or {})
    dated, undated = [], []
    for row in rows:
        row = dict(row)
        row['_account'] = canonical.get(row.get('canonical_account_id') or row['account_id'],
                                        row.get('canonical_account_id') or row['account_id'])
        accounts.setdefault(row['_account'], row.get('account_label') or 'Account ' + row['_account'][:8])
        (undated if row.get('chronology_basis') == 'statement_end_ordering_only' else dated).append(row)
    kinds = account_kinds(matter, canonical)
    by_key = {r['key']: r for r in dated}
    by_account = defaultdict(list)
    for row in dated:
        by_account[row['_account']].append(row)
    for group in by_account.values():
        group.sort(key=_order)
    span = {a: (date.fromisoformat(g[0]['chronology_date']), date.fromisoformat(g[-1]['chronology_date']))
            for a, g in by_account.items() if g}

    partner = defaultdict(list)
    for pair in transfer_pairs:
        debit, credit = by_key.get(pair['debit_id']), by_key.get(pair['credit_id'])
        if debit and credit and debit['_account'] != credit['_account']:
            partner[debit['key']].append(credit)
            partner[credit['key']].append(debit)

    def own_move(row):
        """Money moved between two accounts that both hold the owner's money (hers, joint with her, or pooled):
        shown, never counted as a payee or a use."""
        return kinds.get(row['_account']) in OWNERS_MONEY and any(
            kinds.get(p['_account']) in OWNERS_MONEY for p in partner.get(row['key'], []))

    roles = (matter or {}).get('roles') or []
    names = dict(owner=[(r.get('party') or {}).get('name') for r in roles if r.get('role') == 'owner'],
                 trusted=[(r.get('party') or {}).get('name') for r in roles if r.get('role') == 'trusted'],
                 beneficiary=[(r.get('party') or {}).get('name') for r in roles if r.get('role') == 'beneficiary'])
    people = dict(owner=[short_name(n) for n in names['owner'] if n],
                  trusted=[short_name(n) for n in names['trusted'] if n])
    anchors = anchors_from_matter(matter)
    leads = []
    from services.financial.screening_checks import is_organisation
    organisation_owner = any(is_organisation(name) for name in names['owner'] if name)

    def reaches_trusted(row):
        return _names_trusted(row, names['trusted']) or any(
            kinds.get(p['_account']) in TRUSTED_SIDE for p in partner.get(row['key'], []))

    def kind_of(account):
        return kinds.get(account)

    owner_side = [a for a in sorted(by_account) if kind_of(a) in OWNER_SIDE]
    trusted_side = [a for a in sorted(by_account) if kind_of(a) in TRUSTED_SIDE]

    # A. and B. Before and after each date: cash, new payees, larger payments, new categories.
    comparisons = []
    for anchor in [a for a in anchors if a['used']]:
        at = date.fromisoformat(anchor['date'])
        sections = []
        for account in owner_side:
            first, last = span[account]
            if anchor['kind'] == 'end' or at <= first:
                before_rows = [r for r in by_account[account] if date.fromisoformat(r['chronology_date']) < at]
            else:
                start = max(first, at - timedelta(days=BEFORE_DAYS))
                before_rows = [r for r in by_account[account]
                               if start <= date.fromisoformat(r['chronology_date']) < at]
            after_rows = [r for r in by_account[account] if date.fromisoformat(r['chronology_date']) >= at]
            if not after_rows:
                continue
            window = dict(before_from=before_rows[0]['chronology_date'] if before_rows else None,
                          before_to=before_rows[-1]['chronology_date'] if before_rows else None,
                          after_from=after_rows[0]['chronology_date'], after_to=after_rows[-1]['chronology_date'])
            section = dict(account_id=account, account_label=accounts[account], kind=kind_of(account), window=window)
            # Cash
            cash_before = [r for r in before_rows if is_cash_out(r)]
            cash_after = [r for r in after_rows if is_cash_out(r)]
            places_before = Counter(place_of(r.get('description') or '') for r in cash_before)
            largest_before = max((int(r['amount_minor']) for r in cash_before), default=None)

            def pattern(group, start, end):
                if not group:
                    return dict(count=0, per_month=0, places=[], range=None, figure=_figure([]))
                months = _months(date.fromisoformat(start), date.fromisoformat(end)) if start and end else 1
                places = Counter(place_of(r.get('description') or '') for r in group)
                return dict(count=len(group), per_month=round(len(group) / months, 1),
                            places=[dict(place=p, count=c) for p, c in places.most_common()],
                            range=_range(group), figure=_figure(group))
            section['cash'] = dict(before=pattern(cash_before, window['before_from'], window['before_to']),
                                   after=pattern(cash_after, window['after_from'], window['after_to']))
            if anchor['kind'] == 'event':
                flagged = cash_after
                why = (f"Cash taken out of this account after {anchor['label']} on {day_words(at)}: "
                       f"{len(cash_after)} withdrawals.")
            elif anchor['kind'] == 'end':
                flagged = cash_after
                why = f"Cash taken out after {anchor['label']} on {day_words(at)}."
            else:
                flagged = [r for r in cash_after if place_of(r.get('description') or '') not in places_before
                           or (largest_before is not None and int(r['amount_minor']) > largest_before)]
                why = (f"Cash taken out after {day_words(at)} at places not used before it, or larger than any "
                       f"withdrawal before it ({money(largest_before)})." if cash_before else
                       f"Cash taken out after {day_words(at)}; no cash was taken out of this account in the "
                       f"months before it.")
            if flagged:
                new_places = sorted({place_of(r.get('description') or '') for r in flagged} - set(places_before))
                leads.append(_lead(f"cash_after_{anchor['kind']}", 'cash',
                                   f"Cash after {anchor['label']} ({day_words(at)})", why, flagged,
                                   limitation=CASH_LIMIT + ' ' + LEAD_LIMIT, anchor=anchor, account=account,
                                   extra=dict(new_places=new_places)))
                section['cash']['lead'] = leads[-1]['id']
            # Activity after the authority ended: every payment out of the owner's money after the end date. An
            # organisation owner keeps paying its rent, staff and suppliers after a trusted person leaves, so there
            # the lead holds only the payments that reach the former trusted person: named in the line, or moved
            # into an account of theirs.
            if anchor['kind'] == 'end':
                out = [r for r in after_rows if r['direction'] == 'debit' and not own_move(r)]
                why = f"{len(out)} payments left this account after {day_words(at)}."
                limitation = LEAD_LIMIT
                if organisation_owner:
                    out = [r for r in out if reaches_trusted(r)]
                    who = ' or '.join(people['trusted']) or 'the trusted person'
                    why = (f"{len(out)} payments reached {who} after {day_words(at)}: named in the line or moved "
                           f"into an account of theirs. The owner is an organisation and keeps paying others after "
                           f"that date; payments to others are not listed.")
                    limitation = ORGANISATION_AFTER_END_LIMIT + ' ' + LEAD_LIMIT
                if out:
                    leads.append(_lead('after_end', 'before_after',
                                       f"Payments after {anchor['label']} ({day_words(at)})", why, out,
                                       limitation=limitation, anchor=anchor, account=account))
                    section['after_end_lead'] = leads[-1]['id']
            # New payees, larger payments, new kinds of spending.
            spend_before = [r for r in before_rows if r['direction'] == 'debit' and not is_cash_out(r) and not own_move(r)]
            spend_after = [r for r in after_rows if r['direction'] == 'debit' and not is_cash_out(r) and not own_move(r)]
            seen = defaultdict(list)
            for r in spend_before:
                seen[payee_of(r)].append(r)
            new = defaultdict(list)
            larger = defaultdict(list)
            for r in spend_after:
                payee = payee_of(r)
                if payee not in seen:
                    new[payee].append(r)
                elif len(seen[payee]) >= 1 and int(r['amount_minor']) > LARGER_MULTIPLE * max(int(x['amount_minor']) for x in seen[payee]):
                    larger[payee].append(r)
            section['new_payees'] = []
            if before_rows:
                for payee, group in sorted(new.items(), key=lambda kv: -sum(int(r['amount_minor']) for r in kv[1])):
                    leads.append(_lead('new_payee_after_date', 'before_after', f"New after {day_words(at)}: {payee}",
                                       f"{len(group)} payments to {payee} from {day_words(group[0]['chronology_date'])}; "
                                       f"none to this payee in the months before {day_words(at)}.", group,
                                       anchor=anchor, account=account, extra=dict(payee=payee)))
                    section['new_payees'].append(dict(payee=payee, first=group[0]['chronology_date'],
                                                      figure=_figure(group), lead=leads[-1]['id']))
            section['larger'] = []
            for payee, group in sorted(larger.items()):
                biggest = max(int(x['amount_minor']) for x in seen[payee])
                leads.append(_lead('larger_after_date', 'before_after', f"Larger after {day_words(at)}: {payee}",
                                   f"{len(group)} payments to {payee} after {day_words(at)} are more than "
                                   f"{LARGER_MULTIPLE} times the largest before it ({money(biggest)}).", group,
                                   anchor=anchor, account=account, extra=dict(payee=payee)))
                section['larger'].append(dict(payee=payee, largest_before_minor=str(biggest), figure=_figure(group),
                                              lead=leads[-1]['id']))
            cats_before = {r.get('category') for r in spend_before}
            new_cats = defaultdict(list)
            for r in spend_after:
                if r.get('category') and r.get('category') not in cats_before:
                    new_cats[r['category']].append(r)
            section['new_kinds'] = [dict(kind=c, figure=_figure(g)) for c, g in sorted(new_cats.items())] if before_rows else []
            moves = [r for r in after_rows if r['direction'] == 'debit' and own_move(r)]
            section['own_moves'] = dict(figure=_figure(moves), words='Moved between the owner\'s own accounts: '
                                        'shown, not counted as a use.') if moves else None
            biggest = defaultdict(list)
            for r in spend_after:
                biggest[payee_of(r)].append(r)
            section['largest_uses'] = [dict(payee=p, figure=_figure(g)) for p, g in sorted(
                biggest.items(), key=lambda kv: -sum(int(r['amount_minor']) for r in kv[1]))[:5]]
            sections.append(section)
        comparisons.append(dict(anchor=anchor, accounts=sections))

    # B. Cash by month on every account, and the month a monthly cash deposit pattern falls (Loupe's suggestion).
    cash_months = []
    for account in sorted(by_account):
        months = defaultdict(lambda: dict(cash_in=[], cash_out=[]))
        for r in by_account[account]:
            if is_cash_in(r):
                months[r['chronology_date'][:7]]['cash_in'].append(r)
            elif is_cash_out(r):
                months[r['chronology_date'][:7]]['cash_out'].append(r)
        if not months:
            continue
        first, last = span[account]
        keys = []
        cursor = date(first.year, first.month, 1)
        while cursor <= last:
            keys.append(cursor.strftime('%Y-%m'))
            cursor = date(cursor.year + cursor.month // 12, cursor.month % 12 + 1, 1)
        series = [dict(month=k, cash_in=_figure(months[k]['cash_in']) if k in months else _figure([]),
                       cash_out=_figure(months[k]['cash_out']) if k in months else _figure([])) for k in keys]
        suggestion = _step_change([int(s['cash_in']['total_minor']) for s in series], keys)
        cash_months.append(dict(account_id=account, account_label=accounts[account], kind=kind_of(account),
                                months=series, suggested_change=suggestion))

    # B. Cash deposits into the trusted person's accounts, and C. deposits with no source in the records.
    deposits = []
    for account in trusted_side:
        classes = defaultdict(list)
        for r in by_account[account]:
            if r['direction'] != 'credit':
                continue
            classes[_deposit_class(r, partner, kinds)].append(r)
        no_source = classes.get('cash', []) + classes.get('other', [])
        entry = dict(account_id=account, account_label=accounts[account], kind=kind_of(account),
                     classes=[dict(key=k, words=DEPOSIT_CLASSES[k], figure=_figure(classes.get(k, [])))
                              for k in DEPOSIT_CLASSES],
                     no_source=_figure(no_source))
        if kind_of(account) == 'trusted_control':
            entry['words'] = ('An account under their control, not their own: its deposits are listed by source and '
                              'not raised as leads.')
        elif no_source:
            leads.append(_lead('deposit_no_source', 'no_source', f"Deposits with no source in the records: {accounts[account]}",
                               f"{len(no_source)} deposits: {len(classes.get('cash', []))} in cash and "
                               f"{len(classes.get('other', []))} with no payer and no matching payment from another "
                               f"account in the case.", no_source,
                               limitation='A deposit with no source in these records may have one in records not '
                                          'produced: a loan, a gift, a sale. ' + LEAD_LIMIT, account=account))
            entry['lead'] = leads[-1]['id']
        cash_pairs = [dict(deposit=r['key'], withdrawals=[p['key'] for p in partner.get(r['key'], [])])
                      for r in classes.get('cash', []) if partner.get(r['key'])]
        entry['cash_matching_withdrawals'] = cash_pairs
        deposits.append(entry)

    # Pooled accounts: the trusted person's own money entering an account that holds other people's money.
    pooled = []
    for account in [a for a in sorted(by_account) if kind_of(a) == 'pooled']:
        own = [r for r in by_account[account] if r['direction'] == 'credit' and (
            any(kind_of(p['_account']) in TRUSTED_SIDE for p in partner.get(r['key'], []))
            or _names_trusted(r, names['trusted']))]
        received = [r for r in by_account[account] if r['direction'] == 'credit' and r not in own
                    and not _BANK.search(_upper(r))]
        entry = dict(account_id=account, account_label=accounts[account], trusted_money=_figure(own),
                     received=_figure(received))
        if own:
            who = ' and '.join(people['trusted']) or 'the trusted person'
            leads.append(_lead('own_money_into_pooled', 'no_source',
                               f"{who}'s own money entering an account that holds other people's money",
                               f"{len(own)} deposits come from {who}'s own accounts or name {who}; they are listed "
                               f"apart from money received for the account's owners.", own,
                               limitation='Money of the trusted person in an account holding other people\'s money '
                                          'is kept apart from it by most rules for such accounts; it is not money '
                                          'received for an owner. ' + LEAD_LIMIT, account=account))
            entry['lead'] = leads[-1]['id']
        pooled.append(entry)

    # D. Signs of harm on the owner's side: bills returned unpaid, late and overdraft fees; income that stops.
    harm = []
    for account in owner_side:
        signs = [r for r in by_account[account] if _HARM.search(_upper(r))]
        stopped = _stopped_income(by_account[account], span[account][1], own_move)
        entry = dict(account_id=account, account_label=accounts[account], kind=kind_of(account),
                     returned=_figure(signs), returned_lines=[_line(r) for r in signs], stopped_income=[])
        if signs:
            leads.append(_lead('returned_or_fee', 'harm', 'Bills returned unpaid, late or overdraft fees',
                               f"{len(signs)} lines print a returned item, insufficient funds, a late fee or an "
                               f"overdraft.", signs, account=account))
            entry['lead'] = leads[-1]['id']
        for payer, group, last in stopped:
            leads.append(_lead('income_stopped', 'harm', f"Income that stopped: {payer}",
                               f"{len(group)} regular credits from {payer}, the last on {day_words(last)}; none in "
                               f"the statements after it.", group, account=account, extra=dict(payer=payer)))
            entry['stopped_income'].append(dict(payer=payer, last=last.isoformat(), figure=_figure(group),
                                                lead=leads[-1]['id']))
        if signs or entry['stopped_income']:
            harm.append(entry)

    result = dict(schema=SCHEMA, people=people, anchors=anchors,
                accounts=[dict(account_id=a, account_label=accounts[a], kind=kind_of(a),
                               first=span[a][0].isoformat() if a in span else None,
                               last=span[a][1].isoformat() if a in span else None, payments=len(by_account.get(a, [])))
                          for a in sorted(accounts)],
                comparisons=comparisons, cash_months=cash_months, deposits=deposits, pooled=pooled, harm=harm,
                addresses=list(address_suggestions),
                balances=_balances(balances or [], canonical, kinds, anchors, accounts, by_account),
                leads=leads, payments=len(dated), undated=[_line(r) for r in undated],
                limitation='Every check here runs on every account in the case. A lead is something to ask about, '
                           'not a finding. Totals count lines whose reading is proved (classes p0 to p2); other '
                           'lines are counted beside each total. Leads can share lines; do not add them together.')
    # Every line any figure counts, once, so each figure on the screen opens its printed lines.
    wanted = set()

    def walk(value):
        if isinstance(value, dict):
            if isinstance(value.get('ids'), list) and 'total_minor' in value:
                wanted.update(value['ids'])
            for item in value.values():
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)
    walk(result)
    result['lines'] = {key: _line(by_key[key]) for key in sorted(wanted) if key in by_key}
    return result


DEPOSIT_CLASSES = {
    'from_owner': "From the owner's accounts",
    'own_account': 'From their other accounts in the case',
    'other_account': 'From another account in the case, with no role on Who\'s who',
    'pay': 'Pay, a pension or a benefit from a named payer',
    'refund': 'A refund or reversal',
    'bank': 'Interest from the bank',
    'cash': 'Cash',
    'other': 'No source in the records',
}


def _deposit_class(row, partner, kinds):
    text = _upper(row)
    if is_cash_in(row):
        return 'cash'
    partners = partner.get(row['key'])
    if partners:
        # Every possible partner is kept; the owner's money wins, so money that may have come from the owner is
        # never read as the trusted person moving their own money.
        partner_kinds = {kinds.get(p['_account']) for p in partners}
        if partner_kinds & set(OWNERS_MONEY):
            return 'from_owner'
        if partner_kinds & set(TRUSTED_SIDE):
            return 'own_account'
        return 'other_account'
    payer = row.get('counterparty_raw') or row.get('from_name')
    if _PAY.search(text) or (row.get('category') in ('Payroll', 'Social security', 'Income') and payer):
        return 'pay'
    if _REFUND.search(text) or row.get('category') == 'Refunds and adjustments':
        return 'refund'
    if _BANK.search(text) or row.get('category') == 'Interest income':
        return 'bank'
    return 'other'


def _names_trusted(row, trusted_names):
    text = _upper(row)
    for name in trusted_names:
        bare = _TRAILING_NOTE.sub('', name or '').upper().split()
        if len(bare) >= 2 and bare[-1] in text.split() and (bare[0] in text.split() or bare[0][0] in text.split()):
            return True
    return False


def _stopped_income(rows, last_day, own_move):
    payers = defaultdict(list)
    for r in rows:
        if r['direction'] == 'credit' and not own_move(r) and not is_cash_in(r):
            payers[payee_of(r)].append(r)
    found = []
    for payer, group in sorted(payers.items()):
        days = sorted({date.fromisoformat(r['chronology_date']) for r in group})
        if len(days) < 3:
            continue
        gaps = sorted((b - a).days for a, b in zip(days, days[1:]))
        median = gaps[len(gaps) // 2]
        if 25 <= median <= 35 and (last_day - days[-1]).days > STOP_GAP_DAYS:
            found.append((payer, group, days[-1]))
    return found


def _step_change(values, keys):
    """The month from which the monthly cash deposits fall by a fifth or more, against the months before it, with
    at least three months each side. Loupe's suggestion of a date to ask about, never a recorded date."""
    best = None
    for split in range(3, len(values) - 2):
        before, after = values[:split], values[split:]
        mean_before, mean_after = sum(before) / len(before), sum(after) / len(after)
        if mean_before <= 0:
            continue
        drop = (mean_before - mean_after) / mean_before
        if drop >= STEP_DROP and (best is None or drop > best[0]):
            best = (drop, split, mean_before, mean_after)
    if not best:
        return None
    drop, split, mean_before, mean_after = best
    return dict(month=keys[split], mean_before_minor=str(round(mean_before)), mean_after_minor=str(round(mean_after)),
                fall_percent=round(drop * 100),
                words=f"Loupe suggests a date to ask about: cash deposits average {money(round(mean_before))} a month "
                      f"before {keys[split]} and {money(round(mean_after))} from it.")


def _balances(groups, canonical, kinds, anchors, accounts, by_account=None):
    """Each account's printed balance at its first statement, at each date on the matter and at its last statement,
    from the statements' own opening and closing balances. ``line``: the last payment on or before the point, so
    the figure opens on its printed statement page."""
    by_account = by_account or {}

    def line_at(account, day, first=False):
        rows = by_account.get(account, [])
        if first:
            return rows[0]['key'] if rows and rows[0]['chronology_date'][:7] == day[:7] else None
        before = [r for r in rows if r['chronology_date'] <= day]
        return before[-1]['key'] if before else None
    merged = {}
    for group in groups:
        account = canonical.get(group['account_id'], group['account_id'])
        key = (account, group['currency'], group['balance_kind'])
        if key not in merged:
            merged[key] = dict(group, account_id=account, periods=[])
        merged[key]['periods'].extend(group['periods'])
    out = []
    for group in merged.values():
        account = group['account_id']
        periods = sorted([p for p in group['periods'] if p.get('start') and p.get('end')], key=lambda p: p['start'])
        if not periods:
            continue
        points = [dict(at=periods[0]['start'], balance_minor=periods[0]['opening_minor'], basis='opening',
                       file=periods[0].get('evidence_file_id'), statement=periods[0]['source_document_id'],
                       line=line_at(account, periods[0]['start'], first=True))]
        for anchor in anchors:
            ended = [p for p in periods if p['end'] < anchor['date']]
            if ended:
                p = ended[-1]
                points.append(dict(at=p['end'], balance_minor=p['closing_minor'], basis='closing', anchor=anchor['key'],
                                   file=p.get('evidence_file_id'), statement=p['source_document_id'],
                                   line=line_at(account, p['end'])))
        last = periods[-1]
        points.append(dict(at=last['end'], balance_minor=last['closing_minor'], basis='closing',
                           file=last.get('evidence_file_id'), statement=last['source_document_id'],
                           line=line_at(account, last['end'])))
        series = [dict(at=p['end'], balance_minor=p['closing_minor']) for p in periods]
        out.append(dict(account_id=account, account_label=accounts.get(account, group.get('label')),
                        kind=kinds.get(account), currency=group['currency'], balance_kind=group['balance_kind'],
                        points=points, series=series))
    return out


# ---------------------------------------------------------------------------
# Reading the case
# ---------------------------------------------------------------------------

def before_after(session, *, case_id, matter_id=None):
    """Read the case's current payments, its matter and its statements' balances, then analyse them.

    The payments are read in one query as the working ledger counts them (a corrected payment's replacement, never
    the original; a set-aside payment or a removed statement left out), with a person's saved names and categories
    over Loupe's reading of each line. The full ledger capture took 151 s and the account history 284 s on a
    10,846-payment case at load 15-20 (measured 14 Dec 2026), too slow for a screen."""
    from services.financial.matters import list_matters
    from services.financial.account_consolidation import canonical_map
    matters = list_matters(session, case_id=case_id)['matters']
    matter = None
    if matter_id is not None:
        matter = next((m for m in matters if m['id'] == str(matter_id)), None)
        if matter is None:
            raise BeforeAfterError('That matter is not in this case.', 404)
    elif matters:
        matter = matters[0]
    canonical = {str(k): str(v) for k, v in canonical_map(session, case_id).items()}
    rows, labels = current_rows(session, case_id)
    result = analyse(rows, matter=matter, accounts=labels, canonical=canonical, transfer_pairs=exact_pairs(rows, canonical),
                     balances=statement_balances(session, case_id), address_suggestions=_address_suggestions(session, case_id))
    result.update(case_id=str(case_id), matter_id=matter and matter['id'], matter_title=matter and matter.get('title'),
                  matters=[dict(id=m['id'], title=m.get('title')) for m in matters])
    return result


def _account_label(holder, institution, identifier):
    return ' \u00b7 '.join(x for x in (' '.join((holder or '').split()), institution, identifier) if x) or 'Account details missing'


def current_rows(session, case_id):
    """(rows, {account id: label}): the case's current payments with what the checks read."""
    from sqlalchemy import select
    from postgres.models.financial import FinancialAccount as A, FinancialSourceDocument as D, FinancialTransaction as T
    from services.financial.payment_labels import _inferred_labels
    from services.financial.payment_categories import stored_for
    saved = T.metadata_['investigation_labels']
    query = (select(T.id, T.account_id, T.description, T.amount_minor, T.currency, T.direction, T.transaction_date,
                    T.posted_date, T.value_date, T.effective_date, T.ordering_date, T.proof_class, T.counterparty_raw,
                    saved['from_name'].as_string(), saved['to_name'].as_string(), T.provenance['date_basis'].as_string(),
                    A.holder_name, A.institution_name, A.identifier_as_printed, A.account_type)
             .join(D, D.id == T.source_document_id).join(A, A.id == T.account_id)
             .where(T.case_id == case_id, D.case_id == case_id, A.case_id == case_id, T.ledger_status == 'admitted',
                    D.status == 'admitted', T.superseded_by_id.is_(None))
             .order_by(T.ordering_date, T.id))
    rows, labels, ids = [], {}, []
    for r in session.execute(query):
        (pid, account, description, amount, currency, direction, tdate, pdate, vdate, edate, odate, proof, raw,
         saved_from, saved_to, basis, holder, institution, identifier, account_type) = r
        direction = getattr(direction, 'value', direction)
        undated = basis == 'statement_end_ordering_only'
        day = odate if undated else next((d for d in (vdate, tdate, pdate, edate, odate) if d), None)
        label = labels.setdefault(str(account), _account_label(holder, institution, identifier))
        inferred = _inferred_labels(description or '', direction, account_type, institution)
        side = 'to_name' if direction == 'debit' else 'from_name'
        person = saved_to if direction == 'debit' else saved_from
        reading = (inferred.get('counterparty') or {}).get('value')
        row = dict(key=str(pid), account_id=str(account), description=description or '', amount_minor=str(int(amount or 0)),
                   currency=currency or '', direction=direction, chronology_date=day.isoformat() if day else None,
                   chronology_basis='statement_end_ordering_only' if undated or not day else 'transaction_date',
                   proof_class=getattr(proof, 'value', proof), account_label=label,
                   counterparty_raw=raw if raw and raw.strip() else None,
                   category=(inferred.get('category') or {}).get('value'))
        row[side] = person if person and person.strip() else reading
        rows.append(row)
        ids.append(pid)
    by_key = {row['key']: row for row in rows}
    for pid, record in stored_for(session, ids).items():
        if record.category and str(pid) in by_key:
            by_key[str(pid)]['category'] = record.category
    return rows, labels


def exact_pairs(rows, canonical, days=7):
    """Possible transfers between two accounts of the case: a debit and a credit of the same amount and currency in
    different accounts, at most ``days`` apart. Every possible partner is kept; a pairing is a reading, never a
    tracing of the same money."""
    from collections import defaultdict as _dd
    debits = _dd(list)
    for row in rows:
        if row['direction'] == 'debit' and row.get('chronology_basis') != 'statement_end_ordering_only':
            debits[(row['currency'], row['amount_minor'])].append(row)
    pairs = []
    for row in rows:
        if row['direction'] != 'credit' or row.get('chronology_basis') == 'statement_end_ordering_only':
            continue
        when = date.fromisoformat(row['chronology_date'])
        mine = canonical.get(row['account_id'], row['account_id'])
        for debit in debits.get((row['currency'], row['amount_minor']), []):
            if canonical.get(debit['account_id'], debit['account_id']) == mine:
                continue
            if abs((date.fromisoformat(debit['chronology_date']) - when).days) <= days:
                pairs.append(dict(debit_id=debit['key'], credit_id=row['key']))
    return pairs


def statement_balances(session, case_id):
    """Each account's statements with their printed opening and closing balances, in the account history's shape
    (a credit card's balance is what is owed, shown with its sign turned as the account history shows it)."""
    from sqlalchemy import select
    from postgres.models.financial import FinancialAccount as A, FinancialSourceDocument as D, FinancialStatementPeriod as P
    query = (select(P.account_id, P.currency, P.period_start, P.period_end, P.opening_balance_minor, P.closing_balance_minor,
                    D.id, D.evidence_file_id, A.account_type, A.holder_name, A.institution_name, A.identifier_as_printed)
             .join(D, D.id == P.source_document_id).join(A, A.id == P.account_id)
             .where(P.case_id == case_id, D.case_id == case_id, A.case_id == case_id, D.status == 'admitted')
             .order_by(P.account_id, P.period_start, P.id))
    groups = {}
    for (account, currency, start, end, opening, closing, document, file, account_type, holder, institution,
         identifier) in session.execute(query):
        liability = account_type == 'credit_card'
        sign = -1 if liability else 1
        key = f'{account}:{currency}:{"liability" if liability else "asset"}'
        group = groups.setdefault(key, dict(key=key, account_id=str(account), currency=currency,
                                            balance_kind='liability' if liability else 'asset',
                                            label=_account_label(holder, institution, identifier), periods=[]))
        group['periods'].append(dict(source_document_id=str(document), evidence_file_id=str(file) if file else None,
                                     start=start.isoformat() if start else None, end=end.isoformat() if end else None,
                                     opening_minor=str(sign * opening) if opening is not None else None,
                                     closing_minor=str(sign * closing) if closing is not None else None))
    return list(groups.values())


def _address_suggestions(session, case_id):
    """Changes of the printed address on statements, as Loupe's reading (the matter's suggestion rule reads the
    statement headers); a person's decision on each is shown with it."""
    from sqlalchemy import select
    from postgres.models.financial_matters import FinancialMatterSuggestion as S
    rows = session.scalars(select(S).where(S.case_id == case_id, S.rule_id == 'address_moved')
                           .order_by(S.created_at, S.id).limit(201)).all()
    return [dict(id=str(s.id), status=s.status, summary=s.summary, evidence=s.evidence,
                 resolved_by=s.resolved_by, resolved_at=s.resolved_at.isoformat() if s.resolved_at else None)
            for s in rows[:200]]


# ---------------------------------------------------------------------------
# Leads for the Review step (services.financial.lead_checks)
# ---------------------------------------------------------------------------

_MEMO = {}
LEAD_CHECK = {
    'before_after': lambda l: l['kind'] in ('new_payee_after_date', 'larger_after_date') and l['anchor']['key'].startswith('start:'),
    'cash': lambda l: l['kind'] == 'cash_after_start',
    'after_event': lambda l: l['kind'] == 'cash_after_event' or (
        l['kind'] in ('new_payee_after_date', 'larger_after_date') and l['anchor']['key'].startswith('event:')),
    'after_end': lambda l: l['kind'] in ('after_end', 'cash_after_end') or (
        l['kind'] in ('new_payee_after_date', 'larger_after_date') and l['anchor']['key'].startswith('end:')),
    'no_source': lambda l: l['kind'] in ('deposit_no_source', 'own_money_into_pooled'),
    'balances': lambda l: l['kind'] in ('returned_or_fee', 'income_stopped'),
}


def _for_review(session, case_id, matter):
    """One reading per request: the Review step asks each of these checks in turn on the same session."""
    key = (id(session), str(case_id), matter.get('id'), matter.get('revision'))
    if key not in _MEMO:
        _MEMO.clear()
        _MEMO[key] = before_after(session, case_id=case_id, matter_id=matter.get('id'))
    return _MEMO[key]


def review_leads(check):
    """``run`` for one check key: the leads of that check in the Review step's shape."""
    def run(session, case_id, matter):
        from services.financial.ledger_summary import LedgerSummaryError
        try:
            result = _for_review(session, case_id, matter)
        except (LedgerSummaryError, BeforeAfterError) as exc:
            # Said on the check, never a silent empty list: the ledger could not be read as a whole.
            return dict(leads=[], words=f'This check could not read the ledger: {exc}')
        leads = []
        for lead in result['leads']:
            if not LEAD_CHECK[check](lead):
                continue
            lines = lead['lines']
            payee = lead.get('payee')
            arrive = [lead['account_id']] if lead['kind'] in ('deposit_no_source', 'own_money_into_pooled') else []
            leads.append(dict(id=lead['id'], kind=lead['kind'], title=lead['title'], transaction_ids=lead['transaction_ids'],
                              amount_minor=lead['figure']['total_minor'], currency=lead['figure']['currency'],
                              explanation=lead['reason'], limitation=lead['limitation'],
                              to_account_ids=arrive, to_names=[payee] if payee else [],
                              account_ids=[lead['account_id']] if lead['account_id'] else [],
                              first_date=lines[0]['date'] if lines else None, last_date=lines[-1]['date'] if lines else None))
        words = None
        if check in ('before_after', 'after_event', 'after_end', 'cash'):
            unused = [a for a in result['anchors'] if not a['used']]
            if not any(a['used'] for a in result['anchors']) and check != 'cash':
                words = 'No date with a cited document is recorded, so nothing is compared before and after.'
            elif unused:
                words = f'{len(unused)} recorded date{"s" if len(unused) > 1 else ""} with no cited document not used.'
        return dict(leads=leads, words=words)
    return run


check_before_after = review_leads('before_after')
check_cash = review_leads('cash')
check_after_event = review_leads('after_event')
check_after_end = review_leads('after_end')
check_no_source = review_leads('no_source')
check_balances = review_leads('balances')
