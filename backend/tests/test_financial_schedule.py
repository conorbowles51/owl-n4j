"""The schedule (fraud plan U8): payments marked unexplained, each sum counted once where it left the owner's money.

Every name, bank and amount here is invented for the test."""
import io
import unittest
import unittest.mock
import uuid

from postgres.base import Base
from postgres.models.financial_matters import FinancialLeadDecision
from services.financial import matters as M
from services.financial import schedule as S
from services.financial.decisions import Actor
from tests.test_financial_matters import MatterBase

OWN, SAV, HIS, JNT, SHELL, POOL, STRANGE = 'own', 'sav', 'his', 'jnt', 'shell', 'pool', 'strange'
ACCOUNTS = [dict(id=OWN, label='Example Bank 0451', holders=['Ruth Lowe']), dict(id=SAV, label='Example Bank 0457', holders=['Ruth Lowe']),
            dict(id=HIS, label='Other Union 8812', holders=['Tom Hale']),
            dict(id=JNT, label='Other Union 8840', holders=['Ruth Lowe', 'Tom Hale']),
            dict(id=SHELL, label='Other Union 2290', holders=['Hale Services LLC']),
            dict(id=POOL, label='Third Bank 2201', holders=['Hale Law']), dict(id=STRANGE, label='Far Bank 9999', holders=['Someone'])]


def row(account_id, day, description, minor, direction='debit', proof='p1', key=None):
    return dict(key=key or str(uuid.uuid4()), account_id=account_id, chronology_date=day, description=description,
                amount_minor=minor, currency='USD', direction=direction, proof_class=proof, source_document_id=None,
                locator=dict(page=1))


def state(*kinds):
    kinds = kinds or ((OWN, 'owner'), (SAV, 'owner'), (HIS, 'trusted_own'), (JNT, 'joint'), (SHELL, 'trusted_control'))
    return dict(roles=[dict(id='r1', role='owner', party=dict(name='Ruth Lowe')), dict(id='r2', role='trusted', party=dict(name='Tom Hale'))],
                accounts=[dict(account_id=a, kind=k) for a, k in kinds])


def build(rows, marked=None, st=None, explained=(), **kw):
    marked = rows if marked is None else marked
    said = {r['key']: dict(decision='unexplained', reason='No record', set_by='A Person', set_at='2025-12-01') for r in marked}
    said.update({r['key']: dict(decision='explained', reason='Agreed', set_by='A Person', set_at='2025-12-01') for r in explained})
    return S.build(st or state(), ACCOUNTS, rows, said, **kw)


def zero(view, r):
    return next(p for p in view['not_added'] if p['id'] == r['key'])


