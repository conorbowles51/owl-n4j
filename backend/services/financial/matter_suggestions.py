"""Loupe's suggestions for a matter (fraud plan U1 C), read from the statements of a case. Never facts.

Five general rules, none naming a bank, a place or a person:

1. ``payee_holds_account``: a payment out of one produced account names, as its payee, the holder of another produced
   account ("ONLINE TRANSFER TO M QUILL XXXX4321" from an account held by someone else, where Mara Quill holds
   a produced account). The full name, or the initial and surname, must be printed as words; a masked number ending
   as the holder's account does is added as a reason. Two printed names are never one person by themselves, so the
   suggestion says which form matched and how many lines it covers; nothing is linked or merged.
2. ``shared_address`` and ``address_moved``: two holders whose statements print the same street address, and an
   account whose statements change to a new address (with the holder of another produced account who prints it).
3. ``credit_other_name``: a credit whose description names its receiver (an ACH "INDN" name and the like) as someone
   other than the account's printed holder: payroll under another name.
4. ``joint_holders``: an account printed in two or more people's names: it may hold several owners' money.
5. ``client_money_wording``: an account whose printed wording marks it as holding clients' money (IOLTA, client
   trust, escrow, "in trust for").

Payments are read as the working ledger counts them (``current_payments``): a corrected row is superseded and its
replacement is read, so only corrected values count. Statement headers are the printed lines the
saved reading keeps with their page (statement_import_original.sources). A suggestion keeps its lines and pages so a
person can open them, and enters a matter only when a person confirms it (services.financial.matters).

Suggestions are rebuilt when the case's ledger changed since the last build (the screen asks), or on demand. A
rebuild never changes a suggestion a person confirmed or rejected; an open suggestion it no longer finds is marked
'gone', never deleted.
"""
from __future__ import annotations

import contextlib
import contextvars
import datetime as _dt
import hashlib
import json
import re
import uuid
from collections import defaultdict

from sqlalchemy import func, select

from postgres.models.financial_matters import FinancialMatterBuild, FinancialMatterSuggestion

MAX_LINES = 500
RULES = {
    'payee_holds_account': 'A payee who holds another account in the case',
    'shared_address': 'Two holders print the same address',
    'address_moved': "Statements go to a new address",
    'credit_other_name': 'Credits name someone other than the holder',
    'joint_holders': 'An account in more than one name',
    'client_money_wording': "An account worded as holding clients' money",
}
LIMITATION = ("Loupe's suggestion, read from the statements. It is not counted anywhere until you confirm it, and it "
              "does not say anyone did anything wrong.")

_LEGAL = frozenset('LLC INC PLLC LTD LLP LP CORP CORPORATION CO COMPANY PC PLC LIMITED INCORPORATED'.split())
_NOT_PERSON = frozenset("""LAW BANK TRUST ACCOUNT ESCROW IOLTA CLIENT CLIENTS ESTATE FUND CHURCH CLUB UNION SOCIETY
    ASSOCIATION FOUNDATION SERVICES SERVICE SUPPLY GROUP HOLDINGS PARTNERS PROPERTIES CONSULTING DENTAL MEDICAL CENTER
    CENTRE SCHOOL COUNTY CITY STATE DEPARTMENT OFFICE AGENCY INSURANCE MORTGAGE CREDIT SAVINGS FEDERAL NATIONAL
    BUSINESS CHECKING OPERATING PAYROLL THE OF""".split())
_TITLES = frozenset('MR MRS MS MISS DR SIR MADAM'.split())
_STREET_TYPES = {
    'STREET': 'ST', 'ST': 'ST', 'ROAD': 'RD', 'RD': 'RD', 'LANE': 'LN', 'LN': 'LN', 'ROW': 'ROW', 'COURT': 'CT', 'CT': 'CT',
    'AVENUE': 'AVE', 'AVE': 'AVE', 'AV': 'AVE', 'DRIVE': 'DR', 'DR': 'DR', 'WAY': 'WAY', 'BOULEVARD': 'BLVD', 'BLVD': 'BLVD',
    'PLACE': 'PL', 'PL': 'PL', 'TERRACE': 'TER', 'TER': 'TER', 'CIRCLE': 'CIR', 'CIR': 'CIR', 'PARKWAY': 'PKWY',
    'PKWY': 'PKWY', 'HIGHWAY': 'HWY', 'HWY': 'HWY', 'SQUARE': 'SQ', 'SQ': 'SQ', 'TRAIL': 'TRL', 'TRL': 'TRL',
    'HOLLOW': 'HOLW', 'CLOSE': 'CLOSE', 'CRESCENT': 'CRES', 'ALLEY': 'ALY', 'PIKE': 'PIKE', 'LOOP': 'LOOP', 'RUN': 'RUN',
}
_ADDRESS = re.compile(r'\b(\d{1,6}[A-Z]?)\s+((?:[A-Z][A-Z.\'-]*\s+){0,4}?)(' + '|'.join(sorted(_STREET_TYPES, key=len, reverse=True))
                      + r')\b\.?')
