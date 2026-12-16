"""A stated loss tested line by line (fraud plan U9): every verdict, the line reader, and what the lines leave out."""
import datetime as dt
import json
import unittest

from services.financial import stated_loss as T
from services.financial.stated_loss_match import check_numbers, choose, read_dates

OWNER, SAV, JOINT, OWN, SHELL = 'a-owner', 'a-sav', 'a-joint', 'a-own', 'a-shell'
ACCOUNTS = [
    dict(id=OWNER, label='Fernhill Bank 1100', account_type='Personal checking', holders=['Ruth Calloway']),
    dict(id=SAV, label='Fernhill Bank 1200', account_type='Personal savings', holders=['Ruth Calloway']),
    dict(id=JOINT, label='Moorgate Credit Union 3300', account_type='Joint checking', holders=['Ruth Calloway', 'Glen Tarrant']),
    dict(id=OWN, label='Moorgate Credit Union 4400', account_type='Personal checking', holders=['Glen Tarrant']),
    dict(id=SHELL, label='Moorgate Credit Union 5500', account_type='Business checking', holders=['Tarrant Supply LLC']),
]
KINDS = {OWNER: 'owner', SAV: 'owner', JOINT: 'joint', OWN: 'trusted_own', SHELL: 'trusted_control'}


class Book:
    """A small set of statements, with what Review knows about them."""

    def __init__(self):
        self.rows, self.leads, self.decided, self.proposals, self.authority, self.owed = [], [], {}, {}, [], None
        self.kinds = dict(KINDS)

    def add(self, account, day, amount, text, proof='p0'):
        key = f'p{len(self.rows):03d}'
        self.rows.append(dict(key=key, account_id=account, description=text, amount_minor=abs(amount), currency='USD',
                              direction='debit' if amount < 0 else 'credit', chronology_date=day, proof_class=proof,
                              source_document_id='doc-' + account, locator={'page': 1},
                              account_label=next(a['label'] for a in ACCOUNTS if a['id'] == account)))
        return key

    def move(self, src, dst, day, amount, out, into='TRANSFER IN'):
        return self.add(src, day, -amount, out), self.add(dst, day, amount, into)

    def lead(self, keys, check='after_event', kind='x', title='A lead'):
        self.leads.append(dict(id=f'l{len(self.leads)}', check=check, kind=kind, title=title, transaction_ids=list(keys)))

    def test(self, *lines):
        stated = [dict(id=f's{i}', line=chr(97 + i), text=text, amount_minor=amount, currency='USD',
                       date_from=None, date_to=None) for i, (text, amount) in enumerate(lines)]
        state = dict(roles=[dict(role='owner', party=dict(name='Ruth Calloway')),
                            dict(role='trusted', label='Nephew', party=dict(name='Glen Tarrant'))],
                     accounts=[dict(account_id=a, kind=k) for a, k in self.kinds.items()], authority=self.authority,
                     stated=stated)
        periods = [dict(account_id=a, start=dt.date(2025, 1, 1), end=dt.date(2025, 12, 31), opening=0, closing=0,
                        currency='USD', source_document_id='doc-' + a) for a in self.kinds]
        view = T.check_lines(dict(matter=state, state=state, accounts=ACCOUNTS, rows=self.rows, periods=periods,
                                  proposals=self.proposals, leads=self.leads, decided=self.decided, owed=self.owed))
        for line in view['lines']:
            assert sum(p['amount_minor'] for p in line['parts']) == line['amount_minor'], line
        return view


def verdicts(view, i=0):
    return [(p['verdict'], p['amount_minor']) for p in view['lines'][i]['parts']]


