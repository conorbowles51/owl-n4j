"""Employer and organisation checks (fraud plan U6): screening tests on the owner's accounts, each a lead, never a
finding.

Two checks are off until a fact entered from a document switches them on (services.financial.matters.FACT_TESTS):

* **Just under the approval limit, and split payments** (an approval limit). Payments out of the owner's accounts at
  90% of the limit or more and under it, one lead per payee; two or more payments to one payee within 3 days that are
  each under the limit and together reach it; and the payments under the limit that together reach it on one account
  within 3 days (any payees), grouped by pay day: windows whose largest day pays the same repeating payees (a payroll
  run) form one lead, so a year of pay days is one lead to explain once, and every line stays in a lead.
* **Collections against deposits** (expected receipts: dues times members, fees times services, per period). Money
  collected in person reaches the bank as cash and check deposits that print no payer; per period those deposits are
  set against what the document says should come in. Credits that name a payer (a grant, fees paid online) are
  listed beside the figure and not counted in it.

The rest run on every case, on the accounts they apply to:

* **Round amounts to people**: three or more whole-hundred payments to one person, or to an account of the trusted
  person.
* **Same payee, same amount**: two or more payments of one amount to one payee within 7 days.
* **Check numbers**: a number printed twice, numbers far outside the run, and gaps in the run (also what a voided or
  uncashed check leaves).
* **Weekend card spending** and **personal-type spending**: card purchases on accounts whose printed holder is a
  business or organisation; a case with no such account says so.
* **Credits under another name; a business at the trusted person's address**: credits into the trusted person's
  accounts that name someone other than the holder (payroll under another name), and payments from the owner's money
  to a holder of another account in the case who prints the same street as the trusted person.
* **Cash share of deposits over the term**: the share of the owner's deposits that is cash, before, during and after
  the dates of access (an officer's term).

Every check reads the whole production whatever the brief says, and only current payments (a corrected payment's
replacement, never the original): services.financial.matter_suggestions.current_payments.
"""
from __future__ import annotations

import datetime as _dt
import re
from collections import Counter, defaultdict

from services.financial import leads as L

SPLIT_WINDOW_DAYS = 3        # split payments: days from the first payment of a window to its last
LIMIT_BAND = 0.90            # "just under": at 90% of the limit or more, and under it
SAME_AMOUNT_DAYS = 7         # same payee, same amount: at most this many days apart
ROUND_UNIT = 100_00          # whole hundreds (minor units of a two-decimal currency)
ROUND_MIN_PAYMENTS = 3
CHECK_RUN_SPAN = 50          # a check number more than this far from the run is outside it
PAY_DAY_REPEATS = 3          # a payee on the largest day of at least this many windows is a repeating payee
CASH_SHARE_FALL = 0.2        # a cash share a fifth or more below the share before (or after) the term

LIMIT_WORDS = ('A lead to ask about, not a finding. A payment near or under a limit is often ordinary; the approval '
               'records and invoices would show whether it was split or approved.')
SCREEN_WORDS = 'A lead to ask about, not a finding. The statements show where money went, never whether a use was allowed.'

_CARD = re.compile(r'\b(DEBIT CARD|CARD PURCHASE|POS|PURCHASE|CHECKCARD|CHECK CARD|VISA DEBIT)\b')
_NO_PAYER_DEPOSIT = re.compile(r'^(BRANCH |MOBILE |REMOTE |ATM |COUNTER |TELLER |NIGHT )?(CASH )?DEPOSIT( CASH)?( BRANCH \d+)?$|'
                               r'\bCASH DEPOSIT\b|\bBRANCH DEPOSIT\b|\bMOBILE DEPOSIT\b|\bREMOTE DEPOSIT\b|\bCOUNTER CREDIT\b')
_CHECK = re.compile(r'^(?:CHECK|CHEQUE|CHQ|CK)\s*(?:NO\.?|NUMBER)?\s*#?\s*(\d{1,10})$')
# Organisation and business holders: a legal form, or a word naming an organisation. Fiduciary words (trust, estate,
# escrow) are not here: a trust's account is not a business because it holds other people's money.
_ORG_WORDS = frozenset("""LLC INC PLLC LTD LLP LP CORP CORPORATION CO COMPANY PC PLC LIMITED INCORPORATED CLUB CHURCH
    UNION SOCIETY ASSOCIATION ASSN FOUNDATION LEAGUE COUNCIL DISTRICT COUNTY CITY TOWN TOWNSHIP VILLAGE SCHOOL PTA PTO
    LODGE PARISH MINISTRIES MINISTRY BOOSTERS CHARITY INSTITUTE COOPERATIVE COOP BOARD AUTHORITY DEPARTMENT""".split())
