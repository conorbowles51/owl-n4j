"""Which payments a stated line means (fraud plan U9), read by rules from the line's own words.

A loss schedule says "Transfers from the joint account to Dale Prentiss, Jul-Nov 2025" and an amount. This module reads
from those words, and nothing else:

* the dates (a day, a month, a range), unless the person entered dates with the line;
* check numbers;
* where the money left and where it went: an account by its last four digits, its holder's name, its kind ("the joint
  account", "trust", "savings"), or a person's part in the matter ("her checking", "the bookkeeper");
* any other words, which must be printed on the payment ("ATM", "Hadley", "water").

It then lists the payments that fit. The stated amount confirms the match: either every payment that fits adds to it
to the cent, or exactly one set of whole groups of them does (``choose``). Where neither holds, the caller says so;
nothing is matched by loosening an amount. No model reads a line.
"""
from __future__ import annotations

import calendar
import datetime as _dt
import re

from services.financial.matter_suggestions import _digits, find_form, is_person, name_forms, plain

MAX_GROUPS = 10          # groups tried in combination: with more, some set adds to almost any round amount by chance
OWNER_SIDE = ('owner', 'pooled', 'joint')

# ---------------------------------------------------------------------------
# Dates
# ---------------------------------------------------------------------------

_NAMES = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_NAMES.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
_NAMES['sept'] = 9
# "May" and "March" are words too: a month name counts only with its capital letter.
_MON = r'(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\b\.?'
_DATE = re.compile(
    r'\b(?P<iso>(?:19|20)\d\d-\d\d-\d\d)\b'
    r'|\b(?P<us>\d{1,2}/\d{1,2}/(?:19|20)\d\d)\b'
    rf'|\b(?:(?P<d1>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?)?(?P<mon>{_MON})(?:\s*(?P<d2>\d{{1,2}})(?:st|nd|rd|th)?(?!\d))?(?:,?\s*(?P<y1>(?:19|20)\d\d)\b)?'
    r'|\b(?:in|during|for|of)\s+(?P<y2>(?:19|20)\d\d)\b')
_JOIN = re.compile(r'^\s*(?:-|\u2013|\u2014|to|through|thru|until|and|,)\s*$', re.I)
_LEAD_IN = re.compile(r'\b(?:from|between|in|on|during|since|dated|for|of|through|until|after|before)\s*$', re.I)


def read_dates(text, years=()):
    """(first day, last day, text with the dates taken out, words about a missing year or None). ``years``: the years
    the statements cover; a month with no year is read in the only year they cover, and is left unread otherwise."""
    found, spans = [], []
    for m in _DATE.finditer(text or ''):
        if m.group('iso'):
            try:
                day = _dt.date.fromisoformat(m.group('iso'))
            except ValueError:
                continue
            found.append([day.year, day.month, day.day])
        elif m.group('us'):
            month, day, year = (int(x) for x in m.group('us').split('/'))
            try:
                _dt.date(year, month, day)
            except ValueError:
                continue
            found.append([year, month, day])
        elif m.group('y2'):
            found.append([int(m.group('y2')), None, None])
        else:
            day = m.group('d1') or m.group('d2')
            found.append([int(m.group('y1')) if m.group('y1') else None, _NAMES[m.group('mon').rstrip('.').lower()],
                          int(day) if day else None])
        spans.append(m.span())
    if not found:
        return None, None, text or '', None
    words = None
    # "Mar-Dec 2025": a month with no year takes the next year printed, else the only year the statements cover.
    nxt = None
    for item in reversed(found):
        if item[0] is None:
            item[0] = nxt
        nxt = item[0] or nxt
    last = None
    for item in found:
        if item[0] is None:
            item[0] = last or (list(years)[0] if len(set(years)) == 1 else None)
        last = item[0]
    if any(item[0] is None for item in found):
        words = 'The line gives a month with no year and the statements cover more than one, so its dates were not used.'
        found = []
    starts, ends = [], []
    for year, month, day in found:
        if month is None:
            starts.append(_dt.date(year, 1, 1))
            ends.append(_dt.date(year, 12, 31))
            continue
        size = calendar.monthrange(year, month)[1]
        if day and not 1 <= day <= size:
            day = None
        starts.append(_dt.date(year, month, day or 1))
        ends.append(_dt.date(year, month, day or size))
    # "from 1 March 2025 to 5 May 2025" leaves with its dates: the words that join and introduce them say nothing
    # about where money went.
    out, at = [], 0
    for a, b in spans:
        piece = text[at:a]
        if at and _JOIN.match(piece):
            piece = ''
        out.append(_LEAD_IN.sub(' ', piece))
        at = b
    out.append(text[at:])
    left = ' , '.join(out)
    open_end = len(found) == 1 and re.search(r'\bsince\s*$', text[:spans[0][0]], re.I)
    first = min(starts) if starts else None
    return first, (None if open_end else max(ends) if ends else None), left, words


