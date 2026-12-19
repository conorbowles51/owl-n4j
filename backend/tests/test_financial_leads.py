"""Leads of the Review step (fraud plan U2): one review list, proposals never applied, decisions a person makes,
three groups against the brief that never change the leads.

Every name, bank and amount here is invented for the test."""
import unittest
import uuid
from datetime import date

from sqlalchemy import select

from postgres.base import Base
from postgres.models.financial_matters import FinancialLeadDecision, FinancialMatterBriefReading
from services.financial import leads as L
from services.financial import matters as M
from services.financial.decisions import Actor
from tests.test_financial_matters import MatterBase

OWN, SAV, HIS, JNT = 'own-checking', 'own-savings', 'his-checking', 'joint'
ACCOUNTS = [dict(id=OWN, holder='Ruth Lowe', label='Example Bank 0451'),
            dict(id=SAV, holder='Ruth Lowe', label='Example Bank 0457'),
            dict(id=HIS, holder='Tom Hale', label='Other Union 8812'),
            dict(id=JNT, holder='Ruth Lowe and Tom Hale', label='Other Union 8840')]


def row(account_id, day, description, minor, direction='debit', key=None, proof='p1'):
    return dict(key=key or str(uuid.uuid4()), account_id=account_id, chronology_date=day, description=description,
                amount_minor=minor, currency='USD', direction=direction, proof_class=proof,
                source_document_id=str(uuid.uuid4()), locator=dict(page=1), account_label='acct')


def transfer(day, minor, arrive=None, source=OWN):
    out = row(source, day, 'ONLINE TRANSFER TO T HALE XXXX8812', minor)
    return out, row(HIS, arrive or day, 'ONLINE TRANSFER FROM R LOWE XXXX0451', minor, 'credit')


def ledger():
    rows = []
    for day, minor in (('2025-01-24', 300_00), ('2025-02-21', 300_00),                       # before the date
                       ('2025-04-01', 400_00), ('2025-04-18', 1500_00),                      # pay, then more
                       ('2025-05-01', 400_00), ('2025-05-02', 400_00),                       # a second 400 in May
                       ('2025-06-03', 2000_00)):                                             # repays his deposit
        rows += transfer(day, minor)
    rows += [row(HIS, '2025-05-30', 'ACH DEBIT GREENACRE CARE HOME DEPOSIT', 2000_00),
             row(OWN, '2025-06-05', 'ACH DEBIT GREENACRE CARE HOME', 5000_00),
             row(OWN, '2025-02-04', 'CHECK 1201', 250_00), row(OWN, '2025-12-15', 'CHECK 1240', 250_00),
             row(OWN, '2025-07-15', 'CHECK 1230', 2400_00), row(HIS, '2025-07-14', 'MOBILE DEPOSIT', 2400_00, 'credit'),
             row(OWN, '2025-06-06', 'ATM WITHDRAWAL OTHER TOWN', 300_00),
             row(HIS, '2025-06-07', 'CASH DEPOSIT OTHER TOWN', 300_00, 'credit'),
             row(SAV, '2025-07-08', 'TRANSFER TO OTHER UNION XXXX8840', 40000_00),
             row(JNT, '2025-07-08', 'TRANSFER FROM EXAMPLE BANK', 40000_00, 'credit')]
    rows += transfer('2025-07-10', 6000_00, source=JNT)
    return rows


def authority(kind, **kw):
    return dict(id=str(uuid.uuid4()), kind=kind, source=dict(file='instrument.pdf', page=1), not_in_production=False, **kw)


def matter(pay=True, gifts=True, points=()):
    items = [authority('dates', date_from='2025-03-14')]
    if pay:
        items.append(authority('allowed_pay', amount_minor=400_00, currency='USD', cadence='monthly', date_from='2025-04-01'))
    if gifts:
        items.append(authority('allowed_gifts', habit_before_date=True))
    return dict(accounts=[dict(account_id=OWN, kind='owner'), dict(account_id=SAV, kind='owner'),
                          dict(account_id=HIS, kind='trusted_own'), dict(account_id=JNT, kind='joint')],
                authority=items, brief_points=list(points))


