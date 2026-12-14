"""Accounts holding several owners' money (fraud plan U7): what is owed to each owner against the bank balance.

Every name, bank and amount is invented for the test. The rules are general: nothing here names a known-answer case."""
import re
import uuid
from pathlib import Path
from unittest import TestCase

from sqlalchemy import select

from postgres.models.enums import TransactionDirection
from services.financial import several_owners as S
from services.financial.several_owners import _allocate, _fill, _rising_tide, analyse

TRUST, FIRM, OWN, ELDER, JOINT, AGENT = 'trust', 'firm', 'own', 'elder', 'joint', 'agent'
DOC = dict(evidence_file_id='f', page=1, file='ledger.pdf')
_n = [0]


def r(account, day, minor, direction, description, proof='p2'):
    _n[0] += 1
    return dict(key=f'k{_n[0]:04d}', account_id=account, chronology_date=day, amount_minor=str(minor), currency='USD',
                direction=direction, description=description, proof_class=proof, account_label=account,
                chronology_basis='transaction_date')


def owner(oid, name, account=TRUST, reference=None):
    return dict(id=oid, kind='owner', account_id=account, name=name, reference=reference)


def line(row, oid, role, account=TRUST):
    return dict(id='l-' + row['key'], kind='line', account_id=account, owner_id=oid, transaction_id=row['key'], role=role)


def fee(oid, minor, day, row=None, source=DOC):
    item = dict(id=f'fee-{oid}-{day}', kind='entitlement', account_id=TRUST, owner_id=oid, amount_minor=minor,
                currency='USD', date=day, what='fee', source=source, not_in_production=source is None)
    if row:
        item['transaction_id'] = row['key']
    return item


def opening(oid, minor, day, source=DOC):
    return dict(id=f'open-{oid}', kind='opening', account_id=TRUST, owner_id=oid, amount_minor=minor, currency='USD',
                date=day, source=source, not_in_production=source is None)


def trust_matter(owed, kinds=None):
    kinds = kinds or {TRUST: 'pooled', FIRM: 'trusted_control', OWN: 'trusted_own'}
    return dict(id='m', revision=1, accounts=[dict(account_id=a, kind=k) for a, k in kinds.items()],
                roles=[dict(role='trusted', party=dict(name='Vera Quinlan'))], owed=owed)


BALANCES = [dict(account_id=TRUST, currency='USD', balance_kind='asset', periods=[
    dict(start='2025-01-01', end='2025-01-31', opening_minor='2000000', closing_minor=None)])]


def trust_case():
    """Three clients in a trust account opening with 20,000.00 held for Ames. Bell's 50,000.00 arrives, 10,000.00
    goes to the firm with no fee, Ames is paid; Cole's 60,000.00 arrives and only then is Bell paid (lapping)."""
    rows = dict(
        bell_in=r(TRUST, '2025-01-10', 5000000, 'credit', 'WIRE IN ORIG SHALE MUTUAL REF CLM 55-1'),
        bell_fee=r(TRUST, '2025-01-12', 1000000, 'debit', 'TRANSFER TO OPERATING XXXX9001 FEE BELL'),
        ames_paid=r(TRUST, '2025-01-15', 2000000, 'debit', 'WIRE OUT BNF T AMES'),
        taken=r(TRUST, '2025-02-03', 3500000, 'debit', 'TRANSFER TO OPERATING XXXX9001'),
        int_in=r(TRUST, '2025-02-27', 1234, 'credit', 'INTEREST CREDIT'),
        int_out=r(TRUST, '2025-03-01', 1234, 'debit', 'FOUNDATION'),
        cole_in=r(TRUST, '2025-03-10', 6000000, 'credit', 'DEPOSIT'),
        bell_paid=r(TRUST, '2025-03-14', 4000000, 'debit', 'WIRE OUT BNF L BELL'),
        own_in=r(TRUST, '2025-03-20', 500000, 'credit', 'TRANSFER FROM CU V QUINLAN'),
    )
    owed = [owner('ames', 'T Ames'), owner('bell', 'L Bell', reference='CLM 55-1'), owner('cole', 'Cole'),
            opening('ames', 2000000, '2025-01-01'), fee('bell', 1000000, '2025-01-12', rows['bell_fee']),
            line(rows['bell_in'], 'bell', 'received'), line(rows['ames_paid'], 'ames', 'paid'),
            line(rows['cole_in'], 'cole', 'received'), line(rows['bell_paid'], 'bell', 'paid')]
    return rows, owed