# ---------------------------------------------------------------------------
# Accounts and people
# ---------------------------------------------------------------------------

_OWNER_WORDS = {'HER', 'HIS', 'THEIR', 'OWNER', 'OWNERS', 'CLIENT', 'CLIENTS', 'MOTHER', 'FATHER', 'AUNT', 'UNCLE',
                'VICTIM', 'WARD', 'ELDER', 'DECEDENT', 'ESTATE', 'BENEFICIARY', 'BENEFICIARIES', 'MEMBERS'}
_TRUSTED_WORDS = {'BOOKKEEPER', 'NEPHEW', 'NIECE', 'SON', 'DAUGHTER', 'GRANDSON', 'GRANDDAUGHTER', 'AGENT', 'LAWYER',
                  'ATTORNEY', 'TRUSTEE', 'EXECUTOR', 'GUARDIAN', 'CONSERVATOR', 'CARER', 'CAREGIVER', 'TREASURER',
                  'EMPLOYEE', 'MANAGER', 'ACCOUNTANT', 'CONTROLLER', 'HIMSELF', 'HERSELF', 'DEFENDANT', 'SUBJECT', 'PARTNER',
                  'ADMINISTRATOR', 'ADVISER', 'ADVISOR', 'OFFICER', 'CASHIER', 'PERSONAL'}
_BUSINESS_WORDS = {'BUSINESS', 'COMPANY', 'EMPLOYER', 'ORGANISATION', 'ORGANIZATION', 'CHURCH', 'CLUB', 'UNION', 'CHARITY',
                   'CORPORATION', 'PARTNERSHIP', 'PRACTICE', 'FIRM'}
_POOLED_WORDS = {'TRUST', 'IOLTA', 'ESCROW', 'POOLED', 'CLIENT'}
_TYPE_WORDS = ('SAVINGS', 'CHECKING', 'OPERATING', 'PAYROLL', 'MONEY MARKET')
_TITLE_WORDS = {'MR', 'MRS', 'MS', 'MISS', 'DR', 'MX'}


def _tokens(text):
    return plain(re.sub(r"['’]S\b", ' ', str(text or ''), flags=re.I)).split()


def bare(label):
    """An account's label without a note in brackets, so two records of one account read the same."""
    return ' '.join(re.sub(r'\([^)]*\)', ' ', str(label or '')).split())