def by_desc(rows, text, day):
    return next(r['key'] for r in rows if r['description'].startswith(text) and r['chronology_date'] == day)


class PairingTests(unittest.TestCase):
    def test_payments_pair_with_their_arrival_by_exact_amount_and_never_cash(self):
        rows = ledger()
        pairs = L.pairs_to_trusted(rows, L.context(matter(), ACCOUNTS))
        paired = sorted((rows_by(rows)[k]['chronology_date'], rows_by(rows)[k]['amount_minor']) for k in pairs)
        self.assertIn(('2025-07-15', 2400_00), paired)          # a check deposited the day before it cleared
        self.assertIn(('2025-07-10', 6000_00), paired)          # out of the joint account
        self.assertNotIn(('2025-06-06', 300_00), paired)        # cash is never paired
        self.assertNotIn(('2025-07-08', 40000_00), paired)      # savings into the joint account is not to him
        self.assertEqual(len(pairs), 9)

    def test_one_payment_pairs_with_one_arrival(self):
        rows = [row(OWN, '2025-04-01', 'ONLINE TRANSFER TO T HALE', 400_00), row(OWN, '2025-04-02', 'ONLINE TRANSFER TO T HALE', 400_00),
                row(HIS, '2025-04-01', 'ONLINE TRANSFER FROM R LOWE', 400_00, 'credit')]
        self.assertEqual(len(L.pairs_to_trusted(rows, L.context(matter(), ACCOUNTS))), 1)

    def test_a_check_pairs_only_with_a_credit_that_reads_as_a_deposit(self):
        # Synthetic case 914265f8: CHECK 2166 (75.00, 20 Aug) was paired with "ZELLE FROM M PRENTISS" two days earlier.
        rows = [row(OWN, '2024-08-20', 'CHECK 2166', 75_00), row(HIS, '2024-08-18', 'ZELLE FROM M PRENTISS', 75_00, 'credit')]
        self.assertEqual(L.pairs_to_trusted(rows, L.context(matter(), ACCOUNTS)), {})
        rows.append(row(HIS, '2024-08-19', 'MOBILE DEPOSIT', 75_00, 'credit'))
        pairs = L.pairs_to_trusted(rows, L.context(matter(), ACCOUNTS))
        self.assertEqual([c['description'] for c in pairs.values()], ['MOBILE DEPOSIT'])


def rows_by(rows):
    return {r['key']: r for r in rows}


class ProposalTests(unittest.TestCase):
    def proposals(self, m=None, rows=None):
        rows = rows or ledger()
        ctx = L.context(m or matter(), ACCOUNTS)
        props = L.proposals(rows, ctx, L.pairs_to_trusted(rows, ctx))
        return rows, {(rows_by(rows)[k]['chronology_date'], rows_by(rows)[k]['amount_minor']): [p['kind'] for p in v]
                      for k, v in props.items()}

    def test_agreed_pay_is_proposed_once_a_month_and_never_for_larger_transfers(self):
        _, found = self.proposals()
        self.assertEqual(found[('2025-04-01', 400_00)], ['allowed_pay'])
        self.assertEqual(found[('2025-05-01', 400_00)], ['allowed_pay'])
        self.assertNotIn(('2025-05-02', 400_00), found)          # a second payment in the same month stays open
        self.assertNotIn(('2025-04-18', 1500_00), found)
        self.assertNotIn(('2025-01-24', 300_00), found)          # before the pay began

    def test_a_reimbursement_needs_his_own_payment_to_one_of_her_payees_before_it(self):
        _, found = self.proposals()
        self.assertEqual(found[('2025-06-03', 2000_00)], ['reimbursement'])
        rows = [r for r in ledger() if not r['description'].startswith('ACH DEBIT GREENACRE CARE HOME DEPOSIT')]
        _, found = self.proposals(rows=rows)
        self.assertNotIn(('2025-06-03', 2000_00), found)

    def test_a_gift_matches_her_habit_before_the_date_in_the_same_form(self):
        _, found = self.proposals()
        self.assertEqual(found[('2025-12-15', 250_00)], ['gift_habit'])
        self.assertNotIn(('2025-07-15', 2400_00), found)
        _, found = self.proposals(matter(gifts=False))
        self.assertNotIn(('2025-12-15', 250_00), found)          # no gifts allowed in the documents: no proposal

    def test_a_one_off_allowed_payment_takes_one_equal_payment_nearest_its_date(self):
        m = matter(pay=False)
        m['authority'].append(authority('allowed_pay', amount_minor=400_00, currency='USD', cadence='once', date_from='2025-05-01'))
        _, found = self.proposals(m)
        self.assertEqual([k for k, v in found.items() if 'allowed_pay' in v], [('2025-05-01', 400_00)])


