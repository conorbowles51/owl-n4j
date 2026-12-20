"""Money reaching the trusted circle (fraud plan U3): routes, counting once, tracing, and the brief's three groups."""
import copy
import datetime as dt
import unittest
import uuid

from services.financial import money_reaching as R

OWNER, SAV, JOINT, OWN, SHELL = 'a-owner', 'a-sav', 'a-joint', 'a-own', 'a-shell'
ACCOUNTS = [
    dict(id=OWNER, label='Riverbend 0451', account_type='Personal checking', holders=['Edith Varga']),
    dict(id=SAV, label='Riverbend 0457', account_type='Personal savings', holders=['Edith Varga']),
    dict(id=JOINT, label='Tallowmere 8840', account_type='Joint checking', holders=['Edith Varga', 'Dale Prentiss']),
    dict(id=OWN, label='Tallowmere 8812', account_type='Personal checking', holders=['Dale Prentiss']),
    dict(id=SHELL, label='Tallowmere 2290', account_type='Business checking', holders=['DP Consulting LLC']),
]


def row(account, day, amount, description, direction=None, proof='p0'):
    return dict(key=str(uuid.uuid4()), account_id=account, description=description, amount_minor=abs(amount),
                currency='USD', direction=direction or ('debit' if amount < 0 else 'credit'),
                chronology_date=day, source_document_id='doc-' + account, proof_class=proof, locator={'page': 1},
                account_label=account)


def state(kinds=None, points=None):
    return dict(roles=[dict(id='r-owner', role='owner', party=dict(id=None, name='Edith Varga (synthetic)')),
                       dict(id='r-dale', role='trusted', party=dict(id=None, name='Dale Prentiss (synthetic)'),
                            brief_point_id='bp-dale' if points else None)],
                accounts=[dict(account_id=a, kind=k) for a, k in (kinds or {OWNER: 'owner', SAV: 'owner', JOINT: 'joint',
                                                                            OWN: 'trusted_own', SHELL: 'trusted_control'}).items()],
                authority=[], brief_points=points or [])


def period(account, start, end, opening, closing):
    return dict(account_id=account, start=dt.date.fromisoformat(start), end=dt.date.fromisoformat(end), opening=opening,
                closing=closing, currency='USD', source_document_id='doc-' + account)


def ledger():
    return [
        row(OWNER, '2025-01-24', -30000, 'ONLINE TRANSFER TO D PRENTISS XXXX8812'),
        row(OWN, '2025-01-24', 30000, 'ONLINE TRANSFER FROM E VARGA'),
        row(OWNER, '2025-04-18', -150000, 'ONLINE TRANSFER TO D PRENTISS XXXX8812'),
        row(OWN, '2025-04-18', 150000, 'ONLINE TRANSFER FROM E VARGA'),
        row(OWN, '2025-07-14', 240000, 'MOBILE DEPOSIT'),
        row(OWNER, '2025-07-15', -240000, 'CHECK 2212'),
        row(SAV, '2025-06-02', -600000, 'TRANSFER TO CHECKING XXXX0451'),
        row(OWNER, '2025-06-02', 600000, 'TRANSFER FROM SAVINGS XXXX0457'),
        row(SAV, '2025-07-08', -4000000, 'TRANSFER TO TALLOWMERE FCU XXXX8840'),
        row(JOINT, '2025-07-08', 4000000, 'TRANSFER FROM RIVERBEND SAVINGS BANK'),
        row(JOINT, '2025-07-10', -600000, 'ONLINE TRANSFER TO CHK XXXX8812'),
        row(OWN, '2025-07-10', 600000, 'ONLINE TRANSFER FROM CHK XXXX8840'),
        row(JOINT, '2025-08-22', -980000, 'ACH DEBIT HADLEY MOTORS VEHICLE PURCHASE'),
        row(OWNER, '2025-03-06', -245000, 'ACH DEBIT DP CONSULTING LLC INV'),
        row(SHELL, '2025-03-07', 245000, 'ACH CREDIT VARGA'),
        row(SHELL, '2025-03-09', -240000, 'ONLINE TRANSFER TO D PRENTISS XXXX8812'),
        row(OWN, '2025-03-09', 240000, 'ONLINE TRANSFER FROM DP CONSULTING'),
        row(OWNER, '2025-08-01', -8000, 'ATM WITHDRAWAL HADLEY'),
        row(OWNER, '2025-09-01', -685000, 'ACH DEBIT WILLOWMERE CARE RESIDENCE'),
    ]