class Accounts:
    """The accounts a person marked in the matter, and the words that name them."""

    def __init__(self, state, accounts):
        kinds = {str(a['account_id']): a['kind'] for a in state.get('accounts') or [] if a.get('kind')}
        self.kind = kinds
        self.by_id = {a['id']: a for a in accounts}
        self.tail = {a['id']: _digits(a.get('label'))[-4:] for a in accounts}
        self.holders = {a['id']: [h for h in a.get('holders') or []] for a in accounts}
        self.role_words = {}
        self.people = {}
        for role in state.get('roles') or []:
            name = ((role.get('party') or {}).get('name') or '').strip()
            if name:
                self.people[name] = role.get('role')
            for word in _tokens(role.get('label')):
                if len(word) > 4 and word not in _POOLED_WORDS:
                    self.role_words.setdefault(word, set()).add(name)

    def of_kind(self, *kinds):
        return {a for a, k in self.kind.items() if k in kinds and a in self.by_id}

    def label(self, ids):
        return ' and '.join(sorted({bare(self.by_id[i].get('label')) or 'an account' for i in ids}))

    def is_business(self, account):
        holders = self.holders.get(account) or []
        return bool(holders) and not any(is_person(plain(h).split()) for h in holders)

    def _words(self, account):
        a = self.by_id[account]
        return set(_tokens(a.get('account_type'))) | set(_tokens(' '.join(self.holders.get(account) or [])))

    def _named(self, flat):
        """{account: (strength, words used)} for accounts whose holder the words name: a full name or an initial and
        surname first, then a surname alone, then a business's first word."""
        out = {}
        padded = f' {flat} '
        for account in self.kind:
            if account not in self.by_id:
                continue
            for holder in self.holders.get(account) or []:
                words = [w for w in plain(holder).split() if w not in _TITLE_WORDS]
                hit = find_form(name_forms(holder)[1], flat)
                if hit:
                    found = (3, set(hit[0].split()) | set(words))
                elif is_person(words) and len(words[-1]) >= 3 and f' {words[-1]} ' in padded:
                    found = (2, {words[-1]})
                elif is_person(words) and len(words[0]) >= 3 and f' {words[0]} ' in padded:
                    found = (2, {words[0]})
                elif words and not is_person(words) and len(words[0]) >= 3 and words[0] not in _BUSINESS_WORDS and f' {words[0]} ' in padded:
                    found = (1, {words[0]})
                else:
                    continue
                if account not in out or found[0] > out[account][0]:
                    out[account] = found
        return out

    def resolve(self, phrase):
        """(account ids, the words of the phrase that named them). An empty set when the words name no account."""
        words = _tokens(phrase)
        flat = ' '.join(words)
        marked = {a for a in self.kind if a in self.by_id}
        used = set()
        tails = {a for a in marked if self.tail.get(a) and self.tail[a] in {w[-4:] for w in words if w[-4:].isdigit()}}
        if tails:
            return tails, set(words)
        joint = self.of_kind('joint') if 'JOINT' in words else set()
        if joint:
            return joint, {'JOINT', 'ACCOUNT'}
        types = [t for t in _TYPE_WORDS if f' {t} ' in f' {flat} ']
        named = self._named(flat)
        if named:
            top = max(s for s, _ in named.values())
            hits = {a for a, (s, _) in named.items() if s == top}
            for a in hits:
                used |= named[a][1]
            # A person named as the receiver means their own account, not one held with someone else.
            alone = {a for a in hits if self.kind[a] != 'joint'}
            hits = alone or hits
            if 'TRUST' in words or 'IOLTA' in words:
                pooled = {a for a in hits if self.kind[a] == 'pooled'}
                hits, used = (pooled, used | {'TRUST', 'IOLTA'}) if pooled else (hits, used)
        elif set(words) & _POOLED_WORDS and self.of_kind('pooled') and 'OPERATING' not in words:
            hits = self.of_kind('pooled')
            used |= set(words) & _POOLED_WORDS
        elif set(words) & (set(self.role_words) | _TRUSTED_WORDS):
            used |= set(words) & (set(self.role_words) | _TRUSTED_WORDS)
            names = set().union(*(self.role_words.get(w, set()) for w in words))
            hits = {a for a in marked for h in self.holders.get(a) or [] for n in names
                    if plain(h) == plain(n) and self.kind[a] != 'joint'} or self.of_kind('trusted_own')
        elif set(words) & _BUSINESS_WORDS or 'OPERATING' in words:
            used |= set(words) & (_BUSINESS_WORDS | {'OPERATING'})
            # "The firm" beside a client trust account is the account the trusted person controls; elsewhere a
            # business is whose money it was.
            control = {a for a in self.of_kind('trusted_control') if self.is_business(a)}
            own = {a for a in self.of_kind('owner') if self.is_business(a)}
            hits = (control or own) if self.of_kind('pooled') else (own or control)
        elif set(words) & _OWNER_WORDS:
            used |= set(words) & _OWNER_WORDS
            hits = self.of_kind('owner', 'pooled')
        elif types:
            hits = self.of_kind('owner', 'pooled')
        else:
            return set(), set()
        for t in types:
            fits = {a for a in hits if t in ' '.join(sorted(self._words(a)))}
            used |= set(t.split())
            if fits:
                hits = fits
        return hits, used | {'ACCOUNT', 'ACCOUNTS'}