class CountedOnceTests(unittest.TestCase):
    def test_an_arrival_adds_nothing_and_names_the_line_that_counts_it(self):
        out = row(OWN, '2025-04-18', 'ONLINE TRANSFER TO T HALE XXXX8812', 1500_00)
        into = row(HIS, '2025-04-18', 'ONLINE TRANSFER FROM R LOWE', 1500_00, 'credit')
        view = build([out, into])
        self.assertEqual(view['total'], {'USD': 1500_00})
        self.assertIn('Already counted in line 1', zero(view, into)['why'])
        self.assertEqual(zero(view, into)['in_line'], 1)
        # The arrival marked alone: nothing is counted until the payment that left is marked.
        alone = build([out, into], marked=[into])
        self.assertEqual(alone['total'], {})
        self.assertIn('not marked unexplained', zero(alone, into)['why'])

    def test_adding_the_onward_hop_adds_nothing_and_says_why(self):
        out = row(OWN, '2025-03-06', 'ACH DEBIT HALE SERVICES LLC INV', 2450_00)
        into = row(SHELL, '2025-03-06', 'ACH CREDIT RUTH LOWE', 2450_00, 'credit')
        on = row(SHELL, '2025-03-08', 'TRANSFER TO XXXX8812', 2400_00)
        home = row(HIS, '2025-03-08', 'TRANSFER FROM XXXX2290', 2400_00, 'credit')
        before = build([out, into, on, home], marked=[out])
        after = build([out, into, on, home])
        self.assertEqual(before['total'], {'USD': 2450_00})
        self.assertEqual(after['total'], before['total'])
        for r in (on, home):
            self.assertIn('counted once', zero(after, r)['why'])
            self.assertIn('line 1', zero(after, r)['why'])

    def test_a_move_between_the_owners_accounts_or_into_a_joint_account_counts_only_when_it_leaves(self):
        move = row(SAV, '2025-07-08', 'TRANSFER TO XXXX8840', 40000_00)
        arrive = row(JNT, '2025-07-08', 'TRANSFER FROM EXAMPLE BANK', 40000_00, 'credit')
        own = row(SAV, '2025-07-01', 'TRANSFER TO XXXX0451', 7500_00)
        own_in = row(OWN, '2025-07-01', 'TRANSFER FROM XXXX0457', 7500_00, 'credit')
        leaves = row(JNT, '2025-07-10', 'TRANSFER TO XXXX8812', 6000_00)
        his = row(HIS, '2025-07-10', 'TRANSFER FROM XXXX8840', 6000_00, 'credit')
        view = build([move, arrive, own, own_in, leaves, his])
        self.assertEqual(view['total'], {'USD': 6000_00})
        self.assertIn('counted when it leaves', zero(view, move)['why'])
        self.assertIn('counted when it leaves', zero(view, own)['why'])

    def test_a_move_into_a_joint_account_with_no_statements_waits(self):
        move = row(SAV, '2025-07-08', 'TRANSFER TO OTHER UNION XXXX8840', 40000_00)
        view = build([move])
        self.assertEqual(view['total'], {})
        self.assertEqual(zero(view, move)['code'], 'waits')
        self.assertIn("waits for that account's statements", zero(view, move)['why'])

    def test_a_returned_payment_did_not_leave(self):
        paid = row(OWN, '2025-11-04', 'ACH DEBIT CARE HOME', 7000_00)
        back = row(OWN, '2025-11-05', 'RETURNED ITEM CARE HOME', 7000_00, 'credit')
        again = row(OWN, '2025-11-12', 'ACH DEBIT CARE HOME', 7000_00)
        view = build([paid, back, again], marked=[paid, again])
        self.assertEqual(view['total'], {'USD': 7000_00})
        self.assertEqual(zero(view, paid)['code'], 'returned')

    def test_an_account_with_no_role_is_listed_with_what_to_set(self):
        r = row(STRANGE, '2025-04-01', 'ACH DEBIT SHOP', 10_00)
        view = build([r])
        self.assertEqual(view['total'], {})
        self.assertIn("Who's who", zero(view, r)['why'])


class CashTests(unittest.TestCase):
    def test_a_cash_deposit_counts_where_it_arrived_unless_counted_cash_could_be_it(self):
        skimmed = row(HIS, '2025-06-07', 'CASH DEPOSIT HADLEY', 300_00, 'credit')
        self.assertEqual(build([skimmed])['total'], {'USD': 300_00})
        self.assertEqual(build([skimmed])['arrived'], {'USD': 300_00})
        taken = row(OWN, '2025-06-06', 'ATM WITHDRAWAL HADLEY', 200_00)
        view = build([taken, skimmed])
        self.assertEqual(view['total'], {'USD': 300_00})                   # 200 withdrawn, and 100 more deposited
        deposit = next(l for l in view['lines'] if l['section'] == 'no_source')
        self.assertEqual(deposit['counted'], {'USD': 100_00})
        self.assertIn('200.00 of it may be cash already counted', deposit['payments'][0]['why'])

    def test_one_withdrawal_explains_one_deposit_and_never_an_earlier_one(self):
        taken = row(OWN, '2025-06-06', 'ATM WITHDRAWAL HADLEY', 300_00)
        rows = [row(HIS, '2025-06-01', 'CASH DEPOSIT', 300_00, 'credit'), taken,
                row(HIS, '2025-06-07', 'CASH DEPOSIT', 300_00, 'credit'), row(HIS, '2025-06-08', 'CASH DEPOSIT', 300_00, 'credit')]
        self.assertEqual(build(rows)['total'], {'USD': 900_00})

    def test_withdrawals_left_out_of_the_schedule_are_named_beside_the_deposits(self):
        taken, put = row(OWN, '2025-06-06', 'ATM WITHDRAWAL HADLEY', 300_00), row(HIS, '2025-06-20', 'CASH DEPOSIT', 300_00, 'credit')
        self.assertIn('1 cash withdrawal from', build([taken, put], marked=[put])['lines'][0]['doubt'])
        self.assertNotIn('doubt', build([taken, put], marked=[put], explained=[taken])['lines'][0])