def run(rows, owed, **kw):
    kinds = kw.pop('kinds', None)
    return analyse(list(rows.values()) if isinstance(rows, dict) else rows, matter=trust_matter(owed, kinds),
                   identifiers={FIRM: '5550009001'}, balances=BALANCES, **kw)


def account_of(result, account=TRUST):
    return next(a for a in result['accounts'] if a['account_id'] == account)


def leads(result, kind):
    return [l for l in result['leads'] if l['kind'] == kind]


class OwedSeriesTests(TestCase):
    def test_month_end_owed_bank_and_shortfall_to_the_cent(self):
        rows, owed = trust_case()
        acc = account_of(run(rows, owed))
        got = [(m['month'], m['owed_minor'], m['bank_minor'], m['short_minor']) for m in acc['month_ends']]
        # Jan: 20,000 + 50,000 - 10,000 fee - 20,000 paid = 40,000 owed; bank 20,000 + 50,000 - 10,000 - 20,000 = 40,000.
        # Feb: 35,000 left with no fee: bank 5,000 (+12.34 interest not yet paid on), owed 40,000.
        # Mar: Cole 60,000 in, Bell 40,000 out, her own 5,000 in: owed 60,000, bank 30,000.
        self.assertEqual(got, [('2025-01', 4000000, 4000000, 0), ('2025-02', 4000000, 501234, 3498766),
                               ('2025-03', 6000000, 3000000, 3000000)])
        self.assertEqual(acc['status'], 'complete')
        self.assertEqual(acc['first_short'], '2025-02-03')

    def test_an_unattributed_deposit_makes_the_figures_incomplete_never_zero(self):
        rows, owed = trust_case()
        owed = [o for o in owed if o.get('transaction_id') != rows['cole_in']['key']]
        result = run(rows, owed)
        acc = account_of(result)
        self.assertEqual(acc['status'], 'incomplete')
        self.assertEqual(acc['figures']['unattributed_in']['ids'], [rows['cole_in']['key']])
        [short] = leads(result, 'pooled_short')
        self.assertIn('attributed to no one, so the gap may be larger', short['reason'])
        check = S.review_leads('owed')
        from unittest.mock import patch
        with patch.object(S, '_for_review', return_value=result):
            self.assertIn('figures are incomplete', check(None, 'c', dict(id='m'))['words'])

    def test_an_account_with_no_owners_says_so(self):
        rows, _ = trust_case()
        acc = account_of(run(rows, []))
        self.assertEqual(acc['status'], 'no_owners')
        self.assertIsNone(acc['tracing'])

    def test_an_amount_with_no_document_is_listed_and_not_counted(self):
        rows, owed = trust_case()
        owed = [opening('ames', 2000000, '2025-01-01', source=None) if o['id'] == 'open-ames' else o for o in owed]
        acc = account_of(run(rows, owed))
        self.assertEqual(acc['not_counted'][0]['entry_id'], 'open-ames')
        # Ames's 20,000.00 held is not counted, so paying Ames takes Ames below zero; the sum owed counts only owners
        # still owed (Bell's 40,000.00).
        self.assertEqual(acc['month_ends'][0]['owed_minor'], 4000000)
        self.assertEqual(next(o for o in acc['owners'] if o['id'] == 'ames')['below_zero']['owed_minor'], -2000000)

    def test_interest_pairs_close_and_count_for_no_one(self):
        rows, owed = trust_case()
        acc = account_of(run(rows, owed))
        self.assertEqual(acc['interest']['count'], 1)
        pair = acc['interest']['pairs'][0]
        self.assertEqual((pair['credit']['id'], pair['debit']['id']), (rows['int_in']['key'], rows['int_out']['key']))
        self.assertNotIn(rows['int_out']['key'], acc['figures']['unattributed_out']['ids'])
        self.assertIn('same amount within 5 days', acc['interest']['rule'])

    def test_interest_paid_on_too_late_is_not_paired(self):
        rows = [r(TRUST, '2025-01-28', 500, 'credit', 'INTEREST CREDIT'), r(TRUST, '2025-02-10', 500, 'debit', 'REMIT')]
        acc = account_of(run(rows, [owner('a', 'Ann Lowe')]))
        self.assertEqual(acc['interest']['count'], 0)

    def test_the_trusted_persons_own_money_is_marked_on_its_month(self):
        rows, owed = trust_case()
        acc = account_of(run(rows, owed))
        self.assertEqual(acc['figures']['trusted_in']['ids'], [rows['own_in']['key']])
        self.assertEqual(acc['month_ends'][2]['notes'], ["20 Mar 2025: 5,000.00 in from Vera's own money"])

    def test_p3_lines_are_listed_beside_and_not_counted(self):
        rows, owed = trust_case()
        rows['cole_in']['proof_class'] = 'p3'
        acc = account_of(run(rows, owed))
        self.assertEqual(acc['figures']['p3_attributed']['ids'], [rows['cole_in']['key']])
        self.assertEqual(acc['month_ends'][2]['owed_minor'], 0 + 0)  # Bell paid 40,000 of 40,000; Cole's line not counted

    def test_printed_closing_balances_that_disagree_with_the_lines_are_listed(self):
        rows, owed = trust_case()
        balances = [dict(BALANCES[0], periods=[dict(BALANCES[0]['periods'][0], closing_minor='3999999')])]
        acc = account_of(analyse(list(rows.values()), matter=trust_matter(owed), identifiers={FIRM: '5550009001'},
                                 balances=balances))
        self.assertEqual(acc['mismatches'], [dict(date='2025-01-31', printed_minor=3999999, from_lines_minor=4000000)])


