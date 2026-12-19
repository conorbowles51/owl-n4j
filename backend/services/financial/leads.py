"""Leads: one review list, explanations against the authority, three groups (fraud plan U2).

The Review step of the Embezzlement review lists every lead the checks raise for a matter. A lead is never a
finding: it carries its check, its reason in words, the check's limitation and the payments behind it, each of which
opens on its printed statement line.

What this module adds to the leads the checks return (services.financial.lead_checks):

* **Decisions**, a person's only: explained (with the reason and, where it rests on one, the authority item),
  unexplained, or needs a record (which). A decision is about payments, so one decision can cover a group, and it
  follows a corrected payment to its replacement; the lead then says its lines changed since the decision. Rows are
  only added (``FinancialLeadDecision``).
* **Proposals** Loupe makes and never applies: agreed pay or an allowed payment (amount and cadence of an authority
  item), a reimbursement (the trusted person's own statement shows a payment of the same amount to one of the
  owner's payees within 14 days before), a gift matching the owner's habit before the date (the same amount in the
  same form before the date the access began). Each proposal shows its basis and its lines. A mark, not a proposal:
  a payment to the trusted person before the date the access began.
* **Groups against the brief.** With confirmed points of the brief, each lead sits in exactly one of three groups of
  equal weight, with the rule that placed it: from your brief, found outside your brief, against your brief. The
  group is computed when the list is read and stored nowhere, so a lead's id, payments and decisions never depend on
  the brief, and with no brief there is one list.

Every check runs on the whole production whatever the brief says; the brief is read only to place a lead in a group.
Payments are read as the working ledger counts them (services.financial.matter_suggestions.current_payments): only
corrected values, set-aside rows out.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import importlib
import json
import re
import time
import uuid
from collections import defaultdict

from sqlalchemy import select

from postgres.models.financial_matters import FinancialLeadDecision
from services.financial import matters as M
from services.financial.lead_checks import CHECKS

DECISIONS = {'explained': 'Explained', 'unexplained': 'Unexplained', 'needs_record': 'Needs a record',
             'reopened': 'Back on the open list'}
PAIR_WINDOW_DAYS = 7          # an owner payment and its arrival in the trusted person's account
REIMBURSE_WINDOW_DAYS = 14    # their own payment to one of the owner's payees, before the repayment
MAX_LINES_IN_LIST = 100       # payments per lead in the list; the rest open page by page
MAX_LEADS = 2000              # leads per matter in one answer; more is refused with words, never clipped
LIMITATION_PAIR = ('Paired by exact amount within 7 days either side, one payment to one arrival. A transfer that was '
                   'rounded, split or merged with other money is not paired here; Follow the money traces those.')

CASH_WORDS = re.compile(r'\b(ATM|CASH|WITHDRAWAL)\b', re.I)
CHECK_WORDS = re.compile(r'^\s*(CHECK|CHEQUE|CHK)\s*#?\s*\d+\s*$', re.I)
GENERIC = {'ACH', 'DEBIT', 'CREDIT', 'ONLINE', 'PMT', 'PAYMENT', 'CARD', 'POS', 'PURCHASE', 'WEB', 'TRANSFER', 'TO',
           'FROM', 'XFER', 'BILL', 'PAY', 'AUTOPAY', 'RECURRING', 'THE', 'AND', 'OF', 'INCL', 'REF', 'ID', 'NO'}


class LeadError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Reading the matter and the ledger
# ---------------------------------------------------------------------------

def _day(iso):
    return _dt.date.fromisoformat(iso) if iso else None


def _money(minor, currency):
    from services.financial.judgements import money
    return money(int(minor), currency or '')


def _fmt_date(iso):
    d = _day(iso)
    return f'{d.day} {d.strftime("%b %Y")}' if d else 'an unknown date'


def payee_words(description):
    """The words of a printed description that name the other side: digits, masked numbers and payment-type words
    removed. Two lines share a payee when one's words hold all of the other's (two words at least)."""
    words = [w for w in re.findall(r"[A-Z][A-Z'&-]*", (description or '').upper()) if w not in GENERIC and len(w) > 1
             and not w.startswith('XXXX')]
    return tuple(words)


def _same_payee(a, b):
    a, b = set(a), set(b)
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    return len(small) >= 2 and small <= big


def _name_words(name):
    return {w for w in re.findall(r"[a-z][a-z'-]+", re.sub(r'\([^)]*\)', ' ', (name or '').casefold())) if len(w) > 1}


def names_match(brief_name, printed):
    """A name from the brief matches a holder when every word of it is in the holder's name ("Dale" and "Dale
    Prentiss"); a match is shown with the rule, never used to merge two people."""
    want, have = _name_words(brief_name), _name_words(printed)
    return bool(want) and want <= have