class FigureTests(unittest.TestCase):
    def test_p3_is_listed_beside_and_never_added(self):
        good, weak = row(OWN, '2025-04-01', 'ACH DEBIT SHOP', 10_00), row(OWN, '2025-04-02', 'ACH DEBIT SHOP', 99_00, proof='p3')
        view = build([good, weak])
        self.assertEqual(view['total'], {'USD': 10_00})
        self.assertEqual(view['p3'], dict(count=1, totals={'USD': 99_00}))

    def test_explained_payments_are_counted_apart(self):
        a, b = row(OWN, '2025-04-01', 'ACH DEBIT SHOP', 10_00), row(OWN, '2025-04-02', 'ACH DEBIT SHOP', 20_00)
        view = build([a, b], marked=[a], explained=[b])
        self.assertEqual((view['total'], view['explained']['totals']), ({'USD': 10_00}, {'USD': 20_00}))

    def test_a_joint_account_with_the_trusted_persons_own_money_in_it_says_so(self):
        his = row(HIS, '2025-05-01', 'TRANSFER TO XXXX8840', 500_00)
        into = row(JNT, '2025-05-01', 'TRANSFER FROM XXXX8812', 500_00, 'credit')
        out = row(JNT, '2025-05-20', 'ACH DEBIT CAR DEALER', 900_00)
        self.assertIn('500.00 of the trusted person', build([his, into, out], marked=[out])['lines'][0]['doubt'])

    def test_a_pooled_account_shows_payments_put_back_and_shortfall(self):
        st = state((POOL, 'pooled'), (HIS, 'trusted_own'))
        taken = row(POOL, '2025-06-11', 'ACH DEBIT CLUB DUES', 1200_00)
        late = row(POOL, '2025-08-19', 'WIRE OUT A CLIENT', 5000_00)
        his, back = row(HIS, '2025-12-22', 'TRANSFER TO XXXX2201', 200_00), row(POOL, '2025-12-22', 'TRANSFER FROM XXXX8812', 200_00, 'credit')
        pooled = [dict(account_id=POOL, currency='USD', status='complete', owners=[dict(name='A Client', owed_minor=5)],
                       last=dict(date='2025-12-31', short_minor=1000_00))]
        view = build([taken, late, his, back], st=st, paid_to_owner={late['key']: 'A Client'}, pooled=pooled)
        self.assertEqual(view['total'], {'USD': 1200_00})
        self.assertIn('Paid to A Client, whose money it was', zero(view, late)['why'])
        bridge = view['pooled'][0]
        self.assertEqual((bridge['payments_minor'], bridge['put_back_minor'], bridge['short_minor'], bridge['agrees']),
                         (1200_00, 200_00, 1000_00, True))

    def test_every_marked_payment_is_counted_or_listed_with_a_reason(self):
        rows = [row(a, f'2025-0{m}-11', d, 100_00 * m, way) for m in range(1, 10) for a in (OWN, JNT, HIS, SHELL, STRANGE)
                for d, way in (('CASH DEPOSIT', 'credit'), ('ATM WITHDRAWAL', 'debit'), ('CHECK 1204', 'debit'), ('ACH DEBIT SHOP', 'debit'))]
        view = build(rows)
        shown = {p['id'] for l in view['lines'] for p in l['payments']} | {p['id'] for p in view['not_added']}
        self.assertEqual(shown, {r['key'] for r in rows})
        self.assertTrue(all(p['why'] for p in view['not_added']))
        self.assertEqual(sum(l['counted']['USD'] for l in view['lines']), view['total']['USD'])