# Personal-type merchants on a business or organisation account (plan: groceries, personal care, entertainment).
_PERSONAL_CATEGORIES = {'Groceries', 'Personal care', 'Entertainment', 'Subscriptions'}
_PERSONAL_WORDS = re.compile(r'\b(GROCERY|GROCERIES|SUPERMARKET|MARKET|SPA|NAIL|NAILS|SALON|BARBER|MASSAGE|BEAUTY|'
                             r'CINEMA|CINEMAS|THEATER|THEATRE|CASINO|LIQUOR|WINE|SPIRITS|OUTLET|OUTLETS|BOUTIQUE|'
                             r'JEWELER|JEWELERS|JEWELRY|MARINA|PET|PETS|TOYS)\b')


# ---------------------------------------------------------------------------
# What the checks read
# ---------------------------------------------------------------------------

def _setup(session, case_id, matter, rows=None, accounts=None):
    rows, accounts = L._inputs(session, case_id, rows, accounts)
    ctx = L.context(matter, accounts)
    return rows, accounts, ctx


def owner_accounts(ctx):
    """The accounts that hold the owner's money: the owner's, those holding several people's money, and those held in
    several names (money stays the owner's until it leaves for the trusted circle)."""
    return ctx['owner'] | ctx['joint']


def is_organisation(holder):
    """Whether a printed holder names a business or organisation (a legal form or an organisation word)."""
    from services.financial.matter_suggestions import plain
    return bool(set(plain(holder).split()) & _ORG_WORDS)


def _dated(rows, accounts_set, direction):
    return [r for r in rows if r['account_id'] in accounts_set and r['direction'] == direction and r['chronology_date']
            and int(r['amount_minor']) > 0]


def _text(row):
    return ' '.join(str(row.get('description') or '').upper().split())


def _words(row):
    """Payee words of a line; none for a line that prints only a check and its number (the payee is on the image)."""
    return () if _CHECK.match(_text(row)) else L.payee_words(row.get('description'))


def _payee_key(row):
    words = _words(row)
    return ' '.join(words) if words else None


def _payee_groups(lines):
    """Group lines by payee: two lines share a payee when one's payee words hold all of the other's (two words at
    least), else when the words are equal. {key words: [rows]}."""
    groups = []    # [(words set, label, rows)]
    for r in sorted(lines, key=lambda r: (r['chronology_date'], r['key'])):
        words = _words(r)
        if not words:
            continue
        for g in groups:
            if set(words) == g[0] or L._same_payee(words, tuple(g[0])):
                g[2].append(r)
                if len(words) < len(g[0]):
                    g[0].clear(), g[0].update(words)
                break
        else:
            groups.append((set(words), ' '.join(words), [r]))
    return [(label, rows) for _, label, rows in groups]


def _label(rows):
    """The payee as most of its lines print it."""
    return Counter(' '.join(L.payee_words(r['description'])) for r in rows).most_common(1)[0][0]


def _acct(ctx, account_id):
    return ctx['labels'].get(account_id, 'an account')


def _day_words(iso):
    return L._fmt_date(iso)


def _money(minor, currency):
    return L._money(minor, currency)


# ---------------------------------------------------------------------------
# Just under the approval limit, and split payments (switched on by an approval limit)
# ---------------------------------------------------------------------------

def _limits(matter):
    return [a for a in matter.get('authority') or [] if a.get('kind') == 'approval_limit' and not a.get('not_in_production')
            and a.get('amount_minor') is not None and a.get('currency')]


def _limit_doc(item):
    src = item.get('source') or {}
    return f" (from page {src.get('page')} of its document)" if src.get('page') else ''


