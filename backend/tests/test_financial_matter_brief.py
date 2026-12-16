"""The investigator's brief on a matter (fraud plan U1B): versions, the model's reading as suggestions, Loupe's
matching of names to the production, a person's Confirm, Change and Drop, and the rule that the brief never limits
the checks.

Every name, bank and amount here is invented for the test. No model is called: the reader is a stand-in."""
import uuid
from pathlib import Path
from unittest import mock

from pydantic import ValidationError
from sqlalchemy import select

from postgres.base import Base
from postgres.models.financial_matters import FinancialMatterBriefReading
from services.financial import matter_brief as B
from services.financial import matter_suggestions as S
from services.financial import matters as M
from services.financial.decisions import Actor
from tests.test_financial_matters import A, B as ACCOUNT_B, MatterBase, account, row
import unittest

BRIEF = ("Ruth Lowe's nephew Tom has had her power of attorney since March. The family says her savings are mostly "
         "gone, about $120,000. Find out whether he took it.")


def answer(*items):
    return dict(items=list(items))


GOOD = answer(
    dict(kind='owner', name='Ruth Lowe', described_as='aunt', quote="Ruth Lowe's nephew Tom"),
    dict(kind='trusted', name='Tom', described_as='nephew', quote="Ruth Lowe's nephew Tom"),
    dict(kind='date', what='power of attorney began', date_text='since March',
         quote='has had her power of attorney since March'),
    dict(kind='figure', what='savings gone', amount='120000.00', currency='USD', quote='about $120,000'),
    dict(kind='cannot_answer', topic='permission', why='The power of attorney', quote='Find out whether he took it.'),
)