_PO_BOX = re.compile(r'\bP\.?\s*O\.?\s*BOX\s+(\d+)\b')
_CARE_OF = re.compile(r'\b(?:C/O|C\.O\.|CARE OF)\s+([A-Z][A-Z .\'-]{1,60}?)\s*,')
_RECEIVER = re.compile(r'\b(?:INDN|IND NAME|INDIVIDUAL NAME|IND ID NAME|RECEIVER|RECV NAME|FOR CREDIT OF|FCO)\s*:?\s+'
                       r'([A-Z][A-Z\'-]*(?:\s+[A-Z][A-Z\'-]*){0,3}?)(?=\s+(?:CO ID|ID|REF|TRN|TRACE|SEC|PPD|CCD|WEB|DES)\b|\s+\d|\s*$)')
_CLIENT_MONEY = re.compile(r'\b(IOLTA|IOLA|CLIENT TRUST|CLIENTS? ACCOUNT|CLIENT FUNDS?|TRUST ACCOUNT|TRUST ACCT|ESCROW|'
                           r'IN TRUST FOR|ATTORNEY TRUST|LAWYER TRUST)\b')
_MASKED = re.compile(r'(?:X{2,}|\*{2,}|ENDING(?: IN)?|ACCT\s*#?|ACCOUNT\s*#?)\s*(\d{4})\b')


class SuggestionError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Names and addresses
# ---------------------------------------------------------------------------

def plain(text):
    """Upper case, parentheses and punctuation removed, spaces collapsed ("Mara Quill (example)" -> "MARA QUILL")."""
    text = re.sub(r'\([^)]*\)', ' ', str(text or '')).upper()
    return ' '.join(re.sub(r'[^A-Z0-9&/]', ' ', text).split())


def is_person(words):
    return 2 <= len(words) <= 4 and all(w.isalpha() for w in words) and not (set(words) & (_LEGAL | _NOT_PERSON))


def split_holders(printed):
    """The people or businesses a printed holder line names: "A and B", "A & B", "A or B", "A; B", one per line.
    A line is split only where every part reads as a person's name, so "Power and Light Co" stays whole."""
    text = re.sub(r'^\s*ACCOUNT HOLDERS?\s*:?\s*', '', str(printed or ''), flags=re.I)
    parts = [p for p in re.split(r'\s*(?:\n|;|\s&\s|\s+and\s+|\s+or\s+)\s*', text, flags=re.I) if p and p.strip()]
    if len(parts) > 1 and all(is_person([w for w in plain(p).split() if w not in _TITLES]) for p in parts):
        return [' '.join(p.split()) for p in parts]
    return [' '.join(text.split())] if text.strip() else []


def name_forms(printed):
    """(key, forms): words that must appear in a description for it to name this holder, strongest first, each with
    how it matched. A person: "MARA QUILL" (full name) and "M QUILL" (initial and surname). A business: its
    name before the legal form ("FERNHILL ADVISORY LLC" -> "FERNHILL ADVISORY")."""
    words = [w for w in plain(printed).split() if w not in _TITLES]
    if not words:
        return None, []
    if is_person(words):
        first, last = words[0], words[-1]
        return ' '.join(words), [(' '.join(words), 'full name'), (f'{first} {last}', 'full name'),
                                 (f'{first[0]} {last}', 'initial and surname')]
    cut = next((i for i, w in enumerate(words) if w in _LEGAL), len(words))
    core = words[:cut] or words
    name = ' '.join(core)
    if len(name.replace(' ', '')) < 5:
        return name, []
    return name, [(name, 'business name')]


def holder_key(printed):
    return name_forms(printed)[0] or plain(printed)


def find_form(forms, text):
    """The first form printed as whole words in ``text`` (already plain), or None."""
    padded = f' {text} '
    for form, how in forms:
        if f' {form} ' in padded:
            return form, how
    return None


def street_address(line):
    """(key, as printed) of the first street address on a printed line, or None. The key is the number and the
    street with its type abbreviated, so "14 Fern Court, Suite B" and "14 Fern Court" are one street."""
    text = ' '.join(str(line or '').upper().replace(',', ' , ').split())
    found = _ADDRESS.search(text)
    if found and found.group(2).strip():
        street = ' '.join(found.group(2).replace('.', '').split())
        return f'{found.group(1)} {street} {_STREET_TYPES[found.group(3)]}', ' '.join(str(line).split())
    box = _PO_BOX.search(text)
    if box:
        return f'PO BOX {box.group(1)}', ' '.join(str(line).split())
    return None


def care_of(line):
    found = _CARE_OF.search(' '.join(str(line or '').upper().split()) + ',')
    return found.group(1).strip() if found else None


# A check reaches an account as a deposit ("MOBILE DEPOSIT", "DEPOSIT", "REMOTE DEP CHECK 1234"), never as a payment
# by another means: a Zelle from a third person for the same amount two days earlier is someone else's money. Both
# pairing paths (money_reaching.pair_payments, leads.pairs_to_trusted) read this.
_DEPOSIT_WORDS = re.compile(r'\b(?:DEPOSITS?|DEP|CHECK|CHEQUE|CHK)\b')
_OTHER_MEANS = re.compile(r'\b(?:ZELLE|VENMO|PAYPAL|CASH ?APP|ACH|WIRE|WIRES|TRANSFER|XFER|TRF|PAYROLL|SALARY|'
                          r'REFUND|INTEREST|DIVIDEND|DIRECT DEP)\b')


