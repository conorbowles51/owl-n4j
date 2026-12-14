import json
import uuid
from unittest import TestCase

from sqlalchemy import select

from postgres.models.enums import TransactionDirection

from services.financial.before_after import analyse, anchors_from_matter, place_of, short_name

OWNER, TRUSTED, CONTROL, POOLED, JOINT = 'acct-owner', 'acct-trusted', 'acct-control', 'acct-pooled', 'acct-joint'
LABELS = {OWNER: 'Edith Varga · 0451', TRUSTED: 'Dale Prentiss · 8812', CONTROL: 'Firm · 2207',
          POOLED: 'Client trust · 2201', JOINT: 'Edith and Dale · 8840'}
_n = [0]


def row(account, day, description, amount, direction='debit', proof='p2', category=None, key=None, **extra):
    _n[0] += 1
    return dict(key=key or f'k{_n[0]:04d}', account_id=account, account_label=LABELS[account], chronology_date=day,
                chronology_basis='transaction_date', description=description, amount_minor=str(amount),
                direction=direction, currency='USD', proof_class=proof, category=category, **extra)


def matter(*, authority=(), accounts=None, roles=None, **more):
    accounts = accounts if accounts is not None else {OWNER: 'owner', TRUSTED: 'trusted_own'}
    return dict(title='Matter 1', roles=roles if roles is not None else [
        dict(id='r1', role='owner', party=dict(name='Edith Varga (synthetic)')),
        dict(id='r2', role='trusted', party=dict(name='Dale Prentiss (synthetic)'))],
        accounts=[dict(account_id=a, kind=k) for a, k in accounts.items()], authority=list(authority), **more)


DOC = dict(evidence_file_id='poa', page=1, file='power-of-attorney.pdf')
START = dict(id='a1', kind='dates', date_from='2025-03-14', what='Power of attorney signed', source=DOC)
CARE = dict(id='a2', kind='life_event', event='moved_into_care', date_from='2025-06-01', source=dict(DOC, file='admission.pdf'))


def case_rows():
    rows = []
    for month in range(1, 6):  # her own small cash at her home ATM before she moved
        rows.append(row(OWNER, f'2025-{month:02d}-06', 'ATM WITHDRAWAL RIVERBEND MAIN ST', 8000, category='Cash withdrawals'))
        rows.append(row(OWNER, f'2025-{month:02d}-20', 'ATM WITHDRAWAL RIVERBEND MAIN ST', 6000, category='Cash withdrawals'))
        rows.append(row(OWNER, f'2025-{month:02d}-10', 'DEBIT CARD HOLLIS GROCERY RIVERBEND', 4500, to_name='HOLLIS GROCERY'))
    for month in range(6, 13):  # after she moved into care: larger cash near him
        rows.append(row(OWNER, f'2025-{month:02d}-08', 'ATM WITHDRAWAL TALLOWMERE FCU HADLEY 07', 40000, category='Cash withdrawals'))
        rows.append(row(OWNER, f'2025-{month:02d}-22', 'ATM WITHDRAWAL TALLOWMERE FCU HADLEY 12', 30000, category='Cash withdrawals'))
        rows.append(row(OWNER, f'2025-{month:02d}-15', 'DEBIT CARD IRONCLAD FITNESS HADLEY', 4900, to_name='IRONCLAD FITNESS HADLEY'))
    rows.append(row(OWNER, '2025-11-05', 'RETURNED ITEM FEE ACH WILLOWMERE CARE RESIDENCE NSF', 3500))
    rows.append(row(OWNER, '2025-11-12', 'ACH DEBIT WILLOWMERE CARE RESIDENCE INCL LATE FEE', 688500, to_name='WILLOWMERE CARE RESIDENCE'))
    # his account: pay, a transfer from her (paired), cash deposits, a refund, an unexplained credit
    for month in range(1, 13):
        rows.append(row(TRUSTED, f'2025-{month:02d}-15', 'ACH CREDIT HADLEY SCHOOL DIST PAYROLL', 198236, 'credit',
                        category='Payroll', from_name='HADLEY SCHOOL DIST'))
    rows.append(row(OWNER, '2025-07-01', 'ONLINE TRANSFER TO D PRENTISS', 250000, key='pair-out'))
    rows.append(row(TRUSTED, '2025-07-02', 'ONLINE TRANSFER FROM E VARGA', 250000, 'credit', key='pair-in'))
    rows.append(row(TRUSTED, '2025-08-04', 'CASH DEPOSIT HADLEY BRANCH', 60000, 'credit'))
    rows.append(row(TRUSTED, '2025-09-04', 'CASH DEPOSIT HADLEY BRANCH', 50000, 'credit'))
    rows.append(row(TRUSTED, '2025-09-10', 'REFUND SUMMIT OUTFITTERS', 3999, 'credit'))
    rows.append(row(TRUSTED, '2025-10-10', 'DEPOSIT', 120000, 'credit'))
    return sorted(rows, key=lambda r: (r['chronology_date'], r['key']))