class CheckTests(unittest.TestCase):
    def test_lines_before_the_date_are_their_own_lead(self):
        rows = ledger()
        found = L.check_agreed_pay(None, None, matter(), rows=rows, accounts=ACCOUNTS)['leads']
        before = [l for l in found if l['before_start']]
        self.assertEqual([(len(l['transaction_ids']), l['amount_minor']) for l in before], [(2, '60000')])
        self.assertEqual(sum(int(l['amount_minor']) for l in found), sum(r['amount_minor'] for r in rows if r['key'] in
                                                                         L.pairs_to_trusted(rows, L.context(matter(), ACCOUNTS))))

    def test_without_the_accounts_the_check_says_what_it_needs(self):
        m = matter()
        m['accounts'] = []
        result = L.check_agreed_pay(None, None, m, rows=ledger(), accounts=ACCOUNTS)
        self.assertEqual(result['leads'], [])
        self.assertIn("Who's who", result['words'])


class PlacingTests(unittest.TestCase):
    def points(self, *extra):
        return [dict(decision='confirmed', kind='trusted', value=dict(party=dict(name='Tom Hale'))),
                dict(decision='changed', kind='date', value=dict(date='2025-03-14'), as_written=dict(date_text='since March'))] + list(extra)

    def test_with_no_brief_there_are_no_groups(self):
        lead = dict(to_account_ids=[HIS], to_names=[], last_date='2025-05-01', amount_minor='1', currency='USD')
        self.assertEqual(L.place(lead, L.context(matter(), ACCOUNTS)), (None, None))

    def test_money_reaching_a_named_person_is_from_the_brief_and_before_its_date_against_it(self):
        ctx = L.context(matter(points=self.points()), ACCOUNTS)
        self.assertEqual(L.place(dict(to_account_ids=[HIS], to_names=[], last_date='2025-05-01', amount_minor='1', currency='USD'), ctx)[0], 'from')
        group, why = L.place(dict(to_account_ids=[HIS], to_names=[], last_date='2025-02-21', amount_minor='1', currency='USD'), ctx)
        self.assertEqual(group, 'against')
        self.assertIn('since March', why)

    def test_a_joint_account_or_unnamed_payee_is_outside_the_brief(self):
        ctx = L.context(matter(points=self.points()), ACCOUNTS)
        self.assertEqual(L.place(dict(to_account_ids=[JNT], to_names=[], last_date='2025-07-08', amount_minor='1', currency='USD'), ctx)[0], 'outside')
        self.assertEqual(L.place(dict(to_account_ids=[], to_names=['OTHER TOWN WATER'], last_date='2025-07-08', amount_minor='1', currency='USD'), ctx)[0], 'outside')

    def test_an_account_under_the_trusted_persons_control_reaches_her_whatever_its_statements_print(self):
        m = matter(points=[dict(decision='confirmed', kind='trusted', value=dict(party=dict(name='Corinne Abelard')))])
        m['accounts'].append(dict(account_id='firm', kind='trusted_control'))
        accounts = ACCOUNTS + [dict(id='firm', holder='Abelard Law PLLC', label='Granite Ridge Bank 2207')]
        lead = dict(to_account_ids=['firm'], to_names=[], last_date='2025-05-01', amount_minor='1', currency='USD')
        self.assertEqual(L.place(lead, L.context(m, accounts))[0], 'outside')      # nobody on Who's who yet
        m['roles'] = [dict(role='trusted', party=dict(name='Corinne Abelard (synthetic)'))]
        self.assertEqual(L.place(lead, L.context(m, accounts)), ('from', 'Money reached Corinne Abelard, whom your brief names'))
        m['roles'] = [dict(role='beneficiary', party=dict(name='Corinne Abelard'))]
        self.assertEqual(L.place(lead, L.context(m, accounts))[0], 'outside')      # only a trusted person controls it

    def test_only_a_date_that_says_when_the_access_began_puts_earlier_money_against_the_brief(self):
        def date_point(day, what, quote):
            return dict(decision='confirmed', kind='date', value=dict(date=day, date_text=day),
                        as_written=dict(what=what, quote=quote, date_text=day))
        who = dict(decision='confirmed', kind='trusted', value=dict(party=dict(name='Tom Hale')))
        lead = dict(to_account_ids=[HIS], to_names=[], last_date='2025-02-21', amount_minor='1', currency='USD')
        measured = date_point('2025-12-31', 'the trust was short', 'how much the trust was short on 31 December 2025')
        self.assertEqual(L.place(lead, L.context(matter(points=[who, measured]), ACCOUNTS))[0], 'from')
        event = date_point('2025-06-01', 'moved into a care home', 'moved into a care home on 1 June 2025')
        self.assertEqual(L.place(lead, L.context(matter(points=[who, event]), ACCOUNTS))[0], 'from')
        began = date_point('2025-03-14', 'gave power of attorney', 'She gave her nephew power of attorney on 14 March 2025')
        self.assertEqual(L.place(lead, L.context(matter(points=[who, began]), ACCOUNTS))[0], 'against')
        since = date_point('2025-05-01', 'paid personal bills', 'paid personal bills starting in May 2025')
        self.assertEqual(L.place(lead, L.context(matter(points=[who, since]), ACCOUNTS))[0], 'against')

    def test_the_role_the_reading_gave_a_date_decides_over_its_words(self):
        def date_point(day, quote, role=None):
            written = dict(what=None, quote=quote, date_text=day)
            if role:
                written['role'] = role
            return dict(decision='confirmed', kind='date', value=dict(date=day, date_text=day), as_written=written)
        who = dict(decision='confirmed', kind='trusted', value=dict(party=dict(name='Tom Hale')))
        lead = dict(to_account_ids=[HIS], to_names=[], last_date='2025-02-21', amount_minor='1', currency='USD')
        # 'trustee' is an access word, but the reading says the date measures the shortfall
        short = 'how much the trust was short when the trustee was audited on 31 December 2025'
        self.assertEqual(L.place(lead, L.context(matter(points=[who, date_point('2025-12-31', short, 'as_of')]), ACCOUNTS))[0], 'from')
        # no start word, but the reading says the access began then
        began = 'She gave her nephew power of attorney on 14 March 2025'
        self.assertEqual(L.place(lead, L.context(matter(points=[who, date_point('2025-03-14', 'Tom moved in on 14 March 2025', 'access_start')]), ACCOUNTS))[0], 'against')
        # a point read before roles existed falls back to the word list
        self.assertEqual(L.place(lead, L.context(matter(points=[who, date_point('2025-03-14', began)]), ACCOUNTS))[0], 'against')
        self.assertEqual(L.place(lead, L.context(matter(points=[who, date_point('2025-12-31', short)]), ACCOUNTS))[0], 'against')

    def test_only_the_current_version_of_the_brief_places_leads(self):
        old = dict(decision='confirmed', kind='trusted', brief_version=1, value=dict(party=dict(name='Tom Hale')))
        m = matter(points=[old])
        m['brief_versions'] = [dict(version=1), dict(version=2)]
        self.assertFalse(L.context(m, ACCOUNTS)['brief']['active'])
        m['brief_points'].append(dict(old, brief_version=2, value=dict(party=dict(name='Ann Byrd'))))
        self.assertEqual(L.context(m, ACCOUNTS)['brief']['people'], ['Ann Byrd'])

    def test_a_first_name_matches_the_holder_and_a_dropped_point_counts_for_nothing(self):
        dropped = dict(decision='dropped', kind='trusted', value=None)
        ctx = L.context(matter(points=[dict(decision='confirmed', kind='trusted', value=dict(party=dict(name='Tom'))), dropped]), ACCOUNTS)
        self.assertEqual(L.place(dict(to_account_ids=[HIS], to_names=[], last_date='2025-05-01', amount_minor='1', currency='USD'), ctx)[0], 'from')
        self.assertFalse(L.context(matter(points=[dropped]), ACCOUNTS)['brief']['active'])