def reads_as_check_deposit(description):
    """True when a credit line reads as a deposited check: a deposit or check word and no other means of payment."""
    text = plain(description)
    return bool(_DEPOSIT_WORDS.search(text)) and not _OTHER_MEANS.search(text)


def names_other_means(description):
    """True when a line names a means of payment other than a paper check: "TRANSFER TO CHK 4400" is a transfer to a
    checking account, not check 4400."""
    return bool(_OTHER_MEANS.search(plain(description)))


def receiver_name(description):
    found = _RECEIVER.search(plain(description))
    return found.group(1).strip() if found else None


# ---------------------------------------------------------------------------
# What the rules read
# ---------------------------------------------------------------------------

def _digits(text):
    return re.sub(r'\D', '', str(text or ''))


def account_label(account):
    tail = _digits(account.get('identifier_as_printed'))[-4:]
    return ' '.join(x for x in (account.get('institution') or 'Account', tail) if x)


def statement_headers(session, case_id):
    """One entry per current saved statement: account, period, file, and its first printed table's lines (the header
    of the first page) with their page. Only these parts of each saved reading are read: reading whole readings took
    56 s on a case of 1,366 statements (measured 13 Dec 2026)."""
    from postgres.models.financial import FinancialSourceDocument as D
    meta, original = D.metadata_, D.metadata_['statement_import_original']
    query = (select(D.id, D.evidence_file_id, meta['statement_account_id'], meta['financial_import_removal'],
                    original['metadata'], original['sources'][0])
             .where(D.case_id == case_id, D.status == 'admitted', D.superseded_by_id.is_(None)).order_by(D.id))
    out = []
    for doc_id, file_id, account_id, removal, info, source in session.execute(query):
        if removal:
            continue
        info = info if isinstance(info, dict) else {}
        lines = []
        if isinstance(source, dict) and isinstance(source.get('page_number'), int):
            for row in sorted(source.get('rows') or [], key=lambda r: r.get('row_index', 0))[:16]:
                text = ' '.join(str(c.get('expected_text') or '') for c in row.get('cells') or []).strip()
                if text:
                    lines.append(dict(text=text, page=source['page_number']))
        out.append(dict(source_document_id=str(doc_id), evidence_file_id=str(file_id) if file_id else None,
                        account_id=account_id if isinstance(account_id, str) else None, holder=info.get('holder'),
                        period_start=info.get('period_start'), period_end=info.get('period_end'), lines=lines))
    return out


_READ_ONCE = contextvars.ContextVar('current_payments_read_once', default=None)


@contextlib.contextmanager
def payments_read_once():
    """Inside this block, current_payments reads each case once per session and hands every later caller a copy of
    each row. The Review step runs several checks that each read the whole case; on the largest case each read took
    18.6 s at load (measured 14 Dec 2026). Nothing is kept after the block ends."""
    token = _READ_ONCE.set({})
    try:
        yield
    finally:
        _READ_ONCE.reset(token)


def current_payments(session, case_id):
    """The case's current payments, as the working ledger counts them: the row admitted (a corrected row is
    superseded and its replacement is read instead; a set-aside row is out) and its saved statement admitted. One
    query, so a case of 28,000 payments is read in seconds; the full ledger capture took 161 s on it at load
    (measured 13 Dec 2026), too slow for a screen."""
    memo = _READ_ONCE.get()
    if memo is not None:
        key = (id(session), str(case_id))
        if key not in memo:
            memo[key] = _read_current_payments(session, case_id)
        return [dict(r, locator=dict(r['locator']) if r['locator'] else r['locator']) for r in memo[key]]
    return _read_current_payments(session, case_id)


def _read_current_payments(session, case_id):
    from postgres.models.financial import FinancialAccount as A, FinancialSourceDocument as D, FinancialTransaction as T
    from services.financial.transaction_query import LOCATOR_PROVENANCE_KEY
    query = (select(T.id, T.account_id, T.description, T.amount_minor, T.currency, T.direction, T.transaction_date,
                    T.posted_date, T.value_date, T.effective_date, T.ordering_date, T.source_document_id, T.proof_class,
                    T.provenance[LOCATOR_PROVENANCE_KEY].label('locator'), A.holder_name, A.institution_name, A.identifier_as_printed)
             .join(D, D.id == T.source_document_id).join(A, A.id == T.account_id)
             .where(T.case_id == case_id, D.case_id == case_id, A.case_id == case_id, T.ledger_status == 'admitted',
                    D.status == 'admitted', T.superseded_by_id.is_(None))
             .order_by(T.ordering_date, T.id))
    rows = []
    for r in session.execute(query):
        day = next((d for d in (r.value_date, r.transaction_date, r.posted_date, r.effective_date, r.ordering_date) if d), None)
        locator = r.locator
        rows.append(dict(key=str(r.id), account_id=str(r.account_id), description=r.description or '',
                         amount_minor=int(r.amount_minor or 0), currency=r.currency or '',
                         direction=getattr(r.direction, 'value', r.direction), chronology_date=day.isoformat() if day else None,
                         source_document_id=str(r.source_document_id), proof_class=getattr(r.proof_class, 'value', r.proof_class),
                         locator=locator if isinstance(locator, dict) else None,
                         account_label=' '.join(x for x in (r.institution_name, _digits(r.identifier_as_printed)[-4:]) if x)))
    return rows


