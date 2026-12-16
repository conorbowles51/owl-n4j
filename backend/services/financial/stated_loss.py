"""A stated loss tested line by line against the records (fraud plan U9).

Someone else has put a figure on the loss: one number, or a schedule of lines. The lines are kept exactly as stated on
the matter (``stated``, services.financial.matters). This module finds the payments each line means
(services.financial.stated_loss_match), splits the stated amount over them, and gives every part a verdict with its
reason and its statement lines:

* supported: the payments are on the statements and tie to the trusted person;
* counted twice: the same money as another stated line, one step later or one step earlier;
* moved: into an account that still holds the owner's money;
* explained by a document: an allowed payment, or a fee or cost entered from a document;
* explained in the records: a repayment, a refund, a loan paid back;
* the owner's habit before the date the access began;
* outside the authority period;
* paid late, paid, or still owed (an account holding several people's money);
* still held for the owner, spent for the owner, bank fees (an account held in several names);
* the trusted person's own money;
* on the statements and tied to nobody; read with too little support to count; the amount does not settle; not found;
  not understood.

The parts of a line always add to the stated amount. Nothing is stored, no verdict is a finding, and a match Loupe
makes to an allowed payment, a repayment or a habit is a suggestion until a person decides it on Review: a person's
decision there always wins. The brief is never read. Payments are the case's current ones, so only corrected values
count; p3 payments are shown and not counted as supported.

It also lists money the stated lines leave out: payments a person marked unexplained on Review, and, beside them, open
leads nobody has decided.
"""
from __future__ import annotations

import calendar
import datetime as _dt
import re
from collections import defaultdict

from services.financial.matter_suggestions import name_forms, plain
from services.financial.stated_loss_match import (
    OWNER_SIDE, Accounts, _on, bare, choose, day, find, looked_for, number_on_check, read_line,
)

PASSED_ON_DAYS = 5       # money passed on out of an account the trusted person controls
REGULAR_TIMES = 3        # the same amount this often, with none of the owner's money just before it, is a regular draw
REFUND_DAYS = 30
MAX_LINES = 500
NOTE = ('Loupe reads each stated line by fixed rules and tests it against the statements and the facts entered from '
        'documents. No verdict is a finding: whether a payment was allowed is outside the statements. The lines stay '
        'exactly as stated.')

# verdict: (label, colour). ask = red, explained = green once a person or a document they linked settles it,
# grey = not counted.
VERDICTS = {
    'supported': ('Supported by the statements', 'ask'),
    'still_owed': ('Still owed', 'ask'),
    'counted_twice': ('Counted twice', 'grey'),
    'moved': ('Moved into an account still the owner\'s', 'grey'),
    'explained_document': ('Explained by a document', 'explained'),
    'explained_records': ('Explained in the records', 'explained'),
    'habit': ('Matches the owner\'s habit before the date', 'explained'),
    'spent_for_owner': ('Spent for the owner', 'explained'),
    'outside_authority': ('Outside the authority period', 'grey'),
    'paid_late': ('Paid late, not lost', 'grey'),
    'paid': ('Paid, not lost', 'grey'),
    'still_held': ('Still held for the owner', 'grey'),
    'bank_fees': ('Bank fees', 'grey'),
    'own_pay': ('Their own pay, or a fee the line names', 'grey'),
    'own_money': ('The trusted person\'s own money', 'grey'),
    'no_tie': ('On the statements, tied to nobody on Who\'s who', 'grey'),
    'other_account': ('Paid from an account not marked as the owner\'s', 'grey'),
    'weak': ('Read with too little support to count', 'grey'),
    'not_settled': ('The amount does not settle', 'grey'),
    'not_found': ('Not found in the records', 'grey'),
    'not_read': ('Loupe could not tell which payments this is', 'grey'),
}
ORDER = list(VERDICTS)
# Checks whose leads tie a payment to the trusted circle. A round amount or a repeated payee is a reason to look and
# ties a payment to nobody.
TYING_CHECKS = {'reaching', 'paid_for', 'cash', 'after_event', 'after_end', 'agreed_pay', 'other_names', 'no_source', 'owed',
                'contribution'}
# Lead kinds inside those checks that say a payment is new, larger, late or below a balance, not whom it was for.
NOT_A_TIE = {'new_payee_after_date', 'larger_after_date', 'same_payee', 'lapping', 'owner_below_zero', 'pooled_short'}
# Open leads listed as money the stated lines leave out: the tying checks, and personal-type spending on a business.
LEFT_OUT_CHECKS = TYING_CHECKS | {'personal_type'}
_FEES = re.compile(r'\b(?:SERVICE FEE|SERVICE CHARGE|MAINTENANCE FEE|MONTHLY FEE|OVERDRAFT|NSF|WIRE FEE|RETURNED ITEM)\b')
_LOAN = re.compile(r'\bLOANS?\b')
_UNPAID = re.compile(r"\b(?:unpaid|not (?:been )?paid|never paid|not (?:been )?(?:disbursed|received|returned)|owed|owing|outstanding|withheld|"
                     r'missing|short(?:fall)?)\b', re.I)


class StatedLossError(ValueError):
    def __init__(self, message, status_code=422):
        super().__init__(message)
        self.status_code = status_code


def _amount(rows):
    return sum(int(r['amount_minor']) for r in rows)


def _iso(value):
    return day(_dt.date.fromisoformat(value[:10])) if value else ''


def _money(minor, currency=''):
    from services.financial.judgements import money
    return money(int(minor), currency or '')


def _weak(row):
    return str(row.get('proof_class') or '').lower() == 'p3'


