"""The case, part by part (fraud plan U11): the last step of the review.

Four columns under the plain headings of services.financial.evidence_parts.PARTS. Each column holds what the case has
for that part, every item with a tag for its kind and a way to open its source:

* **Who's who** (roles, accounts, dates and what was allowed): a person's entries with the document each cites.
* **Money** (``KIND_PARTS``, fixed): every lead of the review (services.financial.leads) under the part or parts its
  kind supports. Leads that hold exactly the same payments are one item that names every check that found them, with
  one id in whichever columns it shows, so nothing is listed twice as if it were two things.
* **Evidence beyond the statements** (services.financial.evidence_parts): the hits filed by rule.
* **Loupe suggests**: open suggestions and document readings, never counted as evidence until a person confirms them.
* **Corroborate results** that weighed this matter's payments or accounts.

For what a part lacks, ``look_for`` names the record that would answer it and what to search for. ``status_of`` says
"evidence found", "evidence found and some against" or "nothing yet"; never that anything is proved. With a brief,
every item is marked from it, outside it or against it, and no item is added, removed or reordered by it.

Nothing here writes. No screen text here defines anything in law (tests/test_financial_case_parts).
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import logging
import re
import time
from collections import defaultdict

from services.financial.evidence_parts import PAGE, PARTS, _DATE_WORDS, _bounded, _date, fold, name_forms

logger = logging.getLogger(__name__)

# Lead kind -> the parts it supports (plan U11 B). A kind in two parts shows in both columns as one item.
KIND_PARTS = {
    # Money reaching, paid for, cash, deposits with no source, what is owed and not there: part 3.
    'reaching_direct': (3,), 'reaching_control': (3,), 'reaching_check': (3,), 'reaching_other_name': (3,),
    'reaching_joint': (3,), 'reaching_own_pay': (3,),
    'bill_moved': (3,), 'card_bill': (3,), 'place': (3,), 'one_off': (3,), 'same_payee': (3,),
    'cash_after_start': (3,), 'cash_after_event': (3, 4), 'cash_after_end': (3, 4),
    'deposit_no_source': (3,), 'own_money_into_pooled': (3,), 'collections': (3,),
    'round_amounts': (3,), 'same_amount': (3,), 'weekend': (3,), 'personal_type': (3,),
    'pooled_short': (3,), 'owner_below_zero': (3,), 'to_trusted_no_entitlement': (3,), 'joint_beyond_contribution': (3,),
    # An owner paid only once another's money arrived, and credits or suppliers under another name: money, and a sign
    # it was not shown for what it was.
    'lapping': (3, 4), 'credit_other_name': (3, 4), 'vendor_address': (3, 4),
    # Before and after, signs of harm, payments set against what was allowed: part 4.
    'new_payee_after_date': (4,), 'larger_after_date': (4,), 'after_end': (4,), 'cash_share': (4,),
    'returned_or_fee': (4,), 'income_stopped': (4,), 'agreed_pay': (4,), 'gift_checks': (4,),
    'under_limit': (4,), 'split_one_payee': (4,), 'split_pay_day': (4,),
    'check_repeated': (4,), 'check_outside_run': (4,), 'check_gap': (4,),
}
# Registered check -> its parts, for a lead kind the table does not name yet.
CHECK_PARTS = {
    'reaching': (3,), 'paid_for': (3,), 'cash': (3,), 'no_source': (3,), 'collections': (3,), 'round_amounts': (3,),
    'same_amount': (3,), 'weekend': (3,), 'personal_type': (3,), 'owed': (3,), 'contribution': (3,),
    'other_names': (3, 4), 'before_after': (4,), 'after_event': (4,), 'after_end': (4,), 'balances': (4,),
    'agreed_pay': (4,), 'gifts': (4,), 'under_limit': (4,), 'check_numbers': (4,), 'cash_share': (4,),
}
# Who's who suggestions and confirmed connections, and document readings.
RULE_PARTS = {
    'payee_holds_account': (1,), 'shared_address': (4,), 'address_moved': (4,), 'credit_other_name': (3, 4),
    'joint_holders': (2,), 'client_money_wording': (2,),
    'doc_signed': (1,), 'doc_approval_limit': (1, 4), 'doc_agreed_pay': (4,), 'doc_gifts': (4,), 'doc_life_event': (4,),
    'doc_owed': (2,), 'check_image_pair': (3,),
}
AUTHORITY_PARTS = {'dates': (1,), 'approval_limit': (1, 4), 'allowed_pay': (4,), 'allowed_gifts': (4,),
                   'life_event': (4,), 'expected_receipts': (2,)}
ACCOUNT_PARTS = {'owner': (2,), 'pooled': (2,), 'joint': (2,), 'trusted_own': (1,), 'trusted_control': (1,)}
READING_AUTHORITY = {'doc_signed': 'dates', 'doc_approval_limit': 'approval_limit', 'doc_agreed_pay': 'allowed_pay',
                     'doc_gifts': 'allowed_gifts', 'doc_life_event': 'life_event'}
BRIEF_PARTS = {'figure': (3,), 'cannot_answer': (4,)}

KIND_LABELS = {'statement': 'Statement lines', 'document': 'Document', 'entry': "Who's who", 'check_image': 'Check image',
               'corroborate': 'Corroborate result', 'brief': 'Your brief', 'stated': 'Stated loss'}
STATED_PARTS = (3,)      # every line of a stated loss is about money taken, whatever its verdict
GROUPS = {'from': 'From your brief', 'outside': 'Found outside your brief', 'against': 'Against your brief'}
FIXED_SENTENCE = ('Whether any use of the money was allowed is for the documents and the witnesses. This page lists what '
                  'the records hold for each part and what is missing. It does not decide anything.')
MAX_LINES = 100          # lines per item in the answer; the rest open page by page through the lead
MAX_RESULTS = 200        # Corroborate answers read, newest first
_CHECK = re.compile(r'\s*(?:check|cheque)\s*#?\s*\d', re.I)
_CASH = re.compile(r'\b(cash|atm)\b', re.I)
_BUSINESS = re.compile(r'\b(LLC|PLLC|INC|LTD|LLP|CORP|CO|COMPANY|SUPPLY|SERVICES|GROUP|CLUB|ASSOCIATION|TRUST|FOUNDATION)\b', re.I)
_SHORT_MONTHS = dict(jan=1, feb=2, mar=3, apr=4, may=5, jun=6, jul=7, aug=8, sep=9, oct=10, nov=11, dec=12)
_SHORT_DATE = re.compile(r'\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* (\d{1,2}), (\d{4})\b')


def plain_name(name):
    """The name as a person would say it: without a note in brackets."""
    return ' '.join(re.sub(r'\([^)]*\)', ' ', str(name or '')).split())


def first_name(name):
    from services.financial.before_after import short_name
    name = plain_name(name)
    return name if name[:1].islower() else short_name(name) or name     # "her clients" is a description, kept whole


def _possessive(name):
    return f"{name}'" if name.endswith('s') and name[:1].islower() else f"{name}'s"


def day_words(iso):
    try:
        day = _dt.date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso or '')
    return f"{day.day} {day.strftime('%b %Y')}"


def money(minor, currency=None):
    from services.financial.judgements import money as m
    return m(int(minor), currency or 'USD')


def _many(count, one, many=None):
    return f"{count:,} {one if count == 1 else many or one + 's'}"


def _item_id(*parts):
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:24]


# ---------------------------------------------------------------------------
# Against the brief
# ---------------------------------------------------------------------------

def brief_grouper(brief):
    """(words, parts) -> (group, why) for a passage, or None without a confirmed brief (pure). The rules follow the
    leads' own (services.financial.leads.place): from your brief when it names a person, a figure or a date the brief
    gives; against your brief when it is about money, names such a person and every date it prints is before the date
    the brief says the access began; everything else is outside."""
    if not (brief or {}).get('active'):
        return None
    people = [(p, [_bounded(f) for f, _ in name_forms(p)] or [_bounded(plain_name(p))]) for p in brief.get('people') or []
              if plain_name(p)]
    starts = sorted(d['date'][:10] for d in brief.get('dates') or [] if d.get('date'))
    figures = [int(f['amount_minor']) for f in brief.get('figures') or []]

    def place(words, parts=()):
        folded = fold(words)
        named = next((p for p, forms in people if any(f.search(folded) for f in forms)), None)
        dates = passage_dates(folded)
        if named and starts and 3 in (parts or ()) and dates and max(dates).isoformat() < starts[0]:
            return 'against', (f'Names {plain_name(named)} and is dated {day_words(max(dates).isoformat())}, before '
                               f'{day_words(starts[0])}, the date your brief gives')
        if named:
            return 'from', f'Names {plain_name(named)}, whom your brief names'
        for minor in figures:
            if f'{minor // 100:,}.{minor % 100:02d}' in folded or re.search(
                    r'(?<![\d,.])' + re.escape(f'{minor // 100:,}') + r'(?![\d,]|\.\d)', folded):
                return 'from', f'Prints {money(minor)}, a figure your brief gives'
        for start in starts:
            if any(d.isoformat() == start for d in dates):
                return 'from', f'Prints {day_words(start)}, a date your brief gives'
        return 'outside', 'Your brief does not mention this'
    return place


def passage_dates(folded):
    """Every full date printed in folded words."""
    out = [d for d in (_date(m) for m in re.finditer(_DATE_WORDS, folded)) if d]
    for m in _SHORT_DATE.finditer(folded):
        try:
            out.append(_dt.date(int(m.group(3)), _SHORT_MONTHS[m.group(1)], int(m.group(2))))
        except ValueError:
            continue
    return out


# ---------------------------------------------------------------------------
# Money
# ---------------------------------------------------------------------------

def parts_of_lead(lead):
    """The parts a lead supports, or () when neither its kind nor its check is in the tables."""
    parts = KIND_PARTS.get(lead.get('kind')) or CHECK_PARTS.get(lead.get('check')) or ()
    if lead.get('kind', '').startswith('reaching_') and lead.get('before_authority'):
        parts = tuple(sorted(set(parts) | {4}))     # money that reached them before the date the access began
    return parts


def _figures(lines, arrivals):
    """Each payment once: proof classes p0 to p2 counted, p3 beside, money out and money in kept apart."""
    out = dict(out=defaultdict(int), into=defaultdict(int), beside=defaultdict(int))
    counts = dict(out=0, into=0, beside=0)
    for line in lines:
        if line['id'] in arrivals:
            continue
        key = 'beside' if line.get('proof_class') == 'p3' else 'out' if line.get('direction') == 'debit' else 'into'
        out[key][line['currency']] += int(line['amount_minor'])
        counts[key] += 1
    return {k: dict(v) for k, v in out.items()}, counts


def _money_words(figures, counts):
    def total(values):
        return ' and '.join(money(v, c) for c, v in sorted(values.items()))
    bits = []
    if counts['out']:
        bits.append(f"{_many(counts['out'], 'payment')}, {total(figures['out'])}")
    if counts['into']:
        bits.append(f"{_many(counts['into'], 'deposit')}, {total(figures['into'])}")
    words = ' and '.join(bits) or 'No payment counted'
    if counts['beside']:
        words += (f". Not counted: {_many(counts['beside'], 'line')} whose statement figures do not prove "
                  f"{'it' if counts['beside'] == 1 else 'them'}, {total(figures['beside'])}")
    return words


_GROUP_ORDER = {'against': 0, 'from': 1, 'outside': 2, None: 3}


def money_items(leads):
    """(items, unplaced leads): one item per set of payments, whatever number of checks found it."""
    together, unplaced = {}, []
    for lead in leads:
        if not parts_of_lead(lead):
            unplaced.append(lead)
            continue
        together.setdefault(tuple(sorted(lead['transaction_ids'])), []).append(lead)
    items = []
    for ids, group in together.items():
        first = group[0]
        arrivals = {a for lead in group for a in lead.get('arrival_ids') or ()}
        figures, counts = _figures(first['lines'], arrivals)
        placed = min(group, key=lambda l: _GROUP_ORDER.get(l.get('group'), 3))
        explained = first['status'] == 'explained'
        parts = sorted({p for lead in group for p in parts_of_lead(lead)})
        decided = sorted({d['reason'] for d in (l.get('decision') for l in first['lines']) if d and d.get('reason')})
        items.append(dict(
            id=_item_id('money', *ids), parts=parts, kind='statement', kind_label=KIND_LABELS['statement'],
            colour='explained' if explained else 'ask', title=first['title'], words=_money_words(figures, counts),
            detail=first['explanation'], limitation=first['limitation'],
            found_by=[dict(lead_id=l['id'], check=l['check'], kind=l['kind'], label=l['check_label'], title=l['title'], why=l['explanation'])
                      for l in group],
            status=first['status'], counts=first['counts'], decided=decided,
            suggested=[dict(label=p['label'], words=p['words'], lines=len(p['line_ids'])) for p in first['proposals']],
            group=placed.get('group'), group_why=placed.get('group_why'), figures=figures,
            line_count=len(first['lines']), payment_ids=list(ids), arrival_ids=sorted(arrivals),
            lines=[slim(l) for l in first['lines']],
            first_date=min((l['date'] for l in first['lines'] if l.get('date')), default=None),
            last_date=max((l['date'] for l in first['lines'] if l.get('date')), default=None)))
    return items, unplaced


def slim(line):
    return dict(id=line['id'], date=line.get('date'), description=line.get('description') or '',
                amount_minor=str(line['amount_minor']), currency=line.get('currency'), direction=line.get('direction'),
                account_label=line.get('account_label'), page=line.get('page'),
                source_document_id=line.get('source_document_id'), proof_class=line.get('proof_class'))


# ---------------------------------------------------------------------------
# Who's who, suggestions, readings, the brief
# ---------------------------------------------------------------------------

def _entry(kind, ident, parts, title, words, *, colour='entered', sources=(), by=None, **extra):
    return dict(id=_item_id(kind, ident), parts=list(parts), kind=kind, kind_label=KIND_LABELS.get(kind, kind),
                colour=colour, title=title, words=words, sources=[s for s in sources if s], by=by, **extra)


def _doc_source(source, label=None):
    """A cited page of a produced file as a link."""
    if not source or not source.get('evidence_file_id'):
        return None
    page = source.get('page')
    return dict(cite=f"doc://{source['evidence_file_id']}" + (f'/{page}' if page else ''),
                label=label or f"{source.get('file') or 'the document'}" + (f', page {page}' if page else ''))


def _by(item):
    when = f" on {day_words(item['set_at'])}" if item.get('set_at') else ''
    return f"Entered by {item['set_by']}{when}" if item.get('set_by') else None


def statement_sources(statements, accounts):
    """{account id: a link to the first page of its first statement}, and the same by holder name."""
    by_account = {}
    for s in sorted(statements, key=lambda s: (s.get('period_start') or '', s['source_document_id'])):
        if not s.get('evidence_file_id') or s.get('account_id') in by_account:
            continue
        page = (s.get('lines') or [{}])[0].get('page') or 1
        period = ' to '.join(day_words(x) for x in (s.get('period_start'), s.get('period_end')) if x)
        by_account[s.get('account_id')] = dict(cite=f"doc://{s['evidence_file_id']}/{page}",
                                               label='the first statement' + (f' ({period})' if period else ''))
    return by_account


ROLE_TITLES = {'owner': 'Whose money it was', 'trusted': 'Trusted with it', 'beneficiary': 'Who else benefited'}


def matter_items(matter, *, accounts, statements, suggestions, readings, dossiers=(), brief=None):
    """The entries a person made on Who's who, with Loupe's open suggestions and readings (pure)."""
    from services.financial.leads import names_match
    from services.financial.matters import ACCOUNT_KINDS, AUTHORITY_KINDS, CADENCES, LIFE_EVENTS
    brief = brief or {}
    place = brief_grouper(brief)
    owners = _brief_owners(matter)
    labels = {str(a['id']): ' · '.join(x for x in (plain_name(a.get('holder')), a.get('label')) if x) for a in accounts}
    holders = {str(a['id']): a.get('holder') or '' for a in accounts}
    first_page = statement_sources(statements, accounts)
    by_suggestion = {s['id']: s for s in suggestions}
    owed = [o for o in matter.get('owed') or []]
    out = []

    def mark(item, words, parts=()):
        if place is not None:
            item['group'], item['group_why'] = place(words, parts)
            named = next((o for o in owners if names_match(plain_name(o), words)), None)
            if item['group'] == 'outside' and named:
                item['group'], item['group_why'] = 'from', f'Names {plain_name(named)}, whose money your brief says it was'
        return item

    for role in matter.get('roles') or []:
        name = (role.get('party') or {}).get('name') or ''
        mine = [a for a in matter.get('accounts') or [] if names_match(plain_name(name), holders.get(a['account_id']))]
        sources = [_doc_source(s) for s in role.get('sources') or []]
        sources += [dict(first_page[a['account_id']], label=f"{labels.get(a['account_id'])}: {first_page[a['account_id']]['label']}")
                    for a in mine if a['account_id'] in first_page]
        if role['role'] == 'owner' and not sources:
            pooled = [a['account_id'] for a in matter.get('accounts') or [] if a['kind'] == 'pooled']
            sources += [dict(first_page[a], label=f'{labels.get(a)}: {first_page[a]["label"]}') for a in pooled if a in first_page]
        suggestion = by_suggestion.get(role.get('suggestion_id') or '')
        lines = [slim(l) for l in ((suggestion or {}).get('evidence') or {}).get('lines') or []]
        words = role.get('label') or {'trusted': 'Had access to the money', 'beneficiary': 'Received money',
                                      'owner': 'The money was theirs'}[role['role']]
        dates = [day_words(role[k]) for k in ('effective_from', 'effective_to') if role.get(k)]
        item = _entry('entry', role['id'], (2,) if role['role'] == 'owner' else (1,), plain_name(name),
                      f"{ROLE_TITLES[role['role']]}." + (f' {words[:1].upper() + words[1:]}.' if role.get('label') else '')
                      + (f" {' to '.join(dates)}." if dates else ''),
                      sources=sources, by=_by(role), lines=lines,
                      line_count=((suggestion or {}).get('evidence') or {}).get('line_count') or len(lines),
                      dossiers=[d for d in dossiers if _same_person(name, d['name'])], opens_who=not sources and not lines)
        mark(item, name)
        if item.get('group') == 'outside' and role.get('brief_version'):
            item['group'], item['group_why'] = 'from', 'Entered from your brief'
        out.append(item)
    for account in matter.get('accounts') or []:
        ident = account['account_id']
        source = first_page.get(ident)
        out.append(mark(_entry('entry', ident + account['kind'], ACCOUNT_PARTS[account['kind']], labels.get(ident) or 'An account',
                               ACCOUNT_KINDS.get(account['kind'], 'An account') + '.', sources=[source], by=_by(account),
                               opens_who=source is None), holders.get(ident) or ''))
    for item in matter.get('authority') or []:
        kind = item['kind']
        if item.get('not_in_production'):
            out.append(_entry('entry', item['id'], AUTHORITY_PARTS[kind], AUTHORITY_KINDS[kind],
                              'Not counted: the document is not in the production, so no check uses it.', colour='not_counted',
                              by=_by(item), not_in_production=True, opens_who=True, group='outside' if place else None,
                              group_why='Your brief does not mention this' if place else None))
            continue
        bits = []
        if item.get('what'):
            bits.append(item['what'][:1].upper() + item['what'][1:])
        if kind == 'life_event':
            bits.append(LIFE_EVENTS.get(item.get('event'), 'An event'))
        if item.get('amount_minor') is not None:
            bits.append(('Up to ' if kind == 'allowed_gifts' else 'Under ' if kind == 'approval_limit' else '')
                        + money(item['amount_minor'], item.get('currency'))
                        + (f" {CADENCES.get(item['cadence'], '')}" if item.get('cadence') else ''))
        if item.get('habit_before_date'):
            bits.append('Gifts of the kind made before the date')
        dates = [day_words(item[k]) for k in ('date_from', 'date_to') if item.get(k)]
        words = ', '.join(bits + ([' to '.join(dates)] if dates else [])) + '.'
        same = [r for r in readings if READING_AUTHORITY.get(r['rule']) == kind and r['file_id'] == (item.get('source') or {}).get('evidence_file_id')
                and r['page'] == (item.get('source') or {}).get('page') and same_value(r['value'], item)]
        for r in same:
            r['entered'] = True
        quotes = [r['quote'] for r in same][:1]
        entry = _entry('document', item['id'], AUTHORITY_PARTS[kind], AUTHORITY_KINDS[kind], words,
                       sources=[_doc_source(item.get('source'))], by=_by(item), quote=quotes[0] if quotes else None,
                       allows=kind in ('allowed_pay', 'allowed_gifts', 'approval_limit'), date=item.get('date_from'))
        starts = sorted(d['date'] for d in brief.get('dates') or [])
        if place is not None:
            if kind == 'dates' and starts and item.get('date_from') and item['date_from'][:10] not in starts:
                entry['group'], entry['group_why'] = 'against', (f"The document gives {day_words(item['date_from'])}; your brief "
                                                                 f'gives {day_words(starts[0])}')
            else:
                mark(entry, f"{item.get('what') or ''} {_long(item.get('date_from'))} "
                            f"{money(item['amount_minor'], item.get('currency')) if item.get('amount_minor') else ''}")
        out.append(entry)
    for item in matter.get('connections') or []:
        suggestion = by_suggestion.get(item.get('suggestion_id') or '')
        evidence = (suggestion or {}).get('evidence') or {}
        source = item.get('source')
        out.append(mark(_entry('document' if source else 'statement', item['id'], RULE_PARTS.get(item['rule_id'], (4,)),
                               item['summary'], 'Confirmed from what the records print.',
                               sources=[_doc_source(source)] + _pages(evidence), by=_by(item), quote=item.get('quote'),
                               lines=[slim(l) for l in evidence.get('lines') or []],
                               line_count=evidence.get('line_count') or 0), item['summary']))
    if any(o.get('kind') in ('opening', 'entitlement') for o in owed):
        people = {o.get('id'): o for o in owed if o.get('kind') == 'owner'}
        docs = {}
        for o in owed:
            if o.get('source'):
                docs.setdefault((o['source']['evidence_file_id'], o['source'].get('page')), _doc_source(o['source']))
        entered = [o for o in owed if o.get('kind') in ('opening', 'entitlement')]
        out.append(mark(_entry('entry', 'owed', (2,), 'What the account owes each person',
                               f"{_many(len(people), 'person', 'people')} entered, with {_many(len(entered), 'amount')} from "
                               'documents. The month by month figures are on Follow the money.',
                               sources=list(docs.values()), opens_who=not docs),
                        ' '.join(str(o.get('name') or '') for o in people.values())))
    for s in suggestions:
        if s['status'] != 'open':
            continue
        evidence = s.get('evidence') or {}
        out.append(mark(_entry('statement', s['id'], RULE_PARTS.get(s['rule_id'], (4,)), s['summary'],
                               ' '.join(evidence.get('reasons') or []), colour='suggested', sources=_pages(evidence),
                               lines=[slim(l) for l in evidence.get('lines') or []], line_count=evidence.get('line_count') or 0,
                               limitation=evidence.get('limitation'), opens_who=True), s['summary']))
    for r in readings:
        if r.get('entered') or r['status'] == 'rejected' or (r['status'] == 'confirmed' and r['rule'] != 'check_image_pair'):
            continue            # entered or confirmed: the entry itself is listed above, with the page; rejected: kept below
        kind = 'check_image' if r['rule'] == 'check_image_pair' else 'document'
        out.append(mark(_entry(kind, r['key'], RULE_PARTS[r['rule']], r['summary'], '', colour='suggested' if r['status'] == 'open' else 'entered',
                               sources=[_doc_source(dict(evidence_file_id=r['file_id'], page=r['page'], file=r['file']))],
                               quote=r['quote'], reading=r), f"{r['summary']} {r['quote']}", RULE_PARTS[r['rule']]))
    for point in matter.get('brief_points') or []:
        if point.get('kind') != 'figure' or point.get('decision') not in ('confirmed', 'changed') or not _current(matter, point):
            continue
        value = point.get('value') or {}
        written = point.get('as_written') or {}
        if value.get('amount_minor') is None:
            continue
        out.append(_entry('brief', point['id'], BRIEF_PARTS['figure'], f"A figure to test: {money(value['amount_minor'], value.get('currency'))}",
                          'Not counted: your brief states it, the records have not confirmed it.', colour='not_counted',
                          quote=written.get('quote'), by=_by(point), opens_brief=True,
                          group='from', group_why='Your brief gives this figure'))
    return out


def merge_connections(money, entries):
    """A connection a person confirmed about exactly the payments of a money item is said on that item, not listed as a
    second one (pure)."""
    by_payments = {tuple(i['payment_ids']): i for i in money}
    out = list(money)
    for e in entries:
        ids = tuple(sorted(l['id'] for l in e.get('lines') or []))
        same = by_payments.get(ids) if e['kind'] == 'statement' and e['colour'] == 'entered' and ids and e['line_count'] == len(ids) else None
        if same is None:
            out.append(e)
            continue
        same.setdefault('confirmed', []).append(dict(title=e['title'], by=e['by']))
        same['parts'] = sorted(set(same['parts']) | set(e['parts']))
    return out


def _long(iso):
    try:
        d = _dt.date.fromisoformat(str(iso)[:10])
    except ValueError:
        return ''
    return f"{d.day} {d.strftime('%B')} {d.year}"


def _brief_owners(matter):
    return [((p.get('value') or {}).get('party') or {}).get('name') for p in matter.get('brief_points') or []
            if p.get('kind') == 'owner' and p.get('decision') in ('confirmed', 'changed') and _current(matter, p)
            and ((p.get('value') or {}).get('party') or {}).get('name')]


def _current(matter, point):
    versions = matter.get('brief_versions') or []
    return not versions or point.get('brief_version') in (None, versions[-1]['version'])


def _pages(evidence):
    out = []
    for p in evidence.get('pages') or []:
        if p.get('evidence_file_id'):
            out.append(dict(cite=f"doc://{p['evidence_file_id']}/{p.get('page') or 1}",
                            label=f"{p.get('account_label') or 'the statement'}" + (f" ({p['period']})" if p.get('period') else ''),
                            text=p.get('text')))
    return out


def same_value(reading, entry):
    """A reading says what the entry already records (the same date, amount or kind of gift)."""
    for key in ('date_from', 'amount_minor', 'cadence', 'event'):
        if reading.get(key) is not None and str(reading[key])[:10] != str(entry.get(key) or '')[:10]:
            return False
    return True


def _same_person(a, b):
    from services.financial.leads import _name_words
    one, two = _name_words(plain_name(a)), _name_words(plain_name(b))
    return bool(one) and one == two


# ---------------------------------------------------------------------------
# What to look for
# ---------------------------------------------------------------------------

def look_for(matter, items, hits, kinds, *, questions=(), accounts=()):
    """Cards for what each part lacks (pure). Each names the record that would answer it, with the words to search for
    and, where payments raise the question, the payments and days to put to Corroborate."""
    roles = defaultdict(list)
    for r in matter.get('roles') or []:
        roles[r['role']].append(plain_name((r.get('party') or {}).get('name')))
    who = first_name(roles['trusted'][0]) if roles['trusted'] else 'the person trusted with it'
    full = roles['trusted'][0] if roles['trusted'] else ''
    owner = first_name(roles['owner'][0]) if roles['owner'] else 'the owner'
    owners_full = roles['owner'][0] if roles['owner'] and not roles['owner'][0][:1].islower() else ''
    authority = [a for a in matter.get('authority') or [] if not a.get('not_in_production')]
    has = {a['kind'] for a in authority}
    account_kinds = defaultdict(list)
    for a in matter.get('accounts') or []:
        account_kinds[a['kind']].append(a['account_id'])
    rules = {part: {r['rule'] for h in hits.get(part) or [] for r in h['rules'] if r['part'] == part} for part in PARTS}
    held = {k['kind'] for k in kinds if k.get('items')}
    interview = 'interview' in held or any('interview' in fold(h['title'] + ' ' + h['words']) for p in hits.values() for h in p)
    money_by = defaultdict(list)
    for i in items:
        if i['kind'] == 'statement' and i.get('found_by'):
            for f in i['found_by']:
                money_by[f['check']].append(i)
    out = []

    def add(part, key, text, record, search, *, about=(), lines=None, from_brief=False, quote=None):
        payments, days = [l['id'] for l in lines or ()], [l['date'] for l in lines or () if l.get('date')]
        for i in about:
            payments += [p for p in i['payment_ids'] if p not in set(i.get('arrival_ids') or ())]
            days += [d for d in (i.get('first_date'), i.get('last_date')) if d]
        payments = list(dict.fromkeys(payments))
        out.append(dict(id=_item_id('look', part, key), key=key, part=part, text=text, record=record, searches=[w for w in dict.fromkeys(' '.join(x.split()) for x in search.split('|')) if w],
                        from_brief=from_brief, quote=quote, payment_ids=payments,
                        date_from=min(days) if days else None, date_to=max(days) if days else None))

    # 1 Trusted with it
    if not roles['trusted']:
        add(1, 'nobody', 'Nobody is recorded as trusted with the money.',
            "an appointment, employment letter, engagement letter or the bank's signature card", 'power of attorney|appointed|employment letter|signature card')
    if 'dates' not in has:
        add(1, 'start', f'No document entered here fixes the date {_possessive(who)} access began.',
            "the power of attorney, appointment or employment letter, at the page with its date, or the bank's signature card",
            'power of attorney|appointed|employment letter|start date')
    if 'signatory' not in rules[1]:
        add(1, 'signatory', f"No record found shows who could sign on {_possessive(owner)} accounts.",
            "the bank's signature cards or mandates, and the online access record", 'signature card|authorized signer|signatory|online access')
    # 2 Belonged to someone else
    if not roles['owner']:
        add(2, 'owner', 'Nobody is recorded as the person the money belonged to.',
            'the account opening forms or the first statement of each account', 'account holder|account opening')
    elif not owners_full and account_kinds['pooled']:
        add(2, 'owner-names', f'The owner is entered as "{roles["owner"][0]}", not by name.',
            "the client ledger or settlement statements that name each person", 'client ledger|settlement statement')
    if not (account_kinds['owner'] or account_kinds['pooled'] or account_kinds['joint']):
        add(2, 'accounts', "No account is marked as holding the owner's money.", 'the statements that print the owner as holder',
            f'account holder|{owners_full}')
    unmarked = [a for a in accounts if str(a['id']) not in {x for v in account_kinds.values() for x in v}]
    if unmarked:
        add(2, 'unmarked', f"{_many(len(unmarked), 'account')} in the case {'is' if len(unmarked) == 1 else 'are'} not marked as anyone's on "
            "Who's who, so no check reads " + ('it.' if len(unmarked) == 1 else 'them.'), 'the printed holder on each statement', 'account holder')
    if account_kinds['joint'] and not (rules[2] & {'holder'} and 'document' in {h['kind'] for h in hits.get(2) or []}):
        add(2, 'joint', 'No document found says why the account in several names was opened or whose money was meant to be in it.',
            "the bank's account opening form and any letter about it", 'joint account|account opening')
    if account_kinds['pooled'] and not matter.get('owed'):
        add(2, 'owed', 'What each person is owed from the shared account is not entered.', 'the client ledger and settlement statements',
            'settlement statement|client ledger|net to client')
    # 3 Taken as their own
    cash = [i for i in money_by['cash'] + money_by['after_event'] + money_by['after_end'] if any(_CASH.search(l['description']) for l in i['lines'])]
    cash = list({i['id']: i for i in cash}.values())
    if cash:
        add(3, 'cash', 'Who took the cash is not on the statements.',
            'messages, interviews, bank camera or location records for those days', 'cash|withdrawal|took out', about=cash)
    arrivals = [i for i in money_by['no_source'] if any(f['kind'] == 'deposit_no_source' for f in i['found_by'])]
    if arrivals:
        count = len({p for i in arrivals for p in i['payment_ids']})
        add(3, 'no-source', f"Where {_many(count, 'deposit')} into {_possessive(who)} accounts came from is not on the statements.",
            'deposit slips, receipt books, cash count sheets or messages for those days', 'deposit slip|receipt book|cash count|cash takings', about=arrivals)
    checks = list({l['id']: l for i in items if i['kind'] == 'statement' and i.get('found_by') for l in i['lines']
                   if l.get('direction') == 'debit' and _CHECK.match(l['description'])}.values())
    if checks and not any(i['kind'] == 'check_image' for i in items):
        add(3, 'check-images', f"The statements do not print who {_many(len(checks), 'check')} {'was' if len(checks) == 1 else 'were'} made out to.",
            'the images of the checks, front and back', 'pay to the order of|check image|cancelled check', lines=checks)
    one_off = [i for i in money_by['paid_for'] if any(f['title'] and i['line_count'] == 1 for f in i['found_by'])]
    if one_off and 'property' not in rules[3]:
        add(3, 'property', 'Who kept what was bought is not on the statements.', 'the bill of sale, title or delivery note, and photos',
            'bill of sale|title|delivered', about=one_off)
    if 'owner' in account_kinds and not any(i['kind'] == 'statement' and 3 in i['parts'] and i['colour'] == 'ask' for i in items):
        add(3, 'no-lead', 'No check lists money that reached the person trusted with it or paid for them.',
            'statements of their own accounts for the same months', f'{full}')
    # 4 Without permission and on purpose
    proposed = {i['reading']['rule'] for i in items if i.get('reading') and i['colour'] == 'suggested'}
    if 'allowed_gifts' not in has and 'doc_gifts' not in proposed:
        add(4, 'permission', f'No document entered here says whether {who} could use any of this money for themselves.',
            'the page of the power of attorney, trust, agreement or policy that says so', 'gift|allowed|permission|personal use')
    if 'allowed_pay' not in has and 'doc_agreed_pay' not in proposed:
        add(4, 'pay', f'No document entered here says what {who} was to be paid.', 'the care agreement, employment letter, fee terms or minutes',
            'salary|agreed pay|fee|a month')
    if any(i for i in items if i['kind'] == 'statement' and i['colour'] != 'suggested' and 'new address' in i['title']):
        add(4, 'address', 'The statements do not say who asked for them to go to a new address.', "the bank's change of address request",
            'change of address|new address|care of')
    if not interview:
        add(4, 'agreement', f'No interview found says what {owner} knew or agreed to.',
            f"an interview with {'the people who run ' if _BUSINESS.search(owner) else ''}{owner}, or with someone who knew the arrangement",
            f'interview|agreed|{owners_full}')
    if 'hiding' not in rules[4] and 'altered' not in rules[4]:
        add(4, 'hiding', 'No message or document found asks to keep anything quiet or changes a record.',
            'messages, emails and original documents for the dates of the largest payments', 'delete this|do not tell|don\'t tell|between us')
    texts = {'permission': (f'Your brief asks whether {who} was allowed to use the money.',
                            'the document that sets what was allowed, and what the witnesses say', 'permission|allowed|personal use'),
             'agreement': (f'Your brief asks whether {owner} agreed to how the money was used.',
                           f'what {owner} and the witnesses say, and any message from them', f'agreed|consent|{owners_full}'),
             'capacity': (f'Your brief asks whether {owner} could understand and agree.',
                          'medical records and the people who saw them at the time', 'capacity|doctor|assessment|confused'),
             'intent': (f'Your brief asks what {who} meant to do.', 'messages, notes and interviews', f'{full}')}
    for q in questions:
        topic = {'consent': 'agreement'}.get(q.get('topic'), q.get('topic'))     # the brief's word for it
        same = next((c for c in out if c['key'] == topic), None)
        if same is not None:                    # the same question, raised by both: one card, marked as the brief's too
            same.update(from_brief=True, quote=q.get('quote'))
        elif topic in texts:
            add(4, topic, *texts[topic], from_brief=True, quote=q.get('quote'))
        else:
            add(4, 'brief:' + str(q['id']), q.get('question') or 'A question your brief asks that statements cannot answer.',
                'a document or a witness', owners_full, from_brief=True, quote=q.get('quote'))
    return out


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

def status_of(part, items, hits, cards):
    """"found", "against" (evidence found and some against) or "nothing" with what to look for, and the counts by kind
    (pure). Suggestions are counted apart: they are not evidence until a person confirms them."""
    evidence = [i for i in items if i['colour'] in ('ask', 'explained', 'entered')]
    by_kind = defaultdict(int)
    cited = {s.get('cite') for i in evidence if i['kind'] == 'document' for s in i.get('sources') or []}
    for i in evidence:
        by_kind[i['kind_label']] += 1
    fresh = [h for h in hits if h.get('cite') not in cited or not h.get('cite')]     # a page already cited counts once
    for h in fresh:
        by_kind[h['kind_label']] += 1
    against = []
    explained = sum(1 for i in evidence if i['colour'] == 'explained')
    if explained:
        against.append(f"{_many(explained, 'item')} explained, with the reason on each")
    allows = sum(1 for i in evidence if i.get('allows')) if part == 4 else 0
    if allows:
        against.append(f"{_many(allows, 'document')} that allowed some payments")
    brief = sum(1 for i in evidence + list(hits) if i.get('group') == 'against')
    if brief:
        against.append(f"{_many(brief, 'item')} against your brief")
    total = len(evidence) + len(fresh)
    suggested = sum(1 for i in items if i['colour'] == 'suggested')
    counts = [dict(label=k, count=v) for k, v in by_kind.items()]
    if not total:
        words = 'Nothing yet' + (f': look for {cards[0]["record"]}.' if cards else '.')
        return dict(key='nothing', words=words, total=0, by_kind=[], against=[], suggested=suggested)
    return dict(key='against' if against else 'found', words='Evidence found and some against' if against else 'Evidence found',
                total=total, by_kind=counts, against=against, suggested=suggested)


# ---------------------------------------------------------------------------
# The board
# ---------------------------------------------------------------------------

_COLOUR_ORDER = {'entered': 0, 'ask': 1, 'explained': 2, 'suggested': 3, 'not_counted': 4}


def board(items, hits_by_part, cards):
    """The four columns (pure): every item and every hit in each part it supports, one id wherever it shows."""
    parts = []
    for part, heading in PARTS.items():
        mine = sorted((i for i in items if part in i['parts']), key=lambda i: _COLOUR_ORDER[i['colour']])
        hits = hits_by_part.get(part) or []
        look = [c for c in cards if c['part'] == part]
        parts.append(dict(part=part, heading=heading, status=status_of(part, mine, hits, look), look_for=look,
                          item_ids=[i['id'] for i in mine], evidence=hits))
    return parts


def page_hits(hits, *, grouped, limit=PAGE):
    """The first ``limit`` hits of each group (or of the list, with no brief) and every group's full count."""
    if not grouped:
        return [dict(group=None, count=len(hits), hits=hits[:limit])]
    return [dict(group=g, count=sum(1 for h in hits if h.get('group') == g),
                 hits=[h for h in hits if h.get('group') == g][:limit]) for g in GROUPS]