def gather(session, case_id):
    """(accounts, statements, rows, note)."""
    from services.financial.account_parties import _account_party_state
    accounts = _account_party_state(session, case_id=case_id)['accounts']
    statements = statement_headers(session, case_id)
    without = sum(1 for s in statements if not s['lines'])
    note = (f'{without} of {len(statements)} saved statements keep no printed header lines, so their addresses and wording '
            'were not read.') if without else None
    return accounts, statements, current_payments(session, case_id), note


# ---------------------------------------------------------------------------
# Rules (pure: accounts, statements, rows -> suggestions)
# ---------------------------------------------------------------------------

def _money(minor, currency):
    from services.financial.judgements import money
    return money(minor, currency)


def _line(row):
    locator = row.get('locator') or {}
    return dict(id=str(row.get('key') or row.get('id')), date=row.get('chronology_date') or row.get('ordering_date'),
                amount_minor=int(row.get('amount_minor') or 0), currency=row.get('currency') or '',
                direction=row.get('direction'), description=row.get('description') or '',
                account_id=row.get('account_id'), account_label=row.get('account_label'),
                source_document_id=row.get('source_document_id'),
                page=locator.get('page') if isinstance(locator, dict) else None, proof_class=row.get('proof_class'))


def _totals(lines):
    totals = defaultdict(int)
    for line in lines:
        totals[line['currency']] += line['amount_minor']
    return dict(totals)


def _total_text(totals):
    return ' and '.join(_money(v, k) for k, v in sorted(totals.items()))


def _key(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:64]


def _lines_evidence(lines):
    lines = sorted(lines, key=lambda l: (l['date'] or '', l['id']))
    return dict(lines=lines[:MAX_LINES], line_count=len(lines), totals=_totals(lines),
                lines_shown=min(len(lines), MAX_LINES))


def _holders(accounts, statements):
    """{account id: [printed holder names]}: the account's recorded holder and each statement's printed holder."""
    out = defaultdict(list)
    for account in accounts:
        for name in split_holders(account.get('holder_as_recorded')):
            if name and name not in out[account['id']]:
                out[account['id']].append(name)
    for statement in statements:
        for name in split_holders(statement.get('holder')):
            if statement.get('account_id') and name and name not in out[statement['account_id']]:
                out[statement['account_id']].append(name)
        for line in statement['lines']:
            if re.match(r'^\s*ACCOUNT HOLDERS\s*:', line['text'], re.I):
                for name in split_holders(line['text']):
                    if statement.get('account_id') and name not in out[statement['account_id']]:
                        out[statement['account_id']].append(name)
    return out


def rule_payee_holds_account(accounts, statements, rows, holders):
    index = {a['id']: a for a in accounts}
    people = []  # (key, printed, forms, account)
    for account_id, names in holders.items():
        for name in names:
            key, forms = name_forms(name)
            if forms and account_id in index:
                people.append((key, name, forms, index[account_id]))
    by_last = defaultdict(list)
    for person in people:
        by_last[person[2][0][0].split()[-1]].append(person)
    found = defaultdict(lambda: dict(lines=[], hows=set(), tails=set()))
    for row in rows:
        if row.get('direction') != 'debit':
            continue
        paying = row.get('account_id')
        own = {holder_key(n) for n in holders.get(paying, [])}
        text = plain(row.get('description'))
        for key, printed, forms, account in (p for word in set(text.split()) for p in by_last.get(word, ())):
            if account['id'] == paying or key in own:
                continue
            hit = find_form(forms, text)
            if not hit:
                continue
            group = found[(key, paying)]
            group['printed'], group['account'] = printed, account
            group['accounts'] = group.get('accounts', {}) | {account['id']: account}
            group['lines'].append(_line(row))
            group['hows'].add(hit[1])
            masked = _MASKED.search(text)
            for acc in group['accounts'].values():
                if masked and _digits(acc.get('identifier_as_printed'))[-4:] == masked.group(1):
                    group['tails'].add((masked.group(1), account_label(acc)))
    out = []
    for (key, paying), group in found.items():
        payer = index.get(paying, {})
        payer_name = ', '.join(holders.get(paying, [])) or payer.get('holder_as_recorded') or 'another holder'
        held = '; '.join(sorted(account_label(a) for a in group['accounts'].values()))
        evidence = _lines_evidence(group['lines'])
        how = 'the full name' if 'full name' in group['hows'] or 'business name' in group['hows'] else 'the initial and surname only'
        reasons = [f"{evidence['line_count']} payments out of {account_label(payer)} name {group['printed']} as payee, by {how}."]
        reasons += [f'The masked number on these lines ends {tail}, as {label} does.' for tail, label in sorted(group['tails'])]
        if how == 'the initial and surname only':
            reasons.append('An initial and a surname can belong to more than one person; check the lines before you confirm.')
        person = is_person([w for w in plain(group['printed']).split() if w not in _TITLES])
        party_id = next((p['id'] for a in group['accounts'].values() for p in a.get('effective_holder_parties') or []), None)
        out.append(dict(
            rule_id='payee_holds_account', key=_key('payee', key, paying),
            summary=f"{group['printed']}, who holds {held}, is paid from {payer_name}'s account {account_label(payer)}: "
                    f"{evidence['line_count']} payments, {_total_text(evidence['totals'])}.",
            evidence=dict(reasons=reasons, **evidence, accounts=[dict(id=a['id'], label=account_label(a)) for a in group['accounts'].values()]
                          + [dict(id=paying, label=account_label(payer))],
                          proposal=dict(kind='role', role='trusted' if person else 'beneficiary', party_name=group['printed'],
                                        party_id=party_id, choices=['trusted', 'beneficiary']))))
    return out