PAIRS = [dict(debit_id='pair-out', credit_id='pair-in')]


def leads_of(result, kind):
    return [lead for lead in result['leads'] if lead['kind'] == kind]


class BeforeAfterTests(TestCase):
    def test_her_own_small_cash_before_the_date_never_fires_and_cash_after_the_event_does(self):
        rows = case_rows()
        result = analyse(rows, matter=matter(authority=[START, CARE]), transfer_pairs=PAIRS)
        before = {r['key'] for r in rows if 'RIVERBEND MAIN' in r['description']}
        after = {r['key'] for r in rows if 'HADLEY 07' in r['description'] or 'HADLEY 12' in r['description']}
        for kind in ('cash_after_start', 'cash_after_event'):
            [lead] = leads_of(result, kind)
            self.assertEqual(set(lead['transaction_ids']), after, kind)
            self.assertFalse(before & set(lead['transaction_ids']))
            self.assertEqual(lead['figure']['total_minor'], str(14 * 0 + 7 * 70000))
            self.assertIn('Who took the cash is not on the statement', lead['limitation'])
        [event] = leads_of(result, 'cash_after_event')
        self.assertEqual(event['new_places'], ['TALLOWMERE FCU HADLEY'])
        self.assertEqual(event['anchor']['date'], '2025-06-01')

    def test_without_a_date_no_before_and_after_lead_is_raised_and_the_monthly_cash_is_still_shown(self):
        result = analyse(case_rows(), matter=matter(), transfer_pairs=PAIRS)
        self.assertEqual(result['anchors'], [])
        self.assertEqual(leads_of(result, 'cash_after_start') + leads_of(result, 'cash_after_event'), [])
        owner = next(c for c in result['cash_months'] if c['account_id'] == OWNER)
        self.assertEqual(len(owner['months']), 12)
        self.assertEqual(owner['months'][0]['cash_out']['count'], 2)

    def test_a_returned_item_and_a_late_fee_are_listed(self):
        result = analyse(case_rows(), matter=matter(authority=[START]), transfer_pairs=PAIRS)
        [lead] = leads_of(result, 'returned_or_fee')
        self.assertEqual([l['description'] for l in lead['lines']],
                         ['RETURNED ITEM FEE ACH WILLOWMERE CARE RESIDENCE NSF', 'ACH DEBIT WILLOWMERE CARE RESIDENCE INCL LATE FEE'])

    def test_an_address_change_is_shown_as_loupes_reading_with_its_status(self):
        suggestion = dict(id='s1', status='open', summary='From June 2025 the statements go to a new address.',
                          evidence={}, resolved_by=None, resolved_at=None)
        result = analyse(case_rows(), matter=matter(), address_suggestions=[suggestion])
        self.assertEqual(result['addresses'], [suggestion])

    def test_deposits_into_his_account_are_classed_and_cash_and_unexplained_ones_raise_the_lead(self):
        result = analyse(case_rows(), matter=matter(), transfer_pairs=PAIRS)
        [entry] = result['deposits']
        classes = {c['key']: c['figure']['count'] for c in entry['classes']}
        self.assertEqual(classes, dict(from_owner=1, own_account=0, other_account=0, pay=12, refund=1, bank=0, cash=2, other=1))
        [lead] = leads_of(result, 'deposit_no_source')
        self.assertEqual(lead['figure']['total_minor'], str(60000 + 50000 + 120000))
        self.assertEqual(entry['no_source']['count'], 3)

    def test_money_from_the_owner_is_never_read_as_his_own_transfer(self):
        """The bank deposits worksheet subtracts only money from his other accounts: money from her accounts, or from
        an account with no role, stays in his deposits for a person to judge."""
        rows = [row(OWNER, '2025-03-01', 'TRANSFER TO D PRENTISS', 40000, key='o-out'),
                row(TRUSTED, '2025-03-01', 'TRANSFER IN', 40000, 'credit', key='o-in'),
                row(CONTROL, '2025-04-01', 'TRANSFER TO DALE', 30000, key='c-out'),
                row(TRUSTED, '2025-04-01', 'TRANSFER IN', 30000, 'credit', key='c-in'),
                row(POOLED, '2025-05-01', 'TRANSFER OUT', 20000, key='u-out'),
                row(TRUSTED, '2025-05-01', 'TRANSFER IN', 20000, 'credit', key='u-in'),
                # Both her account and his other account could be the source: her money wins.
                row(OWNER, '2025-06-01', 'TRANSFER OUT', 10000, key='b-out1'),
                row(CONTROL, '2025-06-02', 'TRANSFER OUT', 10000, key='b-out2'),
                row(TRUSTED, '2025-06-02', 'TRANSFER IN', 10000, 'credit', key='b-in')]
        pairs = [dict(debit_id=d, credit_id=c) for d, c in
                 [('o-out', 'o-in'), ('c-out', 'c-in'), ('u-out', 'u-in'), ('b-out1', 'b-in'), ('b-out2', 'b-in')]]
        result = analyse(rows, matter=matter(accounts={OWNER: 'owner', TRUSTED: 'trusted_own', CONTROL: 'trusted_control'}),
                         transfer_pairs=pairs)
        entry = next(d for d in result['deposits'] if d['account_id'] == TRUSTED)
        classes = {c['key']: c['figure']['ids'] for c in entry['classes']}
        self.assertEqual(classes['from_owner'], ['o-in', 'b-in'])
        self.assertEqual(classes['own_account'], ['c-in'])
        self.assertEqual(classes['other_account'], ['u-in'])
        self.assertEqual(leads_of(result, 'deposit_no_source'), [])

    def test_an_account_under_their_control_lists_its_deposits_without_a_lead(self):
        rows = [row(CONTROL, '2025-01-05', 'MOBILE DEPOSIT', 90000, 'credit'),
                row(CONTROL, '2025-02-05', 'MOBILE DEPOSIT', 80000, 'credit')]
        result = analyse(rows, matter=matter(accounts={CONTROL: 'trusted_control'}))
        self.assertEqual(leads_of(result, 'deposit_no_source'), [])
        self.assertEqual(result['deposits'][0]['no_source']['count'], 2)
        self.assertIn('not raised as leads', result['deposits'][0]['words'])

    def test_the_trusted_persons_own_money_into_a_pooled_account_is_kept_apart_from_client_deposits(self):
        rows = [row(POOLED, '2025-12-01', 'TRANSFER FROM LAKEMONT CU C ABELARD', 1000000, 'credit', key='in'),
                row(TRUSTED, '2025-12-01', 'ONLINE TRANSFER TO GRANITE RIDGE', 1000000, key='out'),
                row(POOLED, '2025-11-01', 'WIRE IN ORIG HARBORLINE INSURANCE CO', 5000000, 'credit'),
                row(POOLED, '2025-11-30', 'INTEREST CREDIT', 1200, 'credit')]
        result = analyse(rows, matter=matter(accounts={POOLED: 'pooled', TRUSTED: 'trusted_own'},
                                             roles=[dict(id='r', role='trusted', party=dict(name='Corinne Abelard'))]),
                         transfer_pairs=[dict(debit_id='out', credit_id='in')])
        [pooled] = result['pooled']
        self.assertEqual(pooled['trusted_money']['ids'], ['in'])
        self.assertEqual(pooled['received']['total_minor'], '5000000')
        [lead] = leads_of(result, 'own_money_into_pooled')
        self.assertEqual(lead['transaction_ids'], ['in'])

    def test_the_month_business_cash_deposits_fall_is_suggested_not_recorded(self):
        rows = [row(OWNER, f'2025-{m:02d}-10', 'BRANCH DEPOSIT CASH', 900000 if m < 6 else 600000, 'credit')
                for m in range(1, 13)]
        result = analyse(rows, matter=matter(accounts={OWNER: 'owner'}))
        suggestion = result['cash_months'][0]['suggested_change']
        self.assertEqual(suggestion['month'], '2025-06')
        self.assertTrue(suggestion['words'].startswith('Loupe suggests'))
        self.assertEqual(result['anchors'], [])

    def test_p3_lines_are_counted_beside_the_total_not_in_it(self):
        rows = case_rows()
        weak = next(r for r in rows if 'HADLEY 07' in r['description'] and r['chronology_date'] >= '2025-07')
        weak['proof_class'] = 'p3'
        [lead] = leads_of(analyse(rows, matter=matter(authority=[CARE])), 'cash_after_event')
        self.assertEqual(lead['figure']['count'], 14)
        self.assertEqual(lead['figure']['not_counted'], 1)
        self.assertEqual(lead['figure']['total_minor'], str(7 * 70000 - 40000))

    def test_money_moved_between_her_own_accounts_is_shown_not_counted_as_a_new_payee(self):
        rows = case_rows() + [row(JOINT, '2025-07-08', 'TRANSFER FROM RIVERBEND SAVINGS BANK', 4000000, 'credit', key='j-in'),
                              row(OWNER, '2025-07-07', 'TRANSFER TO TALLOWMERE FCU', 4000000, key='j-out')]
        result = analyse(sorted(rows, key=lambda r: (r['chronology_date'], r['key'])),
                         matter=matter(authority=[START], accounts={OWNER: 'owner', JOINT: 'joint', TRUSTED: 'trusted_own'}),
                         transfer_pairs=PAIRS + [dict(debit_id='j-out', credit_id='j-in')])
        self.assertFalse(any('j-out' in lead['transaction_ids'] for lead in result['leads']))
        section = next(s for s in result['comparisons'][0]['accounts'] if s['account_id'] == OWNER)
        self.assertEqual(section['own_moves']['figure']['ids'], ['j-out'])
        self.assertIn('IRONCLAD FITNESS HADLEY', [p['payee'] for p in section['new_payees']])

    def test_leads_and_totals_are_identical_with_and_without_a_brief(self):
        plain = analyse(case_rows(), matter=matter(authority=[START, CARE]), transfer_pairs=PAIRS)
        _n[0] = 0
        plain = analyse(case_rows(), matter=matter(authority=[START, CARE]), transfer_pairs=PAIRS)
        _n[0] = 0
        briefed = analyse(case_rows(), matter=matter(authority=[START, CARE], brief=dict(
            text='Dale took about 120,000 from her savings.', readings=[dict(kind='figure', value='120000')])),
            transfer_pairs=PAIRS)
        self.assertEqual(json.dumps(plain['leads'], sort_keys=True), json.dumps(briefed['leads'], sort_keys=True))

    def test_anchors_carry_their_document_or_not_in_the_production(self):
        anchors = anchors_from_matter(matter(authority=[START, CARE, dict(id='a3', kind='dates', date_to='2025-11-30',
                                                                         source=dict(evidence_file_id='f', page=2))]))
        self.assertEqual([(a['kind'], a['date']) for a in anchors],
                         [('start', '2025-03-14'), ('event', '2025-06-01'), ('end', '2025-11-30')])
        self.assertTrue(all(a['used'] for a in anchors))
        self.assertEqual(anchors[2]['source'], dict(evidence_file_id='f', page=2))
        self.assertEqual(anchors[1]['label'], 'moved into care')

    def test_a_date_with_no_document_is_shown_grey_and_compares_nothing(self):
        undocumented = dict(START, source=None, not_in_production=True)
        result = analyse(case_rows(), matter=matter(authority=[undocumented]), transfer_pairs=PAIRS)
        [anchor] = result['anchors']
        self.assertFalse(anchor['used'])
        self.assertIn('no document is cited', anchor['why_not_used'])
        self.assertEqual(result['comparisons'], [])
        self.assertEqual([l for l in result['leads'] if l['anchor']], [])

    def test_activity_after_the_authority_ended_is_listed(self):
        end = dict(id='a3', kind='dates', date_to='2025-11-01', source=DOC)
        [lead] = leads_of(analyse(case_rows(), matter=matter(authority=[end]), transfer_pairs=PAIRS), 'after_end')
        self.assertTrue(all(l['date'] >= '2025-11-01' and l['direction'] == 'debit' for l in lead['lines']))
        self.assertEqual(lead['figure']['count'], 8)

    def test_after_an_officer_leaves_an_organisation_only_payments_reaching_them_are_listed(self):
        """m121416045731389: a club owner's lead listed its rent, insurance and coach after the treasurer's term
        ended (20 lines, 2 to him); a person owner still has every payment listed (test above)."""
        roles = [dict(id='r1', role='owner', party=dict(name='Millbrook Rowing Club (synthetic)')),
                 dict(id='r2', role='trusted', party=dict(name='Glen Ashby (synthetic)'))]
        end = dict(id='a3', kind='dates', date_to='2025-11-01', source=DOC)
        rows = [row(OWNER, '2025-10-03', 'RENT BOATHOUSE', 120000),
                row(OWNER, '2025-11-03', 'RENT BOATHOUSE', 120000),
                row(OWNER, '2025-11-05', 'INSURANCE RIVER MUTUAL', 30000),
                row(OWNER, '2025-11-07', 'ONLINE TRANSFER TO G ASHBY XXXX4471', 40000, key='named'),
                row(OWNER, '2025-11-09', 'ONLINE TRANSFER 0099', 25000, key='pair-out'),
                row(TRUSTED, '2025-11-09', 'ONLINE TRANSFER FROM 0042', 25000, direction='credit', key='pair-in')]
        result = analyse(rows, matter=matter(authority=[end], roles=roles), transfer_pairs=PAIRS)
        [lead] = leads_of(result, 'after_end')
        self.assertEqual(lead['transaction_ids'],
                         ['named', 'pair-out'])
        self.assertIn('2 payments reached Glen', lead['reason'])
        self.assertIn('organisation', lead['reason'])
        person = analyse(rows, matter=matter(authority=[end]), transfer_pairs=PAIRS)
        self.assertEqual(leads_of(person, 'after_end')[0]['figure']['count'], 4)

    def test_words(self):
        self.assertEqual(place_of('ATM WITHDRAWAL TALLOWMERE FCU HADLEY 07'), 'TALLOWMERE FCU HADLEY')
        self.assertEqual(place_of('ATM WITHDRAWAL 4412'), 'no place printed')
        self.assertEqual(short_name('Edith Varga (synthetic)'), 'Edith')
        self.assertEqual(short_name('Harrow Lane Dental Supply LLC (synthetic)'), 'Harrow Lane Dental Supply LLC')