def _brief_questions(session, case_id, matter):
    """What the brief asks that statements cannot answer, from the reading of the current version."""
    from services.financial.matter_brief import brief_view
    if not matter.get('brief'):
        return []
    view = brief_view(session, case_id=case_id, matter_id=matter['id'], with_matches=False)
    reading = view.get('reading') or {}
    if not reading.get('current'):
        return []
    return [i for i in reading.get('items') or [] if i['kind'] == 'cannot_answer'
            and (i.get('decision') or {}).get('decision') != 'dropped']


def _dossiers(session, case_id):
    from sqlalchemy import select
    from postgres.models.case_profile import CaseProfile as P
    rows = session.execute(select(P.id, P.display_name).where(P.case_id == case_id, P.archived_at.is_(None))
                           .order_by(P.display_name, P.id)).all()
    return [dict(id=str(r.id), name=r.display_name) for r in rows]


def _corroborate_items(session, case_id, items, account_parts, place):
    """Corroborate answers about this matter's payments or accounts: each opens on its answer (parts from what it
    weighed)."""
    from sqlalchemy import select
    from postgres.models.case_selection import CaseSelection as S
    from postgres.models.relation_run import RelationRun as R
    block = R.result['corroboration']
    rows = session.execute(select(R.selection_id, S.members, block['question'], block['level'], R.created_at)
                           .join(S, S.id == R.selection_id).where(R.case_id == case_id, R.status == 'done', S.case_id == case_id)
                           .order_by(R.created_at.desc()).limit(MAX_RESULTS)).all()
    parts_of = defaultdict(set)
    for i in items:
        for p in i.get('payment_ids') or ():
            parts_of[p] |= set(i['parts'])
    parts_of.update({k: set(v) for k, v in account_parts.items()})
    out, seen = [], set()
    for selection_id, members, question, level, created in rows:
        if selection_id in seen or not isinstance(question, dict):
            continue
        seen.add(selection_id)
        parts = set().union(*(parts_of.get(str(m.get('id')), set()) for m in members or [] if isinstance(m, dict)), set())
        if not parts:
            continue
        level = level if isinstance(level, dict) else {}
        item = _entry('corroborate', str(selection_id), sorted(parts), question.get('text') or 'A question put to Corroborate',
                      level.get('sentence') or level.get('name') or 'Answered by rules over the records.',
                      by=f'Asked on {day_words(created.isoformat())}' if created else None,
                      sources=[dict(href=f'/cases/{case_id}/corroborate?q={selection_id}&tab=ask', label='the Corroborate answer')])
        if place is not None:
            item['group'], item['group_why'] = place(question.get('text') or '', parts)
        out.append(item)
    return out