class StoredTests(MatterBase):
    """Through the database: a decision on the schedule, a correction, the download and the agent's read."""

    def setUp(self):
        super().setUp()
        Base.metadata.create_all(self.engine, tables=[FinancialLeadDecision.__table__])
        from postgres.models.financial import FinancialTransaction
        from sqlalchemy import select
        self.document = self.make_copy(rows=((400_00, 'aa'), (20_00, 'bb')))
        self.T, self.select = FinancialTransaction, select
        rows = list(self.db.scalars(select(FinancialTransaction)))
        for r in rows:
            r.direction, r.description = 'debit', '=SUM(A1) SHOP'
        self.db.commit()
        self.matter = self.new()
        self.matter = self.change(self.matter, account_kind=M.AccountKindInput(account_id=self.account.id, kind='owner'))
        self.ids = [str(r.id) for r in rows]

    def view(self):
        return S.schedule_view(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']))

    def mark(self, ids, decision='unexplained', actor=None):
        return S.decide(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']), line_ids=ids, decision=decision,
                        reason='No record supports it', actor=actor or self.actor)

    def test_add_take_out_and_correct(self):
        from postgres.models.financial import FinancialStatementPeriod
        self.mark(self.ids)
        self.assertEqual(self.view()['total'], {'GBP': 420_00})
        original = self.db.scalar(self.select(self.T).where(self.T.amount_minor == 400_00))
        period = self.db.scalar(self.select(FinancialStatementPeriod).where(FinancialStatementPeriod.source_document_id == self.document.id))
        replacement = self.add_row(period, self.document, amount=450_00, content_hash='cc' * 32)
        replacement.direction, replacement.description = 'debit', 'SHOP'
        original.ledger_status, original.superseded_by_id = 'superseded', replacement.id
        self.db.commit()
        view = self.view()
        self.assertEqual(view['total'], {'GBP': 470_00})                   # exactly the correction
        self.assertEqual(sum(l['changed'] for l in view['lines']), 1)
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(S.export_xlsx(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']))))
        cells = [c.value for sheet in book for line in sheet.iter_rows() for c in line]
        self.assertTrue(any(isinstance(c, str) and c.startswith('=SUM(A1) SHOP 400.00') for c in cells))   # the original stays
        self.assertTrue(all(c.data_type != 'f' for sheet in book for line in sheet.iter_rows() for c in line))
        # The correction route holds a corrected statement at p3: the total says so and gives the sum with it.
        self.assertIsNone(view['corrected_hold'])
        self.document.metadata_ = {**(self.document.metadata_ or {}), 'admissibility_reservations': [
            'Corrected ledger reading: printed running-balance chain requires revalidation.']}
        for r in self.db.scalars(self.select(self.T)):
            r.proof_class = 'p3'
        self.document.proof_class = 'p3'
        self.db.commit()
        held = self.view()
        self.assertEqual(held['total'], {})
        self.assertEqual(held['corrected_hold']['with_them'], {'GBP': 470_00})
        self.assertIn('where a person corrected an amount', held['corrected_hold']['words'])
        self.assertNotIn('counted_parts', held)
        self.mark([str(replacement.id)], 'reopened')
        self.assertEqual(self.view()['corrected_hold']['with_them'], {'GBP': 20_00})

    def test_only_a_person_decides_and_only_on_this_cases_payments(self):
        with self.assertRaises(M.MatterError):
            self.mark(self.ids, actor=Actor(name='A model', email='model@example.test', origin=dict(kind='model', model='m')))
        with self.assertRaises(S.ScheduleError) as caught:
            self.mark([str(uuid.uuid4())])
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(self.view()['total'], {})

    def test_payments_are_found_by_words_and_amount(self):
        found = S.find_payments(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']), q='shop 400.00')
        self.assertEqual(found['total'], 1)

    def test_a_schedule_too_large_for_a_workbook_is_refused_whole(self):
        self.mark(self.ids)
        with unittest.mock.patch.object(S, 'EXPORT_ROWS', 1), self.assertRaises(S.ScheduleError):
            S.export_xlsx(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']))

    def test_the_agent_reads_the_schedule_with_citations(self):
        from services.agent import ledger_reading_tools as LR
        self.mark(self.ids)
        read = LR.get_leads(self.db, case_id=self.case.id, schedule=True)
        self.assertEqual(read['schedule_total'], {'GBP': 420_00})
        self.assertTrue(read['items'][0]['lines'][0]['citation'].startswith('txn://'))
        self.assertIn('outside the statements', read['note'])


if __name__ == '__main__':
    unittest.main()