class CleaningTests(unittest.TestCase):
    def test_a_date_keeps_the_role_the_reading_gave_it_and_an_unknown_role_is_dropped(self):
        text = 'She gave Tom power of attorney on 14 March 2025. The trust was short $40,000 on 31 December 2025.'
        items, left = B.clean_items(text, answer(
            dict(kind='date', what='power of attorney given', date_text='14 March 2025', role='access_start',
                 quote='She gave Tom power of attorney on 14 March 2025'),
            dict(kind='date', what='trust short', date_text='31 December 2025', role='As_Of',
                 quote='The trust was short $40,000 on 31 December 2025'),
            dict(kind='date', what='trust short', date_text='31 December 2025', role='deadline',
                 quote='The trust was short $40,000 on 31 December 2025')))
        self.assertEqual([i.get('role') for i in items if i['kind'] == 'date'][:2], ['access_start', 'as_of'])
        self.assertTrue(all(i.get('role') in (None, *B.DATE_ROLES) for i in items))
        self.assertEqual(B._as_written(items[0])['role'], 'access_start')

    def test_an_accurate_reading_is_kept_as_the_brief_says_it(self):
        items, left = B.clean_items(BRIEF, GOOD)
        self.assertEqual(left, [])
        self.assertEqual([i['kind'] for i in items], ['owner', 'trusted', 'date', 'figure', 'cannot_answer', 'cannot_answer'])
        added = items[-1]
        self.assertEqual((added['topic'], added['added_by'], added['question'], added['quote']),
                         ('consent', 'loupe', 'Did Ruth Lowe agree to how the money was used?', "Ruth Lowe's nephew Tom"))
        figure = items[3]
        self.assertEqual((figure['amount_minor'], figure['currency']), (12000000, 'USD'))
        date = items[2]
        self.assertEqual((date['date_text'], date['exact_date']), ('since March', None))
        self.assertEqual(items[1]['name'], 'Tom')
        # 'aunt' is not in the brief, so it is not kept as how the brief describes her
        self.assertIsNone(items[0]['described_as'])
        self.assertEqual(items[1]['described_as'], 'nephew')

    def test_what_the_brief_does_not_say_is_left_out_and_counted(self):
        items, left = B.clean_items(BRIEF, answer(
            dict(kind='trusted', name='Tom Hale', quote="Ruth Lowe's nephew Tom"),        # a surname the brief lacks
            dict(kind='figure', amount='92003.32', quote='about $120,000'),               # a corrected amount
            dict(kind='figure', amount='120000', quote='about $150,000'),                 # words not in the brief
            dict(kind='date', date_text='14 March 2025', quote='since March'),            # a completed date
            dict(kind='person', name='Tom', quote='Tom'),                                 # an unknown kind
            'loose text',
        ))
        self.assertEqual(items, [])
        self.assertEqual([l['why'] for l in left], [
            'The name is not written so in the brief.', 'The amount is not one the brief states.',
            'Its words are not in the brief.', 'The date is not written so in the brief.',
            'Not a kind of point Loupe reads from a brief.', 'Not an item.'])

    def test_statements_cannot_answer_only_consent_permission_capacity_or_intent(self):
        items, left = B.clean_items(BRIEF, answer(
            dict(kind='owner', name='Ruth Lowe', quote="Ruth Lowe's"),
            dict(kind='trusted', name='Tom', quote='nephew Tom'),
            dict(kind='cannot_answer', topic='permission', quote='power of attorney'),
            dict(kind='cannot_answer', topic='consent', why='Ruth Lowe herself', quote='whether he took it'),
            dict(kind='cannot_answer', question='How much reached him?', quote='whether he took it'),
            dict(kind='cannot_answer', topic='permission', quote='whether he took it')))
        questions = [(i['question'], i['why']) for i in items if i['kind'] == 'cannot_answer']
        self.assertEqual(questions, [('Was each use of the money by Tom allowed?', B.TOPICS['permission'][1]),
                                     ('Did Ruth Lowe agree to how the money was used?', 'Ruth Lowe herself')])
        self.assertEqual([l['why'] for l in left], ['Statements can show this: the money checks answer it.',
                                                    'The same question as point i3.'])

    def test_a_described_person_reads_with_the(self):
        text = 'A paralegal moved money out of the clients\' account.'
        items, _ = B.clean_items(text, answer(dict(kind='trusted', name='paralegal', quote='A paralegal'),
                                              dict(kind='owner', name='clients', quote="the clients'")))
        self.assertEqual(sorted(i['question'] for i in items if i['kind'] == 'cannot_answer'),
                         ['Did the clients agree to how the money was used?', 'Was each use of the money by the paralegal allowed?'])

    def test_a_description_that_says_whose_keeps_its_own_words(self):
        items, _ = B.clean_items('She took her clients\' money.', answer(dict(kind='owner', name='her clients', quote="her clients'")))
        self.assertIn('Did her clients agree to how the money was used?', [i.get('question') for i in items])

    def test_an_answer_without_a_list_says_so(self):
        self.assertEqual(B.clean_items(BRIEF, {'answer': 'none'})[1][0]['why'], 'The answer held no list of items.')

    def test_the_same_person_twice_is_kept_once_and_counted(self):
        items, left = B.clean_items(BRIEF, answer(dict(kind='trusted', name='Tom', quote='nephew Tom'),
                                                  dict(kind='trusted', name='tom', quote='Tom')))
        self.assertEqual([i['kind'] for i in items], ['trusted', 'cannot_answer'])  # Loupe adds the permission question
        self.assertEqual(left[0]['why'], 'The same person as point i1.')

    def test_stated_amounts_and_exact_dates(self):
        self.assertEqual(B.stated_amounts('about $120,000 and $55k, then 1.5 million'), {12000000, 5500000, 150000000})
        self.assertEqual(B.stated_amounts('$1,820.50'), {182050})
        self.assertEqual(B.exact_date('since 14 March 2025'), '2025-03-14')
        self.assertEqual(B.exact_date('on March 14, 2025'), '2025-03-14')
        self.assertEqual(B.exact_date('3/14/2025'), '2025-03-14')
        self.assertIsNone(B.exact_date('since March'))
        self.assertIsNone(B.exact_date('in 2025'))
        self.assertIsNone(B.exact_date('31 February 2025'))

    def test_a_month_with_its_year_fixes_the_first_of_that_month(self):
        self.assertEqual(B.date_value('starting in September 2025'),
                         dict(date='2025-09-01', precision='month', date_text='starting in September 2025'))
        self.assertEqual(B.date_value('Sept. 2025')['date'], '2025-09-01')
        self.assertEqual(B.date_value('since 14 March 2025')['precision'], 'day')
        for words in ('since March', 'in 2025', 'last spring'):
            self.assertEqual((B.date_value(words)['date'], B.date_value(words)['precision']), (None, None))