PERIODS = [period(SHELL, '2025-01-01', '2025-12-31', 10000, 15000),
           period(SAV, '2025-01-01', '2025-12-31', 14824317, 5624685),
           period(OWNER, '2025-01-01', '2025-12-31', 500000, 120000),
           period(JOINT, '2025-01-01', '2025-12-31', 0, 182000)]

BRIEF = [
    dict(id='bp-dale', kind='trusted', decision='confirmed', as_written=dict(quote='nephew Dale', name='Dale'),
         value=dict(role='trusted', party=dict(id=None, name='Dale Prentiss (synthetic)')), role_id='r-dale'),
    dict(id='bp-date', kind='date', decision='confirmed', as_written=dict(quote='since March', date_text='since March'),
         value=dict(date=None, date_text='since March')),
    dict(id='bp-fig', kind='figure', decision='confirmed',
         as_written=dict(quote='about $120,000', what='her savings', amount_minor=12000000, currency='USD'),
         value=dict(amount_minor=12000000, currency='USD')),
]


def person(view, name='Dale'):
    return next(p for p in view['people'] if name in p['name'])


def route(view, key):
    return next((r for r in person(view)['routes'] if r['key'] == key), None)


class RoutesTests(unittest.TestCase):
    def setUp(self):
        self.rows = ledger()
        self.view = R.build(state(), ACCOUNTS, self.rows, PERIODS)

    def test_direct_and_check_routes(self):
        self.assertEqual(route(self.view, 'direct')['counted'], {'USD': 180000})
        self.assertEqual(route(self.view, 'direct')['count'], 2)
        check = route(self.view, 'check')
        self.assertEqual((check['count'], check['counted']), (1, {'USD': 240000}))
        self.assertEqual(check['pairs'][0]['days'], -1)  # deposited the day before the check cleared

    def test_a_check_never_pairs_with_a_zelle_of_the_same_amount(self):
        # Synthetic case 914265f8: CHECK 2166 (75.00, 20 Aug) was shown as "By check, deposited into their account"
        # against "ZELLE FROM M PRENTISS" (75.00, 18 Aug) into Dale's account.
        rows = [row(OWNER, '2024-08-20', -7500, 'CHECK 2166'), row(OWN, '2024-08-18', 7500, 'ZELLE FROM M PRENTISS')]
        self.assertEqual(R.pair_payments(rows, {OWNER}, {OWN}), [])
        rows.append(row(OWN, '2024-08-19', 7500, 'MOBILE DEPOSIT'))
        self.assertEqual([c['description'] for _, c, _ in R.pair_payments(rows, {OWNER}, {OWN})], ['MOBILE DEPOSIT'])

    def test_a_transfer_to_a_checking_account_is_not_read_as_a_check(self):
        # "TRANSFER TO CHK 4400" names checking account 4400, not check 4400: it pairs with the transfer that arrives.
        rows = [row(OWNER, '2025-03-08', -240000, 'TRANSFER TO CHK 4400'), row(OWN, '2025-03-08', 240000, 'TRANSFER IN')]
        self.assertEqual([c['description'] for _, c, _ in R.pair_payments(rows, {OWNER}, {OWN})], ['TRANSFER IN'])

    def test_a_hop_is_counted_once_where_it_left_the_owner(self):
        control = route(self.view, 'control')  # an invoice from a company under his control stays in the route
        self.assertEqual(control['counted'], {'USD': 245000})
        self.assertEqual(control['through'][0]['names_a_bill'], 1)
        # 2,400.00 went on to him, not the 2,450.00 paid in, so it is listed apart from "the same money passed on".
        self.assertEqual(person(self.view)['next_step']['counted'], {})
        self.assertEqual(person(self.view)['other_from_control']['counted'], {'USD': 240000})
        total = person(self.view)['total']['counted']['USD']
        self.assertEqual(total, 180000 + 240000 + 600000 + 245000)  # the onward 2,400.00 is not added

    def test_a_rounded_onward_transfer_is_traced_under_each_rule(self):
        rows = [r for r in self.rows]
        rows[13] = dict(rows[13], description='ACH DEBIT DP CONSULTING LLC')
        view = R.build(state(), ACCOUNTS, rows, PERIODS)
        control = route(view, 'control')
        through = control['through'][0]
        self.assertEqual((through['same_amount_onward'], through['differs_onward']), (0, 1))
        rules = {r['rule']: r['reached_minor'] for r in through['tracing']['rules']}
        self.assertEqual(set(rules), set(R.DOCTRINE_WORDS))
        # Opening 100.00 of the holder's own money, then 2,450.00 of the owner's, then 2,400.00 out. The lowest balance
        # rule and first in, first out spend the holder's 100.00 first, so 2,300.00 of the owner's money goes on;
        # last in, first out takes the owner's 2,450.00 first, so all 2,400.00 does. The rules differ and none wins.
        self.assertEqual(rules['lowest_intermediate_balance'], 230000)
        self.assertEqual(rules['first_in_first_out'], 230000)
        self.assertEqual(rules['last_in_first_out'], 240000)
        self.assertNotIn('chosen', str(through))

    def test_the_onward_step_stays_with_a_company_named_in_its_own_right(self):
        rows = [dict(r, description='ACH DEBIT DP CONSULTING LLC') if 'INV' in r['description'] else r for r in self.rows]
        matter = state()
        matter['roles'].append(dict(id='r-dp', role='beneficiary', party=dict(id=None, name='DP Consulting LLC')))
        view = R.build(matter, ACCOUNTS, rows, PERIODS)
        company = person(view, 'DP Consulting')
        through = next(r for r in company['routes'] if r['key'] == 'control')['through'][0]
        rules = {r['rule']: r['reached_minor'] for r in through['tracing']['rules']}
        self.assertEqual(rules['last_in_first_out'], 240000)
        self.assertEqual(company['other_from_control']['pairs'][0]['to'], 'Dale Prentiss (synthetic)')
        self.assertIsNone(route(view, 'control'))  # Dale's own routes no longer hold the company's

    def test_consolidated_accounts_are_read_as_one(self):
        # SHELL is also read as a second record, SHELL2, holding its May statement; a person consolidated them.
        rows = [dict(r, description='ACH DEBIT DP CONSULTING LLC') if 'INV' in r['description'] else r for r in self.rows]
        rows = [dict(r, account_id='a-shell2') if r['account_id'] == SHELL and r['chronology_date'] >= '2025-03-09' else r for r in rows]
        periods = [p for p in PERIODS if p['account_id'] != SHELL] + [period(SHELL, '2025-01-01', '2025-03-08', 10000, 255000),
                                                                      period('a-shell2', '2025-03-09', '2025-12-31', 255000, 15000)]
        accounts = ACCOUNTS + [dict(id='a-shell2', label='Tallowmere 2290', account_type=None, holders=['DP Consulting LLC'])]
        split = route(R.build(state(), accounts, rows, periods), 'control')
        self.assertEqual(split['through'][0]['tracing']['rules'][0]['reached_minor'], 0)  # the onward step is on the other record
        view = R.build(*R.consolidate(state(), accounts, rows, periods, {'a-shell2': SHELL, SHELL: SHELL}))
        through = route(view, 'control')['through']
        self.assertEqual(len(through), 1)
        self.assertEqual({r['rule']: r['reached_minor'] for r in through[0]['tracing']['rules']}['last_in_first_out'], 240000)

    def test_a_missing_month_stops_the_trace(self):
        rows = [dict(r, description='ACH DEBIT DP CONSULTING LLC') if 'INV' in r['description'] else r for r in self.rows]
        gap = [p for p in PERIODS if p['account_id'] != SHELL] + [period(SHELL, '2025-01-01', '2025-03-31', 10000, 15000),
                                                                   period(SHELL, '2025-05-01', '2025-12-31', 15000, 15000)]
        through = route(R.build(state(), ACCOUNTS, rows, gap), 'control')['through'][0]
        self.assertIn('2025-04-01 to 2025-04-30', through['tracing']['stopped'])
        self.assertNotIn('rules', through['tracing'])

    def test_a_move_between_the_owners_accounts_is_never_counted(self):
        self.assertEqual(self.view['moves_own']['counted'], {'USD': 600000})
        ids = {x['out']['id'] for p in self.view['people'] for r in p['routes'] for x in r['pairs']}
        self.assertNotIn(self.rows[6]['key'], ids)

    def test_the_joint_account_counts_only_on_exit(self):
        self.assertEqual(self.view['into_joint']['counted'], {'USD': 4000000})
        joint = route(self.view, 'joint')
        self.assertEqual((joint['count'], joint['counted']), (1, {'USD': 600000}))
        ids = {x['out']['id'] for p in self.view['people'] for r in p['routes'] for x in r['pairs']}
        self.assertNotIn(self.rows[8]['key'], ids)

    def test_payroll_under_another_name_and_own_pay(self):
        rows = self.rows + [row(OWNER, '2025-04-11', -174000, 'ACH PAYROLL T BRENNAN'),
                            row(OWN, '2025-04-11', 174000, 'ACH CREDIT PAYROLL INDN T BRENNAN'),
                            row(OWNER, '2025-01-03', -161240, 'ACH PAYROLL D PRENTISS'),
                            row(OWN, '2025-01-03', 161240, 'ACH CREDIT PAYROLL INDN D PRENTISS')]
        view = R.build(state(), ACCOUNTS, rows, PERIODS)
        self.assertEqual(route(view, 'other_name')['counted'], {'USD': 174000})
        self.assertEqual(route(view, 'own_pay')['counted'], {'USD': 161240})

    def test_a_fee_the_line_names_is_kept_apart_from_the_route(self):
        rows = [dict(r, description='TRANSFER TO DP CONSULTING FEE HADDAD') if 'INV' in r['description'] else r
                for r in self.rows]
        view = R.build(state(), ACCOUNTS, rows, PERIODS)
        self.assertIsNone(route(view, 'control'))
        self.assertEqual(route(view, 'own_pay')['counted'], {'USD': 245000})

    def test_an_unmarked_account_enters_no_total(self):
        view = R.build(state({OWNER: 'owner'}), ACCOUNTS, self.rows, PERIODS)
        # Only the two lines that name him, each listed as not seen arriving.
        self.assertEqual(person(view)['total']['count'], 2)
        self.assertEqual(route(view, 'direct')['not_seen_arriving'], 2)
        self.assertEqual({a['account_id'] for a in view['unmarked_accounts']}, {SAV, JOINT, OWN, SHELL})

    def test_p3_lines_are_listed_beside_not_summed(self):
        rows = [dict(r, proof_class='p3') if r['description'] == 'CHECK 2212' else r for r in self.rows]
        check = route(R.build(state(), ACCOUNTS, rows, PERIODS), 'check')
        self.assertEqual(check['counted'], {})
        self.assertEqual(check['p3'], {'count': 1, 'totals': {'USD': 240000}})

    def test_a_correction_moves_the_total_by_exactly_the_correction(self):
        # current_payments reads only the replacement of a corrected row; the total follows it.
        rows = [dict(r, amount_minor=140000) if r['description'].startswith('ONLINE TRANSFER') and abs(r['amount_minor']) == 150000
                else r for r in self.rows]
        before = person(self.view)['total']['counted']['USD']
        after = person(R.build(state(), ACCOUNTS, rows, PERIODS))['total']['counted']['USD']
        self.assertEqual(before - after, 10000)