# ---------------------------------------------------------------------------
# The rest of the words
# ---------------------------------------------------------------------------

_STOP = set('''A AN THE OF AND OR TO FROM FOR IN INTO OUT AT BY ON WITH THAT WHICH WERE WAS IS ARE BE BEEN NOT HER HIS THEIR ITS
    PAID PAY PAYS PAYMENT PAYMENTS TRANSFER TRANSFERS TRANSFERRED MOVED MOVE MOVES SENT SEND MADE MAKE BOUGHT BUY PURCHASE
    PURCHASED PURCHASES BILL BILLS EXPENSE EXPENSES SPENT SPENDING USED USING TAKEN TOOK WRITTEN CHARGES CHARGE COSTS COST
    MONEY FUNDS FUND AMOUNT AMOUNTS TOTAL VARIOUS ALL SEVERAL MULTIPLE ACCOUNT ACCOUNTS WITHDRAWN MR MRS MS DR MISS OWN
    DUE SHARE WITHOUT AUTHORITY AUTHORIZATION UNAUTHORIZED UNAUTHORISED IMPROPER ALLEGED LOSS CHECK CHECKS CHEQUE CHEQUES NO NUMBER
    BETWEEN DURING SINCE THROUGH THRU UNTIL AFTER BEFORE MONTHLY WEEKLY YEARLY ANNUAL LLC INC PLLC LTD CO CORP'''.split())
# The words a schedule uses beside the words a statement prints for the same thing.
_SAME = {
    'CAR': ('CAR', 'AUTO', 'VEHICLE', 'MOTOR'), 'VEHICLE': ('VEHICLE', 'AUTO', 'MOTOR', 'CAR'), 'AUTO': ('AUTO', 'CAR', 'VEHICLE', 'MOTOR'),
    'TRUCK': ('TRUCK', 'AUTO', 'MOTOR', 'VEHICLE'), 'CARD': ('VISA', 'MASTERCARD', 'AMEX', 'DISCOVER', 'CREDIT CARD', 'CARD'),
    'ATM': ('ATM',), 'CASH': ('ATM', 'CASH', 'WITHDRAW'), 'WITHDRAWAL': ('WITHDRAW', 'ATM'),
    'ELECTRIC': ('ELECTRIC', 'POWER', 'ENERGY'), 'ELECTRICITY': ('ELECTRIC', 'POWER', 'ENERGY'),
    'PHONE': ('PHONE', 'TELECOM', 'WIRELESS', 'MOBILE'), 'TELEPHONE': ('PHONE', 'TELECOM', 'WIRELESS', 'MOBILE'),
    'WAGES': ('PAYROLL', 'WAGE', 'SALARY'), 'SALARY': ('PAYROLL', 'SALARY'), 'PAYROLL': ('PAYROLL', 'SALARY'),
    'REFUND': ('REFUND', 'RETURN'), 'REPAYMENT': ('REPAY',),
}


def content(words, used=()):
    return [w for w in words if w not in _STOP and w not in used and (len(w) >= 3 or w.isdigit()) and w not in ('ACCOUNT', 'ACCOUNTS')]


def printed(word, flat):
    """Whether a statement line (already plain) prints this word, its plural, or the statement's own word for it."""
    one = word[:-1] if len(word) > 3 and word.endswith('S') and not word.endswith('SS') else word
    options = _SAME.get(word) or _SAME.get(one) or (one,)
    return any(f' {o}' in f' {flat}' for o in options)