class ReadingTests(unittest.TestCase):
    def test_dates(self):
        D = dt.date
        for text, first, last in (
                ('Transfers, Mar-Dec 2025', D(2025, 3, 1), D(2025, 12, 31)),
                ('Paid 8 Jul 2025', D(2025, 7, 8), D(2025, 7, 8)), ('Paid on July 8, 2025', D(2025, 7, 8), D(2025, 7, 8)),
                ('Paid in 2025', D(2025, 1, 1), D(2025, 12, 31)), ('From 2025-03-04 to 2025-03-09', D(2025, 3, 4), D(2025, 3, 9)),
                ('Since March 2025', D(2025, 3, 1), None), ('It may march on', None, None)):
            self.assertEqual(read_dates(text)[:2], (first, last), text)

    def test_a_month_with_no_year_uses_the_only_year_covered_or_says_so(self):
        self.assertEqual(read_dates('Cash, June', [2025])[0], dt.date(2025, 6, 1))
        first, _, _, words = read_dates('Cash, June', [2024, 2025])
        self.assertIsNone(first)
        self.assertIn('no year', words)

    def test_check_numbers(self):
        for text, want in (('Checks 1052, 1063 and 1071', ['1052', '1063', '1071']), ('Checks #701 #702', ['701', '702']),
                           ('Checks 2228-2230', ['2228', '2229', '2230']), ('Check no. 0045210', ['45210']), ('Paycheck', [])):
            self.assertEqual(check_numbers(text)[0], want, text)

    def test_two_sets_of_payments_that_both_fit_are_never_chosen_between(self):
        rows = [dict(key=k, amount_minor=a) for k, a in (('a', 100), ('b', 100), ('c', 200), ('d', 50))]
        picked, how, _, words = choose([rows], 300, lambda r: r['key'])
        self.assertIsNone(how)
        self.assertIn('More than one set', words)