def stated_items(view, place=None, money_found=()):
    """Each line of the stated loss with what the records say about it (services.financial.stated_loss), as one item of
    part 3. The line is shown as stated; its verdicts, reasons and payments are that unit's own. Against the brief it goes
    by its words, and where they say nothing, with the lead that holds all its payments (pure)."""
    out = []
    for line in view.get('lines') or []:
        parts = line['parts']
        tones = {p['tone'] for p in parts}
        colour = ('ask' if 'ask' in tones else 'explained' if tones == {'explained'} else 'suggested' if 'suggests' in tones
                  else 'not_counted')
        rows = {l['id']: l for p in parts for l in p['lines']}
        sources = {(p['source']['evidence_file_id'], p['source']['page']): p['source'] for p in parts if p.get('source')
                   and p['source'].get('evidence_file_id')}
        sums = {}
        for p in parts:
            sums[(p['label'], p['currency'])] = sums.get((p['label'], p['currency']), 0) + int(p['amount_minor'])
        item = _entry('stated', line['stated_id'], STATED_PARTS, f"Stated: {line['text']}, {money(line['amount_minor'], line['currency'])}",
                      '; '.join(f'{label}: {money(minor, currency)}' for (label, currency), minor in sums.items()) + '.', colour=colour,
                      sources=[_doc_source(x) for x in sources.values()], opens_total=True)
        item.update(detail=' '.join(dict.fromkeys(p['reason'].rstrip('.') + '.' for p in parts if p.get('reason'))),
                    lines=[slim(l) for l in rows.values()],
                    line_count=max([len(rows)] + [p['count'] for p in parts]),
                    payment_ids=list(rows), first_date=min((l['date'] for l in rows.values() if l.get('date')), default=None),
                    last_date=max((l['date'] for l in rows.values() if l.get('date')), default=None))
        if place:
            item['group'], item['group_why'] = place(line['text'], STATED_PARTS)
            same = next((m for m in money_found if rows and m.get('group') in ('from', 'against') and set(rows) <= set(m['payment_ids'])), None)
            if item['group'] == 'outside' and same:
                item['group'], item['group_why'] = same['group'], same['group_why']
        out.append(item)
    return out