class LeadTests(TestCase):
    def test_lapping_fires_on_the_late_payment_and_not_on_the_on_time_one(self):
        rows, owed = trust_case()
        result = run(rows, owed)
        [lap] = leads(result, 'lapping')
        self.assertEqual(lap['transaction_ids'], sorted([rows['bell_paid']['key'], rows['cole_in']['key']]))
        self.assertEqual(lap['title'], "L Bell paid 4 days after Cole's money arrived")
        self.assertIn('could not have covered the payment', lap['reason'])
        self.assertFalse(any(rows['ames_paid']['key'] in l['transaction_ids'] for l in leads(result, 'lapping')))

    def test_no_lapping_when_the_balance_covered_the_payment(self):
        rows, owed = trust_case()
        del rows['taken']  # nothing left with no fee: the balance never falls below what is owed
        self.assertEqual(leads(run(rows, owed), 'lapping'), [])

    def test_transfers_to_the_firm_with_no_fee_entered(self):
        rows, owed = trust_case()
        result = run(rows, owed)
        [lead] = leads(result, 'to_trusted_no_entitlement')
        self.assertEqual(lead['transaction_ids'], [rows['taken']['key']])
        self.assertEqual(account_of(result)['figures']['to_trusted_entitled']['ids'], [rows['bell_fee']['key']])
        self.assertIn("Vera's accounts", lead['title'])

    def test_the_shortfall_lead_lists_the_payments_no_one_explains(self):
        rows, owed = trust_case()
        [short] = leads(run(rows, owed), 'pooled_short')
        self.assertEqual(short['transaction_ids'], [rows['taken']['key']])
        self.assertEqual(short['short_minor'], '3000000')
        self.assertIn('(from the amounts you entered)', short['title'])

    def test_an_owner_paid_more_than_was_held_for_them(self):
        rows, owed = trust_case()
        owed = [o for o in owed if o['id'] != 'open-ames']
        result = run(rows, owed)
        [below] = leads(result, 'owner_below_zero')
        self.assertEqual(below['transaction_ids'], [rows['ames_paid']['key']])
        self.assertIn('another owner\'s money paid the difference', below['reason'])

    def test_a_correction_moves_the_figures_by_exactly_the_correction(self):
        """The attribution was made on the original line; the replacement carries it and only its value counts."""
        rows, owed = trust_case()
        before = account_of(run(rows, owed))['month_ends'][2]
        fixed = dict(rows['cole_in'], key='k-fixed', amount_minor='5900000')
        rows2 = {k: v for k, v in rows.items() if k != 'cole_in'}
        rows2['fixed'] = fixed
        after = account_of(run(rows2, owed, superseded={rows['cole_in']['key']: 'k-fixed'}))
        self.assertEqual(before['owed_minor'] - after['month_ends'][2]['owed_minor'], 100000)
        self.assertEqual(before['bank_minor'] - after['month_ends'][2]['bank_minor'], 100000)
        self.assertEqual(after['changed_since_decision'][0]['now'], 'k-fixed')
        self.assertEqual(after['status'], 'complete')

    def test_review_leads_take_the_review_shape(self):
        from unittest.mock import patch
        from services.financial.lead_checks import registered_lead_checks
        rows, owed = trust_case()
        result = run(rows, owed)
        keys = {c['key']: c['run'] for c in registered_lead_checks()}
        self.assertEqual(keys['owed'], 'services.financial.several_owners:check_owed')
        self.assertEqual(keys['contribution'], 'services.financial.several_owners:check_contribution')
        with patch.object(S, '_for_review', return_value=result):
            got = S.check_owed(None, 'c', dict(id='m'))
        self.assertEqual(sorted(l['kind'] for l in got['leads']), ['lapping', 'pooled_short', 'to_trusted_no_entitlement'])
        for lead in got['leads']:
            self.assertEqual(set(lead) >= {'id', 'kind', 'title', 'transaction_ids', 'amount_minor', 'currency',
                                           'explanation', 'limitation', 'to_account_ids', 'to_names'}, True)
            self.assertIn('not a finding', lead['limitation'])