_CHECKS = re.compile(r'\b(?:checks?|cheques?|chks?)\s*(?:nos?\.?|numbers?|#)?\s*((?:#?\d{3,7}\b(?:\s*(?:,|;|&|\band\b|\bto\b|\bthrough\b|-))*\s*)+)', re.I)
_AMOUNTS = re.compile(r'(?:[$\u00a3\u20ac]\s*|\bUSD\s*)\d[\d,]*(?:\.\d+)?|\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b|\b\d+\.\d\d\b', re.I)
_CHECK_LINE = re.compile(r'\b(?:CHECK|CHEQUE|CHK)\s*(?:NO\.?|#)?\s*0*(\d{3,7})\b')


def check_numbers(text):
    """(numbers, text without them). "2228 to 2230" and "2228-2230" are every number between."""
    out = []
    for m in _CHECKS.finditer(text or ''):
        parts = re.findall(r'\d{3,7}|to|through|-', m.group(1))
        for i, part in enumerate(parts):
            if part.isdigit():
                if i >= 2 and not parts[i - 1].isdigit() and parts[i - 2].isdigit() and 0 < int(part) - int(parts[i - 2]) <= 200:
                    out += [str(n) for n in range(int(parts[i - 2]) + 1, int(part) + 1)]
                else:
                    out.append(str(int(part)))
    return list(dict.fromkeys(out)), _CHECKS.sub(' ', text or '')


def number_on_check(description):
    found = _CHECK_LINE.search(plain(description))
    return str(int(found.group(1))) if found else None


_FROM_TO = re.compile(r'^(?P<head>.*?)\b(?:from|out of)\s+(?P<src>.+?)\s+(?:to|into)\s+(?P<dst>.+)$', re.I)
_TO_FROM = re.compile(r'^(?P<head>.*?)\b(?:to|into)\s+(?P<dst>.+?)\s+(?:from|out of)\s+(?P<src>.+)$', re.I)
_TO = re.compile(r'^(?P<head>.*?)\b(?:to|into)\s+(?P<dst>.+)$', re.I)
_FROM = re.compile(r'^(?P<head>.*?)\b(?:from|out of)\s+(?P<src>.+)$', re.I)


def read_line(line, accounts, years=()):
    """What one stated line says, as a plan to find its payments: dates, check numbers, source and destination
    accounts, and the words the payments must print."""
    text = ' '.join(str(line.get('text') or '').split())
    start, end, rest, date_words = read_dates(text, years)
    due = end or start
    if line.get('date_from') or line.get('date_to'):
        start = _dt.date.fromisoformat(line['date_from'][:10]) if line.get('date_from') else None
        end = _dt.date.fromisoformat(line['date_to'][:10]) if line.get('date_to') else None
        due, date_words = end or start, None
    numbers, rest = check_numbers(_AMOUNTS.sub(' ', rest))
    rest = ' '.join(re.sub(r'[,;:()–—]+|\s-\s|-\s*$', ' , ', rest).split()).strip(' ,-')
    match = _FROM_TO.match(rest) or _TO_FROM.match(rest) or _TO.match(rest) or _FROM.match(rest)
    parts = match.groupdict() if match else dict(head=rest)
    head, src, dst = (parts.get(k) or '' for k in ('head', 'src', 'dst'))
    transfers = bool(re.search(r'\b(?:transfer|wire)', rest, re.I)) and not re.search(r'\bche(?:ck|que)s?\b', rest, re.I)
    from_ids, from_used = accounts.resolve(src) if src else (set(), set())
    to_ids, to_used = accounts.resolve(dst) if dst else (set(), set())
    if to_ids - from_ids:
        to_ids = to_ids - from_ids      # one name can hold both accounts
    must = content(_tokens(dst), to_used) if dst and not to_ids else []
    if src and not from_ids:
        must += content(_tokens(src), from_used)
    head_ids, head_used = accounts.resolve(head)
    if not src and not numbers and head_ids and set(_tokens(head)) & {'SAVINGS', 'CHECKING', 'OPERATING', 'JOINT'}:
        from_ids = head_ids             # "Savings moved to the joint account"
    head_used = head_used - {'PAYROLL'}  # "Payroll paid to ..." says what was paid, not which account
    if not src and not from_ids and to_ids and head_ids and not head_ids & to_ids:
        from_ids = head_ids             # "Amounts Marlow Ltd sent on to Ana Reyes", "Trust transfers to operating"
    if not src and not dst and not numbers and head_ids <= accounts.of_kind('trusted_own', 'trusted_control') and \
            not content(_tokens(head), head_used):
        to_ids = head_ids               # "Marlow Ltd payments"
    clauses = []
    for piece in re.split(r'\s+and\s+|\s*,\s*|\s*&\s*', head):
        words = content(_tokens(piece), head_used)
        if words:
            clauses.append(words)
    whole = content(_tokens(head), head_used)
    return dict(text=text, transfers=transfers, start=start, end=end, due=due, date_words=date_words, checks=numbers, from_ids=from_ids,
                to_ids=to_ids, must=must, clauses=clauses, head=whole,
                read=bool(numbers or from_ids or to_ids or must or whole))