def under_limit_leads(rows, ctx, limits):
    owner = owner_accounts(ctx)
    debits = _dated(rows, owner, 'debit')
    leads = []
    for item in limits:
        limit, currency = int(item['amount_minor']), item['currency']
        limit_text, doc = _money(limit, currency), _limit_doc(item)
        mine = [r for r in debits if r['currency'] == currency]
        # 1. Just under the limit, one lead per payee (lines with no payee words, a bare check, are one lead).
        near = [r for r in mine if limit * LIMIT_BAND <= int(r['amount_minor']) < limit]
        bare = [r for r in near if not _words(r)]
        for label, lines in _payee_groups(near) + ([('checks and lines that print no payee', bare)] if bare else []):
            leads.append(L.make_lead(
                'under_limit', f'Just under the {limit_text} approval limit: {label}, {len(lines)} '
                               f'{"payment" if len(lines) == 1 else "payments"}', lines,
                explanation=f'Each payment is at {int(LIMIT_BAND * 100)}% of the {limit_text} approval limit{doc} or more, '
                            'and under it.',
                limitation=LIMIT_WORDS, to_names=[label], limit_id=item.get('id')))
        under = sorted((r for r in mine if 0 < int(r['amount_minor']) < limit), key=lambda r: (r['account_id'], r['chronology_date'], r['key']))
        # 2. Split to one payee: two or more payments within the window, each under the limit, together reaching it.
        for label, lines in _payee_groups(under):
            by_account = defaultdict(list)
            for r in lines:
                by_account[r['account_id']].append(r)
            for account_id, group in by_account.items():
                for window in _windows(group, limit):
                    leads.append(L.make_lead(
                        'split_one_payee', f'Split payments to {label}: {len(window)} payments within '
                                           f'{SPLIT_WINDOW_DAYS} days, together {_money(sum(int(r["amount_minor"]) for r in window), currency)}',
                        window,
                        explanation=f'Each payment is under the {limit_text} approval limit{doc}; together they reach it. '
                                    f'They are to one payee from {_acct(ctx, account_id)}.',
                        limitation=LIMIT_WORDS, to_names=[label], limit_id=item.get('id')))
        # 3. Split across payees on one account, grouped by pay day.
        by_account = defaultdict(list)
        for r in under:
            by_account[r['account_id']].append(r)
        for account_id, group in by_account.items():
            leads.extend(_pay_day_leads(group, _windows(group, limit), ctx, account_id, limit_text, doc, item))
    return leads


def _windows(group, limit):
    """The distinct maximal windows of SPLIT_WINDOW_DAYS days (the screen the pattern review has always used):
    payments each under the limit whose sum reaches it, two or more."""
    group = sorted(group, key=lambda r: (r['chronology_date'], r['key']))
    days = [_dt.date.fromisoformat(r['chronology_date']).toordinal() for r in group]
    out, previous_end = [], -1
    for start in range(len(group)):
        end = start
        while end + 1 < len(group) and days[end + 1] - days[start] <= SPLIT_WINDOW_DAYS:
            end += 1
        if end <= previous_end:
            continue
        previous_end = end
        window = group[start:end + 1]
        if len(window) >= 2 and sum(int(r['amount_minor']) for r in window) >= limit:
            out.append(window)
    return out


def _pay_day(window):
    by = Counter()
    for r in window:
        by[r['chronology_date']] += int(r['amount_minor'])
    return max(sorted(by), key=lambda d: by[d])


def _pay_day_leads(group, windows, ctx, account_id, limit_text, doc, item):
    """Windows grouped by pay day: a window's pay day is its largest day; payees on the pay days of at least
    PAY_DAY_REPEATS windows repeat; windows whose pay day pays the same repeating payees are one lead, and windows
    with no repeating payee on their pay day are one lead together. Every line of every window is in a lead."""
    if not windows:
        return []
    days = [_pay_day(w) for w in windows]
    seen = Counter()
    for w, d in zip(windows, days):
        for key in {_payee_key(r) for r in w if r['chronology_date'] == d and _payee_key(r)}:
            seen[key] += 1
    repeating = {k for k, n in seen.items() if n >= PAY_DAY_REPEATS}
    groups = defaultdict(list)
    for w, d in zip(windows, days):
        sig = frozenset(k for k in (_payee_key(r) for r in w if r['chronology_date'] == d) if k in repeating)
        groups[sig].append((d, w))
    out = []
    for sig, items in sorted(groups.items(), key=lambda kv: (-len(kv[1]), sorted(kv[0]))):
        lines = {r['key']: r for _, w in items for r in w}
        pay_days = sorted({d for d, _ in items})
        if sig:
            names = sorted(sig)
            who = ', '.join(names[:4]) + (f' and {len(names) - 4} more' if len(names) > 4 else '')
            title = f'Payments on {len(pay_days)} pay {"day" if len(pay_days) == 1 else "days"} that together reach the {limit_text} limit: {who}'
            why = (f'On each of these days several payments from {_acct(ctx, account_id)}, each under the {limit_text} approval '
                   f'limit{doc}, together reach it within {SPLIT_WINDOW_DAYS} days. The same payees are paid on each day '
                   f'({who}), as a payroll or a regular run is.')
        else:
            title = f'Payments to different payees that together reach the {limit_text} limit, on {len(pay_days)} {"day" if len(pay_days) == 1 else "days"}'
            why = (f'On each of these days several payments from {_acct(ctx, account_id)}, each under the {limit_text} approval '
                   f'limit{doc}, together reach it within {SPLIT_WINDOW_DAYS} days. No payee repeats across these days.')
        out.append(L.make_lead('split_pay_day', title, list(lines.values()), explanation=why,
                               limitation=LIMIT_WORDS + ' Different payees may be involved; payments a bank '
                               'or payroll pays together are ordinary.', pay_days=pay_days, windows=len(items),
                               limit_id=item.get('id')))
    return out