class ReviewBase(MatterBase):
    def setUp(self):
        super().setUp()
        Base.metadata.create_all(self.engine, tables=[FinancialLeadDecision.__table__, FinancialMatterBriefReading.__table__])
        self.rows = ledger()
        self.matter = self.new()
        self.m = matter()

    def review(self, m=None, **kw):
        state = m or self.m
        view = M.matter_view(self.db, self.case.id, M._matter(self.db, self.case.id, uuid.UUID(self.matter['id'])))
        view.update(accounts=state['accounts'], authority=state['authority'], brief_points=state['brief_points'])
        view['tests'] = M.case_checks(dict(view, roles=[dict(role='owner'), dict(role='trusted')]),
                                      [dict(id=a['id'], label=a['label']) for a in ACCOUNTS])
        with unittest.mock.patch.object(M, 'matter_view', return_value=view):
            return L.review(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']), rows=self.rows,
                            accounts=ACCOUNTS, coverage=False, **kw)

    def decide(self, lead, decision, actor=None, m=None, **kw):
        view = M.matter_view(self.db, self.case.id, M._matter(self.db, self.case.id, uuid.UUID(self.matter['id'])))
        state = m or self.m
        view.update(accounts=state['accounts'], authority=state['authority'], brief_points=state['brief_points'])
        view['tests'] = M.case_checks(dict(view, roles=[dict(role='owner'), dict(role='trusted')]),
                                      [dict(id=a['id'], label=a['label']) for a in ACCOUNTS])
        with unittest.mock.patch.object(M, 'matter_view', return_value=view):
            return L.decide(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']), lead_id_=lead['id'],
                            decision=decision, actor=actor or self.actor, rows=self.rows, accounts=ACCOUNTS, **kw)

    def lead(self, found, check='agreed_pay', before=False):
        return next(l for l in found['leads'] if l['check'] == check and bool(l.get('before_start')) == before)