def _addresses(statements):
    """Per account, its statements in period order with the street address each prints."""
    by = defaultdict(list)
    for statement in statements:
        if not statement.get('account_id'):
            continue
        address = None
        for line in statement['lines']:
            hit = street_address(line['text'])
            if hit:
                address = dict(key=hit[0], printed=hit[1], page=line['page'], care_of=care_of(line['text']))
                break
        by[statement['account_id']].append(dict(statement, address=address))
    for items in by.values():
        items.sort(key=lambda s: (s.get('period_start') or '', s['source_document_id']))
    return by


def _page(statement, account, text):
    return dict(source_document_id=statement['source_document_id'], evidence_file_id=statement.get('evidence_file_id'),
                page=(statement.get('address') or {}).get('page') or 1, text=text, account_label=account_label(account),
                period=' to '.join(x for x in (statement.get('period_start'), statement.get('period_end')) if x))


def _month(iso):
    try:
        return _dt.date.fromisoformat(iso[:10]).strftime('%B %Y')
    except (TypeError, ValueError):
        return 'a later statement'


def rule_addresses(accounts, statements, holders):
    index = {a['id']: a for a in accounts}
    by = _addresses(statements)
    out, moved_to = [], set()
    first_of = {}
    for account_id, items in by.items():
        with_address = [s for s in items if s['address']]
        if with_address:
            first_of[account_id] = with_address[0]
    # Address changes, with whoever else prints the new street.
    for account_id, items in by.items():
        account = index.get(account_id)
        if not account:
            continue
        previous = None
        for statement in items:
            address = statement['address']
            if not address:
                continue
            if previous and address['key'] != previous['address']['key']:
                others = []
                for other_id, other in first_of.items():
                    if other_id != account_id and other['address']['key'] == address['key'] and \
                            {holder_key(n) for n in holders.get(other_id, [])} != {holder_key(n) for n in holders.get(account_id, [])}:
                        others.append((other_id, other))
                names = sorted({n for other_id, _ in others for n in holders.get(other_id, [])})
                who = ', '.join(holders.get(account_id, [])) or account.get('holder_as_recorded') or 'the holder'
                reasons = [f"Statements of {account_label(account)} printed “{previous['address']['printed']}” and, "
                           f"from {_month(statement.get('period_start'))}, print “{address['printed']}”."]
                if address.get('care_of'):
                    reasons.append(f"The new address is printed in care of {address['care_of'].title()}.")
                if names:
                    reasons.append(f"{' and '.join(names)} {'prints' if len(names) == 1 else 'print'} the same street address on "
                                   f"{'their' if len(names) > 1 else 'the'} own statements.")
                pages = [_page(previous, account, previous['address']['printed']), _page(statement, account, address['printed'])]
                pages += [_page(other, index[other_id], other['address']['printed']) for other_id, other in others if other_id in index]
                for other_id, _ in others:
                    moved_to.add(frozenset((account_id, other_id)))
                summary = (f"From {_month(statement.get('period_start'))} the statements of {who}'s account {account_label(account)} "
                           f"go to a new address" + (f", the address {' and '.join(names)} {'prints' if len(names) == 1 else 'print'}" if names else '') + '.')
                out.append(dict(rule_id='address_moved', key=_key('moved', account_id, previous['address']['key'], address['key']),
                                summary=summary, evidence=dict(reasons=reasons, pages=pages, lines=[], line_count=0, totals={},
                                                               accounts=[dict(id=account_id, label=account_label(account))]
                                                               + [dict(id=o, label=account_label(index[o])) for o, _ in others if o in index],
                                                               proposal=dict(kind='connection'))))
            previous = statement
    # Two holders who print the same street (each account's first printed address).
    streets = defaultdict(list)
    for account_id, statement in first_of.items():
        streets[statement['address']['key']].append(account_id)
    for street, ids in streets.items():
        groups = defaultdict(list)
        for account_id in ids:
            groups[frozenset(holder_key(n) for n in holders.get(account_id, [])) or frozenset([account_id])].append(account_id)
        keys = sorted(groups, key=lambda g: sorted(g))
        for i, left in enumerate(keys):
            for right in keys[i + 1:]:
                if left & right:
                    continue
                a, b = groups[left][0], groups[right][0]
                if frozenset((a, b)) in moved_to or a not in index or b not in index:
                    continue
                na = ', '.join(holders.get(a, [])) or index[a].get('holder_as_recorded')
                nb = ', '.join(holders.get(b, [])) or index[b].get('holder_as_recorded')
                sa, sb = first_of[a], first_of[b]
                out.append(dict(rule_id='shared_address', key=_key('shared', street, sorted(map(sorted, (left, right)))),
                                summary=f"{na} and {nb} print the same street address on their statements.",
                                evidence=dict(reasons=[f"{na}: “{sa['address']['printed']}” ({account_label(index[a])}).",
                                                       f"{nb}: “{sb['address']['printed']}” ({account_label(index[b])}).",
                                                       'People and businesses can share an address for ordinary reasons.'],
                                              pages=[_page(sa, index[a], sa['address']['printed']), _page(sb, index[b], sb['address']['printed'])],
                                              lines=[], line_count=0, totals={},
                                              accounts=[dict(id=a, label=account_label(index[a])), dict(id=b, label=account_label(index[b]))],
                                              proposal=dict(kind='connection'))))
    return out