def _line(row):
    locator = row.get('locator') if isinstance(row.get('locator'), dict) else {}
    return dict(id=row['key'], date=row.get('chronology_date'), description=row.get('description') or '',
                amount_minor=int(row['amount_minor']), currency=row.get('currency') or '', direction=row.get('direction'),
                account_label=row.get('account_label'), page=locator.get('page'), proof_class=row.get('proof_class'),
                source_document_id=str(row['source_document_id']) if row.get('source_document_id') else None)


def _plural(n, one='payment', many=None):
    return f'{n} {one if n == 1 else (many or one + "s")}'


def _payee(row):
    from services.financial.leads import payee_words
    return payee_words(row.get('description'))


# ---------------------------------------------------------------------------
# What the records say about each payment
# ---------------------------------------------------------------------------

class Records:
    """Everything the verdicts read, worked out once from ``data`` (``gather``)."""

    def __init__(self, data):
        from services.financial import money_reaching as R
        self.matter, self.rows = data['matter'], data['rows']
        self.state, self.periods = data['state'], data['periods']
        self.index = {r['key']: r for r in self.rows}
        self.account_list = data['accounts']
        self.accounts = Accounts(self.state, data['accounts'])
        self.kind = self.accounts.kind
        self.owner_side = self.accounts.of_kind(*OWNER_SIDE)
        self.own = self.accounts.of_kind('trusted_own')
        self.control = self.accounts.of_kind('trusted_control')
        self.circle = self.own | self.control
        self.partner, self.source_of = {}, {}
        marked = self.owner_side | self.circle
        for debit, credit, _gap in R.pair_payments(self.rows, marked, marked):
            self.partner[debit['key']] = credit
            self.source_of[credit['key']] = debit
        self.decided = {k: v for k, v in (data.get('decided') or {}).items() if v}
        self.proposals = data.get('proposals') or {}
        self.leads = data.get('leads') or []
        self.owed = data.get('owed') or dict(accounts=[], leads=[])
        roles = self.state.get('roles') or []
        names = lambda role: [((r.get('party') or {}).get('name') or '').strip() for r in roles if r.get('role') == role]
        self.trusted = ' and '.join(filter(None, (self.short(n) for n in names('trusted')))) or 'the trusted person'
        self.whose = R.whose_money([n for n in names('owner') if n], [dict(kind=k) for k in self.kind.values()])
        starts = sorted((a for a in self.state.get('authority') or [] if a.get('kind') == 'dates' and a.get('date_from')
                         and not a.get('not_in_production')), key=lambda a: a['date_from'])
        ends = sorted((a for a in self.state.get('authority') or [] if a.get('kind') == 'dates' and a.get('date_to')
                       and not a.get('not_in_production')), key=lambda a: a['date_to'])
        self.start, self.end = (starts[0] if starts else None), (ends[-1] if ends else None)
        self.entitled, self.held = {}, {}
        for account in self.owed.get('accounts') or []:
            names_ = {o['id']: o['name'] for o in account.get('owners') or []}
            self.held[account['account_id']] = account
            for item in (account.get('entries') or {}).get('entitlements') or []:
                key = item.get('transaction_id')
                for moved in account.get('changed_since_decision') or []:
                    if moved.get('was') == key:
                        key = moved.get('now')
                if key and item.get('source') and not item.get('not_in_production'):
                    self.entitled[key] = dict(item, owner=names_.get(item.get('owner_id')) or 'an owner')
        self.tied = {}
        for lead in self.leads:
            if lead.get('check') in TYING_CHECKS and lead.get('kind') not in NOT_A_TIE:
                for i in lead.get('transaction_ids') or []:
                    self.tied.setdefault(i, lead)
        self.years = sorted({p['start'].year for p in self.periods} | {p['end'].year for p in self.periods}
                            if self.periods else {_on(r).year for r in self.rows if _on(r)})
        self._passed, self._why, self._credits = None, {}, None

    @staticmethod
    def short(name):
        from services.financial.before_after import short_name
        return short_name(name) if name else None

    def group(self, account):
        """One bank account saved as two records is one account here (its last four digits, else its record)."""
        return self.accounts.tail.get(account) or account

    def covered(self, accounts):
        mine = [p for p in self.periods if p['account_id'] in accounts]
        return (min(p['start'] for p in mine), max(p['end'] for p in mine)) if mine else (None, None)

    def explanation(self, row):
        if row['key'] not in self._why:
            self._why[row['key']] = self._explain(row)
        return self._why[row['key']]

    def named_before(self, words):
        """Current payments in and out of the owner's side whose printed payee holds every one of these words."""
        if self._credits is None:
            self._credits = defaultdict(list)
            for r in self.rows:
                if r['account_id'] in self.owner_side and _on(r):
                    for w in set(_payee(r)):
                        self._credits[w].append((r, set(_payee(r))))
        first = min(words, key=lambda w: len(self._credits.get(w, ())))
        return [r for r, have in self._credits.get(first, ()) if words <= have]

    def _explain(self, row):
        """(verdict, reason, source, who settled it or None) when something explains a payment, else None. A person's
        decision on Review wins over every suggestion, either way: "unexplained" sets it aside, and "explained" settles
        it, keeping what kind of explanation it is and its document."""
        decision = self.decided.get(row['key'])
        if decision and decision['decision'] == 'explained':
            basis, why = decision.get('basis') or {}, self._from_records(row)
            words = f"Explained on Review: {(decision.get('reason') or 'no reason given').rstrip('.')}."
            if why:
                return why[0], f'{why[1]} {words}', why[2] or basis.get('source'), decision.get('set_by') or 'a person'
            return ('explained_document' if basis.get('authority_id') or basis.get('source') else 'explained_records',
                    words, basis.get('source'), decision.get('set_by') or 'a person')
        if decision and decision['decision'] == 'unexplained':
            return None
        return self._from_records(row)

    def _from_records(self, row):
        """What the dates of authority, the documents entered and the statements say, before any decision."""
        when = (row.get('chronology_date') or '')[:10]
        if self.start and when and when < self.start['date_from']:
            return ('outside_authority', f"Before {_iso(self.start['date_from'])}, when the authority began.",
                    self.start.get('source'), self.start.get('set_by') or 'entered')
        if self.end and when and when > self.end['date_to']:
            return ('outside_authority', f"After {_iso(self.end['date_to'])}, when the authority ended.", self.end.get('source'),
                    self.end.get('set_by') or 'entered')
        fee = self.entitled.get(row['key'])
        if fee:
            what = {'fee': 'A fee', 'costs': 'Costs repaid'}.get(fee.get('what'), 'An amount due')
            return ('explained_document', f"{what} for {fee['owner']}, entered from a document.", fee.get('source'),
                    fee.get('set_by') or 'entered')
        for p in self.proposals.get(row['key']) or []:
            verdict = {'allowed_pay': 'explained_document', 'reimbursement': 'explained_records', 'gift_habit': 'habit'}.get(p['kind'])
            if verdict:
                return verdict, p['words'].rstrip('.') + '.', p.get('source'), None
        return self.returned(row)

    def returned(self, row):
        """A refund of one equal payment, or a loan paid back, read from the statements, for a payee who is not in the
        trusted circle."""
        if row.get('direction') != 'debit' or self.partner.get(row['key']):
            return None
        words = set(_payee(row)) - {'REFUND', 'OVERPAYMENT', 'RETURN', 'LOAN', 'REPAY', 'REPAYMENT', 'OWNER', 'DEPOSIT'}
        if not words:
            return None
        when = _on(row)
        named = [r for r in self.named_before(words) if r['currency'] == row['currency']] if when else []
        same = [r for r in named if r['direction'] == 'credit' and _on(r) <= when]
        if not same:
            return None
        loans = [r for r in same if _LOAN.search(plain(r['description']))]
        if loans:
            back = [r for r in named if r['direction'] == 'debit' and _on(r) >= _on(loans[0])
                    and (_on(r), r['key']) <= (when, row['key'])]
            if _amount(back) <= _amount(loans):
                return ('explained_records', f"Pays back a loan: {_money(_amount(loans), row['currency'])} came in from the same name "
                        f"on {day(_on(loans[0]))}.", None, None)
            return None
        equal = next((r for r in reversed(same) if int(r['amount_minor']) == int(row['amount_minor'])
                      and (when - _on(r)).days <= REFUND_DAYS), None)
        if equal:
            return ('explained_records', f"Returns an equal payment of {_money(equal['amount_minor'], equal['currency'])} received from "
                    f"the same name on {day(_on(equal))}.", None, None)
        return None

    def tie(self, row):
        """Why a payment ties to the trusted circle, in words, or None."""
        credit = self.partner.get(row['key'])
        if credit and credit['account_id'] in self.circle:
            check = ', a check whose payee is printed only on its image' if re.match(r'\s*(?:CHECK|CHEQUE|CHK)\b', row['description'] or '', re.I) else ''
            return f"Arrived in {bare(credit.get('account_label')) or 'an account in the case'} for the same amount{check}"
        # A person's mark does not say why the payment ties to anyone, so the check's own words stay beside it.
        decision = self.decided.get(row['key'])
        mark = f"Marked unexplained on Review by {decision.get('set_by') or 'a person'}" \
            if decision and decision['decision'] == 'unexplained' else ''
        lead = self.tied.get(row['key'])
        if lead:
            from services.financial.before_after import is_cash_out
            who = '. Who took the cash is not on the statement' if is_cash_out(row) else ''
            return f"On Review: {bare(lead['title'])}{who}" + (f'. {mark}' if mark else '')
        if mark:
            return mark
        if row['account_id'] in self.owner_side:
            flat = f" {plain(row['description'])} "
            for account in self.circle:
                if any(f' {f} ' in flat for h in self.accounts.holders.get(account) or [] for f, _ in name_forms(h)[1]):
                    return f"Printed with the holder of {self.accounts.label([account])}; its arrival is not in the statements"
        return None

    # -- money passed on out of an account the trusted person controls ----------------------------------------

    def passed_on(self):
        """({payment id: [(feed payment id, amount)]}, {ids of regular draws}): for each payment out of an account
        under the trusted person's control to their own, how much of it is the owner's money passed on.

        A feed is a payment in from the owner's money that nothing explains. An equal payment within three days is the
        same money; then each other payment takes from the feeds of the five days before it, latest first. A payment
        of the same amount made three times or more with no feed just before it is a regular draw, and takes nothing
        unless it equals a feed."""
        if self._passed is not None:
            return self._passed
        feeds, onward = defaultdict(list), defaultdict(list)
        for key, credit in self.partner.items():
            debit = self.index[key]
            if debit['account_id'] in self.owner_side and credit['account_id'] in self.control and not self.explanation(debit) \
                    and not self.named_fee(debit):
                feeds[self.group(credit['account_id'])].append(credit)
            elif debit['account_id'] in self.control and credit['account_id'] in self.own:
                onward[self.group(debit['account_id'])].append(debit)
        taken, regular = defaultdict(list), set()
        for group, outs in onward.items():
            outs.sort(key=lambda r: (r['chronology_date'] or '', r['key']))
            left = {f['key']: int(f['amount_minor']) for f in feeds[group]}
            near = lambda r, days: [f for f in sorted(feeds[group], key=lambda f: f['chronology_date'], reverse=True)
                                    if 0 <= (_on(r) - _on(f)).days <= days]
            alone = defaultdict(int)
            for r in outs:
                if not near(r, PASSED_ON_DAYS):
                    alone[int(r['amount_minor'])] += 1
            for r in outs:
                same = next((f for f in near(r, 3) if left[f['key']] == int(r['amount_minor']) == int(f['amount_minor'])), None)
                if same:
                    taken[r['key']].append((self.source_of[same['key']]['key'], int(r['amount_minor'])))
                    left[same['key']] = 0
                elif alone[int(r['amount_minor'])] >= REGULAR_TIMES:
                    regular.add(r['key'])
            for r in outs:
                if r['key'] in regular or taken.get(r['key']):
                    continue
                rest = int(r['amount_minor'])
                for f in near(r, PASSED_ON_DAYS):
                    part = min(rest, left[f['key']])
                    if part > 0:
                        taken[r['key']].append((self.source_of[f['key']]['key'], part))
                        left[f['key']] -= part
                        rest -= part
        self.regular_amounts = {int(self.index[k]['amount_minor']) for k in regular}
        self._passed = (dict(taken), regular)
        return self._passed

    def own_pay(self, row):
        """Words for payroll in the trusted person's own name, or a fee the line names that no document entered covers."""
        credit = self.partner.get(row['key'])
        if not credit or credit['account_id'] not in self.circle:
            return None
        flat = plain(row['description'])
        if credit['account_id'] in self.control:
            return 'The line names a fee or costs, and no document for it is entered. Enter the fee to settle it.' if self.named_fee(row) else None
        from services.financial.money_reaching import _PAYROLL
        from services.financial.matter_suggestions import find_form
        names = [h for a in self.own for h in self.accounts.holders.get(a) or []]
        if _PAYROLL.search(flat) and any(find_form(name_forms(h)[1], flat) for h in names):
            return f"Payroll printed in {self.trusted}'s own name. Whether the amount was agreed is in the payroll records."
        return None

    def named_fee(self, row):
        from services.financial.money_reaching import _FEE_WORDS
        return bool(_FEE_WORDS.search(plain(row['description'])))

    def group_key(self, row):
        """What keeps payments together when only some of them add to the stated amount: the same client, the same
        reason, the same regular draw, or the same payee's lead."""
        fee = self.entitled.get(row['key'])
        if fee:
            return f"fee:{fee['owner']}"
        if row['account_id'] in self.control:
            return 'regular' if row['key'] in self.passed_on()[1] else 'passed on'
        found = self.explanation(row)
        if found:
            return f'{found[0]}'
        if self.own_pay(row) or self.named_fee(row):
            return 'own pay or fee'
        flat, side = plain(row['description']), self.kind.get(row['account_id'])
        if _FEES.search(flat):
            return 'bank fee'
        credit = self.partner.get(row['key'])
        form = 'check' if number_on_check(flat) else 'payment'
        if credit:
            return f"{form} from {side} to {self.kind.get(credit['account_id'])}"
        return f"{form} from {side}: {' '.join(_payee(row)[:3])}"