class SuggestionTests(TestCase):
    def test_a_name_or_reference_on_a_line_is_suggested_and_counts_nothing(self):
        rows, owed = trust_case()
        bare = [o for o in owed if o['kind'] == 'owner']
        result = run(rows, bare)
        acc = account_of(result)
        by_line = {s['line']['id']: s for s in acc['suggestions']}
        self.assertEqual(by_line[rows['bell_in']['key']]['owner_id'], 'bell')
        self.assertIn('CLM 55-1', by_line[rows['bell_in']['key']]['reason'])
        self.assertEqual((by_line[rows['bell_paid']['key']]['role'], by_line[rows['ames_paid']['key']]['owner_id']),
                         ('paid', 'ames'))
        self.assertNotIn(rows['cole_in']['key'], by_line)  # a plain DEPOSIT names no owner
        self.assertNotIn(rows['bell_fee']['key'], by_line)  # a transfer to the firm is never suggested as paid to Bell
        self.assertEqual(acc['month_ends'][-1]['owed_minor'], 0)  # nothing counts until confirmed

    def test_a_fee_transfer_is_suggested_as_the_fee_entered(self):
        rows, owed = trust_case()
        owed = [o for o in owed if o['kind'] == 'owner'] + [fee('bell', 1000000, '2025-01-12')]
        acc = account_of(run(rows, owed))
        [s] = [s for s in acc['suggestions'] if s['line']['id'] == rows['bell_fee']['key']]
        self.assertEqual((s['kind'], s['entitlement_id']), ('link_entitlement', 'fee-bell-2025-01-12'))


