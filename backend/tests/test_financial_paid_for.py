"""Paid for the trusted person (fraud plan U4): the owner's money paying the trusted person's bills and spending.

Every name, bank, town and number here is invented for the test; no rule names a bank, a place or a person."""
import json
import re
import unittest
import uuid
from pathlib import Path

from sqlalchemy import select

from services.financial import paid_for as P

OWN, SAV, HIS, JOINT = 'own-0001', 'own-0002', 'his-0003', 'jnt-0004'


def acct(id, holder, institution, number, account_type='checking'):
    return dict(id=id, holder_name=holder, institution_name=institution, identifier_as_printed=number,
                account_type=account_type)


ACCOUNTS = [acct(OWN, 'Ruth Lowe', 'Elmstead Savings Bank', '1100 2200 0451'),
            acct(SAV, 'Ruth Lowe', 'Elmstead Savings Bank', '1100 2200 0457', 'savings'),
            acct(HIS, 'Tom Hale', 'Brackenford Federal Credit Union', '7700 8800 8812'),
            acct(JOINT, 'Ruth Lowe\nTom Hale', 'Brackenford Federal Credit Union', '7700 8800 8840')]


def matter(kinds=None, *, date_from=None, roles=True):
    kinds = {OWN: 'owner', SAV: 'owner', HIS: 'trusted_own', JOINT: 'joint'} if kinds is None else kinds
    out = dict(id='m1', accounts=[dict(account_id=k, kind=v) for k, v in kinds.items()],
               roles=[dict(role='trusted', party=dict(id=None, name='Tom Hale'))] if roles else [], authority=[])
    if date_from:
        out['authority'] = [dict(kind='dates', date_from=date_from, not_in_production=False,
                                 source=dict(file_name='instrument.pdf', page=2))]
    return out


def row(account_id, description, minor, day, direction='debit', proof='p2'):
    return dict(key=str(uuid.uuid4()), chronology_date=day, amount_minor=minor, currency='USD', direction=direction,
                description=description, account_id=account_id, source_document_id=str(uuid.uuid4()),
                locator=dict(kind='page_only', page=1), proof_class=proof)


def statement(account_id, lines):
    return dict(source_document_id=str(uuid.uuid4()), evidence_file_id=None, account_id=account_id, holder=None,
                period_start='2025-01-01', period_end='2025-01-31', lines=[dict(text=t, page=1) for t in lines])


STATEMENTS = [statement(OWN, ['Elmstead Savings Bank', 'Account holder: Ruth Lowe', '27 Linden Row, Elmstead, PA 17000']),
              statement(SAV, ['Elmstead Savings Bank', 'Account holder: Ruth Lowe', '27 Linden Row, Elmstead, PA 17000']),
              statement(HIS, ['Brackenford Federal Credit Union', 'Account holder: Tom Hale', '9 Mill Lane, Oakham, PA 17090']),
              statement(JOINT, ['Account holders: Ruth Lowe and Tom Hale', '9 Mill Lane, Oakham, PA 17090'])]


def months(account_id, description, minor, months_, day=11):
    return [row(account_id, description, minor, f'2025-{m:02d}-{day:02d}') for m in months_]


def run(rows, *, kinds=None, date_from=None, statements=STATEMENTS, accounts=ACCOUNTS, roles=True):
    m = matter(kinds, date_from=date_from, roles=roles)
    return P.compute([dict(a) for a in accounts], statements, [dict(r) for r in rows], m, reference=P.reference_date(m))


def kinds_of(result):
    return [(l['kind'], l['line_count']) for l in result['leads']]