class ReviewTests(ReviewBase):
    def test_every_check_of_the_matter_is_listed_with_why_it_is_off(self):
        found = self.review(matter(pay=False))
        keys = [c['key'] for c in found['checks']]
        self.assertIn('reaching', keys)
        self.assertIn('under_limit', keys)
        pay = next(c for c in found['checks'] if c['key'] == 'agreed_pay')
        self.assertFalse(pay['on'])
        self.assertIn('none in the documents', pay['words'])
        self.assertEqual(pay['lead_ids'], [])
        limit = next(c for c in found['checks'] if c['key'] == 'under_limit')
        self.assertFalse(limit['on'])
        on = self.review()
        self.assertTrue(next(c for c in on['checks'] if c['key'] == 'agreed_pay')['lead_ids'])

    def test_the_approval_limit_check_switches_on_with_the_limit(self):
        m = matter()
        m['authority'].append(authority('approval_limit', amount_minor=2500_00, currency='USD'))
        self.assertTrue(next(c for c in self.review(m)['checks'] if c['key'] == 'under_limit')['on'])

    def test_a_proposal_is_never_applied_without_a_person(self):
        found = self.review()
        lead = self.lead(found)
        self.assertTrue(lead['proposals'])
        self.assertEqual(lead['status'], 'open')
        self.assertEqual(lead['counts']['explained'], 0)
        self.assertEqual(self.db.scalars(select(FinancialLeadDecision)).all(), [])

    def test_accepting_a_proposal_explains_only_its_payments_and_survives_a_rerun(self):
        lead = self.lead(self.review())
        pay = next(p for p in lead['proposals'] if p['kind'] == 'allowed_pay')
        saved = self.decide(lead, 'explained', proposal='allowed_pay', authority_id=pay['authority_id'], line_ids=pay['line_ids'])
        self.assertEqual(saved['reason_kind'], 'proposal')
        self.assertIn('agreed pay', saved['reason'])
        again = self.lead(self.review())
        self.assertEqual(again['id'], lead['id'])
        self.assertEqual(again['counts']['explained'], len(pay['line_ids']))
        self.assertEqual(again['status'], 'open')                       # the larger transfers stay open
        self.assertNotIn('allowed_pay', [p['kind'] for p in again['proposals']])

    def test_several_allowed_payments_make_one_proposal_and_each_payment_keeps_its_document(self):
        m = matter(pay=False)
        m['authority'] += [authority('allowed_pay', amount_minor=400_00, currency='USD', cadence='once', date_from='2025-04-01'),
                           authority('allowed_pay', amount_minor=1500_00, currency='USD', cadence='once', date_from='2025-04-18')]
        lead = self.lead(self.review(m))
        boxes = [p for p in lead['proposals'] if p['kind'] == 'allowed_pay']
        self.assertEqual(len(boxes), 1)
        self.assertIsNone(boxes[0]['authority_id'])
        self.assertEqual(len(boxes[0]['sources']), 2)
        saved = self.decide(lead, 'explained', m=m, proposal='allowed_pay', line_ids=boxes[0]['line_ids'])
        self.assertEqual(len(saved['basis']['per_payment']), 2)
        self.assertEqual(len({v['authority_id'] for v in saved['basis']['per_payment'].values()}), 2)

    def test_a_proposal_cannot_be_accepted_for_payments_without_it(self):
        lead = self.lead(self.review())
        pay = next(p for p in lead['proposals'] if p['kind'] == 'allowed_pay')
        with self.assertRaises(L.LeadError):
            self.decide(lead, 'explained', proposal='allowed_pay', authority_id=pay['authority_id'],
                        line_ids=lead['transaction_ids'])

    def test_one_decision_covers_a_group_and_a_reopen_puts_it_back(self):
        lead = self.lead(self.review(), before=True)
        self.decide(lead, 'unexplained', reason='No gift clause covers these')
        self.assertEqual(self.lead(self.review(), before=True)['status'], 'unexplained')
        self.decide(lead, 'reopened', reason='Looked again')
        self.assertEqual(self.lead(self.review(), before=True)['status'], 'open')
        self.assertEqual(len(self.review()['history']), 2)              # both kept

    def test_needs_a_record_says_which(self):
        lead = self.lead(self.review(), before=True)
        with self.assertRaises(L.LeadError):
            self.decide(lead, 'needs_record')
        saved = self.decide(lead, 'needs_record', record='The gift letter of January')
        self.assertEqual(saved['basis'], dict(record='The gift letter of January'))

    def test_only_a_person_decides(self):
        lead = self.lead(self.review(), before=True)
        model = Actor(name='Claude (for Investigator)', email=self.user.email, user_id=self.user.id,
                      origin=dict(kind='model', model='Claude', for_name='Investigator', citation={}))
        with self.assertRaises(M.MatterError) as caught:
            self.decide(lead, 'explained', actor=model, reason='The model thinks so')
        self.assertEqual(caught.exception.status_code, 403)

    def test_a_decision_follows_a_corrected_payment_and_says_the_lines_changed(self):
        from postgres.models.financial import FinancialStatementPeriod, FinancialTransaction
        document = self.make_copy(rows=((300_00, 'aa'),))
        original = self.db.scalar(select(FinancialTransaction).where(FinancialTransaction.amount_minor == 300_00))
        old_key = str(original.id)
        before = [r for r in self.rows if r['chronology_date'] == '2025-01-24' and r['direction'] == 'debit'][0]
        before['key'] = old_key
        lead = self.lead(self.review(), before=True)
        self.decide(lead, 'unexplained', reason='Before the date')
        period = self.db.scalar(select(FinancialStatementPeriod).where(FinancialStatementPeriod.source_document_id == document.id))
        replacement = self.add_row(period, document, amount=300_00, content_hash='cc' * 32)
        original.ledger_status, original.superseded_by_id = 'superseded', replacement.id
        self.db.commit()
        before['key'] = str(replacement.id)
        moved = self.lead(self.review(), before=True)
        self.assertNotEqual(moved['id'], lead['id'])
        self.assertTrue(moved['lines_changed'])
        self.assertEqual(moved['status'], 'unexplained')

    def test_leads_are_identical_with_and_without_a_brief_and_each_is_in_one_group(self):
        def strip(found):
            return [(l['id'], l['check'], l['transaction_ids'], l['amount_minor'], l['status'],
                     [p['kind'] for p in l['proposals']]) for l in found['leads']], \
                   [(c['key'], c['on'], c['lead_ids'], c['counts']) for c in found['checks']]
        plain = self.review()
        self.assertIsNone(plain['groups'])
        accurate = matter(points=[dict(decision='confirmed', kind='trusted', value=dict(party=dict(name='Tom Hale'))),
                                  dict(decision='changed', kind='date', value=dict(date='2025-03-14'), as_written=dict(date_text='since March'))])
        wrong = matter(points=[dict(decision='confirmed', kind='trusted', value=dict(party=dict(name='Ann Byrd'))),
                               dict(decision='confirmed', kind='figure', value=dict(amount_minor=120000_00, currency='USD'))])
        for m in (accurate, wrong):
            found = self.review(m)
            self.assertEqual(strip(found), strip(plain))
            placed = [i for g in found['groups'].values() for i in g]
            self.assertEqual(sorted(placed), sorted(l['id'] for l in found['leads']))
        groups = self.review(accurate)['groups']
        self.assertEqual(len(groups['against']), 1)
        self.assertTrue(groups['from'])
        self.assertEqual(self.review(wrong)['groups']['from'], [])

    def test_all_of_a_leads_payments_open_page_by_page(self):
        found = self.review(max_lines=2)
        lead = self.lead(found)
        self.assertEqual(lead['lines_shown'], 2)
        self.assertGreater(lead['line_count'], 2)
        full = self.review(max_lines=10 ** 9)
        self.assertEqual([l['id'] for l in self.lead(full)['lines']], self.lead(full)['transaction_ids'])

    def test_a_check_not_in_this_version_says_so_and_the_rest_still_run(self):
        found = self.review(checks=[dict(key='agreed_pay', label='x', run='services.financial.leads:check_agreed_pay'),
                                    dict(key='reaching', label='Money reaching', run='services.financial.not_there:run')])
        reaching = next(c for c in found['checks'] if c['key'] == 'reaching')
        self.assertIn('not available', reaching['words'])
        self.assertTrue(next(c for c in found['checks'] if c['key'] == 'agreed_pay')['lead_ids'])

    def test_the_coverage_line_is_follow_the_moneys_own(self):
        import types
        fake = types.ModuleType('fake_reaching')
        fake.coverage = lambda session, case_id, matter: dict(points_at_minor=5, left_minor=9, currency='USD', words='w')
        with unittest.mock.patch.dict('sys.modules', {'fake_reaching': fake}), \
                unittest.mock.patch.object(L, 'COVERAGE', 'fake_reaching:coverage'):
            self.assertEqual(L._coverage(None, None, {})['words'], 'w')
            fake.coverage = lambda session, case_id, matter: None
            self.assertIsNone(L._coverage(None, None, {}))
        with unittest.mock.patch.object(L, 'COVERAGE', 'not_a_module_here:coverage'):
            self.assertFalse(L._coverage(None, None, {})['available'])

    def test_a_p3_payment_is_counted_beside_the_total(self):
        self.rows[4]['proof_class'] = 'p3'                             # 1 Apr, to him
        lead = self.lead(self.review())
        self.assertEqual(lead['proof_totals']['weak_count'], 1)

    def test_the_line_where_a_payment_arrived_is_listed_and_never_added_again(self):
        import types
        out, arrived = self.rows[0], self.rows[1]
        fake = types.ModuleType('fake_reaching')
        fake.check = lambda session, case_id, matter: dict(leads=[dict(
            id='x' * 64, kind='reaching_direct', title='Money reaching him', transaction_ids=[out['key'], arrived['key']],
            arrival_ids=[arrived['key']], explanation='1 payment', limitation='No more.')])
        with unittest.mock.patch.dict('sys.modules', {'fake_reaching': fake}):
            lead = self.lead(self.review(checks=[dict(key='reaching', label='Money reaching', run='fake_reaching:check')]), 'reaching')
        self.assertEqual((lead['line_count'], lead['payment_count'], lead['totals']), (2, 1, {'USD': 300_00}))