class VerdictTests(unittest.TestCase):
    def setUp(self):
        self.b = Book()

    def test_supported_when_it_arrives_with_the_trusted_person(self):
        a, _ = self.b.move(OWNER, OWN, '2025-04-18', 150000, 'ONLINE TRANSFER TO G TARRANT')
        view = self.b.test(('Transfers to Glen Tarrant, Apr 2025', 150000))
        part = view['lines'][0]['parts'][0]
        self.assertEqual((part['verdict'], part['tone'], part['transaction_ids']), ('supported', 'ask', [a]))
        self.assertEqual(len(part['also_lines']), 1)

    def test_a_mark_on_review_keeps_the_reason_beside_it(self):
        a = self.b.add(OWNER, '2025-04-18', -9000, 'ACH DEBIT FENWICK POWER')
        self.b.lead([a], check='paid_for', title='Fenwick Power: moved')
        self.b.decided[a] = dict(decision='unexplained', set_by='A Reviewer')
        self.assertEqual(self.b.test(('Fenwick Power', 9000))['lines'][0]['parts'][0]['reason'],
                         'On Review: Fenwick Power: moved. Marked unexplained on Review by A Reviewer.')

    def test_on_the_statements_but_tied_to_nobody(self):
        self.b.add(OWNER, '2025-04-18', -9000, 'ACH DEBIT FENWICK POWER')
        self.assertEqual(verdicts(self.b.test(('Fenwick Power', 9000))), [('no_tie', 9000)])

    def test_money_passed_on_is_counted_once_and_only_when_the_first_step_is_stated(self):
        self.b.move(OWNER, SHELL, '2025-03-06', 245000, 'ACH DEBIT TARRANT SUPPLY LLC')
        self.b.move(SHELL, OWN, '2025-03-08', 240000, 'TRANSFER TO CHK 4400')
        hop = ('Transfers from Tarrant Supply LLC to Glen Tarrant', 240000)
        both = self.b.test(('Payments to Tarrant Supply LLC', 245000), hop)
        self.assertEqual((verdicts(both), verdicts(both, 1)), ([('supported', 245000)], [('counted_twice', 240000)]))
        self.assertIn('line a', both['lines'][1]['parts'][0]['reason'])
        self.assertEqual(verdicts(self.b.test(hop)), [('supported', 240000)])

    def test_the_same_payments_on_two_lines_count_once(self):
        self.b.move(OWNER, OWN, '2025-04-18', 150000, 'ONLINE TRANSFER TO G TARRANT')
        view = self.b.test(('Transfers to Glen Tarrant', 150000), ('Money sent to her nephew', 150000))
        self.assertEqual(verdicts(view, 1), [('counted_twice', 150000)])

    def test_a_move_between_the_owners_accounts(self):
        self.b.move(SAV, OWNER, '2025-06-02', 600000, 'TRANSFER TO CHECKING')
        self.assertEqual(verdicts(self.b.test(('Savings transferred to checking', 600000))), [('moved', 600000)])

    def joint(self):
        self.b.move(SAV, JOINT, '2025-07-08', 4000000, 'TRANSFER TO MOORGATE CU')
        self.b.move(JOINT, OWN, '2025-07-10', 600000, 'TRANSFER TO CHK 4400')
        self.b.add(OWNER, '2025-02-01', -685000, 'ACH DEBIT ORCHARD CARE HOME')
        self.b.add(JOINT, '2025-09-01', -685000, 'ACH DEBIT ORCHARD CARE HOME')
        self.b.add(JOINT, '2025-09-30', -500, 'MONTHLY SERVICE FEE')

    def test_money_moved_into_a_joint_account_splits_by_what_became_of_it(self):
        self.joint()
        view = self.b.test(('Savings moved to the joint account', 4000000),
                           ('Transfers from the joint account to Glen Tarrant', 600000))
        self.assertEqual(dict(verdicts(view)), dict(counted_twice=600000, spent_for_owner=685000, bank_fees=500, still_held=2714500))
        self.assertEqual(verdicts(view, 1), [('supported', 600000)])

    def test_a_joint_account_with_other_money_is_not_split(self):
        self.joint()
        self.b.add(JOINT, '2025-07-01', 100, 'DEPOSIT')
        self.assertEqual(verdicts(self.b.test(('Savings moved to the joint account', 4000000))), [('moved', 4000000)])

    def test_a_document_or_a_suggestion_explains(self):
        a, _ = self.b.move(OWNER, OWN, '2025-04-18', 40000, 'ONLINE TRANSFER TO G TARRANT')
        self.b.proposals[a] = [dict(kind='allowed_pay', words='Matches agreed pay', source=dict(file='care.pdf', page=2))]
        part = self.b.test(('Transfers to Glen Tarrant', 40000))['lines'][0]['parts'][0]
        self.assertEqual((part['verdict'], part['tone'], part['suggested']), ('explained_document', 'suggests', True))
        self.assertEqual(part['source']['file'], 'care.pdf')

    def test_a_persons_decision_wins_over_a_suggestion_either_way(self):
        a, _ = self.b.move(OWNER, OWN, '2025-04-18', 40000, 'ONLINE TRANSFER TO G TARRANT')
        self.b.proposals[a] = [dict(kind='allowed_pay', words='Matches agreed pay', source=None)]
        self.b.decided[a] = dict(decision='unexplained', set_by='A Reviewer')
        self.assertEqual(verdicts(self.b.test(('Transfers to Glen Tarrant', 40000))), [('supported', 40000)])
        self.b.decided[a] = dict(decision='explained', reason='Agreed', set_by='A Reviewer', basis={})
        part = self.b.test(('Transfers to Glen Tarrant', 40000))['lines'][0]['parts'][0]
        self.assertEqual((part['verdict'], part['tone'], part['settled_by']), ('explained_document', 'explained', 'A Reviewer'))
        self.assertEqual(part['reason'], 'Matches agreed pay. Explained on Review: Agreed.')
        self.b.proposals = {}
        self.assertEqual(verdicts(self.b.test(('Transfers to Glen Tarrant', 40000))), [('explained_records', 40000)])

    def test_a_loan_paid_back_and_a_refund(self):
        self.b.add(OWNER, '2025-02-03', 2500000, 'DEPOSIT LOAN P ASHDOWN')
        for day in ('2025-06-01', '2025-07-01'):
            self.b.add(OWNER, day, -1000000, 'TRANSFER TO P ASHDOWN')
        self.b.add(OWNER, '2025-03-11', 124000, 'DEPOSIT BRIGHTWELL CLINIC')
        self.b.add(OWNER, '2025-03-13', -124000, 'REFUND BRIGHTWELL CLINIC')
        view = self.b.test(('Transfers to P Ashdown', 2000000), ('Refund to Brightwell Clinic', 124000))
        self.assertEqual((verdicts(view), verdicts(view, 1)), ([('explained_records', 2000000)], [('explained_records', 124000)]))

    def test_more_paid_back_than_was_lent_is_not_explained(self):
        self.b.add(OWNER, '2025-02-03', 500000, 'DEPOSIT LOAN P ASHDOWN')
        for day in ('2025-06-01', '2025-07-01'):
            self.b.add(OWNER, day, -500000, 'TRANSFER TO P ASHDOWN')
        self.assertEqual(dict(verdicts(self.b.test(('Transfers to P Ashdown', 1000000)))), dict(explained_records=500000, no_tie=500000))

    def test_before_the_authority_began(self):
        self.b.authority = [dict(kind='dates', date_from='2025-03-14', date_to=None, source=dict(file='poa.pdf', page=1))]
        self.b.move(OWNER, OWN, '2025-01-24', 30000, 'ONLINE TRANSFER TO G TARRANT')
        self.b.move(OWNER, OWN, '2025-04-24', 30000, 'ONLINE TRANSFER TO G TARRANT')
        self.assertEqual(dict(verdicts(self.b.test(('Transfers to Glen Tarrant', 60000)))), dict(supported=30000, outside_authority=30000))

    def test_marking_a_payment_explained_keeps_the_date_that_puts_it_outside(self):
        self.b.authority = [dict(kind='dates', date_from='2025-03-14', date_to=None, source=dict(file='poa.pdf', page=1))]
        a, _ = self.b.move(OWNER, OWN, '2025-01-24', 30000, 'ONLINE TRANSFER TO G TARRANT')
        self.b.decided[a] = dict(decision='explained', reason='Before the date', set_by='A Reviewer', basis={})
        self.assertEqual(verdicts(self.b.test(('Transfers to Glen Tarrant', 30000))), [('outside_authority', 30000)])

    def test_checks_are_read_by_number(self):
        a, _ = self.b.move(OWNER, OWN, '2025-07-15', 240000, 'CHECK 2212', 'MOBILE DEPOSIT')
        self.b.add(OWNER, '2025-07-16', -99900, 'CHECK 2213')
        view = self.b.test(('Check 2212', 240000))
        self.assertEqual(view['lines'][0]['parts'][0]['transaction_ids'], [a])
        self.assertIn('printed only on its image', view['lines'][0]['parts'][0]['reason'])

    def test_a_line_read_with_little_support_is_not_counted_as_supported(self):
        self.b.add(OWNER, '2025-04-18', -9000, 'ACH DEBIT FENWICK POWER', proof='p3')
        self.b.lead(['p000'])
        self.assertEqual(verdicts(self.b.test(('Fenwick Power', 9000))), [('weak', 9000)])

    def test_the_rest_of_a_line_no_payment_covers_is_said(self):
        self.b.move(OWNER, OWN, '2025-04-18', 150000, 'ONLINE TRANSFER TO G TARRANT')
        self.assertEqual(verdicts(self.b.test(('Transfers to Glen Tarrant', 200000))), [('supported', 150000), ('not_found', 50000)])

    def test_a_smaller_amount_than_the_payments_is_not_forced_to_fit(self):
        for day in ('2025-04-18', '2025-05-18'):
            self.b.move(OWNER, OWN, day, 150000, 'ONLINE TRANSFER TO G TARRANT')
        self.assertEqual(verdicts(self.b.test(('Transfers to Glen Tarrant', 200000))), [('not_settled', 200000)])
        view = self.b.test(('Transfers to Glen Tarrant', 150000))
        self.assertEqual(verdicts(view), [('not_settled', 150000)])
        self.assertIn('does not say which', view['lines'][0]['parts'][0]['reason'])

    def test_outside_the_statements_not_found_and_not_read(self):
        self.b.move(OWNER, OWN, '2025-04-18', 150000, 'ONLINE TRANSFER TO G TARRANT')
        view = self.b.test(('Transfers to Glen Tarrant, Dec 2024', 4900), ('Payments to Acme Widgets', 100), ('Total loss', 5))
        self.assertEqual([verdicts(view, i)[0][0] for i in range(3)], ['not_found', 'not_found', 'not_read'])
        self.assertIn('Outside the produced statements', view['lines'][0]['parts'][0]['reason'])
        self.assertNotIn('Outside', view['lines'][1]['parts'][0]['reason'])

    def test_a_payment_from_an_account_nobody_marked_is_not_called_missing(self):
        self.b.add(OWNER, '2025-04-18', -9000, 'ACH DEBIT FENWICK POWER')
        self.b.kinds = {}
        view = self.b.test(('Fenwick Power', 9000), ('Fenwick Power, all year', 10000), ('Payments to Acme Widgets', 100))
        self.assertEqual([verdicts(view, i) for i in range(3)],
                         [[('other_account', 9000)], [('other_account', 9000), ('not_found', 1000)], [('not_found', 100)]])
        self.assertIn("on Who's who", view['lines'][0]['parts'][0]['reason'])

    def test_a_corrected_amount_moves_the_verdict_by_exactly_the_correction(self):
        self.b.move(OWNER, OWN, '2025-04-18', 150000, 'ONLINE TRANSFER TO G TARRANT')
        line = ('Transfers to Glen Tarrant', 160000)
        before = dict(verdicts(self.b.test(line)))
        for r in self.b.rows:
            r['amount_minor'] = 153000
        after = dict(verdicts(self.b.test(line)))
        self.assertEqual(after['supported'] - before['supported'], 3000)
        self.assertEqual(before['not_found'] - after['not_found'], 3000)

    def test_payroll_in_their_own_name_is_set_apart(self):
        self.b.move(OWNER, OWN, '2025-04-18', 150000, 'PAYROLL GLEN TARRANT')
        self.assertEqual(verdicts(self.b.test(('Payroll to Glen Tarrant', 150000))), [('own_pay', 150000)])


