"""Employer and organisation checks (fraud plan U6): screening leads on the owner's accounts, two of them switched on by
a fact entered from a document (an approval limit, expected receipts). Every name and amount is invented."""
import json
import unittest
import uuid

from services.financial import lead_checks
from services.financial import matters as M
from services.financial import screening_checks as SC

CLUB, HIS, OTHER = 'club-checking', 'his-checking', 'vendor-checking'
ACCOUNTS = [dict(id=CLUB, holder='Example Rowing Club', label='Example Bank 6631'),
            dict(id=HIS, holder='Tom Hale', label='Other Union 4471'),
            dict(id=OTHER, holder='Hale Marine Services LLC', label='Other Union 2290')]


def row(account_id, day, description, minor, direction='debit', key=None):
    return dict(key=key or str(uuid.uuid4()), account_id=account_id, chronology_date=day, description=description,
                amount_minor=minor, currency='USD', direction=direction, proof_class='p1',
                source_document_id=str(uuid.uuid4()), locator=dict(page=1), account_label='acct')


def authority(kind, **kw):
    return dict(id=str(uuid.uuid4()), kind=kind, source=dict(evidence_file_id='f', page=2), not_in_production=False, **kw)


def matter(items=(), points=(), owner_holder_kind='owner'):
    return dict(accounts=[dict(account_id=CLUB, kind=owner_holder_kind), dict(account_id=HIS, kind='trusted_own')],
                authority=list(items), brief_points=list(points), roles=[])


LIMIT = authority('approval_limit', amount_minor=1000_00, currency='USD')
DUES = authority('expected_receipts', amount_minor=2100_00, currency='USD', cadence='monthly', what='dues')
TERM = authority('dates', date_from='2025-02-01', date_to='2025-10-31')


def run(fn, rows, m, accounts=ACCOUNTS):
    return fn(None, 'case', m, rows=rows, accounts=accounts)


def ids(leads, kind=None):
    return sorted(i for l in leads if kind in (None, l['kind']) for i in l['transaction_ids'])


class UnderLimitTests(unittest.TestCase):
    def test_off_without_a_limit_and_just_under_it_once_entered(self):
        rows = [row(CLUB, '2025-03-06', 'ACH DEBIT ASHCROFT MARINE INV', 965_00, key='u1'),
                row(CLUB, '2025-04-09', 'ACH DEBIT ASHCROFT MARINE INV', 980_00, key='u2'),
                row(CLUB, '2025-05-07', 'ACH DEBIT ASHCROFT MARINE INV', 1000_00, key='at'),     # at the limit: not under
                row(CLUB, '2025-06-07', 'ACH DEBIT ASHCROFT MARINE INV', 400_00, key='low')]
        self.assertEqual(run(SC.check_under_limit, rows, matter())['leads'], [])
        self.assertIn('No approval limit', run(SC.check_under_limit, rows, matter())['words'])
        found = run(SC.check_under_limit, rows, matter([LIMIT]))['leads']
        self.assertEqual(ids(found, 'under_limit'), ['u1', 'u2'])
        undocumented = dict(LIMIT, source=None, not_in_production=True)
        self.assertEqual(run(SC.check_under_limit, rows, matter([undocumented]))['leads'], [])

    def test_split_to_one_payee_and_pay_days_grouped_without_losing_a_line(self):
        rows = [row(CLUB, '2025-06-24', 'ACH DEBIT ASHCROFT MARINE INV', 700_00, key='s1'),
                row(CLUB, '2025-06-24', 'ACH DEBIT ASHCROFT MARINE INV', 650_00, key='s2')]
        days = ['2025-%02d-%02d' % (m, d) for m in range(1, 13) for d in (3, 17)]
        for day in days:                                        # a payroll run: three people each pay day
            for name, minor in (('R OKONJO', 600_00), ('S PELLETIER', 500_00), ('J ABARA', 450_00)):
                rows.append(row(CLUB, day, f'ACH PAYROLL {name}', minor))
        found = run(SC.check_under_limit, rows, matter([LIMIT]))['leads']
        self.assertEqual(ids(found, 'split_one_payee'), ['s1', 's2'])
        pay_days = [l for l in found if l['kind'] == 'split_pay_day']
        self.assertEqual(len(pay_days), 2)                      # 24 payroll days in one lead; the split day apart
        windows = SC._windows([r for r in rows], 1000_00)
        self.assertEqual(sorted({r['key'] for w in windows for r in w}), ids(pay_days))
        self.assertEqual(max(len(l['pay_days']) for l in pay_days), 24)