class MovedBillTests(unittest.TestCase):
    def test_a_bill_that_moved_accounts_fires(self):
        rows = (months(HIS, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 6821, [1, 2, 3])
                + months(OWN, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 7979, range(4, 13)))
        result = run(rows)
        self.assertEqual(kinds_of(result), [('bill_moved', 9)])
        lead = result['leads'][0]
        self.assertEqual(lead['totals'], {'USD': 9 * 7979})
        self.assertIn("moved to Ruth's money on 11 Apr 2025", lead['title'])
        self.assertIn("Tom's account paid it Jan-Mar (3)", lead['detail'])
        self.assertEqual(len(lead['his_lines']), 3)  # his own payments are shown beside, never added
        self.assertEqual(lead['also'], ['same_payee'])

    def test_a_bill_paid_from_her_money_in_the_months_his_account_skipped(self):
        rows = (months(HIS, 'ONLINE PMT RIVERTON CU VISA XXXX6610', 20000, [1, 2, 3, 4, 5, 7, 8, 10, 11, 12], day=24)
                + months(OWN, 'ONLINE PMT RIVERTON CU VISA XXXX6610', 485000, [6, 9], day=24))
        result = run(rows)
        self.assertEqual(kinds_of(result), [('bill_moved', 2)])
        self.assertIn('in months Tom', result['leads'][0]['title'])
        self.assertIn('card_bill', result['leads'][0]['also'])  # its number is on his statements too
        # The check list counts a lead under every check that found it, so no check reads "0" beside it.
        counts = {c['key']: c['leads'] for c in result['checks']}
        self.assertEqual((counts['bill_moved'], counts['card_bill']), (1, 1))

    def test_a_shop_he_uses_every_few_days_is_not_a_bill_that_moved(self):
        his = [row(HIS, 'DEBIT CARD FOODWAY STORES', 3000, f'2025-01-{d:02d}') for d in (2, 6, 10, 14, 18, 22)]
        result = run(his + [row(OWN, 'DEBIT CARD FOODWAY STORES', 4000, '2025-03-01')])
        self.assertEqual(kinds_of(result), [('same_payee', 1)])


class SharedPayeeTests(unittest.TestCase):
    def test_an_honest_shared_utility_raises_one_group_to_explain_once(self):
        rows = (months(OWN, 'ACH DEBIT KESTON TELECOM', 6499, range(1, 13), day=17)
                + months(HIS, 'ACH DEBIT KESTON TELECOM', 8100, range(1, 13), day=20))
        result = run(rows)
        self.assertEqual(kinds_of(result), [('same_payee', 12)])
        lead = result['leads'][0]
        self.assertEqual(lead['check'], 'paid_for')
        self.assertTrue(lead['group_key'])
        self.assertIn('can be honest', lead['detail'])

    def test_a_care_home_fee_does_not_fire(self):
        # He paid the deposit once and her account repaid him the same amount four days later: a payment made for her.
        rows = (months(OWN, 'ACH DEBIT WILLOWBANK CARE RESIDENCE', 685000, range(6, 13), day=5)
                + [row(HIS, 'ACH DEBIT WILLOWBANK CARE RESIDENCE', 200000, '2025-05-30'),
                   row(OWN, 'ONLINE TRANSFER TO T HALE XXXX8812', 200000, '2025-06-03'),
                   row(HIS, 'ONLINE TRANSFER FROM R LOWE XXXX0451', 200000, '2025-06-03', 'credit')])
        result = run(rows)
        self.assertEqual(result['leads'], [])
        self.assertEqual([(x['line']['amount_minor'], x['repaid_on']) for x in result['repaid_lines']],
                         [(200000, '2025-06-03')])

    def test_money_sent_to_him_or_between_her_accounts_is_not_a_payee(self):
        rows = [row(OWN, 'ONLINE TRANSFER TO T HALE XXXX8812', 50000, '2025-04-01'),
                row(SAV, 'ONLINE TRANSFER TO CHECKING XXXX0451', 90000, '2025-04-02'),
                row(HIS, 'ONLINE TRANSFER TO CHECKING XXXX0451', 1000, '2025-04-03')]
        self.assertEqual(run(rows)['leads'], [])

    def test_a_joined_line_is_read_on_its_own_words(self):
        # The statement line ran into the next entry's words; the payee name is still in its own words.
        rows = (months(HIS, 'ACH DEBIT ASHFORD COUNTRY CLUB DUES', 120000, [1, 4], day=2)
                + [row(OWN, 'ACH DEBIT ASHFORD COUNTRY CLUB DUES TRANSFER TO CHECKING XXXX8812 FEE', 120000, '2025-07-01')])
        result = run(rows)
        self.assertEqual(kinds_of(result), [('bill_moved', 1)])


class CardBillTests(unittest.TestCase):
    def test_a_card_at_his_bank_and_at_none_of_hers(self):
        rows = [row(OWN, 'ONLINE PMT BRACKENFORD VISA XXXX4417', 118000, d) for d in ('2025-05-26', '2025-08-25')]
        result = run(rows)
        self.assertEqual(kinds_of(result), [('card_bill', 2)])
        self.assertIn('Brackenford, the bank that holds Tom', result['leads'][0]['detail'])

    def test_a_loan_whose_number_is_on_his_statements(self):
        rows = [row(HIS, 'ONLINE TRANSFER TO SAVINGS LOAN 8830 NOTE', 1000, '2025-01-05'),
                row(OWN, 'ONLINE PMT HOLLIS AUTO LOAN 8830', 61240, '2025-05-22')]
        result = run(rows)
        self.assertEqual(kinds_of(result), [('card_bill', 1)])
        self.assertIn('ending 8830 is printed on', result['leads'][0]['detail'])

    def test_her_own_card_at_her_own_bank_does_not_fire(self):
        self.assertEqual(run([row(OWN, 'ONLINE PMT ELMSTEAD VISA XXXX1234', 30000, '2025-05-26')])['leads'], [])


