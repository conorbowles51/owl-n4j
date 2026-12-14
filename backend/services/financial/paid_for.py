"""Paid for the trusted person (fraud plan U4, check G2): the owner's money paying for the trusted person.

FinCEN's elder-theft study: people with access to someone's account "will pay their own bills directly". Statements
show this when the trusted person's own statements are produced beside the owner's: the same payee on both, a bill
that stops on one and starts on the other, a card or loan that is theirs, merchants in their town.

Five checks, run on every payment of the accounts a person marked in the matter, whatever the brief says:

A. ``same_payee``: the owner's money paid a payee the trusted person's own account also pays.
B. ``bill_moved``: a payee the trusted person's account pays as a bill (two or more payments) is paid from the
   owner's money in the periods the trusted person's account did not pay it.
C. ``card_bill``: the owner's money paid a card or loan account that is not among the case's accounts, and either
   its number is printed on the trusted person's statements or it is at the trusted person's bank and at none of the
   owner's.
D. ``place``: card purchases from the owner's money at merchants whose name carries the town printed on the trusted
   person's statements (and on none of the owner's), first paid from the owner's money on or after the date of
   authority.
E. ``one_off``: a payment out of an account that holds the owner's money and is also in the trusted person's name, to
   a payee the owner's accounts never paid before, larger than any payment the owner's own accounts made to anyone
   before the date of authority.

Each payment of the owner's money is in at most one lead, the first check above in the order B, C, D, E, A that
finds it; the others are listed on it as further reasons. Every lead is a question to ask, never a finding: a shared
payee can serve both people honestly (a telephone company billing each of them). A payment the trusted person made
and the owner's money repaid in the same amount within 30 days is a payment made for the owner, so it never ties a
payee to the trusted person.

Which accounts hold the owner's money and which are the trusted person's own are a person's entries in the matter
(services.financial.matters). Nothing here sets or guesses them; a check that cannot run says what it needs.
Payments are read as the working ledger counts them (matter_suggestions.current_payments): only current, corrected
rows. Totals add p0 to p2 lines; p3 and p4 lines are listed beside with their count.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
from collections import defaultdict

from sqlalchemy import select

from services.financial.matter_suggestions import (_line, care_of, current_payments, find_form, is_person,
                                                   name_forms, plain, split_holders, statement_headers)

OWNER_KINDS = ('owner', 'pooled', 'joint')
TRUSTED_KINDS = ('trusted_own',)
REPAID_WITHIN_DAYS = 30
# A bill is paid about monthly or less often; a shop paid every few days is not a bill that moves.
BILL_CYCLE_DAYS = 25
BEFORE_MONTHS_WITHOUT_DATE = 3
COUNTED_PROOF = ('p0', 'p1', 'p2')
CHECK_ORDER = ('bill_moved', 'card_bill', 'place', 'one_off', 'same_payee')
CHECKS = {
    'bill_moved': 'A bill that moved accounts',
    'card_bill': 'A card or loan tied to {him}',
    'place': 'Places tied to {him}',
    'one_off': 'One-off purchase',
    'same_payee': 'A payee {his} own account pays',
}
LIMITATION = ("These are payments to payees tied to {him}. Whether each was for {owner_for} is outside the statements. "
              "A lead is a question to ask, not a finding.")

_SKIP_RULES = {'cash-withdrawal', 'cash-deposit', 'bank-charge', 'own-account-transfer', 'third-party-account'}
_CARD_RULES = {'debit-card-descriptor', 'debit-card-merchant'}
_CARD_WORDS = re.compile(r'\b(VISA|MASTERCARD|MASTER CARD|AMEX|AMERICAN EXPRESS|DISCOVER|CREDIT CARD|CARD PMT|'
                         r'CARD PAYMENT|LOAN|MORTGAGE|LINE OF CREDIT|HELOC)\b')
_MASKED_TAIL = re.compile(r'(?:X{2,}|\*{2,}|#|ENDING(?: IN)?|ACCT|ACCOUNT)\s*(\d{4})\b')
_LOOSE_TAIL = re.compile(r'\b(\d{4})\b')
_TOWN = re.compile(r',\s*([A-Z][A-Z .\'-]{1,40}?)\s*,\s*[A-Z]{2}\s+\d{5}(?:-\d{4})?\b')
_BANK_WORDS = frozenset('BANK BANKS CREDIT UNION FEDERAL FCU CU SAVINGS NATIONAL NA N A OF THE TRUST CO COMPANY '
                        'FINANCIAL ASSOCIATION ASSN AND & SYNTHETIC'.split())


class PaidForError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Small readings
# ---------------------------------------------------------------------------

def _day(iso):
    return _dt.date.fromisoformat(iso) if iso else None


def _first_name(printed):
    words = plain(printed).split()
    if is_person(words):
        return words[0].title()
    return ' '.join(re.sub(r'\([^)]*\)', ' ', str(printed or '')).split()) or None


def _possessive(name):
    """'Edith' -> "Edith's"; a description a person typed for the owner, such as 'her clients', -> "her clients'"."""
    name = str(name or '')
    if name.endswith('s') and name[:1].islower():
        return f"{name}'"
    return f"{name}'s"


def _payee_key(name):
    return plain(name) or None


def _number_on(description):
    """The last four digits of the account a card or loan payment names: a masked number first, else a lone
    four-digit group."""
    masked = _MASKED_TAIL.findall(' '.join(str(description or '').upper().split()))
    if masked:
        return masked[-1]
    loose = _LOOSE_TAIL.findall(plain(description))
    return loose[-1] if loose else None


def _flat(text):
    """plain() with a masked number's digits apart from its mask ("XXXX6610" -> "XXXX 6610")."""
    return plain(re.sub(r'([X*]{2,})(\d)', r'\1 \2', str(text or '').upper()))