def looked_for(plan, accounts):
    """The plan in words, always shown beside the verdict, so a wrong match is seen at once."""
    out = []
    if plan['checks']:
        out.append('check' + ('s ' if len(plan['checks']) > 1 else ' ') + ', '.join(plan['checks']))
    if plan['from_ids']:
        out.append('payments out of ' + accounts.label(plan['from_ids']))
    if plan['to_ids']:
        out.append('money going to ' + accounts.label(plan['to_ids']))
    words = [w.title() if w != 'ATM' else w for w in dict.fromkeys(plan['must'] + [w for c in plan['clauses'] for w in c])]
    if words:
        out.append(f"the word{'s' if len(words) > 1 else ''} {', '.join(words)}, or the statement's own words for "
                   f"{'them' if len(words) > 1 else 'it'}")
    if plan['start'] or plan['end']:
        out.append(f"dated {day(plan['start']) if plan['start'] else 'the first statement'} to {day(plan['end']) if plan['end'] else 'the last statement'}")
    return '; '.join(out)


def day(value):
    return f'{value.day} {value.strftime("%b %Y")}' if value else ''


# ---------------------------------------------------------------------------
# The payments
# ---------------------------------------------------------------------------

def _on(row):
    value = row.get('chronology_date')
    return _dt.date.fromisoformat(value[:10]) if value else None


def in_dates(row, plan):
    when = _on(row)
    if when is None:
        return not (plan['start'] or plan['end'])
    return (plan['start'] is None or when >= plan['start']) and (plan['end'] is None or when <= plan['end'])


