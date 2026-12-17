"""The ways in besides a brief (fraud plan U1B F to I): from a person, an account, a stated figure, the whole
production. Pure parts on invented lines; the writes on SQLite, as test_financial_matters does."""
import re
import unittest
import uuid
from pathlib import Path

from pydantic import ValidationError

from postgres.models.financial import FinancialAccount
from services.financial import matters as M
from services.financial import money_reaching
from services.financial import ways_in as W
from tests import test_financial_money_reaching as R
from tests.test_financial_matter_brief import BriefBase
from tests.test_financial_matters import MatterBase

SHOP, SHELL, MARA, CLIENT, FIRM, JOINT, SAV, BLANK = ('shop', 'shell', 'mara', 'client', 'firm', 'joint', 'sav', 'blank')


def account(id, label, holder, **extra):
    return dict(id=id, label=label, account_type='checking', holders=[holder] if isinstance(holder, str) else holder or [],
                recorded=[holder] if isinstance(holder, str) else holder or [], parties=[], **extra)


ACCOUNTS = [account(SHOP, 'Example Bank 3407', 'Fernhill Supply LLC'), account(SHELL, 'Other Bank 2290', 'MQ Advisory LLC'),
            account(MARA, 'Other Bank 5521', 'Mara Quill'), account(SAV, 'Example Bank 9001', 'Ann Byrd'),
            account(JOINT, 'Other Bank 8840', ['Ann Byrd', 'Mara Quill']), account(BLANK, 'Third Bank 7777', None)]


def row(account_id, day, minor, description, proof='p0'):
    return dict(key=str(uuid.uuid4()), account_id=account_id, chronology_date=day, amount_minor=abs(minor), currency='USD',
                direction='debit' if minor < 0 else 'credit', description=description, source_document_id='doc',
                account_label=account_id, locator=dict(page=2), proof_class=proof)


def move(a, b, day, minor, out, into, into_day=None, proof='p0'):
    return [row(a, day, -minor, out, proof), row(b, into_day or day, minor, into, proof)]


def flow(view, source, target):
    return next((f for f in view['flows'] if f['from_name'] == source and f['to_name'] == target), None)