def _first_entry(description):
    """The printed line up to where another entry's opening words begin. A statement line read with the next
    entry's words joined to it (a wrapped description) is tested on its own words only."""
    from services.financial.payment_parties import _ENTRY_OPENING
    value = ' '.join(str(description or '').upper().split())
    found = _ENTRY_OPENING.search(value)
    return (value[:found.start()].strip(), True) if found and found.start() > 0 else (value, False)


def _digits(text):
    return re.sub(r'\D', '', str(text or ''))


def _tail(account):
    return _digits(account.get('identifier_as_printed'))[-4:] or None


def _bank_word(institution):
    words = [w for w in plain(institution).split() if w not in _BANK_WORDS and not w.isdigit()]
    return words[0] if words and len(words[0]) >= 4 else None


def _town(line):
    found = _TOWN.search(' '.join(str(line or '').upper().split()))
    return ' '.join(found.group(1).split()) if found else None


def _phrase_in(phrase, text):
    return bool(phrase) and f' {phrase} ' in f' {text} '


def _month_span(dates):
    """'Jan-Apr' or 'Jun, Sep' style months of a sorted list of ISO dates."""
    months = sorted({(d[:4], int(d[5:7])) for d in dates if d})
    if not months:
        return ''
    names = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()
    runs, start, prev = [], months[0], months[0]
    for m in months[1:]:
        if m[0] == prev[0] and m[1] == prev[1] + 1:
            prev = m
            continue
        runs.append((start, prev))
        start = prev = m
    runs.append((start, prev))
    return ', '.join(names[a[1] - 1] if a == b else f'{names[a[1] - 1]}-{names[b[1] - 1]}' for a, b in runs)


def _date_words(iso):
    d = _day(iso)
    return f'{d.day} {d.strftime("%b %Y")}' if d else ''


def _money(minor, currency):
    from services.financial.judgements import money
    return money(minor, currency)


# ---------------------------------------------------------------------------
# Who and which accounts, from the matter
# ---------------------------------------------------------------------------