from tests.test_financial_matters import MatterBase  # noqa: E402


class CorrectedValuesTests(MatterBase):
    """The checks read the case's current payments: a corrected payment's replacement, never the original, which
    stays in the ledger (and on its source panel) as superseded."""

    def cash_row(self, period, document, amount):
        row = self.add_row(period, document, amount=amount, direction=TransactionDirection.debit,
                           content_hash=uuid.uuid4().hex * 2)
        row.description = 'ATM WITHDRAWAL TALLOWMERE FCU HADLEY 07'
        self.db.commit()
        return row

    def lead(self):
        from services.financial.before_after import current_rows
        rows, labels = current_rows(self.db, self.case.id)
        event = dict(id='e', kind='life_event', event='moved_into_care', date_from='2026-01-01', source=DOC)
        [lead] = leads_of(analyse(rows, matter=matter(authority=[event], accounts={}), accounts=labels), 'cash_after_event')
        return lead

    def test_a_correction_moves_the_lead_by_exactly_the_correction(self):
        from postgres.models.financial import FinancialStatementPeriod
        document = self.make_copy(rows=())
        period = self.db.scalar(select(FinancialStatementPeriod).where(FinancialStatementPeriod.source_document_id == document.id))
        original = self.cash_row(period, document, 400_00)
        self.cash_row(period, document, 300_00)
        before = self.lead()
        replacement = self.cash_row(period, document, 40_00)
        original.ledger_status, original.superseded_by_id = 'superseded', replacement.id
        self.db.commit()
        after = self.lead()
        self.assertEqual(int(before['figure']['total_minor']) - int(after['figure']['total_minor']), 360_00)
        self.assertNotIn(str(original.id), after['transaction_ids'])
        self.assertIn(str(replacement.id), after['transaction_ids'])
        self.assertEqual(self.db.get(type(original), original.id).amount_minor, 400_00)  # the original stays