def rule_credit_other_name(accounts, rows, holders):
    index = {a['id']: a for a in accounts}
    other_holders = {}
    for account_id, names in holders.items():
        for name in names:
            other_holders.setdefault(account_id, []).append(name_forms(name))
    found = defaultdict(list)
    for row in rows:
        if row.get('direction') != 'credit':
            continue
        name = receiver_name(row.get('description'))
        if not name:
            continue
        own = [forms for _, forms in other_holders.get(row.get('account_id'), [])]
        if any(find_form(forms, name) for forms in own) or any(_initials_match(name, forms) for forms in own):
            continue
        found[(row.get('account_id'), name)].append(_line(row))
    out = []
    for (account_id, name), lines in found.items():
        account = index.get(account_id)
        if not account:
            continue
        evidence = _lines_evidence(lines)
        holder = ', '.join(holders.get(account_id, [])) or account.get('holder_as_recorded') or 'its holder'
        reasons = [f"{evidence['line_count']} credits into {account_label(account)} name {name} as the receiver.",
                   f"The account's printed holder is {holder}."]
        elsewhere = sorted({account_label(index[o]) for o, forms in ((o, f) for o, fs in other_holders.items() for _, f in fs)
                            if o != account_id and o in index and find_form(forms, name)})
        if elsewhere:
            reasons.append(f"{name} also matches the holder of {', '.join(elsewhere)}.")
        out.append(dict(rule_id='credit_other_name', key=_key('receiver', account_id, name),
                        summary=f"{name} is named as the receiver on {evidence['line_count']} credits into {holder}'s account "
                                f"{account_label(account)}: {_total_text(evidence['totals'])}.",
                        evidence=dict(reasons=reasons, **evidence, accounts=[dict(id=account_id, label=account_label(account))],
                                      proposal=dict(kind='connection'))))
    return out


def _initials_match(name, forms):
    """A receiver printed as initial and surname of the holder ("R LOWE" for "Ruth Lowe") is the holder's name."""
    words = name.split()
    return any(form.split()[-1] == words[-1] and form.split()[0][0] == words[0][0] for form, _ in forms) if words else False


def rule_joint(accounts, statements, holders):
    index = {a['id']: a for a in accounts}
    out = []
    for account_id, names in holders.items():
        people = []
        for name in names:
            if is_person([w for w in plain(name).split() if w not in _TITLES]) and holder_key(name) not in {holder_key(p) for p in people}:
                people.append(name)
        if len(people) < 2 or account_id not in index:
            continue
        account = index[account_id]
        reasons = [f"{account_label(account)} is printed in the names of {' and '.join(people)}."]
        for name in people:
            others = sorted(account_label(index[o]) for o, ns in holders.items() if o != account_id and o in index
                            and holder_key(name) in {holder_key(n) for n in ns})
            if others:
                reasons.append(f"{name} also holds {', '.join(others)}.")
        reasons.append("A joint account can hold money that belongs to each holder; each holder's contribution decides a share.")
        pages = [dict(source_document_id=s['source_document_id'], evidence_file_id=s.get('evidence_file_id'), page=1,
                      text=s.get('holder') or '', account_label=account_label(account),
                      period=' to '.join(x for x in (s.get('period_start'), s.get('period_end')) if x))
                 for s in statements if s.get('account_id') == account_id][:1]
        out.append(dict(rule_id='joint_holders', key=_key('joint', account_id),
                        summary=f"{account_label(account)} is held in more than one name ({' and '.join(people)}).",
                        evidence=dict(reasons=reasons, pages=pages, lines=[], line_count=0, totals={},
                                      accounts=[dict(id=account_id, label=account_label(account))],
                                      proposal=dict(kind='account_kind', account_id=account_id, account_kind='joint'))))
    return out