# A brief's date contradicts money that arrived before it only when it says when the access began ("power of attorney
# on 14 March 2025", "since May 2025", "took over the books in 2023"). A date the brief measures at ("how much the
# trust was short on 31 December 2025") or an event ("moved into a care home in June") says nothing about money
# before it. The reading gives each date what it marks; these words pick out the start of access.
_ACCESS_WORDS = re.compile(r'\b(power of attorney|attorney in fact|access|took over|taken over|in charge|handled|handles|'
                           r'handling|appointed|named (?:as )?(?:her|his|their)? ?(?:agent|trustee|executor|guardian)|'
                           r'trustee|guardian|conservator|bookkeeper|signatory|signer)\b', re.I)
_START_WORDS = re.compile(r'\b(since|starting|started|began|beginning)\b', re.I)
_START_OF_DATE = re.compile(r'(since|starting|from|after)\b', re.I)     # "since May 2025", "from 1 March"


def _marks_access_start(point):
    written = point.get('as_written') or {}
    if written.get('role'):
        # The reading says what the date marks ('short on 31 December' is as_of); the word list is for points read
        # before roles existed.
        return written['role'] == 'access_start'
    what = written.get('what') or ''
    quote = written.get('quote') or ''
    date_text = written.get('date_text') or (point.get('value') or {}).get('date_text') or ''
    return bool(_ACCESS_WORDS.search(what) or _ACCESS_WORDS.search(quote)
                or _START_OF_DATE.match(date_text.strip()) or _START_WORDS.search(quote))


def context(matter, accounts):
    """What the checks and proposals read from the matter: account kinds, holders, the date the access began, the
    allowed payments and gifts (each with its document), and the confirmed points of the brief."""
    kinds = {a['account_id']: a['kind'] for a in matter.get('accounts') or []}
    holders = {a['id']: a.get('holder') or '' for a in accounts}
    labels = {a['id']: a.get('label') or 'An account' for a in accounts}
    authority = [a for a in matter.get('authority') or [] if not a.get('not_in_production')]
    starts = sorted(a['date_from'] for a in authority if a['kind'] == 'dates' and a.get('date_from'))
    # Only the current version of the brief places leads: points confirmed on an earlier version are history.
    versions = matter.get('brief_versions') or []
    current = versions[-1]['version'] if versions else None
    points = [p for p in matter.get('brief_points') or [] if p.get('decision') in ('confirmed', 'changed')
              and (current is None or p.get('brief_version') in (None, current))]
    people = [p['value']['party']['name'] for p in points
              if p['kind'] in ('trusted', 'beneficiary') and (p.get('value') or {}).get('party')]
    brief_dates = [dict(date=p['value']['date'], text=(p.get('as_written') or {}).get('date_text') or p['value'].get('date_text'))
                   for p in points if p['kind'] == 'date' and (p.get('value') or {}).get('date') and _marks_access_start(p)]
    figures = [dict(amount_minor=int(p['value']['amount_minor']), currency=p['value'].get('currency'))
               for p in points if p['kind'] == 'figure' and (p.get('value') or {}).get('amount_minor') is not None]
    # The people Who's who records as trusted: an account marked as theirs or under their control reaches them,
    # whatever name its statements print (a firm's operating account under the lawyer's control).
    trusted_names = [r['party']['name'] for r in matter.get('roles') or []
                     if r.get('role') == 'trusted' and (r.get('party') or {}).get('name')]
    return dict(
        kinds=kinds, holders=holders, labels=labels, trusted_names=trusted_names,
        owner={k for k, v in kinds.items() if v in ('owner', 'pooled')},
        joint={k for k, v in kinds.items() if v == 'joint'},
        trusted={k for k, v in kinds.items() if v in ('trusted_own', 'trusted_control')},
        start=starts[0] if starts else None,
        start_item=next((a for a in authority if a['kind'] == 'dates' and a.get('date_from') == (starts[0] if starts else None)), None),
        pay=[a for a in authority if a['kind'] == 'allowed_pay'],
        gifts=[a for a in authority if a['kind'] == 'allowed_gifts'],
        brief=dict(active=bool(points), people=people, dates=brief_dates, figures=figures))