class CollectionsTests(unittest.TestCase):
    def test_deposits_with_no_payer_against_expected_receipts_and_named_credits_beside(self):
        rows = []
        for month, cash in ((1, 1260_00), (2, 600_00), (3, 1260_00)):
            rows += [row(CLUB, f'2025-{month:02d}-06', 'BRANCH DEPOSIT CASH', cash, 'credit', key=f'c{month}'),
                     row(CLUB, f'2025-{month:02d}-06', 'MOBILE DEPOSIT', 840_00, 'credit', key=f'k{month}'),
                     row(CLUB, f'2025-{month:02d}-10', 'ACH CREDIT ROWSAFE LESSON FEES', 1500_00, 'credit')]
        found = run(SC.check_collections, rows, matter([DUES]))
        [lead] = found['leads']
        self.assertEqual(lead['transaction_ids'], ['c2', 'k2'])
        self.assertEqual(lead['shortfall_minor'], '660' + '00')
        self.assertIn('Page 2 of the document says 2,100.00 of dues', lead['explanation'])
        self.assertIn('1 credit that names a payer (1,500.00) is on the statements', lead['explanation'])
        self.assertIn('1 period short', found['words'])
        self.assertIn('No expected receipts', run(SC.check_collections, rows, matter())['words'])


class EveryCaseTests(unittest.TestCase):
    def test_round_amounts_to_a_person_but_not_rent_to_a_business(self):
        rows = [row(CLUB, f'2025-0{m}-17', 'ONLINE TRANSFER TO G ASHBY XXXX4471', 500_00, key=f'r{m}') for m in (3, 4, 6)]
        rows += [row(CLUB, f'2025-0{m}-01', 'ONLINE PMT TOWPATH PROPERTIES LLC RENT', 1200_00) for m in (1, 2, 3, 4)]
        found = run(SC.check_round_amounts, rows, matter())['leads']
        self.assertEqual(ids(found), ['r3', 'r4', 'r6'])

    def test_the_same_amount_to_one_payee_within_days_but_not_monthly(self):
        rows = [row(CLUB, '2025-06-03', 'ACH DEBIT KEYSTONE REGATTA TIMING', 640_00, key='a'),
                row(CLUB, '2025-06-06', 'ACH DEBIT KEYSTONE REGATTA TIMING', 640_00, key='b')]
        rows += [row(CLUB, f'2025-0{m}-12', 'ACH DEBIT RIVERGUARD MUTUAL INS PREMIUM', 186_50) for m in range(1, 8)]
        self.assertEqual(ids(run(SC.check_same_amount, rows, matter())['leads']), ['a', 'b'])

    def test_check_numbers_repeated_outside_the_run_and_missing(self):
        rows = [row(CLUB, '2025-01-%02d' % (n - 2100), f'CHECK {n}', 100_00, key=str(n)) for n in range(2101, 2111) if n != 2105]
        rows += [row(CLUB, '2025-02-01', 'CHECK 2107', 90_00, key='2107b'), row(CLUB, '2025-05-21', 'CHECK 3507', 750_00, key='3507')]
        found = run(SC.check_check_numbers, rows, matter())['leads']
        kinds = {l['kind']: l for l in found}
        self.assertEqual(sorted(kinds['check_repeated']['transaction_ids']), ['2107', '2107b'])
        self.assertEqual(kinds['check_outside_run']['transaction_ids'], ['3507'])
        self.assertEqual(kinds['check_gap']['missing_numbers'], [2105])
        self.assertEqual(sorted(kinds['check_gap']['transaction_ids']), ['2104', '2106'])
        self.assertIn('voided', kinds['check_gap']['limitation'])

    def test_weekend_and_personal_type_only_on_an_organisation_account(self):
        rows = [row(CLUB, '2025-03-15', 'DEBIT CARD PURCHASE FRESHFIELD GROCERY', 142_37, key='g'),      # Saturday
                row(CLUB, '2025-08-27', 'DEBIT CARD PURCHASE BELLA VISTA DAY SPA', 210_00, key='spa'),   # Wednesday
                row(CLUB, '2025-05-17', 'DEBIT CARD PURCHASE CONCEPT2 ROWING', 1460_00, key='boat')]     # Saturday
        self.assertEqual(ids(run(SC.check_weekend, rows, matter())['leads']), ['boat', 'g'])
        self.assertEqual(ids(run(SC.check_personal_type, rows, matter())['leads']), ['g', 'spa'])
        person = [dict(ACCOUNTS[0], holder='Ruth Lowe'), *ACCOUNTS[1:]]
        for fn in (SC.check_weekend, SC.check_personal_type):
            found = run(fn, rows, matter(), person)
            self.assertEqual(found['leads'], [])
            self.assertIn('No business or organisation account', found['words'])

    def test_credits_under_another_name_into_the_trusted_persons_account(self):
        rows = [row(HIS, '2025-04-11', 'ACH CREDIT EXAMPLE PAYROLL INDN T BRENNAN', 1740_00, 'credit', key='t1'),
                row(HIS, '2025-04-11', 'ACH CREDIT EXAMPLE PAYROLL INDN TOM HALE', 1612_40, 'credit', key='own')]
        ctx = SC.L.context(matter(), ACCOUNTS)
        found = SC.other_name_leads(rows, ctx, ACCOUNTS)
        self.assertEqual(ids(found), ['t1'])

    def test_a_business_at_the_trusted_persons_street_paid_from_the_owners_money(self):
        rows = [row(CLUB, '2025-04-02', 'ACH DEBIT HALE MARINE SERVICES INV', 450_00, key='v1')]
        statements = [dict(account_id=HIS, period_start='2025-01-01', source_document_id='d1',
                           lines=[dict(text='9 Larch Row, Millbrook, PA 17001', page=1)]),
                      dict(account_id=OTHER, period_start='2025-01-01', source_document_id='d2',
                           lines=[dict(text='9 Larch Row, Suite B, Millbrook, PA 17001', page=1)])]
        found = SC.other_name_leads(rows, SC.L.context(matter(), ACCOUNTS), ACCOUNTS, statements)
        self.assertEqual([l['kind'] for l in found], ['vendor_address'])
        self.assertEqual(found[0]['transaction_ids'], ['v1'])

    def test_cash_share_falls_during_the_term(self):
        rows = []
        for month in range(1, 13):
            cash = 300_00 if 2 <= month <= 10 else 1260_00
            rows += [row(CLUB, f'2025-{month:02d}-06', 'BRANCH DEPOSIT CASH', cash, 'credit', key=f'c{month}'),
                     row(CLUB, f'2025-{month:02d}-06', 'MOBILE DEPOSIT', 840_00, 'credit')]
        found = run(SC.check_cash_share, rows, matter([TERM]))
        [lead] = found['leads']
        self.assertEqual(sorted(lead['transaction_ids']), sorted(f'c{m}' for m in range(2, 11)))
        self.assertIn('No date the access began', run(SC.check_cash_share, rows, matter())['words'])