class PlaceTests(unittest.TestCase):
    def rows(self):
        return [row(OWN, 'DEBIT CARD IRONHILL FITNESS OAKHAM', 4900, '2025-07-05'),
                row(OWN, 'DEBIT CARD OAKHAM AUTO PARTS', 21245, '2025-07-12'),
                row(OWN, 'DEBIT CARD HOLLIS GROCERY ELMSTEAD', 6000, '2025-07-13'),
                row(OWN, 'DEBIT CARD BREWHALL OAKHAM', 1000, '2025-02-01'),
                row(OWN, 'DEBIT CARD BREWHALL OAKHAM', 8640, '2025-07-26')]

    def test_merchants_in_his_printed_town_after_the_date(self):
        result = run(self.rows(), date_from='2025-03-14')
        self.assertEqual(kinds_of(result), [('place', 2)])
        lead = result['leads'][0]
        self.assertEqual(sorted(m['name'] for m in lead['merchants']), ['IRONHILL FITNESS OAKHAM', 'OAKHAM AUTO PARTS'])
        # A merchant first paid from her money before the date is listed apart, not counted.
        self.assertEqual([p['name'] for p in result['places_before']], ['BREWHALL OAKHAM'])

    def test_without_a_date_every_merchant_in_his_town_is_shown_and_the_screen_says_why(self):
        result = run(self.rows())
        self.assertEqual(kinds_of(result), [('place', 4)])
        self.assertIn('No date of authority is entered', result['leads'][0]['detail'])

    def test_a_town_printed_on_her_statements_too_cannot_tell_them_apart(self):
        same = [statement(OWN, ['9 Elm Road, Oakham, PA 17090']), STATEMENTS[2]]
        result = run(self.rows(), statements=same)
        self.assertEqual(result['leads'], [])
        place = next(c for c in result['checks'] if c['key'] == 'place')
        self.assertFalse(place['ran'])
        self.assertIn('cannot tell them apart', place['why'])

    def test_a_care_of_line_on_her_statement_is_not_her_town(self):
        moved = [statement(OWN, ['c/o Tom Hale, 9 Mill Lane, Oakham, PA 17090']), STATEMENTS[0], STATEMENTS[2]]
        self.assertEqual(kinds_of(run(self.rows(), statements=moved, date_from='2025-03-14')), [('place', 2)])


class OneOffTests(unittest.TestCase):
    def base(self):
        return [row(OWN, 'ACH DEBIT HOLLOWAY HOME INS', 112800, '2025-02-14'),
                row(OWN, 'ACH DEBIT HEARTH HEALTH INS', 28640, '2025-01-02')]

    def test_a_large_payment_to_a_new_payee_from_the_account_in_both_names(self):
        rows = self.base() + [row(JOINT, 'ACH DEBIT OAKHAM MOTORS VEHICLE PURCHASE', 980000, '2025-08-22')]
        result = run(rows, date_from='2025-03-14')
        self.assertEqual(kinds_of(result), [('one_off', 1)])
        self.assertIn('the largest was 1,128.00', result['leads'][0]['detail'])

    def test_a_payee_she_paid_before_is_not_one_off(self):
        rows = self.base() + [row(JOINT, 'ACH DEBIT HOLLOWAY HOME INS', 980000, '2025-08-22')]
        self.assertEqual(run(rows, date_from='2025-03-14')['leads'], [])

    def test_no_account_in_both_names_says_so(self):
        result = run(self.base(), kinds={OWN: 'owner', HIS: 'trusted_own'})
        check = next(c for c in result['checks'] if c['key'] == 'one_off')
        self.assertFalse(check['ran'])
        self.assertIn('is also in Tom', check['why'])