def find(plan, rows, accounts, partner, source=None):
    """(sets of payments out that fit the plan, words no payment prints). The sets are ways to read the same words,
    the narrowest first: payments that print every word, then payments that print any one phrase ("card and club
    dues"). ``partner``: {payment id: the credit it arrived as, in another account of the case}. A payment fits a
    destination when it arrived there, or prints the destination's holder or number and arrived nowhere else in the
    case. A describing word no statement prints ("Ghost payroll") is set aside and named, never a reason to say a
payment is missing. ``source``: the accounts to look in instead of the owner's."""
    looked_in, source = source, source or plan['from_ids'] or accounts.of_kind(*OWNER_SIDE)
    if plan['to_ids'] and (looked_in or not plan['from_ids']):
        source = source - plan['to_ids']
    forms = [name_forms(h)[1] for a in plan['to_ids'] for h in accounts.holders.get(a) or []]
    tails = {accounts.tail[a] for a in plan['to_ids'] if len(accounts.tail.get(a) or '') == 4}
    fits, flat_of = [], {}
    for row in rows:
        if row.get('direction') != 'debit' or row['account_id'] not in source or not in_dates(row, plan):
            continue
        flat = plain(row['description'])
        if plan['checks'] and number_on_check(row['description']) not in plan['checks']:
            continue
        if plan['to_ids']:
            credit = partner.get(row['key'])
            if credit is not None:
                if credit['account_id'] not in plan['to_ids']:
                    continue
            elif not (any(find_form(f, flat) for f in forms) or any(t in {w[-4:] for w in flat.split()} for t in tails)):
                continue
        if plan['must'] and not all(printed(w, flat) for w in plan['must']):
            continue
        flat_of[row['key']] = flat
        fits.append(row)
    if plan['transfers']:
        # "Transfers" does not mean checks, unless checks are all there is.
        fits = [r for r in fits if not number_on_check(r['description'])] or fits
    if plan['checks'] or not plan['clauses']:
        return [fits], []
    known = [w for w in dict.fromkeys(plan['head']) if any(printed(w, flat_of[r['key']]) for r in fits)]
    unknown = [w for w in dict.fromkeys(plan['head']) if w not in known]
    if not known:
        # With a payee or an account named, the other words describe ("Consulting fees"); on their own they are all
        # there is to go on, and no payment prints them.
        return [fits if plan['must'] or plan['to_ids'] or plan['from_ids'] else []], unknown
    every = [r for r in fits if all(printed(w, flat_of[r['key']]) for w in known)]
    sets = [every]
    if len(plan['clauses']) > 1:
        picked = []
        for words in ([w for w in c if w in known] for c in plan['clauses']):
            if words:
                picked += [r['key'] for r in fits if all(printed(w, flat_of[r['key']]) for w in words)]
                sets.append([r for r in fits if all(printed(w, flat_of[r['key']]) for w in words)])
        sets.insert(1, [r for r in fits if r['key'] in set(picked)])
    if plan['must'] or plan['to_ids']:
        sets.append(fits)
    out = []
    for rows_ in sets:
        if rows_ and rows_ not in out:
            out.append(rows_)
    return out or [[]], unknown


def choose(sets, target, group_of):
    """(payments, how, the set they came from, words): the payments the stated amount confirms, to the cent. In
    order, over every reading of the words: all the payments that fit ('all'); the one payment of that amount ('one');
    one whole group of them, or exactly one set of groups ('groups': the same client, the same reason). Otherwise the
    narrowest reading, not confirmed (None)."""
    amount = lambda rs: sum(int(r['amount_minor']) for r in rs)
    for rows in sets:
        if rows and amount(rows) == target:
            return rows, 'all', rows, None
    words = None
    for rows in sets:
        equal = [r for r in rows if int(r['amount_minor']) == target]
        if len(equal) == 1:
            return equal, 'one', rows, None
        if equal:
            words = words or f'{len(equal)} payments of this amount fit, and the line does not say which.'
    for rows in sets:
        groups = {}
        for r in rows:
            groups.setdefault(group_of(r), []).append(r)
        if words or len(groups) < 2 or amount(rows) < target:
            continue
        sums = {k: amount(v) for k, v in groups.items()}
        single = [k for k in sums if sums[k] == target]
        if len(single) == 1:
            return groups[single[0]], 'groups', rows, None
        if len(groups) > MAX_GROUPS:
            continue
        # {sum: [how many sets of groups add to it (2 means more than one), the first such set]}
        reach = {0: [1, ()]}
        for key in sorted(sums, key=str):
            for total, (count, pick) in list(reach.items()):
                at = total + sums[key]
                if at > target:
                    continue
                if at in reach:
                    reach[at][0] = 2
                else:
                    reach[at] = [count, pick + (key,)]
        count, pick = reach.get(target) or (0, ())
        if count == 1:
            return [r for r in rows if group_of(r) in pick], 'groups', rows, None
        if count:
            words = 'More than one set of these payments adds to the stated amount, so none was chosen.'
    return sets[0], None, sets[0], words