class ProductionTests(unittest.TestCase):
    def test_every_account_is_listed_once_with_its_holder(self):
        view = W.production(ACCOUNTS, [])
        ids = [a['id'] for h in view['holders'] for a in h['accounts']]
        self.assertEqual(sorted(ids), sorted(a['id'] for a in ACCOUNTS))
        self.assertEqual(view['holders'][-1]['name'], 'Third Bank 7777 (no holder printed)')

    def test_money_held_for_clients_is_not_the_firms_own(self):
        accounts = [account(CLIENT, 'Example Bank 2201', 'Quill Law PLLC IOLTA Client Trust Account'),
                    account(FIRM, 'Example Bank 2207', 'Quill Law PLLC')]
        rows = move(CLIENT, FIRM, '2025-05-01', 750000, 'TRANSFER TO OPERATING XXXX2207', 'TRANSFER FROM TRUST XXXX2201')
        view = W.production(accounts, rows)
        self.assertEqual(flow(view, 'Quill Law PLLC IOLTA Client Trust Account', 'Quill Law PLLC')['counted'], {'USD': 750000})
        self.assertEqual(view['own_moves']['count'], 0)

    def test_a_pair_needs_more_than_an_equal_amount(self):
        rows = move(SHOP, MARA, '2025-05-01', 4000, 'CARD PURCHASE GARDEN CENTRE', 'REFUND BOOKSHOP')
        view = W.production(ACCOUNTS, rows)
        self.assertEqual((view['flow_count'], view['not_counted']['count']), (0, 1))
        self.assertEqual(view['not_counted']['pairs'][0]['why'], 'the same amount and dates only')

    def test_a_supported_pair_takes_its_line_before_a_nearer_coincidence(self):
        paid = row(SHOP, '2025-05-01', -50000, 'ONLINE TRANSFER TO M QUILL XXXX5521')
        chance = row(SAV, '2025-05-01', 50000, 'INTEREST')
        real = row(MARA, '2025-05-03', 50000, 'ONLINE TRANSFER FROM FERNHILL SUPPLY')
        view = W.production(ACCOUNTS, [paid, chance, real])
        self.assertEqual(view['flows'][0]['pairs'][0]['into']['id'], real['key'])
        self.assertEqual(view['not_counted']['count'], 0)

    def test_pay_under_another_name_is_supported_by_the_name_both_lines_print(self):
        rows = move(SHOP, MARA, '2025-05-01', 174000, 'ACH PAYROLL T ROWAN', 'ACH CREDIT FERNHILL PAYROLL INDN T ROWAN')
        pair = W.production(ACCOUNTS, rows)['flows'][0]['pairs'][0]
        self.assertEqual(pair['why'], 'both lines name T ROWAN')

    def test_the_same_amount_passed_on_is_marked_and_no_grand_total_is_given(self):
        rows = (move(SHOP, SHELL, '2025-05-01', 245000, 'ACH DEBIT MQ ADVISORY INV', 'ACH CREDIT FERNHILL SUPPLY')
                + move(SHELL, MARA, '2025-05-02', 245000, 'TRANSFER TO M QUILL', 'TRANSFER FROM MQ ADVISORY')
                + move(SHELL, MARA, '2025-05-09', 90000, 'TRANSFER TO M QUILL', 'TRANSFER FROM MQ ADVISORY'))
        view = W.production(ACCOUNTS, rows)
        onward = flow(view, 'MQ Advisory LLC', 'Mara Quill')
        self.assertEqual((onward['count'], onward['passed_on']['counted']), (2, {'USD': 245000}))
        self.assertEqual(flow(view, 'Fernhill Supply LLC', 'MQ Advisory LLC')['passed_on']['count'], 0)
        self.assertFalse({'total', 'once', 'grand_total'} & set(view))

    def test_one_holders_moves_shared_accounts_and_unprinted_holders_are_not_flows_between_people(self):
        second = account('mara2', 'Other Bank 5522', 'Mara Quill')
        rows = (move(MARA, 'mara2', '2025-05-01', 1000, 'TRANSFER TO XXXX5522', 'TRANSFER FROM XXXX5521')
                + move(SAV, JOINT, '2025-05-02', 2000, 'TRANSFER TO XXXX8840', 'TRANSFER FROM XXXX9001')
                + move(SAV, BLANK, '2025-05-03', 3000, 'TRANSFER TO XXXX7777', 'TRANSFER FROM XXXX9001'))
        view = W.production(ACCOUNTS + [second], rows)
        self.assertEqual((view['flow_count'], view['own_moves']['counted'], view['shared_moves']['counted'],
                          view['unknown_moves']['counted']), (0, {'USD': 1000}, {'USD': 2000}, {'USD': 3000}))

    def test_a_persons_link_groups_two_printed_names_and_nothing_else_does(self):
        rows = move('x', 'y', '2025-05-01', 1000, 'TRANSFER TO XXXX0002', 'TRANSFER FROM XXXX0001')
        apart = [account('x', 'Bank 0001', 'Mara Quill'), account('y', 'Bank 0002', 'M Quill')]
        self.assertEqual(W.production(apart, rows)['flow_count'], 1)
        party = [dict(id='p-1', name='Mara Quill')]
        self.assertEqual(W.production([dict(a, parties=party) for a in apart], rows)['own_moves']['count'], 1)

    def test_the_lowest_proof_class_is_beside_the_figure_never_in_it(self):
        rows = (move(SHOP, MARA, '2025-05-01', 1000, 'TRANSFER TO M QUILL', 'TRANSFER')
                + move(SHOP, MARA, '2025-06-01', 500, 'TRANSFER TO M QUILL', 'TRANSFER', proof='p3'))
        found = W.production(ACCOUNTS, rows)['flows'][0]
        self.assertEqual((found['counted'], found['p3']), ({'USD': 1000}, dict(count=1, totals={'USD': 500})))

    def test_currencies_are_kept_apart(self):
        rows = move(SHOP, MARA, '2025-05-01', 1000, 'TRANSFER TO M QUILL', 'TRANSFER')
        rows[1]['currency'] = 'MXN'
        self.assertEqual(W.production(ACCOUNTS, rows)['flow_count'], 0)

    def test_lines_page_with_their_total(self):
        rows = [r for d in range(1, 29) for r in move(SHOP, MARA, f'2025-05-{d:02d}', 1000 + d, 'TRANSFER TO M QUILL', 'TRANSFER')]
        one = W.production(ACCOUNTS, rows)['flows'][0]
        page = W.flow_lines(ACCOUNTS, rows, kind='between', from_key=one['from_key'], to_key=one['to_key'], offset=20, limit=20)
        self.assertEqual((page['total'], page['shown'], page['offset'], len(page['pairs'])), (28, 8, 20, 8))