class PooledTests(unittest.TestCase):
    def book(self, owed):
        b = Book()
        b.kinds = {OWNER: 'pooled', OWN: 'trusted_own'}
        paid = b.add(OWNER, '2025-08-19', -50000, 'WIRE P ASHDOWN')
        owner = dict(id='o1', name='P Ashdown', owed_minor=owed, lines=[])
        b.owed = dict(leads=[], accounts=[dict(
            account_id=OWNER, label='Fernhill Bank 1100', kind='pooled', status='complete', currency='USD', owners=[owner],
            entries=dict(entitlements=[]), lines=dict(paid=[dict(id=paid, owner_id='o1')], trusted_in=[]),
            month_ends=[dict(date='2025-12-31', owed_minor=owed, bank_minor=10000, short_minor=max(0, owed - 10000))], last=None)])
        return b

    def test_paid_after_it_was_due_is_late_not_lost(self):
        view = self.book(0).test(('P Ashdown: share not paid when due, Apr 2025', 50000))
        self.assertEqual(verdicts(view), [('paid_late', 50000)])

    def test_money_still_owed(self):
        view = self.book(80000).test(('P Ashdown: settlement share unpaid', 80000))
        self.assertEqual(verdicts(view), [('still_owed', 80000)])
        self.assertIn('31 Dec 2025', view['lines'][0]['parts'][0]['reason'])
        self.assertEqual(view['shortfalls'][0]['short_minor'], 70000)
        self.assertFalse(view['shortfalls'][0]['agrees'])