def pairs_to_trusted(rows, ctx):
    """Payments out of the owner's accounts (and accounts held in several names, still holding her money) that arrive
    in an account of the trusted person: exact amount and currency, at most 7 days apart either way (a check is often
    deposited before it clears; a check pairs only with a credit that reads as a deposit), one payment to one
    arrival, nearest first. Cash is never paired: who took it is not
    on a statement. {debit id: credit row}."""
    sources = ctx['owner'] | ctx['joint']
    credits = defaultdict(list)
    for r in rows:
        if r['account_id'] in ctx['trusted'] and r['direction'] == 'credit' and r['chronology_date'] \
                and not CASH_WORDS.search(r['description']):
            credits[(r['currency'], r['amount_minor'])].append(r)
    used, out = set(), {}
    debits = [r for r in rows if r['account_id'] in sources and r['direction'] == 'debit' and r['chronology_date']
              and not CASH_WORDS.search(r['description'])]
    from services.financial.matter_suggestions import reads_as_check_deposit
    for d in sorted(debits, key=lambda r: (r['chronology_date'], r['key'])):
        day = _day(d['chronology_date'])
        is_check = bool(CHECK_WORDS.match(d['description'] or ''))
        best = None
        for c in credits.get((d['currency'], d['amount_minor']), ()):
            if c['key'] in used or c['account_id'] == d['account_id']:
                continue
            if is_check and not reads_as_check_deposit(c['description']):
                continue        # a check arrives as a deposit, never as a Zelle, wire or transfer
            gap = abs((_day(c['chronology_date']) - day).days)
            if gap <= PAIR_WINDOW_DAYS and (best is None or gap < best[0]):
                best = (gap, c)
        if best:
            used.add(best[1]['key'])
            out[d['key']] = best[1]
    return out


def lead_id(kind, ids):
    return hashlib.sha256(json.dumps([kind, sorted(ids)]).encode()).hexdigest()


def make_lead(kind, title, lines, *, explanation, limitation, to_account_ids=(), to_names=(), **extra):
    lines = sorted(lines, key=lambda r: (r['chronology_date'] or '', r['key']))
    currency = lines[0]['currency'] if lines else ''
    return dict(id=lead_id(kind, [r['key'] for r in lines]), kind=kind, title=title,
                transaction_ids=[r['key'] for r in lines],
                amount_minor=str(sum(r['amount_minor'] for r in lines)), currency=currency,
                explanation=explanation, limitation=limitation, to_account_ids=sorted(set(to_account_ids)),
                to_names=sorted(set(to_names)), account_ids=sorted({r['account_id'] for r in lines}),
                first_date=lines[0]['chronology_date'] if lines else None,
                last_date=lines[-1]['chronology_date'] if lines else None, **extra)


# ---------------------------------------------------------------------------
# U2's own checks (each switched on by a fact entered from a document)
# ---------------------------------------------------------------------------

def _payments_to_trusted_leads(kind, rows, ctx, pairs, title_word, explanation):
    by = defaultdict(list)
    index = {r['key']: r for r in rows}
    for debit_id, credit in pairs.items():
        before = bool(ctx['start'] and index[debit_id]['chronology_date'] < ctx['start'])
        by[(credit['account_id'], before)].append(index[debit_id])
    leads = []
    for (to_account, before), lines in sorted(by.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        who = ctx['holders'].get(to_account) or ctx['labels'].get(to_account, 'the trusted person')
        when = (f', before {_fmt_date(ctx["start"])}, when the access began' if before else
                f', from {_fmt_date(ctx["start"])}' if ctx['start'] else '')
        leads.append(make_lead(kind, f'{title_word} {who} into {ctx["labels"].get(to_account, "an account")}{when}', lines,
                               explanation=explanation, limitation=LIMITATION_PAIR, to_account_ids=[to_account],
                               to_names=[who], before_start=before))
    return leads


def check_agreed_pay(session, case_id, matter, *, rows=None, accounts=None):
    rows, accounts = _inputs(session, case_id, rows, accounts)
    ctx = context(matter, accounts)
    if not ctx['trusted'] or not (ctx['owner'] | ctx['joint']):
        return dict(leads=[], words="Set the owner's accounts and the trusted person's own accounts on Who's who; "
                                     'this check reads payments from one to the other.')
    pay = '; '.join(M._authority_fact(a, 'allowed_pay')['text'] for a in ctx['pay']) or 'none entered'
    if len(ctx['pay']) > 3:     # seven fees read as one long line; each is listed with its document in the check table
        pay = f'{len(ctx["pay"])} allowed payments, each listed with its document under the checks'
    leads = _payments_to_trusted_leads(
        'agreed_pay', rows, ctx, pairs_to_trusted(rows, ctx), 'Payments to',
        f'Every payment from the owner\'s money that arrived in the trusted person\'s account, set against the agreed '
        f'pay ({pay}). Loupe proposes "agreed pay" for the payments that match its amount and cadence; the rest are '
        'open.')
    return dict(leads=leads, words=None)


def check_gifts(session, case_id, matter, *, rows=None, accounts=None):
    rows, accounts = _inputs(session, case_id, rows, accounts)
    ctx = context(matter, accounts)
    if not ctx['start']:
        return dict(leads=[], words='Enter the date the access began, from its document, on Who\'s who; gifts are '
                                    'set against the owner\'s habit before that date.')
    if not ctx['owner']:
        return dict(leads=[], words="Set the owner's accounts on Who's who.")
    pairs = pairs_to_trusted(rows, ctx)
    after = [r for r in rows if r['account_id'] in ctx['owner'] and r['direction'] == 'debit' and r['chronology_date']
             and r['chronology_date'] >= ctx['start'] and CHECK_WORDS.match(r['description'] or '') and r['key'] not in pairs]
    leads = []
    if after:
        leads.append(make_lead('gift_checks', f'Checks written from {_fmt_date(ctx["start"])}', after,
                               explanation='Checks from the owner\'s accounts after the access began. The payee is '
                                           'printed on the check image only, not on the statement. Loupe proposes '
                                           '"matches her habit before the date" where she wrote checks of the same '
                                           'amount before it.',
                               limitation='A check of the same amount before the date shows a habit, not that this '
                                          'check went to the same person or was a gift.'))
    return dict(leads=leads, words=None)


# ---------------------------------------------------------------------------
# Proposals (never applied) and marks
# ---------------------------------------------------------------------------

def _period(day, cadence):
    if cadence == 'weekly':
        return day.isocalendar()[:2]
    if cadence == 'fortnightly':
        return (day.toordinal() // 14,)
    if cadence == 'quarterly':
        return (day.year, (day.month - 1) // 3)
    if cadence == 'yearly':
        return (day.year,)
    return (day.year, day.month)


def proposals(rows, ctx, pairs):
    """{payment id: [proposal]} over the whole production; a lead shows those for its own payments.

    * allowed payment: a payment to the trusted person equal to an allowed payment, on or after its start; recurring
      pay takes the first equal payment in each period, a one-off payment one equal payment, nearest its date.
    * reimbursement: a payment to the trusted person equal to a payment from their own account, up to 14 days before,
      to a payee the owner's own accounts also pay.
    * gift habit: with gifts allowed, a check or payment to the trusted person after the date the access began,
      equal to one of the same form the owner made before it.
    """
    out = defaultdict(list)
    index = {r['key']: r for r in rows}
    to_him = sorted((index[k] for k in pairs), key=lambda r: (r['chronology_date'], r['key']))
    taken = set()
    for item in ctx['pay']:
        fact = M._authority_fact(item, 'allowed_pay')
        amount, currency, cadence = item.get('amount_minor'), item.get('currency'), item.get('cadence')
        start = item.get('date_from') or None
        same = [r for r in to_him if r['amount_minor'] == amount and r['currency'] == currency and r['key'] not in taken
                and (not start or r['chronology_date'] >= start) and (not item.get('date_to') or r['chronology_date'] <= item['date_to'])]
        chosen = []
        if cadence == 'once':
            if same:
                target = _day(start) if start else _day(same[0]['chronology_date'])
                chosen = [min(same, key=lambda r: (abs((_day(r['chronology_date']) - target).days), r['key']))]
        else:
            seen = set()
            for r in same:
                period = _period(_day(r['chronology_date']), cadence)
                if period not in seen:
                    seen.add(period)
                    chosen.append(r)
        for r in chosen:
            taken.add(r['key'])
            out[r['key']].append(dict(kind='allowed_pay', label='agreed pay' if cadence != 'once' else 'allowed payment',
                                      words=f'Matches {fact["text"].lower()}', authority_id=item.get('id'),
                                      source=item.get('source'), basis_ids=[]))
    owner_payees = [payee_words(r['description']) for r in rows
                    if r['account_id'] in ctx['owner'] and r['direction'] == 'debit']
    own = [r for r in rows if r['account_id'] in ctx['trusted'] and r['direction'] == 'debit' and r['chronology_date']]
    for r in to_him:
        if r['key'] in taken:
            continue
        day = _day(r['chronology_date'])
        for o in own:
            gap = (day - _day(o['chronology_date'])).days
            words = payee_words(o['description'])
            if o['amount_minor'] == r['amount_minor'] and o['currency'] == r['currency'] and 0 <= gap <= REIMBURSE_WINDOW_DAYS \
                    and any(_same_payee(words, p) for p in owner_payees):
                out[r['key']].append(dict(
                    kind='reimbursement', label='reimbursement',
                    words=(f'Repays {_money(o["amount_minor"], o["currency"])} the trusted person paid from their own account '
                           f'to {" ".join(words).title()} on {_fmt_date(o["chronology_date"])}, a payee the owner\'s '
                           'accounts also pay'), authority_id=None, source=None, basis_ids=[o['key']]))
                taken.add(r['key'])
                break
    if ctx['gifts'] and ctx['start']:
        gift = ctx['gifts'][0]
        before = [r for r in rows if r['account_id'] in ctx['owner'] and r['direction'] == 'debit'
                  and r['chronology_date'] and r['chronology_date'] < ctx['start']]
        for r in rows:
            if r['key'] in taken or r['account_id'] not in ctx['owner'] or r['direction'] != 'debit' \
                    or not r['chronology_date'] or r['chronology_date'] < ctx['start']:
                continue
            is_check = bool(CHECK_WORDS.match(r['description'] or ''))
            if not is_check and r['key'] not in pairs:
                continue
            same = [b for b in before if b['amount_minor'] == r['amount_minor'] and b['currency'] == r['currency']
                    and (bool(CHECK_WORDS.match(b['description'] or '')) if is_check else b['key'] in pairs)]
            if same:
                dates = ', '.join(_fmt_date(b['chronology_date']) for b in same[:4])
                out[r['key']].append(dict(
                    kind='gift_habit', label='matches her habit before the date',
                    words=(f'Same amount, same form as {len(same)} payment{"s" if len(same) != 1 else ""} before '
                           f'{_fmt_date(ctx["start"])} ({dates}); {M._authority_fact(gift, "allowed_gifts")["text"].lower()}'),
                    authority_id=gift.get('id'), source=gift.get('source'), basis_ids=[b['key'] for b in same]))
    return out


# ---------------------------------------------------------------------------
# Groups against the brief
# ---------------------------------------------------------------------------

def place(lead, ctx):
    """(group, why) for one lead, or (None, None) with no confirmed brief. Against your brief: money reached a
    person the brief names before a date the brief gives. From your brief: money arrived in an account of a person
    the brief names, or the lead's total is a figure the brief gives. Everything else is found outside your brief.
    An account held in several names, or one of the owner's, never counts as reaching a person."""
    brief = ctx['brief']
    if not brief['active']:
        return None, None
    reached = [a for a in lead.get('to_account_ids') or [] if ctx['kinds'].get(a) not in ('owner', 'pooled', 'joint')]
    named = [p for p in brief['people'] for a in reached
             if names_match(p, ctx['holders'].get(a))
             or (ctx['kinds'].get(a) in ('trusted_own', 'trusted_control')
                 and any(names_match(p, t) for t in ctx.get('trusted_names') or []))]
    named += [p for p in brief['people'] for n in lead.get('to_names') or [] if names_match(p, n)]
    if named and lead.get('last_date'):
        for d in brief['dates']:
            if lead['last_date'] < d['date']:
                return 'against', (f'Money reached {named[0]} before {_fmt_date(d["date"])}, the date your brief gives'
                                   + (f' ("{d["text"]}")' if d.get('text') else ''))
    if named:
        return 'from', f'Money reached {named[0]}, whom your brief names'
    for f in brief['figures']:
        if str(f['amount_minor']) == lead['amount_minor'] and (not f.get('currency') or f['currency'] == lead['currency']):
            return 'from', f'The total is {_money(f["amount_minor"], lead["currency"])}, a figure your brief gives'
    return 'outside', 'Your brief does not name where this money went'


# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------

def _current_ids(session, case_id, ids):
    """{stored id: current id} following each corrected payment to its replacement."""
    from postgres.models.financial import FinancialTransaction as T
    out, pending = {}, {i: i for i in ids}
    for _ in range(20):
        if not pending:
            break
        found = {str(r.id): (str(r.superseded_by_id) if r.superseded_by_id else None, r.ledger_status) for r in session.execute(
            select(T.id, T.superseded_by_id, T.ledger_status).where(T.case_id == case_id, T.id.in_([uuid.UUID(v) for v in pending.values()])))}
        nxt = {}
        for start, at in pending.items():
            nxt_id, _status = found.get(at, (None, None))
            if nxt_id:
                nxt[start] = nxt_id
            else:
                out[start] = at
        pending = nxt
    return out


def _decisions(session, case_id, matter_id, current):
    rows = list(session.scalars(select(FinancialLeadDecision).where(
        FinancialLeadDecision.case_id == case_id, FinancialLeadDecision.matter_id == matter_id)
        .order_by(FinancialLeadDecision.recorded_at, FinancialLeadDecision.id)))
    stored = {i for r in rows for i in r.transaction_ids or []}
    missing = [i for i in stored if i not in current]
    moved = _current_ids(session, case_id, missing) if missing else {}
    latest, history = {}, []
    for r in rows:
        view = decision_view(r)
        history.append(view)
        for tid in r.transaction_ids or []:
            now = tid if tid in current else moved.get(tid)
            if now is None or now not in current:
                continue
            latest[now] = None if r.decision == 'reopened' else dict(view, lines_changed=now != tid)
    return latest, history


def decision_view(r):
    return dict(id=str(r.id), lead_id=r.lead_id, check=r.check_key, decision=r.decision, label=DECISIONS[r.decision],
                transaction_ids=list(r.transaction_ids or []), reason=r.reason, reason_kind=r.reason_kind,
                basis=r.basis, set_by=r.actor_name, set_by_email=r.actor_email,
                set_at=r.recorded_at.isoformat() if r.recorded_at else None)


def lead_status(lines):
    states = [(l.get('decision') or {}).get('decision') for l in lines]
    if not states or any(s is None for s in states):
        return 'open'
    if 'unexplained' in states:
        return 'unexplained'
    if 'needs_record' in states:
        return 'needs_record'
    return 'explained'


# ---------------------------------------------------------------------------
# The review
# ---------------------------------------------------------------------------

def _inputs(session, case_id, rows, accounts):
    from services.financial.matter_suggestions import current_payments
    if rows is None:
        rows = current_payments(session, case_id)
    if accounts is None:
        accounts = case_account_holders(session, case_id)
    return rows, accounts


def case_account_holders(session, case_id):
    from postgres.models.financial import FinancialAccount as A
    from services.financial.matter_suggestions import account_label
    out = []
    for r in session.execute(select(A.id, A.holder_name, A.institution_name, A.identifier_as_printed).where(A.case_id == case_id)):
        out.append(dict(id=str(r.id), holder=r.holder_name or '',
                        label=account_label(dict(institution=r.institution_name, identifier_as_printed=r.identifier_as_printed))))
    return out


def _run(entry):
    module, _, name = entry['run'].partition(':')
    try:
        return getattr(importlib.import_module(module), name), None
    except (ImportError, AttributeError) as exc:
        return None, f'This check is not available in this version of Loupe ({type(exc).__name__}).'


def _line(row, decision, props, marks, pair):
    locator = row.get('locator') or {}
    return dict(id=row['key'], date=row['chronology_date'], amount_minor=str(row['amount_minor']), currency=row['currency'],
                direction=row['direction'], description=row['description'], account_id=row['account_id'],
                account_label=row.get('account_label'), source_document_id=row.get('source_document_id'),
                page=locator.get('page') if isinstance(locator, dict) else None, proof_class=row.get('proof_class'),
                decision=decision, proposals=props, marks=marks,
                arrival=None if pair is None else dict(id=pair['key'], date=pair['chronology_date'],
                                                       account_id=pair['account_id'], account_label=pair.get('account_label'),
                                                       description=pair['description']))


def _sum(lines):
    totals = defaultdict(int)
    for l in lines:
        totals[l['currency']] += int(l['amount_minor'])
    return dict(totals)


def review(session, *, case_id, matter_id, rows=None, accounts=None, checks=None, coverage=None,
           max_lines=MAX_LINES_IN_LIST):
    """The Review step for one matter: every check with its counts, every lead with its payments, proposals and
    decisions, the three groups when the brief has confirmed points, and the coverage line from Follow the money.
    The case's payments are read once for every check (matter_suggestions.payments_read_once)."""
    from services.financial.matter_suggestions import payments_read_once
    with payments_read_once():
        return _review(session, case_id=case_id, matter_id=matter_id, rows=rows, accounts=accounts, checks=checks,
                       coverage=coverage, max_lines=max_lines)


def _review(session, *, case_id, matter_id, rows, accounts, checks, coverage, max_lines):
    started = time.monotonic()
    matter_row = M._matter(session, case_id, matter_id)
    matter = M.matter_view(session, case_id, matter_row)
    rows, accounts = _inputs(session, case_id, rows, accounts)
    ctx = context(matter, accounts)
    index = {r['key']: r for r in rows}
    pairs = pairs_to_trusted(rows, ctx)
    props = proposals(rows, ctx, pairs)
    decided, history = _decisions(session, case_id, matter_row.id, set(index))
    tests = {t['key']: t for t in matter['tests']['tests']}
    registry = checks if checks is not None else CHECKS
    order = [t['key'] for t in matter['tests']['tests']] + [e['key'] for e in registry if e['key'] not in tests]
    out_checks, leads, seen = [], [], set()
    for key in dict.fromkeys(order):
        entries = [e for e in registry if e['key'] == key]
        test = tests.get(key) or dict(key=key, label=entries[0]['label'], group='every', on=True, facts=[], missing=[],
                                      switched_by=None)
        check = dict(key=key, label=entries[0]['label'] if entries else test['label'], group=test['group'], on=test['on'],
                     facts=test.get('facts') or [], switched_by=test.get('switched_by'), missing=test.get('missing') or [],
                     words=None, lead_ids=[], ran=False, counts=dict(open=0, explained=0, unexplained=0, needs_record=0))
        out_checks.append(check)
        if not test['on']:
            check['words'] = f'Off: none in the documents. Enter {test.get("switched_by") or "its fact"} from its document to switch it on.'
            continue
        if not entries:
            check['words'] = 'Loupe does not list leads for this check yet.'
            continue
        words = []
        for entry in entries:
            fn, why = _run(entry)
            if fn is None:
                words.append(why)
                continue
            result = fn(session, case_id, matter, **({'rows': rows, 'accounts': accounts}
                                                       if entry['run'].startswith(__name__ + ':') else {}))
            check['ran'] = True
            if result.get('words'):
                words.append(result['words'])
            _add_leads(result, entry, check, leads, seen, index, decided, props, pairs, ctx, max_lines)
        check['words'] = ' '.join(words) or None
    groups = None
    if ctx['brief']['active']:
        groups = {g: [l['id'] for l in leads if l['group'] == g] for g in ('from', 'outside', 'against')}
    if coverage is None:
        coverage = _coverage(session, case_id, matter) if ctx['brief']['active'] else None
    return dict(case_id=str(case_id), matter_id=str(matter_row.id), matter_title=matter.get('title'),
                payments_checked=len(rows), checks=out_checks, leads=leads, groups=groups, coverage=coverage,
                brief=dict(active=ctx['brief']['active'], people=ctx['brief']['people'], dates=ctx['brief']['dates'],
                           figures=ctx['brief']['figures']),
                start=ctx['start'], history=history[-200:], history_count=len(history),
                seconds=round(time.monotonic() - started, 2),
                note='Every check runs on the whole case, whatever the brief says. A lead is a reason to look, not a '
                     'finding. Totals add each payment once; overlapping leads are never added together.')


def _add_leads(result, entry, check, leads, seen, index, decided, props, pairs, ctx, max_lines):
    for lead in result.get('leads') or []:
        ids = [i for i in lead.get('transaction_ids') or [] if i in index]
        if not ids:
            continue
        if (check['key'], lead['id']) in seen:
            continue
        seen.add((check['key'], lead['id']))
        lines = [_line(index[i], decided.get(i), props.get(i, []),
                       ['before_start'] if ctx['start'] and i in pairs and index[i]['chronology_date'] < ctx['start'] else [],
                       pairs.get(i)) for i in ids]
        status = lead_status(lines)
        # The line where a payment arrived is the same money seen twice: listed with the payment, never added to it.
        arrivals = set(lead.get('arrival_ids') or ())
        group, why = place(lead, ctx)
        proposal_groups = defaultdict(list)
        for l in lines:
            if l['decision'] is None:
                for p in l['proposals']:
                    proposal_groups[p['kind']].append((l, p))
        view = dict(lead, check=check['key'], check_label=check['label'], transaction_ids=ids, line_count=len(lines),
                    totals=_sum([l for l in lines if l['id'] not in arrivals]),
                    proof_totals=_proof_totals([l for l in lines if l['id'] not in arrivals]),
                    payment_count=sum(1 for l in lines if l['id'] not in arrivals), status=status, group=group, group_why=why,
                    lines_changed=any((l['decision'] or {}).get('lines_changed') for l in lines),
                    counts=dict(open=sum(1 for l in lines if l['decision'] is None),
                                explained=sum(1 for l in lines if (l['decision'] or {}).get('decision') == 'explained'),
                                unexplained=sum(1 for l in lines if (l['decision'] or {}).get('decision') == 'unexplained'),
                                needs_record=sum(1 for l in lines if (l['decision'] or {}).get('decision') == 'needs_record')),
                    proposals=[_proposal_group(kind, pairs_) for kind, pairs_ in proposal_groups.items()],
                    marks=dict(before_start=dict(line_ids=[l['id'] for l in lines if 'before_start' in l['marks']],
                                                 date=ctx['start'], source=(ctx['start_item'] or {}).get('source'))),
                    lines_shown=min(len(lines), max_lines), lines=lines[:max_lines])
        view.pop('sources', None)
        leads.append(view)
        check['lead_ids'].append(lead['id'])
        check['counts'][status] += 1
        if len(leads) > MAX_LEADS:
            raise LeadError(f'More than {MAX_LEADS:,} leads in this matter. Narrow the accounts on Who\'s who; no '
                            'partial list was returned.', 409)


def _proof_totals(lines):
    """Headline totals sum proof classes p0 to p2; p3 lines are counted beside."""
    counted = [l for l in lines if l.get('proof_class') != 'p3']
    weak = [l for l in lines if l.get('proof_class') == 'p3']
    return dict(counted=_sum(counted), weak_count=len(weak), weak=_sum(weak))


COVERAGE = 'services.financial.money_reaching:coverage'


def _coverage(session, case_id, matter):
    """The coverage line comes from Follow the money, so both screens show the same figures."""
    module, _, name = COVERAGE.partition(':')
    try:
        fn = getattr(importlib.import_module(module), name)
    except (ImportError, AttributeError):
        return dict(available=False, words='How much of the money that left the owner\'s accounts your brief points at '
                                           'is worked out on Follow the money, which is not ready yet.')
    found = fn(session, case_id, matter)
    return None if found is None else dict(available=True, **found)


def _proposal_group(kind, pairs_):
    """One proposal box per kind: its payments, and each authority item it rests on with its document. Accepting
    it records, per payment, the item that payment matched."""
    items = {}
    for _, p in pairs_:
        items.setdefault(p.get('authority_id'), p)
    first = pairs_[0][1]
    lines = [l for l, _ in pairs_]
    words = first['words'] if len(items) == 1 else (
        f'Each matches one of {len(items)} allowed payments entered from their documents' if kind == 'allowed_pay'
        else first['words'])
    return dict(kind=kind, authority_id=first.get('authority_id') if len(items) == 1 else None, label=first['label'],
                words=words, source=first.get('source') if len(items) == 1 else None,
                sources=[dict(authority_id=a, source=p.get('source'), words=p['words']) for a, p in items.items()],
                line_ids=[l['id'] for l in lines], totals=_sum(lines))


def lead_lines(session, *, case_id, matter_id, lead_id_, offset=0, limit=MAX_LINES_IN_LIST):
    """One lead's payments, page by page, with the count."""
    found = review(session, case_id=case_id, matter_id=matter_id, coverage=False, max_lines=10 ** 9)
    lead = next((l for l in found['leads'] if l['id'] == lead_id_), None)
    if lead is None:
        raise LeadError('That lead is not in this matter now. Reload the list.', 404)
    return dict(lead_id=lead_id_, total=lead['line_count'], offset=offset, lines=lead['lines'][offset:offset + limit])


def decide(session, *, case_id, matter_id, lead_id_, decision, reason='', line_ids=None, proposal=None,
           authority_id=None, record=None, actor, rows=None, accounts=None):
    """A person's decision on some or all of one lead's open or decided payments. ``proposal`` accepts Loupe's
    proposal of that kind for those payments (each must carry it); the reason then quotes the proposal."""
    M._person(actor, 'decide a lead')
    if decision not in DECISIONS:
        raise LeadError('Choose explained, unexplained, needs a record, or back on the open list.')
    try:
        found = review(session, case_id=case_id, matter_id=matter_id, rows=rows, accounts=accounts, coverage=False,
                       max_lines=10 ** 9)
        lead = next((l for l in found['leads'] if l['id'] == lead_id_), None)
        if lead is None:
            raise LeadError('That lead is not in this matter now. Reload the list.', 404)
        full = lead['lines']
        by = {l['id']: l for l in full}
        chosen = list(line_ids) if line_ids else [l['id'] for l in full]
        stray = [i for i in chosen if i not in by]
        if stray:
            raise LeadError(f'{len(stray)} of the payments chosen are not in this lead now. Reload the list.', 409)
        basis, reason_kind = None, 'typed'
        reason = (reason or '').strip()
        if proposal:
            if decision != 'explained':
                raise LeadError('A proposal can only be accepted as explained.')
            def carried(i):
                return next((p for p in by[i]['proposals'] if p['kind'] == proposal
                             and (authority_id is None or p.get('authority_id') == authority_id)), None)
            without = [i for i in chosen if carried(i) is None]
            if without:
                raise LeadError(f'{len(without)} of the payments chosen do not carry that proposal.', 409)
            per = {i: carried(i) for i in chosen}
            p = per[chosen[0]]
            items = {q.get('authority_id'): q for q in per.values()}
            basis = dict(proposal=proposal, label=p['label'],
                         words=p['words'] if len(items) == 1 else f"{len(items)} allowed payments, each from its document",
                         authority_id=p.get('authority_id') if len(items) == 1 else None,
                         source=p.get('source') if len(items) == 1 else None,
                         per_payment={i: dict(authority_id=q.get('authority_id'), source=q.get('source'), words=q['words'])
                                      for i, q in per.items()},
                         basis_ids=sorted({b for q in per.values() for b in q.get('basis_ids') or []}))
            reason_kind = 'proposal'
            reason = reason or f"Accepted Loupe's proposal: {p['label']}. {basis['words']}."
        elif decision == 'explained' and authority_id:
            item = next((a for a in M.matter_view(session, case_id, M._matter(session, case_id, matter_id))['authority']
                         if a['id'] == authority_id), None)
            if item is None:
                raise LeadError('That authority item is not on this matter.', 404)
            basis = dict(authority_id=authority_id, source=item.get('source'))
        if decision == 'needs_record':
            if not (record or '').strip():
                raise LeadError('Say which record would answer it.')
            basis = dict(record=record.strip()[:500])
            reason = reason or f'Needs a record: {record.strip()[:500]}'
        if not reason:
            raise LeadError('Say why.')
        row = FinancialLeadDecision(id=uuid.uuid4(), case_id=case_id, matter_id=uuid.UUID(str(matter_id)),
                                    lead_id=lead_id_, check_key=lead['check'], transaction_ids=chosen, decision=decision,
                                    reason=reason[:4000], reason_kind=reason_kind, basis=basis, actor_name=actor.name,
                                    actor_email=actor.email, actor_user_id=getattr(actor, 'user_id', None),
                                    recorded_at=_dt.datetime.now(_dt.timezone.utc))
        session.add(row)
        session.commit()
        return decision_view(row)
    except Exception:
        session.rollback()
        raise