class MatchingTests(unittest.TestCase):
    def test_a_first_name_finds_every_holder_with_that_name_and_the_lines_that_print_them(self):
        candidates = [dict(name='Tom Hale', party_id=None, accounts=['Example Bank 4321']),
                      dict(name='Tom Byrd', party_id='p1', accounts=[]),
                      dict(name='Ruth Lowe', party_id=None, accounts=['Example Bank 1111'])]
        rows = [row(A, 'ONLINE TRANSFER TO T HALE XXXX4321', 50000), row(A, 'ONLINE TRANSFER TO T HALE XXXX4321', 70000),
                row(A, 'CHECK 1043 TOM BYRD', 9000), row(A, 'GROCER', 100)]
        found = B.match_name('Tom', candidates, rows)
        self.assertEqual([(f['name'], f['line_count']) for f in found], [('Tom Byrd', 1), ('Tom Hale', 2)])
        self.assertEqual(found[1]['totals'], {'USD': 120000})
        self.assertEqual(found[1]['accounts'], ['Example Bank 4321'])
        self.assertEqual(B.match_name('Ann', candidates, rows), [])


class BriefBase(MatterBase):
    def setUp(self):
        super().setUp()
        Base.metadata.create_all(self.engine, tables=[FinancialMatterBriefReading.__table__])
        self.matter = self.new()
        self.candidates = [dict(name='Tom Hale', party_id=None, accounts=['Example Bank 4321']),
                           dict(name='Ruth Lowe', party_id=None, accounts=['Example Bank 1111'])]
        self.rows = [row(A, 'ONLINE TRANSFER TO T HALE XXXX4321', 50000)]
        patcher = mock.patch.object(B, '_candidates', lambda session, case_id: (self.candidates, False, self.rows))
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_brief(self, text=BRIEF):
        self.matter = self.change(self.matter, brief=text)
        return self.matter

    def read(self, raw=GOOD, actor=None):
        return B.read_brief(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']), actor=actor or self.actor,
                            reader=lambda text: (raw, dict(provider='test', model='stand-in', usage={'prompt_tokens': 1})))

    def decide(self, view, item_id, decision, **kw):
        self.matter = B.decide(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']), actor=self.actor,
                               request=B.ItemDecision(reading_id=uuid.UUID(view['reading']['id']), item_id=item_id,
                                                      decision=decision, expected_revision=self.matter['revision'], **kw))
        return self.matter