def _build(session, *, case_id, matter_id):
    from services.financial import leads as L, matters as M
    from services.financial.evidence_parts import evidence_view
    from services.financial.matter_suggestions import payments_read_once, statement_headers, suggestions_view
    notes = []
    with payments_read_once():
        review = L.review(session, case_id=case_id, matter_id=matter_id, coverage=False, max_lines=10 ** 9)
        row = M._matter(session, case_id, matter_id)
        matter = M.matter_view(session, case_id, row)
        place = brief_grouper(review['brief'])
        evidence = evidence_view(session, case_id=case_id, matter_id=matter_id, limit=None, leads=review['leads'], grouper=place)
        suggestions = suggestions_view(session, case_id=case_id, rebuild=False)['suggestions']
        accounts = L.case_account_holders(session, case_id)
        statements = statement_headers(session, case_id)
    items, unplaced = money_items(review['leads'])

    def optional(what, fn, fallback):
        try:
            with session.begin_nested():
                return fn()
        except Exception as exc:  # noqa: BLE001 - the rest of the page still shows; the page says what is missing
            logger.warning('case_parts: %s not read: %s', what, exc)
            notes.append(f'{what} could not be read just now, so they are not listed.')
            return fallback
    dossiers = optional('Dossiers', lambda: _dossiers(session, case_id), [])
    questions = optional('The questions your brief asks', lambda: _brief_questions(session, case_id, matter), [])
    readings = evidence['readings']['items']
    items = merge_connections(items, matter_items(matter, accounts=accounts, statements=statements, suggestions=suggestions, readings=readings,
                          dossiers=dossiers, brief=review['brief']))
    account_parts = {a['account_id']: ACCOUNT_PARTS[a['kind']] for a in matter.get('accounts') or []}
    if matter.get('stated'):
        from services.financial.stated_loss import verdicts_view
        items += optional('The stated loss', lambda: stated_items(verdicts_view(session, case_id=case_id, matter_id=matter_id), place,
                                                                    [i for i in items if i.get('found_by')]), [])
    items += optional('Corroborate answers', lambda: _corroborate_items(session, case_id, items, account_parts, place), [])
    hits = {p['part']: p['hits'] for p in evidence['parts']}
    cards = look_for(matter, items, hits, evidence['kinds'], questions=questions, accounts=accounts)
    for card in cards:
        card['account_ids'] = [a['account_id'] for a in matter.get('accounts') or []
                               if a['kind'] in (('trusted_own', 'trusted_control') if card['part'] in (1, 3) else ('owner', 'joint', 'pooled'))]
    return dict(matter=matter, review=review, evidence=evidence, items=items, unplaced=unplaced, cards=cards,
                parts=board(items, hits, cards), notes=notes + evidence['notes'], accounts=accounts)