class BriefGroupsTests(unittest.TestCase):
    def setUp(self):
        self.rows = ledger()
        self.plain = R.build(state(), ACCOUNTS, self.rows, PERIODS)
        self.briefed = R.build(state(points=BRIEF), ACCOUNTS, self.rows, PERIODS)

    def test_no_brief_no_groups(self):
        self.assertIsNone(self.plain['brief'])

    def test_routes_and_totals_identical_with_and_without_a_brief(self):
        strip = lambda v: [{**p, 'brief_point_id': None} for p in v['people']]
        self.assertEqual(strip(self.plain), strip(self.briefed))
        for key in ('moves_own', 'into_joint', 'left', 'unassigned'):
            self.assertEqual(self.plain[key], self.briefed[key])

    def test_each_sum_sits_in_one_group_and_the_groups_hold_every_route(self):
        groups = self.briefed['brief']
        ids = []
        for group in ('from_brief', 'outside', 'against'):
            for item in groups[group]:
                for r in item.get('routes') or []:
                    ids += [x['out']['id'] for x in r['pairs']]
                ids += [x['out']['id'] for x in item.get('pairs') or []]
                ids += [l['id'] for l in item.get('lines') or []]
                for payee in item.get('payees') or []:
                    ids += [l['id'] for l in payee['lines']]
                ids += [l['id'] for l in (item.get('more') or {}).get('lines') or []]
        self.assertEqual(len(ids), len(set(ids)))
        route_ids = {x['out']['id'] for p in self.plain['people'] for r in p['routes'] for x in r['pairs']}
        self.assertLessEqual(route_ids, set(ids))

    def test_money_before_the_brief_date_is_against_the_brief(self):
        against = {a['kind']: a for a in self.briefed['brief']['against']}
        self.assertEqual(against['before_date']['counted'], {'USD': 30000})
        self.assertEqual(against['before_date']['date'], '2025-03-01')
        self.assertIn('the only March in the statements', against['before_date']['words'])

    def test_a_month_and_year_is_read_from_the_first_of_the_month(self):
        points = [dict(p, value=dict(date=None, date_text='starting in September 2025')) if p['kind'] == 'date' else p for p in BRIEF]
        against = {a['kind']: a for a in R.build(state(points=points), ACCOUNTS, self.rows, PERIODS)['brief']['against']}
        self.assertEqual(against['before_date']['date'], '2025-09-01')
        self.assertIn('the first day the words allow', against['before_date']['words'])

    def test_a_date_that_is_not_a_start_is_shown_and_not_tested(self):
        points = [dict(p, as_written=dict(quote='how much the trust was short on 31 December 2025'),
                       value=dict(date='2025-12-31', date_text='31 December 2025')) if p['kind'] == 'date' else p for p in BRIEF]
        groups = R.build(state(points=points), ACCOUNTS, self.rows, PERIODS)['brief']
        kinds = [a['kind'] for a in groups['against']]
        self.assertNotIn('before_date', kinds)
        self.assertIn('does not say when the access began', next(a for a in groups['against'] if a['kind'] == 'date_not_tested')['words'])
        self.assertEqual(groups['from_brief'][0]['counted'], {'USD': 180000 + 240000 + 600000 + 245000})

    def test_own_pay_before_the_start_stays_with_the_brief(self):
        rows = self.rows + [row(OWNER, '2025-01-03', -161240, 'ACH PAYROLL D PRENTISS'),
                            row(OWN, '2025-01-03', 161240, 'ACH CREDIT PAYROLL INDN D PRENTISS')]
        groups = R.build(state(points=BRIEF), ACCOUNTS, rows, PERIODS)['brief']
        before = next(a for a in groups['against'] if a['kind'] == 'before_date')
        self.assertEqual(before['counted'], {'USD': 30000})
        own = next(r for r in groups['from_brief'][0]['routes'] if r['key'] == 'own_pay')
        self.assertEqual(own['counted'], {'USD': 161240})

    def test_cash_is_shown_by_the_place_the_line_prints(self):
        rows = self.rows + [row(OWNER, '2025-01-06', -8000, 'ATM WITHDRAWAL RIVERBEND MAIN ST')]
        outside = {o['kind']: o for o in R.build(state(points=BRIEF), ACCOUNTS, rows, PERIODS)['brief']['outside']}
        self.assertEqual([(p['place'], p['counted']) for p in outside['cash']['places']],
                         [('HADLEY', {'USD': 8000}), ('RIVERBEND MAIN ST', {'USD': 8000})])

    def test_a_year_alone_is_not_tested_and_says_so(self):
        points = [dict(p, value=dict(date=None, date_text='since 2023')) if p['kind'] == 'date' else p for p in BRIEF]
        against = {a['kind']: a for a in R.build(state(points=points), ACCOUNTS, self.rows, PERIODS)['brief']['against']}
        self.assertNotIn('before_date', against)
        self.assertIn('gives no full date', against['date_not_tested']['words'])

    def test_a_wrong_figure_stays_as_written_beside_the_ledger(self):
        figure = next(a for a in self.briefed['brief']['against'] if a['kind'] == 'figure')
        self.assertEqual(figure['as_written']['quote'], 'about $120,000')
        self.assertEqual(figure['value']['amount_minor'], 12000000)
        savings = figure['balances'][0]
        self.assertEqual(savings['account'], 'Riverbend 0457')  # the brief says savings
        self.assertEqual(savings['fell_by_minor'], 14824317 - 5624685)
        self.assertEqual(savings['closing_minor'], 5624685)

    def test_the_coverage_line(self):
        cov = self.briefed['brief']['coverage']
        # Reached Dale: direct 1,800.00 (with 300.00 before March), check 2,400.00, joint 6,000.00, invoice 2,450.00.
        self.assertEqual(cov['named'], {'USD': 180000 + 240000 + 600000 + 245000})
        # Left her money: every debit on her accounts but the move between them; the move into the joint account once.
        left = 30000 + 150000 + 240000 + 4000000 + 245000 + 8000 + 685000
        self.assertEqual(cov['left'], {'USD': left})

    def test_outside_holds_the_joint_move_and_cash(self):
        outside = {o['kind']: o for o in self.briefed['brief']['outside']}
        self.assertEqual(outside['into_joint']['counted'], {'USD': 4000000})
        self.assertEqual(outside['cash']['counted'], {'USD': 8000})
        self.assertEqual(outside['rest']['counted'], {'USD': 685000})

    def test_payments_for_him_sit_outside_once(self):
        care = next(r for r in self.rows if 'WILLOWMERE' in r['description'])
        view = R.build(state(points=BRIEF), ACCOUNTS, self.rows, PERIODS, paid_for_ids={care['key']})
        outside = {o['kind']: o for o in view['brief']['outside']}
        self.assertEqual(outside['paid_for']['counted'], {'USD': 685000})
        self.assertEqual(outside['rest']['counted'], {})

    def test_points_on_an_earlier_brief_are_history(self):
        old = [dict(p, brief_version=1) for p in BRIEF]
        matter = dict(state(points=old), brief_versions=[dict(version=1), dict(version=2)])
        self.assertIsNone(R.build(matter, ACCOUNTS, self.rows, PERIODS)['brief'])
        matter['brief_versions'] = [dict(version=1)]
        self.assertIsNotNone(R.build(matter, ACCOUNTS, self.rows, PERIODS)['brief'])

    def test_a_dropped_point_is_no_brief(self):
        dropped = [dict(p, decision='dropped') for p in BRIEF]
        self.assertIsNone(R.build(state(points=dropped), ACCOUNTS, self.rows, PERIODS)['brief'])