class BalanceTests(TestCase):
    def test_balances_at_each_date_open_on_a_printed_line(self):
        rows = case_rows()
        groups = [dict(account_id=OWNER, currency='USD', balance_kind='asset', label='Edith', periods=[
            dict(start=f'2025-{m:02d}-01', end=f'2025-{m:02d}-28', opening_minor=str(1000000 - m), closing_minor=str(1000000 - m - 1),
                 source_document_id=f'doc{m}', evidence_file_id=f'file{m}') for m in range(1, 13)])]
        result = analyse(rows, matter=matter(authority=[START]), balances=groups)
        [balance] = result['balances']
        self.assertEqual([p['at'] for p in balance['points']], ['2025-01-01', '2025-02-28', '2025-12-28'])
        self.assertEqual(balance['points'][1]['balance_minor'], str(1000000 - 3))
        owner_rows = [r for r in rows if r['account_id'] == OWNER]
        self.assertEqual(balance['points'][1]['line'], [r for r in owner_rows if r['chronology_date'] <= '2025-02-28'][-1]['key'])
        self.assertEqual(balance['points'][0]['line'], owner_rows[0]['key'])
        self.assertEqual(balance['kind'], 'owner')

    def test_every_figure_opens_its_lines(self):
        result = analyse(case_rows(), matter=matter(authority=[START, CARE]), transfer_pairs=PAIRS)
        for month in result['cash_months'][0]['months']:
            for key in month['cash_out']['ids']:
                self.assertIn(key, result['lines'])
        for entry in result['deposits']:
            for c in entry['classes']:
                self.assertTrue(set(c['figure']['ids']) <= set(result['lines']))