class PersonTests(unittest.TestCase):
    def rows(self):
        return (move(SHOP, SHELL, '2025-05-01', 245000, 'ACH DEBIT MQ ADVISORY INV', 'ACH CREDIT FERNHILL SUPPLY')
                + move(SHELL, MARA, '2025-05-02', 245000, 'TRANSFER TO M QUILL', 'TRANSFER FROM MQ ADVISORY')
                + move(SHOP, MARA, '2025-05-20', 80000, 'CHECK 1052', 'MOBILE DEPOSIT', into_day='2025-05-19')
                + move(SAV, JOINT, '2025-06-01', 4000000, 'TRANSFER TO XXXX8840', 'TRANSFER FROM XXXX9001')
                + move(JOINT, MARA, '2025-06-03', 600000, 'ONLINE TRANSFER TO XXXX5521', 'ONLINE TRANSFER FROM XXXX8840')
                + [row(MARA, '2025-06-05', -12000, 'CARD PURCHASE HARBOUR CLUB')])

    def view(self):
        return W.person_side(ACCOUNTS, self.rows(), 'Mara Quill')

    def test_a_payment_a_company_passes_on_is_not_a_direct_payment(self):
        reached = {r['from_name']: r['person'] for r in self.view()['reached']}
        self.assertEqual(reached['Fernhill Supply LLC']['total']['counted'], {'USD': 80000})
        self.assertEqual([r['key'] for r in reached['Fernhill Supply LLC']['routes']], ['check'])
        self.assertEqual(reached['MQ Advisory LLC']['total']['counted'], {'USD': 245000})

    def test_only_what_leaves_a_shared_account_for_them_reaches_them(self):
        reached = {r['from_name']: r for r in self.view()['reached']}['Ann Byrd']
        self.assertEqual(reached['person']['total']['counted'], {'USD': 600000})
        self.assertEqual([a['id'] for a in reached['joint_accounts']], [JOINT])

    def test_their_accounts_and_the_account_one_step_behind(self):
        view = self.view()
        self.assertEqual([a['id'] for a in view['accounts']], [MARA])
        self.assertEqual([a['id'] for a in view['shared_accounts']], [JOINT])
        self.assertEqual([(b['account']['id'], b['into']['id']) for b in view['behind']], [(SHOP, SHELL)])

    def test_counterparties_hold_every_line_of_their_accounts_once(self):
        view = self.view()
        ids = [l['id'] for way in ('in', 'out') for e in view[way] for l in e['lines']]
        mine = [r['key'] for r in self.rows()]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), sum(1 for r in self.rows() if r['account_id'] == MARA))
        self.assertTrue(mine)

    def test_a_person_with_no_account_is_shown_with_the_lines_that_name_them(self):
        rows = [row(SHOP, '2025-05-01', -5000, 'ONLINE TRANSFER TO T ROWAN')]
        view = W.person_side(ACCOUNTS, rows, 'Tessa Rowan')
        self.assertEqual(view['accounts'], [])
        person = view['reached'][0]['person']
        self.assertEqual((person['total']['count'], person['routes'][0]['not_seen_arriving']), (1, 1))

    def test_the_figures_are_follow_the_moneys(self):
        from services.financial.money_reaching import routes
        state = dict(roles=[dict(id='o', role='owner', party=dict(name='Ann Byrd')), dict(id='t', role='trusted', party=dict(name='Mara Quill'))],
                     accounts=[dict(account_id=SAV, kind='owner'), dict(account_id=JOINT, kind='joint'), dict(account_id=MARA, kind='trusted_own')])
        listed = [dict(id=a['id'], label=a['label'], account_type=None, holders=a['holders']) for a in ACCOUNTS]
        theirs = routes(state, listed, self.rows(), [])['people'][0]['total']
        mine = next(r for r in self.view()['reached'] if r['from_name'] == 'Ann Byrd')['person']['total']
        self.assertEqual((mine['counted'], mine['count']), (theirs['counted'], theirs['count']))