class AgentTests(ReviewBase):
    def test_the_agent_reads_leads_with_payment_citations_and_never_a_decision_it_did_not_see(self):
        from services.agent import ledger_reading_tools as LR
        found = self.review()
        with unittest.mock.patch.object(L, 'review', return_value=found):
            read = LR.get_leads(self.db, case_id=self.case.id)
        self.assertTrue(read['available'])
        self.assertEqual(read['total'], len(found['leads']))
        lead = read['items'][0]
        self.assertTrue(all(l['citation'].startswith('txn://') for l in lead['lines']))
        self.assertTrue(all(p['not_applied'] for i in read['items'] for p in i['proposals']))
        self.assertIn('never a finding', read['note'])

    def test_with_no_matter_the_agent_is_told_where_to_record_one(self):
        from services.agent import ledger_reading_tools as LR
        read = LR.get_leads(self.db, case_id=self.other_case.id)
        self.assertFalse(read['available'])
        self.assertIn("Who's who", read['reason'])

    def test_the_carer_workflow_takes_its_names_from_the_matter(self):
        from services.agent import workflows as W
        self.change(self.matter, add_role=M.RoleInput(role='owner', party=M.PartyChoice(name='Ruth Lowe')))
        roles = W.matter_roles(self.db, self.case.id)
        self.assertEqual(roles, {'owner': ['Ruth Lowe']})
        item = next(w for w in W.catalogue({}, (), roles=roles)['workflows'] if w['id'] == 'carer-abuse')
        self.assertEqual(item['from_matter'], {'person': ['Ruth Lowe']})
        self.assertEqual(W.get('carer-abuse').steps[0].tool, 'get_leads')
        self.assertNotIn('from_matter', W.catalogue({}, ())['workflows'][2])