def sides(matter, accounts):
    """The owner's-money accounts and the trusted person's own accounts, as a person marked them in the matter, with
    the names to show. Nothing is guessed: an account with no kind is on neither side."""
    by_id = {a['id']: a for a in accounts}
    kinds = {str(a.get('account_id')): a.get('kind') for a in (matter or {}).get('accounts') or []}
    owner_ids = [i for i, k in kinds.items() if k in OWNER_KINDS and i in by_id]
    trusted_ids = [i for i, k in kinds.items() if k in TRUSTED_KINDS and i in by_id]
    roles = (matter or {}).get('roles') or []
    trusted_names = [((r.get('party') or {}).get('name') or '').strip() for r in roles if r.get('role') == 'trusted']
    trusted_names = [n for n in trusted_names if n]
    owner_names = [((r.get('party') or {}).get('name') or '').strip() for r in roles if r.get('role') == 'owner']
    owner_names = [n for n in owner_names if n]
    if not trusted_names:
        for i in trusted_ids:
            for n in split_holders(by_id[i].get('holder_name')):
                if n not in trusted_names:
                    trusted_names.append(n)
    trusted_keys = {name_forms(n)[0] for n in trusted_names}
    if not owner_names:
        for i in owner_ids:
            for n in split_holders(by_id[i].get('holder_name')):
                if name_forms(n)[0] not in trusted_keys and n not in owner_names:
                    owner_names.append(n)
    him = ' and '.join(filter(None, (_first_name(n) for n in trusted_names))) or 'the trusted person'
    pooled = [i for i in owner_ids if kinds[i] == 'pooled']
    if pooled and not [r for r in roles if r.get('role') == 'owner']:
        words = dict(owner_money='the money held for several owners', owner_statements='the statements of the accounts holding it',
                     owner_accounts='the accounts holding it', owner_for='the owners')
    else:
        owner = ' and '.join(filter(None, (_first_name(n) for n in owner_names)))
        of = _possessive(owner)
        words = (dict(owner_money=f"{of} money", owner_statements=f"{of} statements",
                      owner_accounts=f"{of} accounts", owner_for=owner) if owner else
                 dict(owner_money="the owner's money", owner_statements="the owner's statements",
                      owner_accounts="the owner's accounts", owner_for='the owner'))
    # An account of the owner's money that is also in the trusted person's name (a joint account, or one they opened
    # with the owner): its holders include a trusted person.
    shared = []
    for i in owner_ids:
        holders = {name_forms(n)[0] for n in split_holders(by_id[i].get('holder_name'))}
        if kinds[i] == 'joint' or holders & trusted_keys:
            shared.append(i)
    missing = []
    if not owner_ids:
        missing.append("which accounts hold the owner's money")
    if not trusted_ids:
        missing.append("which accounts are the trusted person's own")
    return dict(owner_ids=owner_ids, trusted_ids=trusted_ids, shared_ids=shared, him=him, **words,
                trusted_names=trusted_names, owner_names=owner_names, missing=missing)


def reference_date(matter):
    """(ISO date or None, how it was set): the start of the dates of authority a person entered."""
    items = [a for a in (matter or {}).get('authority') or [] if a.get('kind') == 'dates' and a.get('date_from')]
    if not items:
        return None, None
    item = sorted(items, key=lambda a: str(a['date_from']))[0]
    src = item.get('source') or {}
    cited = 'not in the production' if item.get('not_in_production') else (
        ' '.join(x for x in (src.get('file_name') or src.get('name'), f"page {src['page']}" if src.get('page') else None) if x)
        or 'a document page')
    return str(item['date_from']), cited


# ---------------------------------------------------------------------------
# The checks (pure: accounts, statements, rows, matter -> result)
# ---------------------------------------------------------------------------

def _payee(row):
    """(key, name as shown, rule) of a payment's other side: a person's saved name, else the printed counterparty
    field, else Loupe's reading of the description (the same reading the Transactions table shows)."""
    from services.financial.payment_labels import _inferred_labels
    saved = row.get('saved_name')
    if saved:
        return _payee_key(saved), saved, 'saved'
    if row.get('counterparty_raw'):
        return _payee_key(row['counterparty_raw']), row['counterparty_raw'], 'printed'
    labels = _inferred_labels(row.get('description') or '', row.get('direction'), row.get('account_type'),
                              row.get('institution'))
    found = labels.get('counterparty') or {}
    if found.get('value'):
        return _payee_key(found['value']), found['value'], found.get('rule')
    return None, None, None


def _route(row, case_tails, holder_forms):
    """True when the payment goes to an account or a holder in the case: that is money reaching someone, followed
    under Follow the money, not a payment to an outside payee."""
    text = _first_entry(row.get('description'))[0]
    for tail in _MASKED_TAIL.findall(text):
        if tail in case_tails:
            return True
    flat = plain(text)
    return any(find_form(forms, flat) for forms in holder_forms)