class ReviewLeadsTests(TestCase):
    """The Review step lists these leads through services.financial.lead_checks; each check gets its own."""

    def test_each_check_returns_its_leads_in_the_review_shape(self):
        from unittest.mock import patch
        import services.financial.before_after as ba
        from services.financial.lead_checks import registered_lead_checks
        result = analyse(case_rows(), matter=matter(authority=[START, CARE]), transfer_pairs=PAIRS)
        calls = []

        def fake(session, *, case_id, matter_id=None):
            calls.append(matter_id)
            return result
        mine = {e['key']: e['run'].split(':')[1] for e in registered_lead_checks() if e['run'].startswith('services.financial.before_after:')}
        self.assertEqual(set(mine), {'before_after', 'cash', 'after_event', 'after_end', 'no_source', 'balances'})
        seen = {}
        with patch.object(ba, 'before_after', fake):
            ba._MEMO.clear()
            session = object()
            for key, name in mine.items():
                out = getattr(ba, name)(session, 'case', dict(id='m', revision=3))
                seen[key] = [l['kind'] for l in out['leads']]
                for lead in out['leads']:
                    self.assertTrue({'id', 'kind', 'title', 'transaction_ids', 'amount_minor', 'currency', 'explanation',
                                     'limitation', 'to_account_ids', 'to_names'} <= set(lead))
        self.assertEqual(calls, ['m'])  # one reading per request
        self.assertEqual(seen['cash'], ['cash_after_start'])
        self.assertIn('cash_after_event', seen['after_event'])
        self.assertEqual(seen['no_source'], ['deposit_no_source'])
        self.assertEqual(seen['balances'], ['returned_or_fee'])
        self.assertIn('new_payee_after_date', seen['before_after'])
        every = [k for kinds in seen.values() for k in kinds]
        self.assertEqual(len(every), len(result['leads']))  # each lead in exactly one check


class PairTests(TestCase):
    def test_equal_amounts_in_two_accounts_within_seven_days_pair_and_the_same_account_never_does(self):
        from services.financial.before_after import exact_pairs
        out_ = row(OWNER, '2025-07-01', 'ONLINE TRANSFER TO D PRENTISS', 250000, key='o')
        in_ = row(TRUSTED, '2025-07-03', 'ONLINE TRANSFER FROM E VARGA', 250000, 'credit', key='i')
        late = row(TRUSTED, '2025-07-20', 'DEPOSIT', 250000, 'credit', key='late')
        same = row(OWNER, '2025-07-02', 'REFUND', 250000, 'credit', key='same')
        self.assertEqual(exact_pairs([out_, in_, late, same], {}), [dict(debit_id='o', credit_id='i')])
        self.assertEqual(exact_pairs([out_, in_], {TRUSTED: OWNER}), [])  # one account after consolidation