def case_view(session, *, case_id, matter_id):
    """The case, part by part, for one matter. Read-only. Lists of evidence carry their first page and full count."""
    started = time.monotonic()
    b = _build(session, case_id=case_id, matter_id=matter_id)
    grouped = bool(b['review']['brief']['active'])
    for p in b['parts']:
        p['evidence_count'] = len(p['evidence'])
        p['evidence'] = page_hits(p['evidence'], grouped=grouped)
    items = {}
    for i in b['items']:
        lines = i.get('lines') or []
        items[i['id']] = dict(i, lines=lines[:MAX_LINES], line_count=max(i.get('line_count') or 0, len(lines)))
    ev = b['evidence']
    not_filed = ev['not_filed']['hits']
    return dict(case_id=str(case_id), matter_id=str(b['matter']['id']), matter_title=b['matter'].get('title'),
                groups=GROUPS if grouped else None, parts=b['parts'], items=items,
                unplaced=[dict(id=l['id'], title=l['title'], check_label=l['check_label']) for l in b['unplaced']],
                not_filed=dict(count=len(not_filed), hits=not_filed[:PAGE]),
                rejected_readings=[r for r in ev['readings']['items'] if r['status'] == 'rejected'],
                searches=ev['searches'], searches_from_brief=ev['searches_from_brief'], kinds=ev['kinds'], rules=ev['rules'],
                total=ev['total'], notes=b['notes'], reading_limitation=ev['readings']['limitation'],
                sentence=FIXED_SENTENCE, seconds=round(time.monotonic() - started, 2))


def evidence_page(session, *, case_id, matter_id, part, group=None, offset=0, limit=PAGE):
    """More hits of one part (0: not filed), of one group against the brief when there is one."""
    from services.financial import leads as L
    from services.financial.evidence_parts import evidence_view
    review = L.review(session, case_id=case_id, matter_id=matter_id, coverage=False, max_lines=1)
    ev = evidence_view(session, case_id=case_id, matter_id=matter_id, limit=None, leads=review['leads'],
                       grouper=brief_grouper(review['brief']))
    hits = ev['not_filed']['hits'] if part == 0 else next(p['hits'] for p in ev['parts'] if p['part'] == part)
    if group is not None and part:
        hits = [h for h in hits if h.get('group') == group]
    return dict(part=part, group=group, offset=offset, count=len(hits), hits=hits[offset:offset + limit])