def compute(accounts, statements, rows, matter, *, reference=None):
    """The five checks on one matter. ``accounts``: dicts with id, holder_name, institution_name,
    identifier_as_printed, account_type. ``rows``: current payments (matter_suggestions.current_payments) with
    optional saved_name and counterparty_raw. ``reference``: (ISO date, how it was set) or None."""
    side = sides(matter, accounts)
    him = side['him']
    money, stmts, accts, owner_for = side['owner_money'], side['owner_statements'], side['owner_accounts'], side['owner_for']
    out = dict(him=him, owner_money=money, trusted_names=side['trusted_names'], owner_names=side['owner_names'],
               owner_accounts=[], trusted_accounts=[], leads=[], checks=[], missing=side['missing'],
               limitation=LIMITATION.format(him=him, owner_for=owner_for), reference_date=None, reference_basis=None)
    by_id = {a['id']: a for a in accounts}
    label = {a['id']: ' '.join(x for x in (a.get('institution_name'), _tail(a)) if x) for a in accounts}
    out['owner_accounts'] = [dict(id=i, label=label[i], shared=i in side['shared_ids']) for i in side['owner_ids']]
    out['trusted_accounts'] = [dict(id=i, label=label[i]) for i in side['trusted_ids']]
    if side['missing']:
        for key in CHECK_ORDER:
            out['checks'].append(dict(key=key, label=CHECKS[key].format(him=him, his=_his(him)), ran=False,
                                      why='Needs ' + ' and '.join(side['missing']) + ' (Who\'s who).', leads=0))
        return out
    owner_ids, trusted_ids = set(side['owner_ids']), set(side['trusted_ids'])
    case_tails = {t for t in (_tail(a) for a in accounts) if t}
    holder_forms = []
    for a in accounts:
        for n in split_holders(a.get('holder_name')):
            forms = name_forms(n)[1]
            if forms:
                holder_forms.append(forms)
    for r in rows:
        acct = by_id.get(r['account_id']) or {}
        r.setdefault('account_type', acct.get('account_type'))
        r.setdefault('institution', acct.get('institution_name'))
        r.setdefault('account_label', label.get(r['account_id']))

    # Reference date: the date of authority a person entered, else the end of the first months of the owner's
    # statements (said on screen).
    owner_rows = [r for r in rows if r['account_id'] in owner_ids and r.get('chronology_date')]
    if reference and reference[0]:
        ref, basis = reference[0], f'the date of authority entered in the matter ({reference[1]})'
    elif owner_rows:
        first = min(r['chronology_date'] for r in owner_rows)
        d = _day(first)
        month = d.month - 1 + BEFORE_MONTHS_WITHOUT_DATE
        ref = _dt.date(d.year + month // 12, month % 12 + 1, 1).isoformat()
        basis = (f'no date of authority is entered, so the first {BEFORE_MONTHS_WITHOUT_DATE} months of '
                 f"{stmts} stand in for the time before it")
    else:
        ref, basis = None, None
    out['reference_date'], out['reference_basis'] = ref, basis

    # Classify every debit.
    owner_debits, his_debits = [], []
    for r in rows:
        if r.get('direction') != 'debit' or not r.get('chronology_date'):
            continue
        key, name, rule = _payee(r)
        item = dict(row=r, key=key, name=name, rule=rule)
        if rule in _SKIP_RULES or _route(r, case_tails, holder_forms):
            item['skip'] = True
        if r['account_id'] in owner_ids:
            owner_debits.append(item)
        elif r['account_id'] in trusted_ids:
            his_debits.append(item)

    # A payment the trusted person made that the owner's money repaid in the same amount within 30 days was made
    # for the owner: it ties nothing to him.
    repay = defaultdict(list)
    for o in owner_debits:
        if o.get('skip') and _route(o['row'], {_tail(by_id[i]) for i in trusted_ids if _tail(by_id[i])},
                                    [name_forms(n)[1] for n in side['trusted_names'] if name_forms(n)[1]]):
            repay[(o['row']['amount_minor'], o['row']['currency'])].append(_day(o['row']['chronology_date']))
    his_own = []
    for h in his_debits:
        if h.get('skip') or not h['key']:
            continue
        paid = _day(h['row']['chronology_date'])
        back = [d for d in repay.get((h['row']['amount_minor'], h['row']['currency']), [])
                if 0 <= (d - paid).days <= REPAID_WITHIN_DAYS]
        if back:
            h['repaid'] = back[0].isoformat()
            continue
        his_own.append(h)
    his_by_key = defaultdict(list)
    for h in his_own:
        his_by_key[h['key']].append(h)
    # Unnamed or joined lines on the owner's side: a payee name of his (two words or more) printed inside the
    # description names the payee.
    his_phrases = sorted((k for k in his_by_key if len(k.split()) >= 2), key=len, reverse=True)
    for o in owner_debits:
        if o.get('skip'):
            continue
        if o['key'] in his_by_key:
            continue
        flat = _flat(_first_entry(o['row'].get('description'))[0])
        hit = next((k for k in his_phrases if _phrase_in(k, flat)), None)
        if hit:
            o['key'], o['matched_in_words'] = hit, True
            o['name'] = o['name'] or hit

    assigned = {}   # owner row key -> lead kind
    reasons = defaultdict(set)
    leads = []

    def lead(kind, title, detail, owner_items, his_items=(), *, payee=None, extra=None):
        lines = [_line(o['row']) for o in owner_items]
        for o in owner_items:
            assigned[o['row']['key']] = kind
        counted = [l for l in lines if (l.get('proof_class') or 'p2') in COUNTED_PROOF]
        beside = [l for l in lines if l not in counted]
        totals = defaultdict(int)
        for l in counted:
            totals[l['currency']] += l['amount_minor']
        his_lines = [_line(h['row']) for h in his_items]
        ident = hashlib.sha256(json.dumps(['paid_for', kind, payee, sorted(l['id'] for l in lines)]).encode()).hexdigest()[:40]
        group = hashlib.sha256(json.dumps(['paid_for', kind, payee]).encode()).hexdigest()[:40]
        leads.append(dict(id=ident, group_key=group, check='paid_for', kind=kind,
                          label=CHECKS[kind].format(him=him, his=_his(him)), title=title, detail=detail, payee=payee,
                          lines=sorted(lines, key=lambda l: (l['date'] or '', l['id'])), line_count=len(lines),
                          totals=dict(totals), total_text=' and '.join(_money(v, k) for k, v in sorted(totals.items())),
                          not_counted_lines=len(beside),
                          not_counted_why=(f'{len(beside)} line{"s" if len(beside) != 1 else ""} read with less proof '
                                           '(proof class p3 or lower) are listed but not added.') if beside else None,
                          his_lines=sorted(his_lines, key=lambda l: (l['date'] or '', l['id'])),
                          first_date=min((l['date'] for l in lines if l['date']), default=None),
                          also=[], limitation=LIMITATION.format(him=him, owner_for=owner_for), **(extra or {})))

    open_owner = [o for o in owner_debits if not o.get('skip')]
    owner_by_key = defaultdict(list)
    for o in open_owner:
        if o['key']:
            owner_by_key[o['key']].append(o)

    # B. A bill that moved accounts.
    moved_rows = {}
    for key, his in his_by_key.items():
        theirs = owner_by_key.get(key) or []
        if len(his) < 2 or not theirs or any(h['rule'] in _CARD_RULES for h in his):
            continue
        his_days = sorted(_day(h['row']['chronology_date']) for h in his)
        gaps = sorted((b - a).days for a, b in zip(his_days, his_days[1:]) if (b - a).days > 0)
        if not gaps:
            continue
        cycle = gaps[len(gaps) // 2]
        if cycle < BILL_CYCLE_DAYS:
            continue
        half = cycle // 2
        took = [o for o in theirs if all(abs((_day(o['row']['chronology_date']) - d).days) > half for d in his_days)]
        if took:
            moved_rows[key] = (took, his, cycle)
    for key, (took, his, cycle) in sorted(moved_rows.items()):
        name = took[0]['name'] or key
        his_dates = [h['row']['chronology_date'] for h in his]
        own_dates = [o['row']['chronology_date'] for o in took]
        accounts_from = sorted({o['row']['account_label'] for o in took})
        if max(his_dates) < min(own_dates):
            title = f'{name}: moved to {money} on {_date_words(min(own_dates))}'
        else:
            title = f'{name}: paid from {money} in months {him}\'s account did not pay it'
        detail = (f"{him}'s account paid it {_month_span(his_dates)} ({len(his_dates)}); "
                  f"{', '.join(accounts_from)} paid it {_month_span(own_dates)} ({len(own_dates)}). "
                  f"{him}'s account pays it about every {cycle} days.")
        lead('bill_moved', title, detail, took, his, payee=key)
    for key, his in his_by_key.items():
        for o in owner_by_key.get(key) or []:
            reasons[o['row']['key']].add('same_payee')

    # C. Card or loan bills.
    trusted_tails = {_tail(by_id[i]) for i in trusted_ids if _tail(by_id[i])}
    his_text = ' '.join(_flat(r.get('description')) for r in rows if r['account_id'] in trusted_ids)
    his_text += ' ' + ' '.join(_flat(l['text']) for s in statements if s.get('account_id') in trusted_ids for l in s['lines'])
    his_banks = {w for w in (_bank_word(by_id[i].get('institution_name')) for i in trusted_ids) if w}
    # An account in both names is also his, so its bank says nothing about whose card this is.
    owner_banks = {w for w in (_bank_word(by_id[i].get('institution_name')) for i in owner_ids
                               if i not in side['shared_ids']) if w}
    cards = defaultdict(list)
    for o in open_owner:
        text = _first_entry(o['row'].get('description'))[0]
        if not _CARD_WORDS.search(text):
            continue
        number = _number_on(text)
        if number and (number in case_tails):
            continue
        flat = _flat(text)
        why = None
        if number and _phrase_in(number, his_text):
            why = f"its number ending {number} is printed on {him}'s own statements"
        else:
            bank = next((b for b in his_banks - owner_banks if _phrase_in(b, flat)), None)
            if bank:
                why = (f"it is at {bank.title()}, the bank that holds {him}'s own account, and none of {accts} "
                       "in the case is at that bank")
        if why:
            o['card_why'] = why
            cards[(o['key'] or flat, number)].append(o)
    for (key, number), items in sorted(cards.items(), key=lambda kv: str(kv[0])):
        free = [o for o in items if o['row']['key'] not in assigned]
        for o in items:
            if o['row']['key'] in assigned:
                reasons[o['row']['key']].add('card_bill')
        if not free:
            continue
        name = free[0]['name'] or key
        title = f"{name}{' ending ' + number if number else ''}: not one of the case's accounts"
        detail = (f"Paid {len(free)} time{'s' if len(free) != 1 else ''} from {money}; "
                  f"{free[0]['card_why']}.")
        lead('card_bill', title, detail, free, his_by_key.get(key, []), payee=key)

    # D. Places tied to him.
    his_towns, owner_towns = set(), set()
    for s in statements:
        acct = s.get('account_id')
        for l in s['lines']:
            town = _town(l['text'])
            if not town:
                continue
            if acct in trusted_ids:
                his_towns.add(town)
            elif acct in owner_ids and acct not in side['shared_ids'] and not care_of(l['text']):
                owner_towns.add(town)
    towns = sorted(his_towns - owner_towns)
    places = defaultdict(list)
    for o in open_owner:
        if o['rule'] not in _CARD_RULES or not o['key']:
            continue
        town = next((t for t in towns if _phrase_in(plain(t), o['key'])), None)
        if town:
            places[o['key']].append((o, town))
    counted_places, before_places = [], []
    for key, items in sorted(places.items()):
        first = min(o['row']['chronology_date'] for o, _ in items)
        dated = reference and reference[0]
        (before_places if dated and first < ref else counted_places).append((key, items, first))
    place_items = [o for _, items, _ in counted_places for o, _ in items if o['row']['key'] not in assigned]
    for _, items, _ in counted_places:
        for o, _ in items:
            if o['row']['key'] in assigned:
                reasons[o['row']['key']].add('place')
    if place_items:
        merchants = []
        for key, items, first in counted_places:
            merchants.append(dict(name=items[0][0]['name'] or key, town=items[0][1].title(),
                                  lines=sum(1 for o, _ in items if o in place_items),
                                  first_date=first, his_account_pays=key in his_by_key))
        shared = sum(1 for m in merchants if m['his_account_pays'])
        town_words = ', '.join(sorted({m['town'] for m in merchants}))
        title = (f"{len(merchants)} merchant{'s' if len(merchants) != 1 else ''} in {town_words}"
                 + (f" ({shared} also paid from {him}'s own account)" if shared else ''))
        detail = (f"{town_words} is printed on {him}'s statements and on none of {stmts}. "
                  + (f"Each merchant was first paid from {money} on or after {_date_words(ref)}."
                     if ref and reference and reference[0] else
                     f"No date of authority is entered, so these are not compared with a date."))
        lead('place', title, detail, place_items,
             [h for m in merchants for h in his_by_key.get(plain(m['name']), [])], payee=None,
             extra=dict(merchants=merchants, towns=[t.title() for t in towns]))
    out['places_before'] = [dict(name=items[0][0]['name'] or key, first_date=first, lines=len(items))
                            for key, items, first in before_places]

    # E. One-off purchase from an account in both names.
    one_off_bar = None
    if side['shared_ids'] and ref:
        before = [o for o in owner_debits if not o.get('skip') and o['row']['account_id'] not in side['shared_ids']
                  and o['row']['chronology_date'] < ref]
        if before:
            top = max(before, key=lambda o: o['row']['amount_minor'])
            one_off_bar = top['row']['amount_minor'], top['row']['currency'], top
        paid_count = defaultdict(int)
        for o in owner_debits:
            paid_count[o['key'] or plain(_first_entry(o['row'].get('description'))[0])] += 1
        if one_off_bar:
            for o in open_owner:
                r = o['row']
                if r['account_id'] not in side['shared_ids'] or r['chronology_date'] < ref or r['key'] in assigned:
                    continue
                k = o['key'] or plain(_first_entry(r.get('description'))[0])
                if paid_count[k] != 1 or r['currency'] != one_off_bar[1] or r['amount_minor'] <= one_off_bar[0]:
                    continue
                name = o['name'] or ' '.join(str(r.get('description') or '').split())
                title = f"{name}, from {r['account_label']} on {_date_words(r['chronology_date'])}"
                detail = (f"{r['account_label']} is in {him}'s name as well as holding {money}. Its payee was "
                          f"never paid from {accts} before, and the payment is larger than any payment "
                          f"{accts} made before {_date_words(ref)} (the largest was "
                          f"{_money(one_off_bar[0], one_off_bar[1])}).")
                lead('one_off', title, detail, [o], payee=k)

    # A. Same payee, two people: what is left.
    for key in sorted(his_by_key):
        free = [o for o in owner_by_key.get(key) or [] if o['row']['key'] not in assigned]
        if not free:
            continue
        his = his_by_key[key]
        name = free[0]['name'] or key
        words = any(o.get('matched_in_words') for o in free)
        title = f"{name}: paid from {money} and from {him}'s own account"
        detail = (f"{money[0].upper() + money[1:]} paid it {_month_span([o['row']['chronology_date'] for o in free])} ({len(free)}); "
                  f"{him}'s account paid it {_month_span([h['row']['chronology_date'] for h in his])} ({len(his)})."
                  + (" Some of these lines print no payee name of their own; the payee's name is in their printed words."
                     if words else '')
                  + ' A payee both people use can be honest, such as a telephone company billing each of them.')
        lead('same_payee', title, detail, free, his, payee=key)

    for l in leads:
        l['also'] = sorted({k for line in l['lines'] for k in reasons.get(line['id'], set()) if k != l['kind']},
                           key=CHECK_ORDER.index)
    order = {k: i for i, k in enumerate(CHECK_ORDER)}
    leads.sort(key=lambda l: (order[l['kind']], l['first_date'] or '', l['title']))
    out['leads'] = leads
    out['repaid_lines'] = [dict(line=_line(h['row']), repaid_on=h['repaid']) for h in his_debits if h.get('repaid')]
    # A check's count is the leads it found, as the lead's own check or as a further reason listed on it.
    counts = defaultdict(int)
    for l in leads:
        for k in {l['kind'], *l['also']}:
            counts[k] += 1
    why_not = {
        'one_off': (None if side['shared_ids'] else
                    f"No account holding {money} is also in {him}'s name, so there is no such account to check."),
        'place': (None if towns else
                  (f"{him}'s printed town is also printed on {stmts}, so a place cannot tell them apart."
                   if his_towns else f"No town is printed on {him}'s statements.")),
    }
    if side['shared_ids'] and not one_off_bar:
        why_not['one_off'] = f"No payment from {accts} before {_date_words(ref)} to compare with."
    for key in CHECK_ORDER:
        reason = why_not.get(key)
        out['checks'].append(dict(key=key, label=CHECKS[key].format(him=him, his=_his(him)), ran=reason is None,
                                  why=reason, leads=counts[key]))
    total = defaultdict(int)
    for l in leads:
        for cur, v in l['totals'].items():
            total[cur] += v
    out['totals'] = dict(total)
    out['total_text'] = ' and '.join(_money(v, k) for k, v in sorted(total.items()))
    out['line_count'] = sum(l['line_count'] for l in leads)
    return out


def _his(him):
    return f"{him}'s" if him != 'the trusted person' else "the trusted person's"


# ---------------------------------------------------------------------------
# Reading the case
# ---------------------------------------------------------------------------

def _accounts(session, case_id):
    from postgres.models.financial import FinancialAccount as A
    rows = session.execute(select(A.id, A.holder_name, A.institution_name, A.identifier_as_printed, A.account_type)
                           .where(A.case_id == case_id).order_by(A.id)).all()
    return [dict(id=str(r.id), holder_name=r.holder_name, institution_name=r.institution_name,
                 identifier_as_printed=r.identifier_as_printed,
                 account_type=getattr(r.account_type, 'value', r.account_type)) for r in rows]


def _names(session, case_id, ids):
    """{payment id: (person's saved other-side name or None, printed counterparty or None)} for debit lines."""
    from postgres.models.financial import FinancialTransaction as T
    out = {}
    if not ids:
        return out
    labels = T.metadata_['investigation_labels']
    query = (select(T.id, T.counterparty_raw, labels['to_name'].astext)
             .where(T.case_id == case_id, T.superseded_by_id.is_(None), T.ledger_status == 'admitted'))
    for pid, raw, saved in session.execute(query):
        if str(pid) in ids:
            out[str(pid)] = (saved if saved and saved.strip() else None, raw if raw and raw.strip() else None)
    return out


def paid_for_view(session, *, case_id, matter_id):
    from services.financial.matters import MatterError, list_matters
    try:
        matters = list_matters(session, case_id=case_id)['matters']
    except MatterError as exc:
        raise PaidForError(str(exc), getattr(exc, 'status_code', 422)) from exc
    matter = next((m for m in matters if m['id'] == str(matter_id)), None)
    if matter is None:
        raise PaidForError('That matter is not in this case.', 404)
    return _view(session, case_id, matter)


def registry_leads(session, case_id, matter):
    """The leads in the shape the Review step lists (services.financial.lead_checks): one per lead and currency, the
    amount counting each payment once. ``matter`` is services.financial.matters.matter_view output."""
    result = _view(session, case_id, matter)
    if result['missing']:
        return dict(leads=[], words='Set ' + ' and '.join(result['missing']) + " on Who's who.")
    out = []
    for lead in result['leads']:
        by_currency = defaultdict(list)
        for line in lead['lines']:
            by_currency[line['currency']].append(line)
        for currency, lines in sorted(by_currency.items()):
            ids = sorted(l['id'] for l in lines)
            counted = [l for l in lines if (l.get('proof_class') or 'p2') in COUNTED_PROOF]
            dates = sorted(l['date'] for l in lines if l['date'])
            names = sorted({lead['payee']} if lead.get('payee') else {m['name'] for m in lead.get('merchants') or []})
            explanation = lead['detail'] + (f" {lead['not_counted_why']}" if lead.get('not_counted_why') else '')
            out.append(dict(
                id=hashlib.sha256(json.dumps(['paid_for', lead['kind'], ids]).encode()).hexdigest(),
                kind=lead['kind'], check_label=lead['label'], title=lead['title'], transaction_ids=ids,
                amount_minor=str(sum(l['amount_minor'] for l in counted)), currency=currency,
                explanation=explanation, limitation=lead['limitation'], to_account_ids=[], to_names=names,
                account_ids=sorted({l['account_id'] for l in lines if l.get('account_id')}),
                first_date=dates[0] if dates else None, last_date=dates[-1] if dates else None,
                group_key=lead['group_key'],
                before_start=bool(result['reference_date'] and result['reference_basis']
                                  and result['reference_basis'].startswith('the date of authority')
                                  and dates and dates[-1] < result['reference_date'])))
    return dict(leads=out, words=None)


def _view(session, case_id, matter):
    accounts = _accounts(session, case_id)
    rows = current_payments(session, case_id)
    s = sides(matter, accounts)
    wanted = set(s['owner_ids']) | set(s['trusted_ids'])
    rows = [r for r in rows if r['account_id'] in wanted]
    names = _names(session, case_id, {r['key'] for r in rows if r['direction'] == 'debit'})
    for r in rows:
        saved, raw = names.get(r['key'], (None, None))
        r['saved_name'], r['counterparty_raw'] = saved, raw
    statements = [st for st in statement_headers(session, case_id) if st.get('account_id') in wanted]
    result = compute(accounts, statements, rows, matter, reference=reference_date(matter))
    result.update(case_id=str(case_id), matter_id=str(matter['id']), matter_title=matter.get('title'))
    return result