class BriefTests(BriefBase):
    def test_every_version_is_kept_with_who_wrote_it(self):
        self.write_brief()
        self.write_brief(BRIEF + ' He lives in Oakham.')
        versions = self.matter['brief_versions']
        self.assertEqual([v['version'] for v in versions], [1, 2])
        self.assertEqual(versions[0]['text'], BRIEF)
        self.assertEqual({v['set_by'] for v in versions}, {'Investigator'})
        self.assertEqual(self.matter['brief']['version'], 2)
        with self.assertRaises(M.MatterError):
            self.change(self.matter, brief=BRIEF + ' He lives in Oakham.')

    def test_a_reading_applies_nothing_without_a_person(self):
        self.write_brief()
        before = self.matter
        view = self.read()
        after = M.list_matters(self.db, case_id=self.case.id)['matters'][0]
        self.assertEqual((after['revision'], after['roles'], after['brief_points']), (before['revision'], [], []))
        self.assertEqual(len(view['reading']['items']), 6)
        self.assertTrue(all(i['decision'] is None for i in view['reading']['items']))
        self.assertEqual((view['reading']['model'], view['reading']['requested_by']), ('stand-in', 'Investigator'))
        self.assertIn('not confirmed', view['limitation'])
        tom = next(i for i in view['reading']['items'] if i['kind'] == 'trusted')
        self.assertEqual([(m['name'], m['line_count']) for m in tom['matches']], [('Tom Hale', 1)])

    def test_a_wrong_figure_stays_as_the_brief_said_it(self):
        self.write_brief()
        view = self.read()
        figure = next(i for i in view['reading']['items'] if i['kind'] == 'figure')
        self.assertEqual(figure['amount_minor'], 12000000)
        matter = self.decide(view, figure['id'], 'confirm')
        point = matter['brief_points'][0]
        self.assertEqual((point['decision'], point['value']['amount_minor'], point['as_written']['quote']),
                         ('confirmed', 12000000, 'about $120,000'))

    def test_confirming_a_person_records_a_role_as_the_persons_decision(self):
        self.write_brief()
        view = self.read()
        tom = next(i for i in view['reading']['items'] if i['kind'] == 'trusted')
        matter = self.decide(view, tom['id'], 'confirm')
        role = matter['roles'][0]
        self.assertEqual((role['role'], role['party']['name'], role['basis'], role['set_by'], role['label']),
                         ('trusted', 'Tom Hale', 'brief', 'Investigator', 'nephew'))
        self.assertEqual(matter['brief_points'][0]['role_id'], role['id'])
        self.assertEqual([h['part'] for h in matter['history']][-2:], ['roles', 'brief_points'])
        with self.assertRaises(B.BriefError) as caught:
            self.decide(view, tom['id'], 'drop')
        self.assertEqual(caught.exception.status_code, 409)

    def test_several_matching_names_need_a_choice(self):
        self.candidates.append(dict(name='Tom Byrd', party_id=None, accounts=[]))
        self.write_brief()
        view = self.read()
        tom = next(i for i in view['reading']['items'] if i['kind'] == 'trusted')
        with self.assertRaises(B.BriefError):
            self.decide(view, tom['id'], 'confirm')
        matter = self.decide(view, tom['id'], 'change', name='Tom Byrd', reason='Tom Byrd is the nephew')
        self.assertEqual(matter['roles'][0]['party']['name'], 'Tom Byrd')
        self.assertEqual(matter['brief_points'][0]['as_written']['name'], 'Tom')
        self.assertEqual(matter['history'][-1]['reason'], 'Tom Byrd is the nephew')

    def test_change_keeps_the_brief_words_and_drop_is_recorded(self):
        self.write_brief()
        view = self.read()
        date = next(i for i in view['reading']['items'] if i['kind'] == 'date')
        question = next(i for i in view['reading']['items'] if i['kind'] == 'cannot_answer')
        matter = self.decide(view, date['id'], 'change', text='March 2025')
        matter = self.decide(view, question['id'], 'drop')
        changed, dropped = matter['brief_points']
        self.assertEqual((changed['decision'], changed['value']['date_text'], changed['as_written']['date_text']),
                         ('changed', 'March 2025', 'since March'))
        self.assertEqual((dropped['decision'], dropped['value']), ('dropped', None))
        self.assertEqual(matter['authority'], [])  # a date from a brief is never an authority item

    def test_a_confirmed_month_keeps_its_date(self):
        self.write_brief(BRIEF.replace('since March', 'since March 2025'))
        raw = answer(*[dict(i, date_text='since March 2025', quote='since March 2025') if i.get('kind') == 'date' else i
               for i in GOOD['items']])
        view = self.read(raw)
        date = next(i for i in view['reading']['items'] if i['kind'] == 'date')
        matter = self.decide(view, date['id'], 'confirm')
        value = matter['brief_points'][0]['value']
        self.assertEqual((value['date'], value['precision'], value['date_text']), ('2025-03-01', 'month', 'since March 2025'))

    def test_an_old_stored_month_reads_the_same_way(self):
        point = dict(id='p1', kind='date', value=dict(date=None, date_text='September 2025'), brief_version=1)
        state = dict(brief=dict(version=1), brief_points=[point], roles=[])
        M._mark_brief_roles(state)
        self.assertEqual(state['brief_points'][0]['value']['date'], '2025-09-01')
        self.assertIsNone(point['value']['date'])  # the stored point is not changed

    def test_a_role_from_an_earlier_brief_says_so_and_stays_until_removed(self):
        self.write_brief()
        view = self.read()
        tom = next(i for i in view['reading']['items'] if i['kind'] == 'trusted')
        matter = self.decide(view, tom['id'], 'confirm')
        self.assertEqual((matter['roles'][0]['brief_version'], matter['roles'][0]['from_earlier_brief']), (1, False))
        matter = self.write_brief(BRIEF + ' He lives in Oakham.')
        role = matter['roles'][0]
        self.assertEqual((role['party']['name'], role['brief_version'], role['from_earlier_brief']), ('Tom Hale', 1, True))
        matter = self.change(matter, remove_role=role['id'])
        self.assertEqual(matter['roles'], [])

    def test_a_reading_needs_a_brief_and_a_person(self):
        with self.assertRaises(B.BriefError):
            self.read()
        self.write_brief()
        model = Actor(name='Claude (for Investigator)', email=self.user.email, user_id=self.user.id,
                      origin=dict(kind='model', model='Claude', for_name='Investigator', citation={}))
        with self.assertRaises(M.MatterError) as caught:
            self.read(actor=model)
        self.assertEqual(caught.exception.status_code, 403)

    def test_a_failed_reading_is_kept_with_why(self):
        self.write_brief()

        def broken(text):
            raise TimeoutError('no answer in 180 s')
        view = B.read_brief(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']), actor=self.actor,
                            reader=broken)
        self.assertEqual(view['reading']['status'], 'failed')
        self.assertIn('no answer in 180 s', view['reading']['error'])

    def test_the_reading_cost_is_the_cases_and_the_persons(self):
        from services.ai_costs_service import get_current_ai_cost_context
        self.write_brief()
        seen = []

        def reader(text):
            seen.append(get_current_ai_cost_context())
            return GOOD, dict(provider='test', model='stand-in', usage={'prompt_tokens': 1})
        B.read_brief(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']), actor=self.actor, reader=reader)
        [context] = seen
        self.assertEqual((context.case_id, context.user_id, context.meter_calls), (self.case.id, self.user.id, True))

    def test_a_new_version_marks_the_old_reading(self):
        self.write_brief()
        self.read()
        self.write_brief(BRIEF + ' Since June her post goes to him.')
        view = B.brief_view(self.db, case_id=self.case.id, matter_id=uuid.UUID(self.matter['id']))
        self.assertFalse(view['reading']['current'])
        self.assertEqual(view['reading']['brief_text'], BRIEF)


class BriefNeverLimitsTheWorkTests(BriefBase):
    def suggestions(self):
        accounts = [account(str(self.account.id), 'Ruth Lowe'), account(ACCOUNT_B, 'Tom Hale', number='9999 8888 4321')]
        rows = [row(str(self.account.id), 'ONLINE TRANSFER TO T HALE XXXX4321', 50000),
                row(str(self.account.id), 'ATM WITHDRAWAL', 40000)]
        S.build(self.db, case_id=self.case.id, force=True, gatherer=lambda session, case_id: (accounts, [], rows, None))
        self.db.commit()
        view = S.suggestions_view(self.db, case_id=self.case.id, rebuild=False)
        return [(s['rule_id'], s['summary'], s['evidence'].get('totals'), s['evidence'].get('line_count'))
                for s in view['suggestions']]

    def test_checks_and_suggestions_are_identical_with_and_without_a_brief(self):
        checks_before = M.list_matters(self.db, case_id=self.case.id)['matters'][0]['tests']
        suggestions_before = self.suggestions()
        self.write_brief()
        view = self.read()
        figure = next(i for i in view['reading']['items'] if i['kind'] == 'figure')
        self.decide(view, figure['id'], 'confirm')
        checks_after = M.list_matters(self.db, case_id=self.case.id)['matters'][0]['tests']
        self.assertEqual(checks_after, checks_before)
        self.assertEqual(self.suggestions(), suggestions_before)
        self.assertTrue(suggestions_before)

    def test_case_checks_ignores_the_brief_and_its_points(self):
        state = dict(roles=[], accounts=[], authority=[], connections=[], brief=None, brief_points=[])
        with_brief = dict(state, brief=dict(text=BRIEF, version=1),
                          brief_points=[dict(kind='figure', decision='confirmed', value=dict(amount_minor=1))])
        self.assertEqual(M.case_checks(with_brief), M.case_checks(state))

    def test_no_check_reads_the_brief(self):
        root = Path(M.__file__).resolve().parents[1]
        readers = sorted(p.name for p in root.glob('*.py')
                         if p.name not in ('matters.py', 'matter_brief.py', '__init__.py')
                         and ("'brief_points'" in p.read_text(errors='replace') or "['brief']" in p.read_text(errors='replace')))
        self.assertEqual(readers, [])


class WordsTests(unittest.TestCase):
    def test_no_em_dash_and_no_known_answer_name(self):
        source = Path(B.__file__).read_text()
        self.assertNotIn('—', source)
        for word in ('PRENTISS', 'VARGA', 'ABELARD', 'MARSH', 'EDITH', 'DALE'):
            self.assertNotIn(word, source.upper(), word)

    def test_an_item_decision_takes_whole_minor_units(self):
        with self.assertRaises(ValidationError):
            B.ItemDecision(reading_id=uuid.uuid4(), item_id='i1', decision='change', expected_revision=0, amount_minor=1.5)


if __name__ == '__main__':
    unittest.main()