class JointTests(TestCase):
    def test_each_holders_contribution_and_what_left_for_the_trusted_person(self):
        out = r(ELDER, '2025-07-08', 4000000, 'debit', 'TRANSFER TO JOINT')
        inn = r(JOINT, '2025-07-08', 4000000, 'credit', 'TRANSFER FROM RIVER BANK')
        to_agent = r(JOINT, '2025-07-10', 600000, 'debit', 'ONLINE TRANSFER TO CHK XXXX8812')
        car = r(JOINT, '2025-08-22', 980000, 'debit', 'ACH DEBIT HILLTOP MOTORS')
        care = r(JOINT, '2025-09-05', 685000, 'debit', 'ACH DEBIT LINDEN CARE')
        rows = [out, inn, to_agent, car, care]
        kinds = {ELDER: 'owner', JOINT: 'joint', AGENT: 'trusted_own'}
        matter = dict(id='m', revision=1, accounts=[dict(account_id=a, kind=k) for a, k in kinds.items()],
                      roles=[dict(role='owner', party=dict(name='Ruth Lowe')), dict(role='trusted', party=dict(name='Tom Hale'))],
                      owed=[owner('ruth', 'Ruth Lowe', JOINT), owner('tom', 'Tom Hale', JOINT)])
        pairs = [dict(debit_id=out['key'], credit_id=inn['key'])]
        result = analyse(rows, matter=matter, identifiers={AGENT: '6602 7714 8812'}, transfer_pairs=pairs,
                         paid_for_ids={car['key']: 'one-off purchase'})
        acc = account_of(result, JOINT)
        [s] = acc['suggestions']
        self.assertEqual((s['line']['id'], s['owner_id'], s['role']), (inn['key'], 'ruth', 'received'))
        self.assertEqual(acc['contribution']['holders'][0]['put_in_minor'], 0)  # nothing counts until confirmed
        matter['owed'].append(line(inn, 'ruth', 'received', JOINT))
        result = analyse(rows, matter=matter, identifiers={AGENT: '6602 7714 8812'}, transfer_pairs=pairs,
                         paid_for_ids={car['key']: 'one-off purchase'})
        acc = account_of(result, JOINT)
        holders = {h['name']: h for h in acc['contribution']['holders']}
        self.assertEqual((holders['Ruth Lowe']['put_in_minor'], holders['Ruth Lowe']['share_basis_points']), (4000000, 10000))
        self.assertEqual(holders['Tom Hale']['put_in_minor'], 0)
        self.assertEqual(acc['contribution']['left_for_trusted']['ids'], sorted([to_agent['key'], car['key']]))
        self.assertEqual(acc['contribution']['left_for_trusted']['total_minor'], '1580000')
        self.assertIn('not a ruling on who owns the money', acc['contribution']['words'])
        [lead] = leads(result, 'joint_beyond_contribution')
        self.assertEqual(lead['check'], 'contribution')
        self.assertIsNone(acc['tracing'])


class TracingRuleTests(TestCase):
    def test_lowest_balance_worked_numbers(self):
        # A puts in 100, the fund falls to 50; B puts in 100, the fund ends at 120: capped at 50 and 100, then 120
        # shared 50:100.
        self.assertEqual(_fill(12000, {'A': 5000, 'B': 10000}, {'A': 5000, 'B': 10000}), {'A': 4000, 'B': 8000})

    def test_net_loss_and_rising_tide_worked_numbers(self):
        put_in = {'a': 15000000, 'b': 15000000, 'c': 15000000}
        took = {'a': 6000000, 'b': 3000000, 'c': 0}
        net = {k: put_in[k] - took[k] for k in put_in}
        self.assertEqual(_fill(6000000, net, net), {'a': 1500000, 'b': 2000000, 'c': 2500000})
        self.assertEqual(_rising_tide(6000000, put_in, took, net), {'a': 0, 'b': 1500000, 'c': 4500000})

    def test_shares_are_whole_cents_and_sum_to_what_is_shared(self):
        parts = _allocate(100, {'a': 1, 'b': 1, 'c': 1})
        self.assertEqual(sum(parts.values()), 100)
        self.assertEqual(sorted(parts.values()), [33, 33, 34])

    def test_every_rules_figure_is_shown_and_none_is_chosen(self):
        rows, owed = trust_case()
        result = run(rows, owed)
        tracing = account_of(result)['tracing']
        self.assertEqual({o['name'] for o in tracing['owners']}, {'Cole'})
        self.assertEqual(set(tracing['totals']), {'pro_rata', 'lowest_balance', 'net_loss', 'rising_tide'})
        self.assertEqual([r['key'] for r in result['rules']], ['pro_rata', 'lowest_balance', 'net_loss', 'rising_tide'])
        self.assertNotIn('chosen', json_text(tracing))


def json_text(value):
    import json
    return json.dumps(value)


class WordsTests(TestCase):
    def test_no_em_dash_no_legal_citation_and_no_finding_words(self):
        source = Path(S.__file__).read_text()
        strings = re.findall(r"'([^'\n]{20,})'|\"([^\"\n]{20,})\"", source)
        words = ' '.join(a or b for a, b in strings)
        self.assertNotIn('—', source)
        for banned in ('theft', 'stolen', 'fraud', 'misappropriat', ' v. ', 'Restatement', 'Hallett', 'embezzle'):
            self.assertNotIn(banned, words.lower() if banned.islower() else words)


from tests.test_financial_matters import MatterBase  # noqa: E402