class WholeResultTests(unittest.TestCase):
    def test_nothing_runs_without_the_accounts_a_person_marked(self):
        result = run(months(OWN, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 7979, range(4, 13)), kinds={})
        self.assertEqual(result['leads'], [])
        self.assertTrue(all(not c['ran'] and 'Needs' in c['why'] for c in result['checks']))
        self.assertEqual(len(result['checks']), 5)

    def test_every_payment_is_in_one_lead_and_the_total_counts_it_once(self):
        # A Oakham water bill that moved, also paid at a shared payee: one lead, the further reason listed on it.
        rows = (months(HIS, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 6821, [1, 2, 3])
                + months(OWN, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 7979, range(4, 13))
                + [row(OWN, 'ONLINE PMT BRACKENFORD VISA XXXX4417', 118000, '2025-05-26')])
        result = run(rows)
        ids = [line['id'] for l in result['leads'] for line in l['lines']]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(result['totals'], {'USD': 9 * 7979 + 118000})

    def test_less_proven_lines_are_listed_beside_and_not_added(self):
        rows = (months(HIS, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 6821, [1, 2, 3])
                + months(OWN, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 7979, [4, 5])
                + [row(OWN, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 9999, '2025-06-11', proof='p3')])
        lead = run(rows)['leads'][0]
        self.assertEqual((lead['line_count'], lead['totals'], lead['not_counted_lines']), (3, {'USD': 2 * 7979}, 1))

    def test_first_names_and_a_pool_of_owners(self):
        result = run([], kinds={OWN: 'pooled', HIS: 'trusted_own'})
        self.assertEqual((result['him'], result['owner_money']), ('Tom', 'the money held for several owners'))
        self.assertEqual(run([])['owner_money'], "Ruth's money")

    def test_an_owner_described_in_words_takes_a_plain_possessive(self):
        # Case 3's owner on Who's who is 'her clients': the title must read "her clients' money", not "clients's".
        m = matter()
        m['roles'].append(dict(role='owner', party=dict(id=None, name='her clients')))
        result = P.compute([dict(a) for a in ACCOUNTS], STATEMENTS, [], m, reference=P.reference_date(m))
        self.assertEqual(result['owner_money'], "her clients' money")
        self.assertNotIn("s's", repr(result))
        m['roles'][-1]['party']['name'] = 'James Pike'
        result = P.compute([dict(a) for a in ACCOUNTS], STATEMENTS, [], m, reference=P.reference_date(m))
        self.assertEqual(result['owner_money'], "James's money")

    def test_no_screen_word_calls_a_lead_a_finding(self):
        rows = (months(HIS, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 6821, [1, 2, 3])
                + months(OWN, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 7979, range(4, 13))
                + [row(OWN, 'ONLINE PMT BRACKENFORD VISA XXXX4417', 118000, '2025-05-26'),
                   row(OWN, 'DEBIT CARD IRONHILL FITNESS OAKHAM', 4900, '2025-07-05'),
                   row(JOINT, 'ACH DEBIT OAKHAM MOTORS VEHICLE PURCHASE', 980000, '2025-08-22'),
                   row(OWN, 'ACH DEBIT HOLLOWAY HOME INS', 112800, '2025-02-14')]
                + months(OWN, 'ACH DEBIT KESTON TELECOM', 6499, range(1, 13), day=17)
                + months(HIS, 'ACH DEBIT KESTON TELECOM', 8100, range(1, 13), day=20))
        result = run(rows, date_from='2025-03-14')
        self.assertEqual(sorted({l['kind'] for l in result['leads']}), sorted(P.CHECK_ORDER))
        words = [result['limitation']] + [c['why'] or '' for c in result['checks']] + [c['label'] for c in result['checks']]
        for l in result['leads']:
            words += [l['label'], l['title'], l['detail'], l['limitation']]
        text = ' '.join(words)
        self.assertNotRegex(text.lower(), r'\b(theft|thef|stole|stolen|fraud|exploitation|misappropriat|embezzl|loss)\w*')
        self.assertNotIn('—', text)

    def test_the_brief_is_not_an_input(self):
        # The brief never limits the checks: nothing here reads it (PLAN.md section 3 rule 11).
        source = Path(P.__file__).read_text()
        self.assertNotRegex(source, r'(?i)import[^\n]*brief|brief\w*\(')