class OmittedTests(unittest.TestCase):
    def test_marked_payments_the_lines_leave_out_count_once_and_leads_stay_beside(self):
        b = Book()
        stated, _ = b.move(OWNER, OWN, '2025-04-18', 150000, 'ONLINE TRANSFER TO G TARRANT')
        marked = b.add(OWNER, '2025-05-01', -12998, 'DEBIT CARD PIXEL GAMES')
        open_one = b.add(OWNER, '2025-05-02', -700, 'DEBIT CARD KIOSK')
        weak = b.add(OWNER, '2025-05-03', -400, 'DEBIT CARD KIOSK', proof='p3')
        b.decided = {k: dict(decision='unexplained', set_by='A Reviewer') for k in (stated, marked)}
        b.lead([stated, marked, open_one, weak], title='Kiosk')
        b.lead([open_one], title='Kiosk again')
        out = b.test(('Transfers to Glen Tarrant', 150000))['omitted']
        self.assertEqual(out['unexplained']['totals'], {'USD': 12998})
        self.assertEqual([(g['count'], g['totals'], g['not_counted']) for g in out['open_leads']], [(2, {'USD': 700}, 1)])

    def test_a_cash_deposit_is_set_against_cash_a_stated_line_already_counts(self):
        b = Book()
        cash = b.add(OWNER, '2025-06-01', -30000, 'ATM WITHDRAWAL')
        deposit = b.add(OWN, '2025-06-03', 50000, 'CASH DEPOSIT')
        b.lead([cash], check='cash')
        b.lead([deposit], check='no_source', title='Deposits with no source')
        lead = b.test(('Cash withdrawals', 30000))['omitted']['open_leads'][0]
        self.assertEqual((lead['totals'], lead['in_part']), ({'USD': 20000}, 1))
        reason = b.test(('Cash withdrawals', 30000))['lines'][0]['parts'][0]['reason']
        self.assertIn('Who took the cash is not on the statement.', reason)

    def test_the_schedule_and_the_left_out_money_count_by_the_same_rules(self):
        from services.financial.schedule import Ledger, classify
        b = Book()
        out, into = b.move(OWNER, SHELL, '2025-03-06', 245000, 'ACH DEBIT TARRANT SUPPLY LLC')
        hop, end = b.move(SHELL, OWN, '2025-03-08', 240000, 'TRANSFER TO CHK 4400')
        b.add(OWNER, '2025-04-01', -100, 'DEBIT CARD KIOSK')
        b.decided = {k: dict(decision='unexplained', set_by='A Reviewer') for k in (out, into, hop, end)}
        view = b.test(('Kiosk', 100))
        state = dict(roles=[dict(role='owner', party=dict(name='Ruth Calloway')), dict(role='trusted', party=dict(name='Glen Tarrant'))],
                     accounts=[dict(account_id=a, kind=k) for a, k in b.kinds.items()])
        schedule = sum(v['counted_minor'] for v in classify(Ledger(state, ACCOUNTS, b.rows), b.decided).values())
        self.assertEqual(view['omitted']['unexplained']['totals'], {'USD': schedule})
        self.assertEqual(schedule, 245000)


class WordsTests(unittest.TestCase):
    def test_no_finding_words_and_no_long_dashes(self):
        import inspect
        from services.financial import stated_loss_match as M
        text = json.dumps([T.NOTE, T.VERDICTS]) + inspect.getsource(T._test_payments) + inspect.getsource(T._into_joint)
        for word in ('embezzl', 'theft', 'stole', 'fraudulent', '—'):
            self.assertNotIn(word, text.lower())
        self.assertNotIn('—', inspect.getsource(T))
        self.assertTrue(M.__doc__)


if __name__ == '__main__':
    unittest.main()