class MatterOwedTests(MatterBase):
    """What is owed is a person's entries on the matter, through the same decision log as every other part."""

    def pooled(self):
        from services.financial import matters as M
        matter = self.change(self.new(), account_kind=M.AccountKindInput(account_id=self.account.id, kind='pooled'))
        return M, matter

    def test_owners_amounts_and_lines_are_decisions_with_their_document(self):
        M, matter = self.pooled()
        self.assertFalse(next(t for t in matter['tests']['tests'] if t['key'] == 'owed')['ready'])
        matter = self.change(matter, add_owed=M.OwedInput(kind='owner', account_id=self.account.id, name='  Ann   Lowe ',
                                                          reference='CLM 1'))
        self.assertTrue(next(t for t in matter['tests']['tests'] if t['key'] == 'owed')['ready'])
        ann = matter['owed'][0]
        self.assertEqual((ann['name'], ann['basis'], ann['set_by']), ('Ann Lowe', 'person', 'Investigator'))
        src = M.PageSource(evidence_file_id=self.file.id, page=2)
        matter = self.change(matter, add_owed=M.OwedInput(kind='opening', account_id=self.account.id,
                                                          owner_id=uuid.UUID(ann['id']), amount_minor=10000,
                                                          currency='USD', date='2025-01-01', source=src))
        self.assertEqual(matter['owed'][1]['source']['file'], 'power-of-attorney.pdf')
        document = self.make_copy(rows=())
        from postgres.models.financial import FinancialStatementPeriod
        period = self.db.scalar(select(FinancialStatementPeriod).where(FinancialStatementPeriod.source_document_id == document.id))
        row = self.add_row(period, document, amount=5000, direction=TransactionDirection.credit,
                           content_hash=uuid.uuid4().hex * 2)
        matter = self.change(matter, add_owed=M.OwedInput(kind='line', account_id=self.account.id,
                                                          owner_id=uuid.UUID(ann['id']), transaction_id=row.id,
                                                          role='received'))
        with self.assertRaises(M.MatterError) as caught:
            self.change(matter, add_owed=M.OwedInput(kind='line', account_id=self.account.id,
                                                     owner_id=uuid.UUID(ann['id']), transaction_id=row.id, role='paid'))
        self.assertEqual(caught.exception.status_code, 409)
        with self.assertRaises(M.MatterError):  # an owner with entries cannot be removed first
            self.change(matter, remove_owed=uuid.UUID(ann['id']))
        self.assertEqual(len(matter['history']), 4)  # the account kind, the owner, the amount, the line
        self.assertEqual(matter['history'][-1]['part'], 'owed')
        view = S.owed_view(self.db, case_id=self.case.id, matter_id=uuid.UUID(matter['id']))
        [acc] = view['accounts']
        self.assertEqual(acc['owners'][0]['owed_minor'], 15000)
        self.assertEqual(acc['owners'][0]['lines'], [str(row.id)])

    def test_an_amount_needs_its_document_or_not_in_the_production(self):
        M, matter = self.pooled()
        matter = self.change(matter, add_owed=M.OwedInput(kind='owner', account_id=self.account.id, name='Ann Lowe'))
        with self.assertRaises(ValueError):
            M.OwedInput(kind='entitlement', account_id=self.account.id, owner_id=uuid.UUID(matter['owed'][0]['id']),
                        amount_minor=100, currency='USD', date='2025-01-01', what='fee')
        with self.assertRaises(ValueError):  # never a float
            M.OwedInput(kind='opening', account_id=self.account.id, owner_id=uuid.UUID(matter['owed'][0]['id']),
                        amount_minor=1.5, currency='USD', date='2025-01-01', not_in_production=True)

    def test_an_account_not_marked_cannot_hold_owners(self):
        from services.financial import matters as M
        matter = self.new()
        with self.assertRaises(M.MatterError):
            self.change(matter, add_owed=M.OwedInput(kind='owner', account_id=self.account.id, name='Ann Lowe'))

    def test_a_suggestion_loupe_no_longer_makes_is_refused(self):
        M, matter = self.pooled()
        matter = self.change(matter, add_owed=M.OwedInput(kind='owner', account_id=self.account.id, name='Ann Lowe'))
        with self.assertRaises(M.MatterError) as caught:
            self.change(matter, add_owed=M.OwedInput(kind='line', account_id=self.account.id,
                                                     owner_id=uuid.UUID(matter['owed'][0]['id']),
                                                     transaction_id=uuid.uuid4(), role='received', suggestion_id='abc'))
        self.assertEqual(caught.exception.status_code, 409)