import unittest.mock  # noqa: E402

if __name__ == '__main__':
    unittest.main()


class ReadOnceTests(unittest.TestCase):
    def test_inside_the_block_the_case_is_read_once_and_each_caller_gets_its_own_rows(self):
        from services.financial import matter_suggestions as MS
        reads = []
        def fake(session, case_id):
            reads.append(case_id)
            return [dict(key='t1', amount_minor=5, locator={'page': 1})]
        with unittest.mock.patch.object(MS, '_read_current_payments', fake):
            with MS.payments_read_once():
                a = MS.current_payments('s', 'c')
                a[0]['amount_minor'] = 99
                a[0]['locator']['page'] = 7
                b = MS.current_payments('s', 'c')
                MS.current_payments('s', 'other')
            self.assertEqual(reads, ['c', 'other'])
            self.assertEqual((b[0]['amount_minor'], b[0]['locator']['page']), (5, 1))
            MS.current_payments('s', 'c')
            self.assertEqual(reads, ['c', 'other', 'c'])     # nothing kept after the block


class WordingTests(unittest.TestCase):
    def test_many_allowed_payments_are_counted_not_listed_in_the_lead(self):
        items = [dict(id=f'a{i}', kind='allowed_pay', amount_minor=100 * (i + 1), currency='USD', cadence='once',
                      date_from='2025-01-0%d' % (i + 1), source=None) for i in range(5)]
        ctx = dict(pay=items, trusted={'t'}, owner={'o'}, joint=set())
        with unittest.mock.patch.object(L, 'context', return_value=ctx), \
                unittest.mock.patch.object(L, '_payments_to_trusted_leads', side_effect=lambda *a: [a[5]]), \
                unittest.mock.patch.object(L, 'pairs_to_trusted', return_value={}):
            words = L.check_agreed_pay(None, 'c', {}, rows=[], accounts=[])['leads'][0]
        self.assertIn('5 allowed payments, each listed with its document under the checks', words)