class FactsAndBriefTests(unittest.TestCase):
    def test_expected_receipts_switch_collections_on_and_removing_them_switches_it_off(self):
        state = dict(roles=[], accounts=[dict(account_id=CLUB, kind='owner')], authority=[])
        off = {t['key']: t for t in M.case_checks(state)['tests']}
        self.assertFalse(off['collections']['on'])
        state['authority'] = [DUES]
        on = {t['key']: t for t in M.case_checks(state)['tests']}
        self.assertTrue(on['collections']['on'])
        self.assertIn('2,100.00', on['collections']['facts'][0]['text'])
        self.assertEqual(on['collections']['facts'][0]['source'], DUES['source'])
        state['authority'] = [dict(DUES, source=None, not_in_production=True)]
        self.assertFalse({t['key']: t for t in M.case_checks(state)['tests']}['collections']['on'])

    def test_expected_receipts_need_an_amount_and_a_month_quarter_or_year(self):
        source = dict(evidence_file_id=str(uuid.uuid4()), page=2)
        M.AuthorityInput(kind='expected_receipts', amount_minor=2100_00, currency='USD', cadence='monthly', source=source)
        for bad in (dict(cadence='weekly', amount_minor=1, currency='USD'), dict(cadence='monthly')):
            with self.assertRaises(ValueError):
                M.AuthorityInput(kind='expected_receipts', source=source, **bad)

    def test_every_u6_check_is_registered_and_listed(self):
        keys = {e['key'] for e in lead_checks.CHECKS}
        listed = {k for k, *_ in M.CORE_TESTS} | {k for k, *_ in M.FACT_TESTS}
        for key in ('under_limit', 'collections', 'other_names', 'round_amounts', 'same_amount', 'check_numbers',
                    'weekend', 'personal_type', 'cash_share'):
            self.assertIn(key, keys)
            self.assertIn(key, listed)

    def test_leads_are_identical_with_and_without_a_brief(self):
        rows = [row(CLUB, '2025-03-06', 'ACH DEBIT ASHCROFT MARINE INV', 965_00, key='u1'),
                row(CLUB, '2025-03-06', 'ACH DEBIT ASHCROFT MARINE INV', 300_00, key='u2'),
                row(CLUB, '2025-03-15', 'DEBIT CARD PURCHASE FRESHFIELD GROCERY', 142_37),
                row(CLUB, '2025-03-17', 'ONLINE TRANSFER TO G ASHBY XXXX4471', 500_00),
                row(CLUB, '2025-04-17', 'ONLINE TRANSFER TO G ASHBY XXXX4471', 500_00),
                row(CLUB, '2025-05-17', 'ONLINE TRANSFER TO G ASHBY XXXX4471', 500_00),
                row(CLUB, '2025-03-03', 'BRANCH DEPOSIT CASH', 600_00, 'credit')]
        points = [dict(decision='confirmed', kind='trusted', value=dict(party=dict(name='Ann Byrd'))),
                  dict(decision='confirmed', kind='figure', value=dict(amount_minor=120000_00, currency='USD'))]
        items = [LIMIT, DUES, TERM]
        for fn in (SC.check_under_limit, SC.check_collections, SC.check_round_amounts, SC.check_same_amount,
                   SC.check_check_numbers, SC.check_weekend, SC.check_personal_type, SC.check_cash_share):
            plain, briefed = run(fn, rows, matter(items)), run(fn, rows, matter(items, points))
            self.assertEqual(json.dumps(plain, sort_keys=True), json.dumps(briefed, sort_keys=True), fn)


if __name__ == '__main__':
    unittest.main()