class AccountTests(unittest.TestCase):
    def test_counterparties_are_marked_when_they_hold_an_account_in_the_case(self):
        rows = (move(SHOP, MARA, '2025-05-01', 80000, 'TRANSFER TO M QUILL', 'TRANSFER FROM FERNHILL')
                + [row(SHOP, '2025-05-02', -9000, 'ONLINE TRANSFER TO M QUILL'), row(SHOP, '2025-05-03', -700000, 'ACH RENT'),
                   row(SHOP, '2025-05-04', -100, 'CHECK 1099')])
        named = {rows[3]['key']: 'Hilltop Rentals'}
        out = W.account_side(ACCOUNTS, rows, SHOP, named=named)['out']
        self.assertEqual([(e['name'], e['kind']) for e in out], [
            ('Hilltop Rentals', 'name'), ('Mara Quill', 'holder'), ('Mara Quill', 'named_holder'),
            ('Checks (the payee is not printed on the line)', 'no_name')])
        self.assertEqual(out[1]['accounts'], [dict(id=MARA, label='Other Bank 5521')])

    def test_a_suggested_fact_is_carried_with_its_status_and_never_applied(self):
        found = dict(id='s1', status='open', summary='It may hold several owners\' money.',
                     evidence=dict(proposal=dict(kind='account_kind', account_id=SHOP, account_kind='pooled')))
        facts = W.account_side(ACCOUNTS, [], SHOP, suggestions=[found])['account']['suggested']
        self.assertEqual([(f['kind'], f['status']) for f in facts], [('pooled', 'open')])
        rejected = W.account_side(ACCOUNTS, [], SHOP, suggestions=[dict(found, status='rejected')])
        self.assertEqual(rejected['account']['suggested'], [])

    def test_an_account_of_another_case_is_refused(self):
        with self.assertRaises(W.WaysInError) as caught:
            W.account_side(ACCOUNTS, [], 'elsewhere')
        self.assertEqual(caught.exception.status_code, 404)


class WordsTests(unittest.TestCase):
    def test_no_em_dash_and_no_finding_word_in_any_sentence(self):
        text = Path(W.__file__).read_text()
        self.assertNotIn('—', text)
        self.assertIsNone(re.search(r'\b(theft|stolen|embezzled|misappropriat)', text, re.I))

    def test_stated_marks_run_past_z(self):
        self.assertEqual([M._line_mark(i) for i in (0, 25, 26, 27, 701, 702)], ['a', 'z', 'aa', 'ab', 'zz', 'aaa'])


class StartTests(MatterBase):
    def start(self, actor=None, **body):
        return W.start(self.db, case_id=self.case.id, request=W.StartInput(**body), actor=actor or self.actor)

    def stated(self, **kw):
        return dict(dict(text='Transfers to Mara Quill, Jan to Dec 2025', amount_minor=2820000, currency='USD', not_in_production=True), **kw)

    def test_a_matter_started_from_a_person_holds_only_what_the_person_chose(self):
        matter = self.start(way='person', roles=[dict(role='trusted', party=dict(name='Mara Quill'))],
                            accounts=[dict(account_id=str(self.account.id), kind='trusted_own')])
        self.assertEqual([(r['role'], r['party']['name'], r['set_by'], r['basis']) for r in matter['roles']],
                         [('trusted', 'Mara Quill', 'Investigator', 'investigator_knowledge')])
        self.assertEqual([(a['account_id'], a['kind']) for a in matter['accounts']], [(str(self.account.id), 'trusted_own')])
        self.assertEqual((matter['brief'], matter['authority'], len(matter['history'])), (None, [], 2))
        self.assertEqual({h['reason'] for h in matter['history']}, {'Started from a person or business'})

    def test_every_check_runs_whichever_way_a_matter_was_started(self):
        one = self.start(way='person', roles=[dict(role='trusted', party=dict(name='Mara Quill'))])
        plain = self.change(self.new(), add_role=M.RoleInput(role='trusted', party=M.PartyChoice(name='Mara Quill')))
        self.assertEqual(one['tests'], plain['tests'])

    def test_a_brief_can_be_added_later(self):
        matter = self.start(way='stated', stated=[self.stated()])
        matter = self.change(matter, brief='Find out whether the money reached Mara Quill.')
        self.assertEqual((matter['brief']['version'], len(matter['stated'])), (1, 1))

    def test_a_matter_can_start_with_its_brief(self):
        matter = self.start(way='brief', brief='Ann Byrd says about $20,000 is gone.')
        self.assertEqual((matter['brief']['version'], matter['brief']['text']), (1, 'Ann Byrd says about $20,000 is gone.'))

    def test_stated_lines_are_kept_as_stated_with_their_document(self):
        source = dict(evidence_file_id=str(self.file.id), page=3)
        matter = self.start(way='stated', stated=[self.stated(not_in_production=False, source=source),
                                                  self.stated(text='About  half the savings', amount_minor=12215879)])
        self.assertEqual([(s['line'], s['text'], s['amount_minor']) for s in matter['stated']],
                         [('a', 'Transfers to Mara Quill, Jan to Dec 2025', 2820000), ('b', 'About half the savings', 12215879)])
        self.assertEqual((matter['stated'][0]['source']['file'], matter['stated'][0]['source']['page']), ('power-of-attorney.pdf', 3))
        self.assertEqual(matter['tests'], self.new()['tests'])  # a stated figure switches no check on or off
        matter = self.change(matter, remove_stated=uuid.UUID(matter['stated'][0]['id']))
        matter = self.change(matter, add_stated=[M.StatedInput(**self.stated(text='A third line'))])
        self.assertEqual([s['line'] for s in matter['stated']], ['b', 'c'])
        self.assertEqual(len(matter['history'][0]['after']), 2)  # the removed line stays in the history

    def test_a_stated_line_needs_its_document_and_a_whole_amount(self):
        for bad in (dict(not_in_production=False), dict(amount_minor=28200.5), dict(amount_minor=0), dict(text='  ')):
            with self.assertRaises(W.WaysInError):
                self.start(way='stated', stated=[self.stated(**bad)])
        self.assertEqual(M.list_matters(self.db, case_id=self.case.id)['matters'], [])

    def test_nothing_is_left_behind_when_one_choice_is_refused(self):
        with self.assertRaises(M.MatterError) as caught:
            self.start(way='account', roles=[dict(role='owner', party=dict(name='Ann Byrd'))],
                       accounts=[dict(account_id=str(uuid.uuid4()), kind='owner')])
        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(M.list_matters(self.db, case_id=self.case.id)['matters'], [])

    def test_adding_to_a_matter_needs_the_revision_the_person_saw(self):
        matter = self.start(way='person', roles=[dict(role='trusted', party=dict(name='Mara Quill'))])
        more = dict(way='account', matter_id=matter['id'], roles=[dict(role='owner', party=dict(name='Ann Byrd'))])
        with self.assertRaises(M.MatterError) as caught:
            self.start(expected_revision=0, **more)
        self.assertEqual(caught.exception.status_code, 409)
        self.assertEqual(len(self.start(expected_revision=matter['revision'], **more)['roles']), 2)
        with self.assertRaises(ValidationError):
            W.StartInput(**more)

    def test_only_a_person_starts_a_matter_and_an_empty_start_is_refused(self):
        from services.financial.decisions import Actor
        model = Actor(name='Claude (for Investigator)', email=self.user.email, user_id=self.user.id,
                      origin=dict(kind='model', model='claude-test'))
        with self.assertRaises(M.MatterError) as caught:
            self.start(actor=model, way='person', roles=[dict(role='trusted', party=dict(name='Mara Quill'))])
        self.assertEqual(caught.exception.status_code, 403)
        with self.assertRaises(ValidationError):
            W.StartInput(way='person')


class BriefAfterAWayInTests(BriefBase):
    """A brief added to a matter started from a person or an account sorts Follow the money as it does on a matter
    started with that brief: the same three groups, with the same roles and accounts."""
    TEXT = 'Edith gave her nephew Dale her power of attorney in March. About $120,000 of her savings is gone.'

    def setUp(self):
        super().setUp()
        owner, joint, own, shell = str(self.account.id), *(str(self.add_account(n)) for n in ('8840', '8812', '2290'))
        ids = {R.OWNER: owner, R.JOINT: joint, R.OWN: own, R.SHELL: shell}
        kept = [a for a in R.ACCOUNTS if a['id'] in ids]
        self.inputs = ([dict(a, id=ids[a['id']]) for a in kept],
                       [dict(r, account_id=ids[r['account_id']]) for r in R.ledger() if r['account_id'] in ids],
                       [dict(p, account_id=ids[p['account_id']]) for p in R.PERIODS if p['account_id'] in ids])
        self.candidates[:] = [dict(name='Edith Varga', party_id=None, accounts=[]), dict(name='Dale Prentiss', party_id=None, accounts=[])]
        self.owner = dict(roles=[dict(role='owner', party=dict(name='Edith Varga'))], accounts=[dict(account_id=owner, kind='owner')])
        self.trusted = dict(roles=[dict(role='trusted', party=dict(name='Dale Prentiss'))],
                            accounts=[dict(account_id=joint, kind='joint'), dict(account_id=own, kind='trusted_own'),
                                      dict(account_id=shell, kind='trusted_control')])

    def add_account(self, number):
        added = FinancialAccount(id=uuid.uuid4(), case_id=self.case.id, identity_key=f'test-{number}', institution_name='Example Bank',
                                 identifier_as_printed=number, identifier_normalised=number, currency='USD')
        self.db.add(added)
        self.db.commit()
        return added.id

    def started(self, **body):
        return W.start(self.db, case_id=self.case.id, request=W.StartInput(**body), actor=self.actor)

    def add(self, matter, part):
        """The rest of the people and accounts, added to the matter the way in started."""
        return self.started(way='person', matter_id=matter['id'], expected_revision=matter['revision'], **part)

    def grouped(self, matter):
        """The brief's groups once a person confirms every point of it, with the roles and accounts they rest on."""
        self.matter = matter
        view = self.read(dict(items=[
            dict(kind='owner', name='Edith', quote='Edith gave her nephew Dale'),
            dict(kind='trusted', name='Dale', described_as='nephew', quote='her nephew Dale'),
            dict(kind='date', what='power of attorney began', date_text='in March', role='access_start',
                 quote='her power of attorney in March'),
            dict(kind='figure', what='savings gone', amount='120000.00', currency='USD', quote='About $120,000 of her savings'),
        ]))
        for item in view['reading']['items']:
            if item['kind'] != 'cannot_answer':
                self.decide(view, item['id'], 'confirm')
        state = self.matter
        return (money_reaching.build(state, *self.inputs)['brief'],
                sorted((r['role'], r['party']['name']) for r in state['roles']),
                sorted((a['account_id'], a['kind']) for a in state['accounts']))

    def test_the_brief_sorts_the_money_the_same_whichever_way_the_matter_was_started(self):
        both = dict(roles=self.owner['roles'] + self.trusted['roles'], accounts=self.owner['accounts'] + self.trusted['accounts'])
        groups, roles, accounts = self.grouped(self.started(way='brief', brief=self.TEXT, **both))
        # The comparison is worth something: money on the brief, money beside it, and money before its date.
        self.assertEqual([r['role'] for r in groups['from_brief']], ['trusted'])
        self.assertTrue(groups['from_brief'][0]['counted'].get('USD'))
        self.assertTrue(groups['outside'])
        self.assertIn('before_date', [a['kind'] for a in groups['against']])
        self.assertEqual((len(roles), len(accounts)), (2, 4))  # confirming a role already given adds no second one
        person = self.add(self.started(way='person', **self.trusted), self.owner)
        account = self.add(self.started(way='account', **self.owner), self.trusted)
        for matter in (person, account):
            self.assertIsNone(money_reaching.build(matter, *self.inputs)['brief'])  # no brief yet, so no groups
            self.assertEqual(self.grouped(self.change(matter, brief=self.TEXT)), (groups, roles, accounts))


if __name__ == '__main__':
    unittest.main()