class RegistryTests(unittest.TestCase):
    def test_the_review_list_gets_each_lead_once_with_its_current_payments(self):
        from unittest import mock
        from services.financial import lead_checks
        rows = (months(HIS, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 6821, [1, 2, 3])
                + months(OWN, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 7979, [4, 5])
                + [row(OWN, 'ACH DEBIT OAKHAM MUNICIPAL WATER', 9999, '2025-06-11', proof='p3')])
        for r in rows:
            r['account_label'] = 'acct'
        computed = run(rows)
        with mock.patch.object(P, '_view', return_value=computed):
            out = P.registry_leads(None, 'c', matter())
        self.assertIsNone(out['words'])
        [lead] = out['leads']
        self.assertEqual(lead['amount_minor'], str(2 * 7979))  # the p3 line is listed, not added
        self.assertEqual(len(lead['transaction_ids']), 3)
        self.assertEqual(lead['to_names'], ['OAKHAM MUNICIPAL WATER'])
        self.assertTrue({'id', 'kind', 'title', 'currency', 'explanation', 'limitation', 'to_account_ids',
                         'first_date', 'last_date'} <= set(lead))
        entry = next(c for c in lead_checks.registered_lead_checks() if c['key'] == 'paid_for')
        self.assertEqual(entry['run'], 'services.financial.paid_for:registry_leads')

    def test_the_review_list_says_what_is_missing(self):
        from unittest import mock
        with mock.patch.object(P, '_view', return_value=run([], kinds={})):
            out = P.registry_leads(None, 'c', matter({}))
        self.assertEqual(out['leads'], [])
        self.assertIn("Who's who", out['words'])


class CorrectedValuesTests(unittest.TestCase):
    """Only corrected values count, read through the working ledger (database test)."""

    def setUp(self):
        from tests.test_financial_matters import MatterBase
        self.base = type('Base', (MatterBase,), {'runTest': lambda self: None})()
        self.base.setUp()
        self.addCleanup(self.base.tearDown)

    def test_a_correction_moves_the_lead_and_total_by_exactly_the_correction(self):
        from postgres.models.financial import FinancialStatementPeriod, FinancialTransaction
        from services.financial import matters as M
        b = self.base
        b.account.holder_name, b.account.institution_name, b.account.identifier_as_printed = 'Ruth Lowe', 'Elmstead Bank', '0451'
        his = b._account(b.case.id, identity_key='his-account-key')
        his.holder_name, his.institution_name, his.identifier_as_printed = 'Tom Hale', 'Brackenford Credit Union', '8812'
        b.db.add(his)
        b.db.commit()
        made = []
        for account, rows in ((his, [(6821, '2025-01-11'), (6821, '2025-02-11')]),
                              (b.account, [(7979, '2025-04-11'), (8000, '2025-05-12')])):
            doc = b.make_copy(account=account, rows=[(amount, f'{len(made) + i:02d}') for i, (amount, _) in enumerate(rows)])
            for tx, (_, day) in zip(sorted(b.db.scalars(select(FinancialTransaction).where(
                    FinancialTransaction.source_document_id == doc.id)), key=lambda t: t.row_index), rows):
                tx.description, tx.direction = 'ACH DEBIT OAKHAM MUNICIPAL WATER', 'debit'
                tx.transaction_date = tx.ordering_date = __import__('datetime').date.fromisoformat(day)
                made.append(tx)
        b.db.commit()
        matter = M.create_matter(b.db, case_id=b.case.id, request=M.NewMatter(title='Ruth'), actor=b.actor)
        for account_id, kind in ((b.account.id, 'owner'), (his.id, 'trusted_own')):
            matter = b.change(matter, account_kind=M.AccountKindInput(account_id=account_id, kind=kind))
        view = P.paid_for_view(b.db, case_id=b.case.id, matter_id=matter['id'])
        self.assertEqual(kinds_of(view), [('bill_moved', 2)])
        before = view['totals']['GBP']
        original = made[-1]
        period = b.db.scalar(select(FinancialStatementPeriod).where(FinancialStatementPeriod.source_document_id == original.source_document_id))
        doc = b.db.get(type(original).source_document.property.mapper.class_, original.source_document_id)
        replacement = b.add_row(period, doc, amount=8500, content_hash='ff' * 32, account=b.account)
        replacement.description, replacement.direction = original.description, 'debit'
        replacement.transaction_date = replacement.ordering_date = original.transaction_date
        original.ledger_status, original.superseded_by_id = 'superseded', replacement.id
        b.db.commit()
        view = P.paid_for_view(b.db, case_id=b.case.id, matter_id=matter['id'])
        self.assertEqual(view['totals']['GBP'] - before, 8500 - 8000)
        ids = [line['id'] for line in view['leads'][0]['lines']]
        self.assertIn(str(replacement.id), ids)
        self.assertNotIn(str(original.id), ids)


if __name__ == '__main__':
    unittest.main()