def check_under_limit(session, case_id, matter, *, rows=None, accounts=None):
    rows, accounts, ctx = _setup(session, case_id, matter, rows, accounts)
    limits = _limits(matter)
    if not owner_accounts(ctx):
        return dict(leads=[], words="Mark the owner's accounts on Who's who; this check reads payments out of them.")
    if not limits:
        return dict(leads=[], words='No approval limit is entered from a document.')
    return dict(leads=under_limit_leads(rows, ctx, limits), words=None)


# ---------------------------------------------------------------------------
# Collections against deposits (switched on by expected receipts)
# ---------------------------------------------------------------------------

_CADENCE_MONTHS = {'monthly': 1, 'quarterly': 3, 'yearly': 12}


def _period_of(day, cadence):
    months = _CADENCE_MONTHS.get(cadence, 1)
    first = (day.month - 1) // months * months + 1
    return _dt.date(day.year, first, 1)


def _period_end(start, cadence):
    months = _CADENCE_MONTHS.get(cadence, 1)
    m = start.month - 1 + months
    return _dt.date(start.year + m // 12, m % 12 + 1, 1) - _dt.timedelta(days=1)


def _period_words(start, cadence):
    if cadence == 'yearly':
        return str(start.year)
    if cadence == 'quarterly':
        return f'{start.strftime("%b")} to {_period_end(start, cadence).strftime("%b %Y")}'
    return start.strftime('%b %Y')


def is_collected_deposit(row):
    """A deposit that prints no payer: cash or checks paid in at the bank (what is collected in person arrives so)."""
    return row['direction'] == 'credit' and bool(_NO_PAYER_DEPOSIT.search(_text(row)))


def collections_leads(rows, ctx, items, own_moves=frozenset()):
    """Per item and period: the deposits that print no payer into the owner's accounts against the expected amount.
    A period whose deposits fall short is a lead (its deposits are its lines); the rest are counted in words."""
    owner = owner_accounts(ctx)
    credits = [r for r in _dated(rows, owner, 'credit') if r['key'] not in own_moves]
    leads, notes = [], []
    if not credits:
        return leads, ['No deposits into the owner\'s accounts to compare.']
    first = min(_dt.date.fromisoformat(r['chronology_date']) for r in credits)
    last = max(_dt.date.fromisoformat(r['chronology_date']) for r in credits)
    for item in items:
        cadence = item.get('cadence') or 'monthly'
        if cadence not in _CADENCE_MONTHS:
            notes.append(f'Expected receipts {L.M.CADENCES.get(cadence, cadence)} are compared only by month, quarter or year; '
                         'this one was not compared.')
            continue
        currency, expected = item['currency'], int(item['amount_minor'])
        lo = max(first, _dt.date.fromisoformat(item['date_from'])) if item.get('date_from') else first
        hi = min(last, _dt.date.fromisoformat(item['date_to'])) if item.get('date_to') else last
        what = (item.get('what') or 'receipts').strip()
        src = item.get('source') or {}
        said = f"Page {src.get('page')} of the document says" if src.get('page') else 'The document says'
        period = _period_of(lo, cadence)
        short = ok = 0
        while period <= hi:
            end = _period_end(period, cadence)
            in_period = [r for r in credits if r['currency'] == currency and period <= _dt.date.fromisoformat(r['chronology_date']) <= end]
            counted = [r for r in in_period if is_collected_deposit(r)]
            named = [r for r in in_period if not is_collected_deposit(r)]
            got = sum(int(r['amount_minor']) for r in counted)
            if got < expected and counted:
                short += 1
                beside = (f' {len(named)} {"credit that names a payer" if len(named) == 1 else "credits that name a payer"} '
                          f'({_money(sum(int(r["amount_minor"]) for r in named), currency)}) '
                          f'{"is" if len(named) == 1 else "are"} on the statements and not counted here.') if named else ''
                leads.append(L.make_lead(
                    'collections', f'{_period_words(period, cadence)}: cash and check deposits {_money(got, currency)} against '
                                   f'{_money(expected, currency)} expected ({what}), {_money(expected - got, currency)} less', counted,
                    explanation=f'{said} {_money(expected, currency)} of {what} is expected '
                                f'{L.M.CADENCES.get(cadence, "")}. Cash and checks paid in at the bank in {_period_words(period, cadence)} '
                                f'come to {_money(got, currency)}.{beside}',
                    limitation=SCREEN_WORDS + ' Collections can be paid in late, early or into another account; the receipt '
                               'books, count sheets and the members list show what came in.',
                    shortfall_minor=str(expected - got), expected_minor=str(expected), period=period.isoformat()))
            elif got < expected:
                notes.append(f'{_period_words(period, cadence)}: no cash or check deposit at all against {_money(expected, currency)} expected.')
            else:
                ok += 1
            period = _period_of(end + _dt.timedelta(days=1), cadence)
        notes.append(f'{what.capitalize()}: {short} {"period" if short == 1 else "periods"} short of what was expected, '
                     f'{ok} at or above it.')
    return leads, notes


def check_collections(session, case_id, matter, *, rows=None, accounts=None):
    rows, accounts, ctx = _setup(session, case_id, matter, rows, accounts)
    items = [a for a in matter.get('authority') or [] if a.get('kind') == 'expected_receipts' and not a.get('not_in_production')]
    if not owner_accounts(ctx):
        return dict(leads=[], words="Mark the owner's accounts on Who's who; this check reads deposits into them.")
    if not items:
        return dict(leads=[], words='No expected receipts are entered from a document.')
    leads, notes = collections_leads(rows, ctx, items)
    return dict(leads=leads, words=' '.join(notes) or None)


# ---------------------------------------------------------------------------
# Checks on every case
# ---------------------------------------------------------------------------

_TO_NAME = re.compile(r'\b(?:TRANSFER|XFER|PAYMENT|PMT|ZELLE|VENMO|PAYPAL)\s+(?:TO|PAYMENT TO)\s+([A-Z][A-Z\'-]*(?:\s+[A-Z][A-Z\'-]*){0,3})')


def person_payee(row):
    """The person a payment names as its payee ("ONLINE TRANSFER TO G ASHBY XXXX4471" -> "G ASHBY"), or None: two to
    four words with no business or organisation word."""
    from services.financial.matter_suggestions import _LEGAL, _NOT_PERSON
    found = _TO_NAME.search(_text(row))
    if not found:
        return None
    words = [w for w in found.group(1).split() if not w.startswith('XX')]
    while words and (words[-1] in {'STIPEND', 'REIMB', 'REIMBURSEMENT', 'LOAN', 'REPAY', 'REPAYMENT', 'RENT', 'FEE', 'FEES', 'INV'}):
        words.pop()
    if not 2 <= len(words) <= 4 or set(words) & (_LEGAL | _NOT_PERSON | _ORG_WORDS):
        return None
    return ' '.join(words)


def round_amount_leads(rows, ctx):
    owner = owner_accounts(ctx)
    pairs = L.pairs_to_trusted(rows, ctx)
    by = defaultdict(list)
    for r in _dated(rows, owner, 'debit'):
        amount = int(r['amount_minor'])
        if amount < ROUND_UNIT or amount % ROUND_UNIT:
            continue
        to = pairs.get(r['key'])
        if to is not None:
            by[('account', to['account_id'])].append(r)
            continue
        person = person_payee(r)
        if person:
            by[('person', person)].append(r)
    leads = []
    for (how, who), lines in sorted(by.items()):
        if len(lines) < ROUND_MIN_PAYMENTS:
            continue
        name = (ctx['holders'].get(who) or _acct(ctx, who)) if how == 'account' else who
        leads.append(L.make_lead(
            'round_amounts', f'Round amounts to {name}: {len(lines)} payments in whole hundreds', lines,
            explanation=(f'{len(lines)} payments from the owner\'s money in whole hundreds '
                         + (f'arrived in {_acct(ctx, who)}, an account of the trusted person.' if how == 'account'
                            else f'name {who} as the payee.')),
            limitation=SCREEN_WORDS + ' Rent, loans and agreed pay are often round.',
            to_account_ids=[who] if how == 'account' else [], to_names=[name]))
    return leads


def same_amount_leads(rows, ctx):
    owner = owner_accounts(ctx)
    leads = []
    for label, lines in _payee_groups(_dated(rows, owner, 'debit')):
        by_amount = defaultdict(list)
        for r in lines:
            by_amount[(r['account_id'], r['currency'], int(r['amount_minor']))].append(r)
        for (_account_id, currency, amount), group in by_amount.items():
            group.sort(key=lambda r: (r['chronology_date'], r['key']))
            run = [group[0]]
            for r in group[1:] + [None]:
                close = r is not None and (_dt.date.fromisoformat(r['chronology_date'])
                                           - _dt.date.fromisoformat(run[-1]['chronology_date'])).days <= SAME_AMOUNT_DAYS
                if close:
                    run.append(r)
                    continue
                if len(run) >= 2:
                    leads.append(L.make_lead(
                        'same_amount', f'{label}: {_money(amount, currency)} paid {len(run)} times within '
                                       f'{SAME_AMOUNT_DAYS} days', run,
                        explanation=f'The same payee was paid the same amount {len(run)} times within {SAME_AMOUNT_DAYS} days '
                                    f'({_day_words(run[0]["chronology_date"])} to {_day_words(run[-1]["chronology_date"])}). '
                                    'An invoice paid twice looks like this.',
                        limitation=SCREEN_WORDS + ' Two orders of the same price look the same; the invoices show which.',
                        to_names=[label]))
                run = [r] if r is not None else []
    return leads


def check_number_of(row):
    found = _CHECK.match(_text(row))
    return int(found.group(1)) if found and row['direction'] == 'debit' else None


def check_number_leads(rows, ctx):
    owner = owner_accounts(ctx)
    leads = []
    by_account = defaultdict(list)
    for r in _dated(rows, owner, 'debit'):
        n = check_number_of(r)
        if n is not None:
            by_account[r['account_id']].append((n, r))
    for account_id, checks in sorted(by_account.items()):
        numbers = sorted({n for n, _ in checks})
        if len(numbers) < 2:
            continue
        # The run: the longest stretch of numbers whose steps are at most CHECK_RUN_SPAN.
        runs, current = [], [numbers[0]]
        for n in numbers[1:]:
            if n - current[-1] <= CHECK_RUN_SPAN:
                current.append(n)
            else:
                runs.append(current)
                current = [n]
        runs.append(current)
        main = max(runs, key=len)
        account = _acct(ctx, account_id)
        repeats = defaultdict(list)
        for n, r in checks:
            repeats[n].append(r)
        twice = [r for n, rs in sorted(repeats.items()) if len(rs) > 1 for r in rs]
        if twice:
            nums = sorted({n for n, rs in repeats.items() if len(rs) > 1})
            leads.append(L.make_lead('check_repeated', f'{account}: check {", ".join(map(str, nums))} printed more than once', twice,
                                     explanation=f'The same check number is printed on {len(twice)} lines of {account}.',
                                     limitation=SCREEN_WORDS + ' A bank can print a check again when it is corrected; the '
                                                'check images show which.'))
        outside = [r for n, r in sorted(checks, key=lambda x: (x[0], x[1]['key'])) if n not in main]
        if outside and len(main) >= 3:
            nums = sorted({n for n, _ in checks if n not in main})
            leads.append(L.make_lead('check_outside_run', f'{account}: {len(outside)} {"check" if len(outside) == 1 else "checks"} '
                                     f'numbered outside the run {main[0]} to {main[-1]} ({", ".join(map(str, nums[:8]))}'
                                     f'{" and more" if len(nums) > 8 else ""})', outside,
                                     explanation=f'Most checks on {account} are numbered {main[0]} to {main[-1]}; these are '
                                                 f'more than {CHECK_RUN_SPAN} numbers away, as from another checkbook.',
                                     limitation=SCREEN_WORDS + ' A second checkbook can be ordinary; the bank\'s records '
                                                'show who ordered it.'))
        gaps = [n for n in range(main[0], main[-1] + 1) if n not in repeats]
        if gaps:
            around = {}
            index = {n: rs[0] for n, rs in repeats.items()}
            for g in gaps:
                for k in (max(n for n in main if n < g), min(n for n in main if n > g)):
                    around[index[k]['key']] = index[k]
            leads.append(L.make_lead('check_gap', f'{account}: {len(gaps)} check {"number" if len(gaps) == 1 else "numbers"} '
                                     f'missing from the run ({", ".join(map(str, gaps[:8]))}{" and more" if len(gaps) > 8 else ""})',
                                     list(around.values()),
                                     explanation=f'No line of {account} prints check {", ".join(map(str, gaps[:8]))}. The lines '
                                                 'shown are the checks either side.',
                                     limitation=SCREEN_WORDS + ' A gap is also what a voided, lost or uncashed check '
                                                'leaves, and a check can clear after the last statement.', missing_numbers=gaps))
    return leads


def org_accounts(ctx):
    return {a for a in owner_accounts(ctx) if is_organisation(ctx['holders'].get(a))}


def _card_lines(rows, accounts_set):
    return [r for r in _dated(rows, accounts_set, 'debit') if _CARD.search(_text(r)) and not L.CASH_WORDS.search(_text(r))]


def _merchant(row):
    labels = _labels(row)
    return ((labels.get('counterparty') or {}).get('value') or ' '.join(L.payee_words(row['description'])) or 'a merchant')


def _labels(row):
    from services.financial.payment_inference import infer_payment_labels
    try:
        return infer_payment_labels(row['description'], direction=row['direction']) or {}
    except Exception:       # a reading rule that fails on one line never stops the check; the line is still listed
        return {}


def weekend_leads(rows, ctx):
    accounts_set = org_accounts(ctx)
    by = defaultdict(list)
    for r in _card_lines(rows, accounts_set):
        if _dt.date.fromisoformat(r['chronology_date']).weekday() >= 5:
            by[_merchant(r)].append(r)
    return [L.make_lead('weekend', f'Weekend card spending at {m}: {len(lines)} {"purchase" if len(lines) == 1 else "purchases"}',
                        lines, explanation=f'Card purchases dated on a Saturday or Sunday on an account held by a business or '
                                           f'organisation ({", ".join(sorted({_acct(ctx, r["account_id"]) for r in lines}))}).',
                        limitation=SCREEN_WORDS + ' Events and trade shows fall on weekends; the date printed can be the '
                                   'posting date, not the day of the purchase.', to_names=[m])
            for m, lines in sorted(by.items())]


def personal_type(row):
    labels = _labels(row)
    category = (labels.get('category') or {}).get('value')
    if category in _PERSONAL_CATEGORIES:
        return category
    found = _PERSONAL_WORDS.search(_text(row))
    return found.group(1).lower() if found else None


def personal_type_leads(rows, ctx):
    accounts_set = org_accounts(ctx)
    by = defaultdict(list)
    for r in _card_lines(rows, accounts_set):
        kind = personal_type(r)
        if kind:
            by[_merchant(r)].append((kind, r))
    out = []
    for m, items in sorted(by.items()):
        lines = [r for _, r in items]
        kind = Counter(k for k, _ in items).most_common(1)[0][0]
        out.append(L.make_lead('personal_type', f'Personal-type spending at {m}: {len(lines)} '
                               f'{"purchase" if len(lines) == 1 else "purchases"}', lines,
                               explanation=f'Card purchases at a merchant read as personal-type ({kind.lower()}) on an account '
                                           'held by a business or organisation.',
                               limitation=SCREEN_WORDS + ' A merchant\'s name says what it usually sells, not what was bought '
                                          'or for whom; receipts show that.', to_names=[m]))
    return out


def other_name_leads(rows, ctx, accounts, statements=None):
    """Credits into the trusted person's accounts naming someone other than the holder; payments from the owner's money
    to a holder of another account who prints the trusted person's street."""
    from services.financial import matter_suggestions as S
    leads = []
    trusted = ctx['trusted']
    by = defaultdict(list)
    for r in rows:
        if r['account_id'] not in trusted or r['direction'] != 'credit':
            continue
        name = S.receiver_name(r.get('description'))
        if not name:
            continue
        holder = ctx['holders'].get(r['account_id']) or ''
        forms = [f for h in S.split_holders(holder) for f in (S.name_forms(h)[1] or [])]
        if S.find_form(forms, name) or S._initials_match(name, forms):
            continue
        by[(r['account_id'], name)].append(r)
    for (account_id, name), lines in sorted(by.items()):
        holder = ctx['holders'].get(account_id) or 'its holder'
        leads.append(L.make_lead('credit_other_name', f'Credits under another name: {name} into {_acct(ctx, account_id)}, '
                                 f'{len(lines)} {"credit" if len(lines) == 1 else "credits"}', lines,
                                 explanation=f'Each credit names {name} as the receiver; the account\'s printed holder is {holder}. '
                                             'Payroll paid to one name and banked by another looks like this.',
                                 limitation=SCREEN_WORDS + ' A household can share an account; the payroll records show who '
                                            'was paid.', to_account_ids=[account_id], to_names=[name]))
    if statements:
        by_street = {}
        for account_id, items in S._addresses(statements).items():
            first = next((s['address'] for s in items if s['address']), None)
            if first:
                by_street[account_id] = first
        trusted_streets = {by_street[a]['key']: a for a in trusted if a in by_street}
        owner = owner_accounts(ctx)
        debits = _dated(rows, owner, 'debit')
        for account_id, address in sorted(by_street.items()):
            if account_id in owner or account_id in trusted or address['key'] not in trusted_streets:
                continue
            holder = ctx['holders'].get(account_id) or ''
            _key, forms = S.name_forms(holder)
            if not forms:
                continue
            lines = [r for r in debits if S.find_form(forms, S.plain(r['description']))]
            if not lines:
                continue
            person_account = trusted_streets[address['key']]
            person = ctx['holders'].get(person_account) or _acct(ctx, person_account)
            leads.append(L.make_lead('vendor_address', f'Payments to {holder}, which prints the same street as {person}: '
                                     f'{len(lines)} {"payment" if len(lines) == 1 else "payments"}', lines,
                                     explanation=f'{holder} prints “{address["printed"]}” on its statements; {person} prints the '
                                                 'same street on theirs.',
                                     limitation=SCREEN_WORDS + ' People and businesses can share an address for ordinary '
                                                'reasons.', to_account_ids=[account_id], to_names=[holder]))
    return leads


def cash_share_leads(rows, ctx, own_moves=frozenset()):
    """Per owner account: the share of deposits that is cash before, during and after the dates of access. A share
    during the access a fifth or more below the share before (or after, when nothing came before) is a lead whose lines
    are the cash deposits during the access."""
    start = ctx['start']
    if not start:
        return [], None
    ends = [a.get('date_to') for a in ctx.get('dates_items') or [] if a.get('date_to')]
    end = max(ends) if ends else None
    from services.financial.before_after import is_cash_in
    leads = []
    for account_id in sorted(owner_accounts(ctx)):
        credits = [r for r in _dated(rows, {account_id}, 'credit') if r['key'] not in own_moves]
        parts = {'before': [], 'during': [], 'after': []}
        for r in credits:
            d = r['chronology_date']
            parts['before' if d < start else 'after' if end and d > end else 'during'].append(r)

        def share(rs):
            total = sum(int(r['amount_minor']) for r in rs)
            cash = sum(int(r['amount_minor']) for r in rs if is_cash_in(r))
            return (cash / total) if total else None
        shares = {k: share(v) for k, v in parts.items()}
        base = shares['before'] if shares['before'] is not None else shares['after']
        during = shares['during']
        cash_during = [r for r in parts['during'] if is_cash_in(r)]
        if base is None or during is None or not cash_during or base == 0 or during > base * (1 - CASH_SHARE_FALL):
            continue
        pct = lambda x: 'none' if x is None else f'{round(x * 100)}%'
        span = f'{_day_words(start)} to {_day_words(end)}' if end else f'from {_day_words(start)}'
        leads.append(L.make_lead(
            'cash_share', f'{_acct(ctx, account_id)}: cash was {pct(shares["before"])} of deposits before the access, '
                          f'{pct(during)} during it ({span}), {pct(shares["after"])} after', cash_during,
            explanation=f'Of the deposits into {_acct(ctx, account_id)}, cash made up {pct(shares["before"])} before '
                        f'{_day_words(start)}, {pct(during)} during the access and {pct(shares["after"])} after it. The lines '
                        'are the cash deposits during the access.',
            limitation=SCREEN_WORDS + ' Members and customers can move to paying by check or online; the receipt books '
                       'show what was collected in cash.', shares={k: v for k, v in shares.items()}))
    return leads, None


# ---------------------------------------------------------------------------
# Registry entry points: run(session, case_id, matter) -> dict(leads, words)
# ---------------------------------------------------------------------------

def _needs_owner(ctx):
    return None if owner_accounts(ctx) else "Mark the owner's accounts on Who's who; this check reads payments out of them."


def _run(fn, needs_org=False):
    def run(session, case_id, matter, *, rows=None, accounts=None):
        rows_, accounts_, ctx = _setup(session, case_id, matter, rows, accounts)
        missing = _needs_owner(ctx)
        if missing:
            return dict(leads=[], words=missing)
        if needs_org and not org_accounts(ctx):
            return dict(leads=[], words='No business or organisation account in the case: no account marked as the '
                                        "owner's has a printed holder that names a business or organisation.")
        return dict(leads=fn(rows_, ctx), words=None)
    return run


check_round_amounts = _run(round_amount_leads)
check_same_amount = _run(same_amount_leads)
check_check_numbers = _run(check_number_leads)
check_weekend = _run(weekend_leads, needs_org=True)
check_personal_type = _run(personal_type_leads, needs_org=True)


def check_other_names(session, case_id, matter, *, rows=None, accounts=None):
    from services.financial.matter_suggestions import statement_headers
    rows, accounts, ctx = _setup(session, case_id, matter, rows, accounts)
    if not ctx['trusted'] and not owner_accounts(ctx):
        return dict(leads=[], words="Mark the trusted person's accounts and the owner's accounts on Who's who.")
    return dict(leads=other_name_leads(rows, ctx, accounts, statement_headers(session, case_id)), words=None)


def check_cash_share(session, case_id, matter, *, rows=None, accounts=None):
    rows, accounts, ctx = _setup(session, case_id, matter, rows, accounts)
    missing = _needs_owner(ctx)
    if missing:
        return dict(leads=[], words=missing)
    ctx = dict(ctx, dates_items=[a for a in matter.get('authority') or [] if a.get('kind') == 'dates'
                                 and not a.get('not_in_production')])
    if not ctx['start']:
        return dict(leads=[], words='No date the access began is entered from a document, so no term to compare.')
    leads, words = cash_share_leads(rows, ctx)
    return dict(leads=leads, words=words)