def rule_client_money(accounts, statements):
    out = []
    by = defaultdict(list)
    for statement in statements:
        by[statement.get('account_id')].append(statement)
    for account in accounts:
        institution = plain(account.get('institution'))
        hits = []
        for text in (account.get('holder_as_recorded'), account.get('account_type')):
            found = _CLIENT_MONEY.search(plain(text))
            if found:
                hits.append((found.group(1), text, None))
        for statement in by.get(account['id'], []):
            for line in statement['lines']:
                text = plain(line['text'])
                if institution and text == institution:
                    continue
                found = _CLIENT_MONEY.search(text)
                if found:
                    hits.append((found.group(1), line['text'], statement))
                    break
            if len(hits) >= 3:
                break
        if not hits:
            continue
        word, printed, statement = hits[0]
        pages = [dict(source_document_id=s['source_document_id'], evidence_file_id=s.get('evidence_file_id'), page=1, text=t,
                      account_label=account_label(account),
                      period=' to '.join(x for x in (s.get('period_start'), s.get('period_end')) if x))
                 for _, t, s in hits if s][:2]
        out.append(dict(rule_id='client_money_wording', key=_key('clients', account['id']),
                        summary=f"{account_label(account)} is worded as an account for clients' money (“{word.title() if word != 'IOLTA' else word}”): "
                                f"it may hold several owners' money.",
                        evidence=dict(reasons=[f"Printed: “{printed}”.",
                                               "Money held for clients stays theirs; what is owed to each client is entered from settlement "
                                               "statements or client ledgers."],
                                      pages=pages, lines=[], line_count=0, totals={},
                                      accounts=[dict(id=account['id'], label=account_label(account))],
                                      proposal=dict(kind='account_kind', account_id=account['id'], account_kind='pooled'))))
    return out


def suggest(accounts, statements, rows):
    """Every suggestion the five rules make, in a stable order."""
    holders = _holders(accounts, statements)
    found = (rule_payee_holds_account(accounts, statements, rows, holders) + rule_addresses(accounts, statements, holders)
             + rule_credit_other_name(accounts, rows, holders) + rule_joint(accounts, statements, holders)
             + rule_client_money(accounts, statements))
    for item in found:
        item['evidence']['limitation'] = LIMITATION
        item['evidence']['rule'] = RULES[item['rule_id']]
    return sorted(found, key=lambda s: (list(RULES).index(s['rule_id']), s['summary']))


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def fingerprint(session, case_id):
    from postgres.models.financial import FinancialAccount as A, FinancialSourceDocument as D, FinancialTransaction as T
    t = session.execute(select(func.count(T.id), func.max(T.created_at)).where(T.case_id == case_id)).one()
    d = session.execute(select(func.count(D.id), func.max(D.created_at)).where(D.case_id == case_id, D.status == 'admitted')).one()
    a = session.execute(select(func.count(A.id)).where(A.case_id == case_id)).scalar()
    from postgres.models.financial import AdjudicationEvent as E
    e = session.execute(select(func.count(E.id)).where(E.case_id == case_id, E.subject_type.in_(('transaction', 'account')))).scalar()
    return hashlib.sha256(json.dumps([list(t), list(d), a, e], default=str).encode()).hexdigest()


def build(session, *, case_id, force=False, gatherer=None):
    """Rebuild the case's suggestions when its ledger changed (or ``force``). Returns the build row."""
    from postgres.models.case import Case
    if session.scalar(select(Case.id).where(Case.id == case_id).with_for_update()) is None:
        raise SuggestionError('Case not found.', 404)
    stamp = fingerprint(session, case_id)
    record = session.get(FinancialMatterBuild, case_id)
    if record is not None and record.fingerprint == stamp and not force:
        return record
    accounts, statements, rows, note = (gatherer or gather)(session, case_id)
    found = {(s['rule_id'], s['key']): s for s in suggest(accounts, statements, rows)}
    now = _dt.datetime.now(_dt.timezone.utc)
    # Only the statement rules' rows: Loupe's readings of documents (services.financial.evidence_parts) share the table
    # and are never marked gone by a statement build.
    existing = {(r.rule_id, r.key): r for r in session.scalars(select(FinancialMatterSuggestion).where(
        FinancialMatterSuggestion.case_id == case_id, FinancialMatterSuggestion.rule_id.in_(list(RULES))))}
    for ident, item in found.items():
        row = existing.get(ident)
        if row is None:
            session.add(FinancialMatterSuggestion(id=uuid.uuid4(), case_id=case_id, rule_id=item['rule_id'], key=item['key'],
                                                  status='open', summary=item['summary'], evidence=item['evidence'], built_at=now))
        elif row.status in ('open', 'gone'):
            row.status, row.summary, row.evidence, row.built_at = 'open', item['summary'], item['evidence'], now
    for ident, row in existing.items():
        if ident not in found and row.status == 'open':
            row.status = 'gone'
    if record is None:
        record = FinancialMatterBuild(case_id=case_id, fingerprint=stamp)
        session.add(record)
    record.fingerprint, record.built_at, record.payments, record.note = stamp, now, len(rows), note
    session.flush()
    return record