class ReviewHooksTests(unittest.TestCase):
    def test_leads_split_at_the_date_access_began_and_never_read_the_brief(self):
        matter = state()
        matter['authority'] = [dict(kind='dates', date_from='2025-03-14')]
        rows = ledger()
        leads = R.leads_of(R.build(matter, ACCOUNTS, rows, PERIODS), matter)
        direct = [l for l in leads if l['kind'] == 'reaching_direct']
        self.assertEqual([(l['before_authority'], l['amount_minor']) for l in direct], [(True, '30000'), (False, '150000')])
        briefed = dict(matter, brief_points=BRIEF)
        again = R.leads_of(R.build(briefed, ACCOUNTS, rows, PERIODS), briefed)
        self.assertEqual(leads, again)
        self.assertTrue(all(l['to_account_ids'] for l in leads))
        self.assertEqual([l['title'] for l in direct], ['Money reaching Dale Prentiss (synthetic): Direct, before 14 Mar 2025',
                                                       'Money reaching Dale Prentiss (synthetic): Direct, from 14 Mar 2025'])
        self.assertTrue(direct[0]['explanation'].startswith("1 payment left Edith's accounts"))

    def test_coverage_words(self):
        view = R.build(state(points=BRIEF), ACCOUNTS, ledger(), PERIODS)
        cov = R.coverage_of(view)
        self.assertEqual(cov['points_at_minor'], 180000 + 240000 + 600000 + 245000)
        self.assertIn("left Edith's accounts", cov['words'])
        self.assertIsNone(R.coverage_of(R.build(state(), ACCOUNTS, ledger(), PERIODS)))


class DateRoleTests(unittest.TestCase):
    def test_the_role_the_reading_gave_a_date_decides_and_old_points_fall_back_to_words(self):
        short = dict(as_written=dict(quote='how much was short from the trust on 31 December', role='as_of'))
        self.assertFalse(R.is_start(short))
        began = dict(as_written=dict(quote='Tom moved in on 14 March', role='access_start'))
        self.assertTrue(R.is_start(began))
        self.assertTrue(R.is_start(dict(as_written=dict(quote='gave her nephew power of attorney on 14 March'))))


class WhoseMoneyTests(unittest.TestCase):
    def test_people_give_first_names_businesses_keep_theirs_and_pooled_money_has_several_owners(self):
        self.assertEqual(R.whose_money(['Edith Varga (synthetic)']), "Edith's")
        self.assertEqual(R.whose_money(['Harrow Lane Dental Supply LLC (synthetic)']), "Harrow Lane Dental Supply LLC's")
        self.assertEqual(R.whose_money([], [dict(account_id='a', kind='pooled')]), "the owners'")
        self.assertEqual(R.whose_money([], [dict(account_id='a', kind='owner')]), "the owner's")
        # A description typed for the owner on Who's who keeps every word (live case 3 read "her's accounts").
        self.assertEqual(R.whose_money(['her clients']), "her clients'")
        self.assertEqual(R.whose_money(['her late husband']), "her late husband's")


if __name__ == '__main__':
    unittest.main()