# ---------------------------------------------------------------------------
# One line
# ---------------------------------------------------------------------------

class Parts:
    """The parts of one stated line: payments with one verdict and one reason are one part."""

    def __init__(self, records, currency):
        self.records, self.currency, self.items = records, currency, {}

    def add(self, verdict, reason, amount, rows=(), *, source=None, settled=None, also=()):
        key = (verdict, reason, (source or {}).get('evidence_file_id'), (source or {}).get('page'), bool(settled))
        part = self.items.setdefault(key, dict(verdict=verdict, reasons=reason, amount_minor=0, rows={}, also={}, source=source,
                                               settled_by=settled))
        part['amount_minor'] += int(amount)
        part['rows'].update({r['key']: r for r in rows})
        part['also'].update({r['key']: r for r in also})

    def total(self):
        return sum(p['amount_minor'] for p in self.items.values())

    def view(self):
        out = []
        for p in sorted(self.items.values(), key=lambda p: (ORDER.index(p['verdict']), -p['amount_minor'], p['reasons'])):
            label, tone = VERDICTS[p['verdict']]
            suggested = tone == 'explained' and not p['settled_by']
            rows = sorted(p['rows'].values(), key=lambda r: (r['chronology_date'] or '', r['key']))
            also = sorted((r for k, r in p['also'].items() if k not in p['rows']), key=lambda r: (r['chronology_date'] or '', r['key']))
            out.append(dict(verdict=p['verdict'], label=self.label(p['verdict'], label), tone='suggests' if suggested else tone,
                            reason=p['reasons'], amount_minor=p['amount_minor'], currency=self.currency, count=len(rows),
                            lines=[_line(r) for r in rows[:MAX_LINES]], lines_shown=min(len(rows), MAX_LINES),
                            also_lines=[_line(r) for r in also[:MAX_LINES]], transaction_ids=[r['key'] for r in rows],
                            source=p['source'], settled_by=p['settled_by'], suggested=suggested))
        return out

    def label(self, verdict, label):
        r = self.records
        owner = r.whose
        if verdict == 'moved':
            return f'Moved between accounts still {owner}'
        if verdict == 'other_account':
            return f'Paid from an account not marked as {owner}'
        if verdict == 'habit':
            return f'Matches {owner} habit before the date'
        if verdict == 'own_money':
            return f'{r.trusted[0].upper() + r.trusted[1:]}\'s own money'
        if verdict == 'spent_for_owner':
            return f'Paid one of {owner} own bills'
        if verdict == 'still_held':
            return f'Still in an account in {owner} name'
        return label


def _owner_line(line, records):
    """An owner of an account holding several people's money, when a line says their money was not paid."""
    from services.financial.several_owners import _name_tokens
    if not _UNPAID.search(line['text']):
        return None
    words = set(plain(line['text']).split())
    hits = [(account, owner) for account in records.owed.get('accounts') or [] if account.get('kind') == 'pooled'
            for owner in account.get('owners') or [] if _name_tokens(owner.get('name')) and _name_tokens(owner.get('name')) & words]
    return hits[0] if len(hits) == 1 else None


def _at_end(account):
    """What the account owes and holds at the end of its last month, else on its last line."""
    ends = account.get('month_ends') or []
    return ends[-1] if ends else account.get('last')


def _test_owner(line, plan, account, owner, records, parts):
    target = int(line['amount_minor'])
    paid = [records.index[l['id']] for l in (account.get('lines') or {}).get('paid') or []
            if l.get('owner_id') == owner['id'] and l['id'] in records.index]
    due = plan['due']
    if due and not (line.get('date_from') or line.get('date_to')):
        due = _dt.date(due.year, due.month, calendar.monthrange(due.year, due.month)[1])
    equal = [r for r in paid if int(r['amount_minor']) == target]
    chosen = equal[:1] or (paid if _amount(paid) <= target else [])
    rest = target
    owed = int(owner.get('owed_minor') or 0)
    if not equal and owed >= target:
        chosen = []                     # still owed in full: what was paid before is not this line
    for r in chosen:
        late = bool(due and _on(r) > due)
        lapping = next((l for l in records.owed.get('leads') or [] if l.get('kind') == 'lapping' and l.get('owner_id') == owner['id']
                        and r['key'] in l.get('transaction_ids', [])), None)
        reason = f"{owner['name']} was paid {_money(r['amount_minor'], r['currency'])} on {day(_on(r))}" + (
            f", after {day(due)}" if late and due else '') + '.'
        also, late = [], late or bool(lapping and not due)
        if lapping:
            reason += ' ' + lapping['title'].rstrip('.') + '.'
            also = [records.index[i] for i in lapping['transaction_ids'] if i in records.index]
        part = min(rest, int(r['amount_minor']))
        parts.add('paid_late' if late else 'paid', reason, part, [r], also=also)
        rest -= part
    if rest and owed:
        part = min(rest, owed)
        last = _at_end(account) or {}
        received = [records.index[i] for i in owner.get('lines') or [] if i in records.index]
        parts.add('still_owed', f"{_money(owed, line['currency'])} is owed to {owner['name']} on {_iso(last.get('date'))}, from the amounts "
                  f"entered; the account then holds {_money(last.get('bank_minor') or 0, line['currency'])} for everyone it is owed to.",
                  part, received)
        rest -= part
    if rest:
        parts.add('not_found', f"The amounts entered for {owner['name']} show neither a payment nor a debt for this.", rest)


def _not_in_statements(line, plan, records, parts, target, found):
    """Words for a line, or the rest of one, that no payment covers."""
    source = plan['from_ids'] or records.owner_side
    first, last = records.covered(source)
    if first and ((plan['end'] and plan['end'] < first) or (plan['start'] and plan['start'] > last)):
        parts.add('not_found', f'Outside the produced statements, which cover {day(first)} to {day(last)}, so it cannot be tested from '
                               'this production.', target)
    elif found:
        parts.add('not_found', f"The payments that fit come to {_money(found, line['currency'])}, less than the line states. Loupe found no "
                               'others that fit.', target)
    else:
        parts.add('not_found', 'Loupe found no payment that fits. What it looked for is shown with the line.', target)


def _elsewhere(line, plan, records, parts, target):
    """Payments that fit a line but left an account nobody marked as the owner's: said as that, never as not found."""
    others = set(records.accounts.by_id) - records.owner_side
    if not others:
        return False
    sets, _ = find(plan, [r for r in records.rows if r.get('currency') == line['currency']], records.accounts, records.partner, others)
    rows = choose(sets, target, records.group_key)[0]
    if not rows:
        return False
    held = {r['account_id'] for r in rows}
    labels = sorted({bare(records.accounts.by_id[a].get('label')) or 'an account' for a in held})
    where = ', '.join(labels[:3]) + (f' and {len(labels) - 3} more' if len(labels) > 3 else '')
    covered = min(target, _amount(rows))
    parts.add('other_account', f"{_plural(len(rows))} that fit, {_money(_amount(rows), line['currency'])} in all, left {where}, not marked as "
                               f"{records.whose} on Who's who. Set whose account it is there to test them.", covered, rows)
    if covered < target:
        parts.add('not_found', f"The payments that fit come to {_money(covered, line['currency'])}, less than the line states. Loupe found no "
                               'others that fit.', target - covered)
    return True


def _match(line, records):
    plan = read_line(line, records.accounts, records.years)
    owner = _owner_line(line, records)
    out = dict(plan=plan, owner=owner, rows=[], how=None, words=None, missed=[], all_rows=[])
    if owner or not plan['read']:
        return out
    rows = [r for r in records.rows if r.get('currency') == line['currency']]
    sets, missed = find(plan, rows, records.accounts, records.partner)
    chosen, how, fits, words = choose(sets, int(line['amount_minor']), records.group_key)
    out.update(rows=chosen, all_rows=fits, how=how, words=words, missed=missed)
    return out


def _claims(matches):
    """{payment id: index of the first stated line it supports}. A payment two lines name belongs to the first."""
    out = {}
    for i, m in enumerate(matches):
        for r in m['rows']:
            out.setdefault(r['key'], i)
    return out


def _test_payments(i, line, match, records, claims, lines, parts):
    plan, rows, target = match['plan'], match['rows'], int(line['amount_minor'])
    if not rows:
        if plan['read'] and not plan['from_ids'] and _elsewhere(line, plan, records, parts, target):
            return
        if not plan['read'] or (match['missed'] and not (plan['must'] or plan['from_ids'] or plan['to_ids'] or plan['checks'])):
            parts.add('not_read', 'The line\'s words name no payee, account or check in the statements. Name the payee, the accounts or the check numbers, as the statements print them, and Loupe can look again.',
                      target)
        else:
            _not_in_statements(line, plan, records, parts, target, 0)
        return
    found = _amount(rows)
    if match['how'] is None and found > target:
        parts.add('not_settled', f"{_plural(len(rows))} that fit this line come to {_money(found, line['currency'])}, more than it states. "
                                 + (match['words'] or 'No set of them adds to the stated amount.'), target, rows)
        return
    passed, regular = records.passed_on()
    mark = lambda n: f"line {lines[n].get('line') or n + 1}"
    for row in rows:
        amount = int(row['amount_minor'])
        credit = records.partner.get(row['key'])
        if claims.get(row['key'], i) != i:
            parts.add('counted_twice', f'The same payments as {mark(claims[row["key"]])}.', amount, [row])
            continue
        if _weak(row):
            parts.add('weak', 'The line is on the statement but was read with too little support to add. Confirm it in Transactions first.',
                      amount, [row])
            continue
        if credit and row['account_id'] in records.owner_side and records.kind.get(credit['account_id']) == 'joint' \
                and records.kind.get(row['account_id']) != 'joint':
            _into_joint(i, row, credit, records, claims, mark, parts)
            continue
        if credit and records.kind.get(row['account_id']) in OWNER_SIDE and records.kind.get(credit['account_id']) in OWNER_SIDE:
            parts.add('moved', f"Moves money into {bare(credit.get('account_label')) or 'another account'}, which still holds {records.whose} money. "
                               'It counts only when it leaves that account.', amount, [row], also=[credit])
            continue
        decision = (records.decided.get(row['key']) or {}).get('decision')
        if row['account_id'] in records.control and decision != 'explained':
            rest = amount
            for feed, part in passed.get(row['key'], []):
                again = claims.get(feed)
                if again is not None and again != i:
                    parts.add('counted_twice', f'The money of {mark(again)} passed on, one step later. {records.whose[0].upper() + records.whose[1:]} '
                                               'money left once.', part, [row], also=[records.index[feed]])
                else:
                    parts.add('supported', f"{records.whose[0].upper() + records.whose[1:]} money passed on within {PASSED_ON_DAYS} days. No other "
                                           'stated line counts it.', part, [row], also=[records.index[feed]])
                rest -= part
            if rest and (row['key'] in regular or rest in records.regular_amounts):
                parts.add('own_money', f"A regular payment of {_money(rest, row['currency'])} that {records.accounts.label([row['account_id']])} "
                                       f"makes to {records.trusted} without money from the owner just before it."
                                       + (' Here it is part of one larger transfer.' if rest != amount else ''), rest, [row])
            elif rest:
                parts.add('no_tie', f"No money from {records.whose} accounts reached this account in the {PASSED_ON_DAYS} days before, so the "
                                    'statements do not tie it to the owner.', rest, [row])
            continue
        why = records.explanation(row)
        if why:
            verdict, reason, source, settled = why
            also = [records.index[b] for p in records.proposals.get(row['key']) or [] for b in p.get('basis_ids') or [] if b in records.index]
            parts.add(verdict, reason, amount, [row], source=source, settled=settled, also=also)
            continue
        pay = records.own_pay(row) if decision != 'unexplained' else None
        if pay:
            parts.add('own_pay', pay, amount, [row], also=[credit] if credit else ())
            continue
        tie = records.tie(row)
        if tie:
            parts.add('supported', tie + '.', amount, [row], also=[credit] if credit else ())
        else:
            parts.add('no_tie', f'On the statements. Nothing in the records ties them to {records.trusted}.', amount, [row])
    if found < target:
        _not_in_statements(line, plan, records, parts, target - found, found)


def _into_joint(i, row, credit, records, claims, mark, parts):
    """Money moved into an account held in several names: what became of it, when it is all the money that account took
    in. Where other money went in too, which money left depends on a tracing rule, and no rule is chosen here."""
    account, amount = credit['account_id'], int(row['amount_minor'])
    mine = [r for r in records.rows if r['account_id'] == account]
    opening = next((p.get('opening') for p in sorted((p for p in records.periods if p['account_id'] == account), key=lambda p: p['start'])), None)
    others = [r for r in mine if r['direction'] == 'credit' and r['key'] != credit['key']]
    label = bare(credit.get('account_label')) or 'the account'
    outs = sorted((r for r in mine if r['direction'] == 'debit'), key=lambda r: (r['chronology_date'] or '', r['key']))
    if others or opening or _amount(outs) > amount:
        parts.add('moved', f"Moving money into {label}, an account held in {records.whose} name and another's, is not by itself taking it. Other "
                           'money went into that account too, so which money left it depends on a tracing rule. What left it is on Follow the '
                           'money.', amount, [row], also=[credit])
        return
    from services.financial.leads import _same_payee
    paid_before = [_payee(r) for r in records.rows if r['direction'] == 'debit' and r['account_id'] in records.owner_side and r['account_id'] != account]
    for r in outs:
        value = int(r['amount_minor'])
        again = claims.get(r['key'])
        why = records.explanation(r)
        if again is not None and again != i:
            parts.add('counted_twice', f'Counted again in {mark(again)}, where it leaves {label}.', value, [r], also=[row])
        elif _FEES.search(plain(r['description'])):
            parts.add('bank_fees', f'Fees the bank took from {label}.', value, [r])
        elif why:
            parts.add(why[0], why[1], value, [r], source=why[2], settled=why[3])
        elif records.tie(r):
            parts.add('supported', f"Left {label} and is on no other stated line. {records.tie(r)}.", value, [r], also=[row])
        elif any(_same_payee(_payee(r), p) for p in paid_before):
            parts.add('spent_for_owner', f"Paid from {label} to a payee {records.whose} own account also pays.", value, [r])
        else:
            parts.add('no_tie', f'Left {label}. Nothing in the records ties it to {records.trusted}.', value, [r])
    left = amount - _amount(outs)
    if left:
        last = records.covered({account})[1]
        parts.add('still_held', f"Still in {label} on {day(last) if last else 'the last statement date'}. Moving money into an account in "
                                f"{records.whose} name is not by itself taking it.", left, [row], also=[credit])


# ---------------------------------------------------------------------------
# Money the lines leave out, and the loss on an account holding several people's money
# ---------------------------------------------------------------------------

def _left_out(records, claims):
    """Payments no stated line names: those a person marked unexplained, counted once; and open leads tied to the
    trusted circle, listed beside and never added to them."""
    from services.financial.schedule import Ledger, classify
    covered = set(claims) | {records.partner[k]['key'] for k in claims if k in records.partner}
    paid = {l['id']: next((o['name'] for o in a.get('owners') or [] if o['id'] == l.get('owner_id')), 'an owner')
            for a in records.owed.get('accounts') or [] for l in (a.get('lines') or {}).get('paid') or []}
    ledger = Ledger(records.state, records.account_list, records.rows, paid)

    def counted(ids):
        """{payment id: the part of it that counts}, by the same rules as the schedule on The total, so the two never
        differ: a sum counts once, where it left, and a cash deposit is first set against cash already counted."""
        placed = classify(ledger, sorted(set(ids) | set(claims)))
        return {k: v['counted_minor'] for k, v in placed.items() if v['counted_minor'] and k not in covered}
    unexplained = {k for k, d in records.decided.items() if d['decision'] == 'unexplained' and k in records.index}
    parts = counted(unexplained)
    marked = [records.index[k] for k in unexplained if k in parts]
    listed = {}
    for lead in records.leads:
        if lead.get('check') not in LEFT_OUT_CHECKS or lead.get('route') == 'own_pay' or lead.get('kind') in NOT_A_TIE:
            continue
        listed[lead['id']] = [i for i in lead.get('transaction_ids') or [] if i in records.index and i not in records.decided
                              and not records.explanation(records.index[i]) and not records.named_fee(records.index[i])]
    open_parts = counted(unexplained | {i for ids in listed.values() for i in ids})
    seen, open_leads = set(), []
    for lead in records.leads:
        rows = [records.index[i] for i in listed.get(lead['id']) or [] if i in open_parts and i not in seen]
        if not rows:
            continue
        seen |= {r['key'] for r in rows}
        rows.sort(key=lambda r: (r['chronology_date'] or '', r['key']))
        open_leads.append(dict(lead_id=lead['id'], check=lead['check'], title=bare(lead['title']), **_figure(rows, open_parts)))
    marked.sort(key=lambda r: (r['chronology_date'] or '', r['key']))
    by = defaultdict(list)
    for r in marked:
        lead = records.tied.get(r['key']) or next((l for l in records.leads if r['key'] in (l.get('transaction_ids') or [])), None)
        by[bare(lead['title']) if lead else 'Other payments'].append(r)
    return dict(unexplained=_figure(marked, parts), unexplained_groups=[dict(title=t, **_figure(rs, parts)) for t, rs in by.items()],
                open_leads=open_leads,
                words='Payments marked unexplained on Review that no stated line names, each counted once. Open leads are listed beside '
                      'them and not added: nobody has decided them yet.')


def _figure(rows, parts=None):
    """The payments' sum per currency. ``parts``: {payment id: the part of it that counts}, where it is not all of it."""
    counted = [r for r in rows if not _weak(r)]
    part = lambda r: int((parts or {}).get(r['key'], r['amount_minor']))
    totals = defaultdict(int)
    for r in counted:
        totals[r['currency']] += part(r)
    return dict(in_part=sum(part(r) != int(r['amount_minor']) for r in counted), count=len(rows), totals=dict(totals), not_counted=len(rows) - len(counted), lines=[_line(r) for r in rows[:MAX_LINES]],
                lines_shown=min(len(rows), MAX_LINES))


def _shortfalls(records, tested):
    """For each account holding several people's money, what it is short at the last statement date beside the supported
    payments out of it and the trusted person's own money put back in."""
    out = []
    for account in records.owed.get('accounts') or []:
        last = _at_end(account)
        if account.get('kind') != 'pooled' or account.get('status') == 'no_owners' or not last:
            continue
        aid, taken = account['account_id'], {}
        for line in tested:
            for part in line['parts']:
                if part['verdict'] == 'supported':
                    for key in part['transaction_ids']:
                        row = records.index[key]
                        if row['account_id'] == aid:
                            taken[row['key']] = row
        back = [records.index[l['id']] for l in (account.get('lines') or {}).get('trusted_in') or [] if l['id'] in records.index]
        short = int(last['short_minor'])
        agrees = _amount(taken.values()) - _amount(back) == short
        out.append(dict(account_id=aid, label=bare(account['label']), date=last['date'], short_minor=short, currency=account.get('currency'),
                        owed_minor=int(last['owed_minor']), bank_minor=int(last['bank_minor']), incomplete=account['status'] != 'complete',
                        supported=_figure(sorted(taken.values(), key=lambda r: (r['chronology_date'], r['key']))),
                        put_back=_figure(back), agrees=agrees, trusted=records.trusted,
                        words=(f"Supported payments out of the account, less {records.trusted}'s own money put back, equal what the account is "
                               'short of what it owes.' if agrees else
                               'The supported lines and the shortfall differ: the stated lines leave out money, or an amount owed is not entered.')))
    return out


# ---------------------------------------------------------------------------
# The whole answer, and the database
# ---------------------------------------------------------------------------

def check_lines(data):
    """Every stated line with its parts. ``data``: ``gather``'s output, with the matter's ``stated`` lines."""
    records = Records(data)
    lines = data['matter'].get('stated') or []
    matches = [_match(line, records) for line in lines]
    claims = _claims(matches)
    tested = []
    for i, (line, match) in enumerate(zip(lines, matches)):
        parts = Parts(records, line['currency'])
        if match['owner']:
            _test_owner(line, match['plan'], *match['owner'], records, parts)
            looked = f"what is owed and paid to {match['owner'][1]['name']} in {bare(match['owner'][0]['label'])}"
        else:
            _test_payments(i, line, match, records, claims, lines, parts)
            looked = looked_for(match['plan'], records.accounts)
        notes = [w for w in (match['plan']['date_words'],) if w]
        if match['how'] in ('groups', 'one'):
            rest = [r for r in match['all_rows'] if r['key'] not in {x['key'] for x in match['rows']}]
            if rest:
                notes.append(f"{len(match['rows'])} of the {len(match['all_rows'])} payments that fit "
                             f"{'adds' if len(match['rows']) == 1 else 'add'} to the stated amount. The rest, "
                             f"{_plural(len(rest))} of {_money(_amount(rest), line['currency'])} in all, "
                             f"{'is' if len(rest) == 1 else 'are'} not in the line.")
        if match['missed'] and not match['owner']:
            notes.append(f"No payment that fits prints {' or '.join(w.title() for w in match['missed'])}.")
        if parts.total() != int(line['amount_minor']):
            raise StatedLossError(f"The parts of line {line.get('line') or i + 1} do not add to its amount; no partial test was returned.", 500)
        tested.append(dict(stated_id=line['id'], line=line.get('line'), text=line['text'], amount_minor=int(line['amount_minor']),
                           currency=line['currency'], looked_for=looked, notes=notes, parts=parts.view()))
    totals = defaultdict(lambda: defaultdict(int))
    stated = defaultdict(int)
    for line in tested:
        stated[line['currency']] += line['amount_minor']
        for part in line['parts']:
            totals[part['verdict']][line['currency']] += part['amount_minor']
    labels = {p['verdict']: p['label'] for l in tested for p in l['parts']}
    tones = {v: ('suggests' if all(p['suggested'] for l in tested for p in l['parts'] if p['verdict'] == v) and VERDICTS[v][1] == 'explained'
                 else VERDICTS[v][1]) for v in totals}
    return dict(lines=tested, stated=dict(stated),
                verdicts=[dict(verdict=v, label=labels[v], tone=tones[v], totals=dict(totals[v])) for v in ORDER if v in totals],
                omitted=_left_out(records, claims), shortfalls=_shortfalls(records, tested), trusted=records.trusted, whose=records.whose,
                note=NOTE)


def gather(session, *, case_id, matter):
    """What the test reads: payments, accounts and statements as Follow the money reads them, the leads and decisions
    of Review, and what is owed on the accounts holding several people's money."""
    from services.financial import leads as L, money_reaching as R, several_owners as S
    from services.financial.matter_suggestions import payments_read_once
    with payments_read_once():
        state, accounts, rows, periods = R._inputs(session, case_id, matter)
        raw, holders = L._inputs(session, case_id, None, None)
        ctx = L.context(matter, holders)
        proposals = L.proposals(raw, ctx, L.pairs_to_trusted(raw, ctx))
        review = L._review(session, case_id=case_id, matter_id=matter['id'], rows=None, accounts=None, checks=None, coverage=False,
                           max_lines=0)
        decided, _history = L._decisions(session, case_id, matter['id'], {r['key'] for r in raw})
        owed = S.owed_view(session, case_id=case_id, matter_id=matter['id'], matter=matter) \
            if any(a.get('kind') == 'pooled' for a in matter.get('accounts') or []) else None
    return dict(matter=matter, state=state, accounts=accounts, rows=rows, periods=periods, proposals=proposals, leads=review['leads'],
                decided=decided, owed=owed)


def verdicts_view(session, *, case_id, matter_id):
    """The stated lines of a matter, each tested against the records. Read-only; with no stated line nothing is read."""
    from services.financial.matters import MatterError, _matter, matter_view
    try:
        matter = matter_view(session, case_id, _matter(session, case_id, matter_id))
    except MatterError as exc:
        raise StatedLossError(str(exc), exc.status_code) from exc
    base = dict(case_id=str(case_id), matter_id=matter['id'], matter_revision=matter.get('revision'))
    if not matter.get('stated'):
        return dict(base, lines=[], stated={}, verdicts=[], omitted=None, shortfalls=[], trusted=None, whose=None, note=NOTE)
    return dict(base, **check_lines(gather(session, case_id=case_id, matter=matter)))