def as_dict(row):
    return dict(id=str(row.id), rule_id=row.rule_id, rule=RULES.get(row.rule_id, row.rule_id), status=row.status,
                summary=row.summary, evidence=row.evidence or {}, built_at=row.built_at.isoformat() if row.built_at else None,
                resolved_by=row.resolved_by, resolved_at=row.resolved_at.isoformat() if row.resolved_at else None,
                resolution_reason=row.resolution_reason, matter_id=str(row.matter_id) if row.matter_id else None,
                adjudication_id=str(row.adjudication_id) if row.adjudication_id else None)


def suggestions_view(session, *, case_id, rebuild=True, force=False):
    record = None
    if rebuild:
        try:
            record = build(session, case_id=case_id, force=force)
            session.commit()
        except Exception:
            session.rollback()
            raise
    else:
        record = session.get(FinancialMatterBuild, case_id)
    rows = list(session.scalars(select(FinancialMatterSuggestion).where(FinancialMatterSuggestion.case_id == case_id,
                                                                         FinancialMatterSuggestion.rule_id.in_(list(RULES)))
                                .order_by(FinancialMatterSuggestion.rule_id, FinancialMatterSuggestion.summary)))
    counts = defaultdict(int)
    for row in rows:
        counts[row.status] += 1
    return dict(case_id=str(case_id), suggestions=[as_dict(r) for r in rows], counts=dict(counts), rules=RULES,
                limitation=LIMITATION,
                build=dict(built_at=record.built_at.isoformat() if record and record.built_at else None,
                           payments=record.payments if record else 0, note=record.note if record else None))


def _suggestion(session, case_id, suggestion_id):
    row = session.scalar(select(FinancialMatterSuggestion).where(FinancialMatterSuggestion.id == suggestion_id,
                                                                 FinancialMatterSuggestion.case_id == case_id,
                                                                 FinancialMatterSuggestion.rule_id.in_(list(RULES)))
                         .with_for_update())
    if row is None:
        raise SuggestionError('Suggestion not found in this case.', 404)
    return row


def _resolve(row, status, actor, reason):
    now = _dt.datetime.now(_dt.timezone.utc)
    history = list((row.evidence or {}).get('history') or [])
    history.append(dict(status=status, by=actor.name, by_email=actor.email, at=now.isoformat(), reason=reason or None,
                        before=row.status))
    row.evidence = dict(row.evidence or {}, history=history)
    row.status, row.resolved_by, row.resolved_by_email, row.resolved_at = status, actor.name, actor.email, now
    row.resolution_reason = reason or None


def confirm(session, *, case_id, suggestion_id, matter_id, actor, choice=None, reason=''):
    from services.financial.matters import MatterError, STANDARD_REASON, _matter, _person, apply_suggestion
    _person(actor, "confirm Loupe's suggestion")
    try:
        row = _suggestion(session, case_id, suggestion_id)
        if row.status != 'open':
            raise SuggestionError('This suggestion is no longer open.', 409)
        matter = _matter(session, case_id, matter_id, lock=True)
        why = (reason or '').strip() or STANDARD_REASON + row.summary
        try:
            event = apply_suggestion(session, case_id=case_id, matter=matter, suggestion=row, choice=choice, actor=actor,
                                     reason=why)
        except MatterError as exc:
            if str(exc) != 'Nothing changed.':
                raise
            event = None  # the matter already records exactly this (an account kind set by another suggestion)
        _resolve(row, 'confirmed', actor, (reason or '').strip())
        row.matter_id, row.adjudication_id = matter.id, event.id if event is not None else None
        session.flush()
        result = as_dict(row)
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise


def reject(session, *, case_id, suggestion_id, actor, reason=''):
    from services.financial.matters import _person
    _person(actor, "reject Loupe's suggestion")
    try:
        row = _suggestion(session, case_id, suggestion_id)
        if row.status not in ('open', 'gone'):
            raise SuggestionError('This suggestion is no longer open.', 409)
        _resolve(row, 'rejected', actor, (reason or '').strip())
        result = as_dict(row)
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise


def reopen(session, *, case_id, suggestion_id, actor, reason=''):
    """Undo a rejection. A confirmed suggestion is changed in the matter itself, where its history is kept."""
    from services.financial.matters import _person
    _person(actor, "reopen Loupe's suggestion")
    try:
        row = _suggestion(session, case_id, suggestion_id)
        if row.status != 'rejected':
            raise SuggestionError('Only a rejected suggestion can be reopened. Change a confirmed one in the matter.', 409)
        _resolve(row, 'open', actor, (reason or '').strip())
        row.resolved_by = row.resolved_by_email = row.resolved_at = row.resolution_reason = None
        result = as_dict(row)
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise
