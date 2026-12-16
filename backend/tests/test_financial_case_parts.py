"""The case, part by part (fraud plan U11): which part each item supports, one item once, what to look for, the export.

Every name, bank and document here is invented for the test."""
import io
import json
import re
import unittest
import uuid
from pathlib import Path

from services.financial import case_parts as C
from services.financial import case_parts_export as X
from services.financial import leads as L
from services.financial import lead_checks, matter_suggestions, money_reaching, paid_for
from services.financial import evidence_parts as E
from services.financial import matters as M

FINANCIAL = Path(C.__file__).parent
BANNED = ('embezzl', 'legal element', 'fiduciary', 'misappropriat', 'theft', 'steal', 'stole', 'guilt', 'crime', 'proved ',
          'proven', 'entrust', '—')


def line(ident, day='2025-04-02', minor=300_00, direction='debit', description='TRANSFER', proof='p1'):
    return dict(id=ident, date=day, description=description, amount_minor=minor, currency='USD', direction=direction,
                proof_class=proof, account_label='Bank 0451', source_document_id='s1', page=2, decision=None)


def lead(kind, lines, check='reaching', arrivals=(), group='outside', **more):
    return dict(id='lead-' + kind, kind=kind, check=check, check_label=f'Check {check}', title=f'Title {kind}',
                explanation='Why it is listed.', limitation='It does not say more.', status='open', group=group,
                group_why='Because', counts={}, proposals=[], lines=lines, transaction_ids=[l['id'] for l in lines],
                arrival_ids=list(arrivals), **more)


def role(kind, name, **more):
    return dict(id=str(uuid.uuid4()), role=kind, party=dict(name=name), label=None, set_by='Investigator',
                set_at='2026-12-14T10:00:00+00:00', source=None, basis='investigator_knowledge', **more)


def matter(**kw):
    out = dict(id=str(uuid.uuid4()), title='Matter 1', roles=[], accounts=[], authority=[], brief_points=[], owed=None)
    out.update(kw)
    return out


NO_KINDS = [dict(kind='document', items=0), dict(kind='interview', items=0)]


class PartTableTests(unittest.TestCase):
    def test_every_lead_kind_the_checks_can_make_has_its_part(self):
        made = set()
        for path in FINANCIAL.glob('*.py'):
            made |= set(re.findall(r"""_lead\(\s*(?:kind=)?['"]([a-z_]+)['"]""", path.read_text()))
        self.assertGreaterEqual(len(made), 15)          # the scrape still reads the checks
        made |= {f'reaching_{r}' for r in money_reaching.ROUTES} | set(paid_for.CHECKS)
        made |= {'cash_after_start', 'cash_after_event', 'cash_after_end'}
        self.assertEqual(sorted(made - set(C.KIND_PARTS)), [])
        self.assertTrue(all(p and set(p) <= {1, 2, 3, 4} for p in C.KIND_PARTS.values()))

    def test_every_registered_check_has_a_part_so_a_new_kind_is_never_unplaced(self):
        registered = {c['key'] for c in lead_checks.registered_lead_checks()}
        self.assertEqual(sorted(registered - set(C.CHECK_PARTS)), [])
        self.assertEqual(C.parts_of_lead(dict(kind='a_new_kind', check='gifts')), (4,))

    def test_every_suggestion_reading_and_matter_fact_has_its_part(self):
        self.assertEqual(sorted(set(E.READING_RULES) - set(C.RULE_PARTS)), [])
        rules = set(re.findall(r"rule='([a-z_]+)'", Path(matter_suggestions.__file__).read_text()))
        self.assertEqual(sorted(rules - set(C.RULE_PARTS)), [])
        self.assertEqual(set(C.ACCOUNT_PARTS), {'owner', 'pooled', 'joint', 'trusted_own', 'trusted_control'})

    def test_a_lead_in_no_table_is_listed_as_unplaced_never_dropped(self):
        items, unplaced = C.money_items([lead('unknown', [line('a')], check='unknown')])
        self.assertEqual((items, [l['id'] for l in unplaced]), ([], ['lead-unknown']))


class MoneyItemTests(unittest.TestCase):
    def test_an_item_in_two_parts_is_one_item_with_one_id_and_is_counted_once(self):
        items, _ = C.money_items([lead('reaching_direct', [line('a')], before_authority=True)])
        self.assertEqual([i['parts'] for i in items], [[3, 4]])
        parts = C.board(items, {}, [])
        self.assertEqual(parts[2]['item_ids'], parts[3]['item_ids'])
        self.assertEqual(parts[2]['status']['total'], 1)

    def test_two_checks_that_found_the_same_payments_make_one_item_that_names_both(self):
        both = [lead('round_amounts', [line('a'), line('b')], check='round_amounts'),
                lead('larger_after_date', [line('b'), line('a')], check='before_after', group='from')]
        items, _ = C.money_items(both)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['parts'], [3, 4])
        self.assertEqual([f['check'] for f in items[0]['found_by']], ['round_amounts', 'before_after'])
        self.assertEqual(items[0]['group'], 'from')
        self.assertIn('600.00', items[0]['words'])

    def test_the_line_where_money_arrived_is_listed_and_never_added(self):
        rows = [line('out'), line('in', direction='credit')]
        items, _ = C.money_items([lead('reaching_direct', rows, arrivals=['in'])])
        self.assertIn('1 payment, 300.00', items[0]['words'])
        self.assertEqual(len(items[0]['lines']), 2)


class StatedTests(unittest.TestCase):
    def part(self, verdict, tone, minor, lines=()):
        return dict(verdict=verdict, label=f'Label {verdict}', tone=tone, reason='A reason.', amount_minor=minor, currency='USD',
                    count=len(lines), lines=list(lines), source=None)

    def test_a_stated_line_is_one_item_of_part_three_as_stated_with_its_payments(self):
        view = dict(lines=[dict(stated_id='s1', text='Transfers in April', amount_minor=400_00, currency='USD',
                                parts=[self.part('supported', 'ask', 300_00, [line('a')]), self.part('not_found', 'grey', 100_00)]),
                           dict(stated_id='s2', text='Cash', amount_minor=900_00, currency='USD', parts=[self.part('not_found', 'grey', 900_00)])])
        items = C.stated_items(view)
        self.assertEqual([(i['parts'], i['colour'], i['payment_ids']) for i in items], [([3], 'ask', ['a']), ([3], 'not_counted', [])])
        self.assertIn('Transfers in April', items[0]['title'])
        self.assertIn('Label not_found: ', items[0]['words'])
        self.assertTrue(all(i['opens_total'] for i in items))
        rows, _ = X.export_rows(built(items), {})
        self.assertTrue(all(r['source'] for r in rows[2]['rows']))

    def test_one_label_shows_one_sum_and_the_line_goes_with_the_lead_that_holds_its_payments(self):
        view = dict(lines=[dict(stated_id='s1', text='Payroll to another name', amount_minor=500_00, currency='USD',
                                parts=[self.part('supported', 'ask', 300_00, [line('a')]), self.part('supported', 'ask', 200_00, [line('b')])])])
        found, _ = C.money_items([lead('reaching_direct', [line('a'), line('b'), line('c')], group='from')])
        place = C.brief_grouper(BriefTests.BRIEF)
        item = C.stated_items(view, place, found)[0]
        self.assertEqual(item['words'].count('Label supported'), 1)
        self.assertIn('500.00', item['words'])
        self.assertEqual((item['group'], C.stated_items(view, place)[0]['group']), ('from', 'outside'))


class LookForTests(unittest.TestCase):
    def empty(self, **kw):
        m = matter(**kw)
        cards = C.look_for(m, [], {}, NO_KINDS)
        return cards, C.board([], {}, cards)

    def test_a_part_with_nothing_shows_what_to_look_for(self):
        cards, parts = self.empty()
        for p in parts:
            with self.subTest(part=p['part']):
                self.assertEqual(p['status']['key'], 'nothing')
                self.assertTrue(p['look_for'], p['heading'])
                self.assertTrue(p['status']['words'].lower().startswith('nothing yet: look for'))
                self.assertTrue(all(c['record'] for c in p['look_for']))

    def test_each_search_is_a_short_phrase_since_the_case_search_matches_words_in_a_row(self):
        cards, _ = self.empty(roles=[role('trusted', 'Tom Hale'), role('owner', 'Ruth Lowe')])
        phrases = [s for c in cards for s in c['searches']]
        self.assertTrue(phrases)
        self.assertEqual([p for p in phrases if len(p.split()) > 5 or '|' in p or not p], [])

    def test_the_cash_card_carries_its_payments_and_dates(self):
        rows = [line('c1', '2025-06-06', description='ATM WITHDRAWAL'), line('c2', '2025-12-27', description='ATM WITHDRAWAL')]
        items, _ = C.money_items([lead('cash_after_start', rows, check='cash')])
        card = next(c for c in C.look_for(matter(), items, {}, NO_KINDS) if c['key'] == 'cash')
        self.assertEqual((sorted(card['payment_ids']), card['date_from'], card['date_to']), (['c1', 'c2'], '2025-06-06', '2025-12-27'))

    def test_a_question_the_brief_also_asks_is_one_card(self):
        questions = [dict(id='q1', topic='agreement', question='Did Ruth agree?', quote='did she agree')]
        cards = C.look_for(matter(roles=[role('owner', 'Ruth Lowe')]), [], {}, NO_KINDS, questions=questions)
        same = [c for c in cards if c['key'] == 'agreement']
        self.assertEqual([(c['from_brief'], c['quote']) for c in same], [(True, 'did she agree')])


class BriefTests(unittest.TestCase):
    BRIEF = dict(active=True, people=['Tom Hale'], dates=[dict(date='2025-03-14')], figures=[dict(amount_minor=92_000_00)])

    def test_a_passage_is_from_outside_or_against_the_brief(self):
        place = C.brief_grouper(self.BRIEF)
        self.assertEqual(place('Tom Hale signed on 2 April 2025', (1,))[0], 'from')
        self.assertEqual(place('A loss of 92,000 is claimed')[0], 'from')
        self.assertEqual(place('Dated 14 March 2025')[0], 'from')
        self.assertEqual(place('Nothing of note')[0], 'outside')
        self.assertEqual(place('Paid Tom Hale on 24 January 2025', (3,))[0], 'against')
        self.assertEqual(place('Met Tom Hale on 24 January 2025', (1,))[0], 'from')

    def test_no_brief_means_no_marks(self):
        self.assertIsNone(C.brief_grouper(dict(active=False)))
        self.assertIsNone(C.brief_grouper(None))


class WordTests(unittest.TestCase):
    def test_no_string_of_the_step_defines_anything_or_names_a_legal_element(self):
        for module in (C, X):
            with self.subTest(module=module.__name__):
                words = Path(module.__file__).read_text().lower()
                self.assertEqual([b for b in BANNED if b in words], [])

    def test_a_status_never_says_proved(self):
        items, _ = C.money_items([lead('reaching_direct', [line('a')])])
        for p in C.board(items, {}, []) :
            self.assertNotIn('prove', json.dumps(p['status']).lower())


def built(items, cards=(), brief=True):
    m = matter(roles=[role('owner', 'Ruth Lowe')])
    return dict(matter=m, review=dict(brief=dict(active=brief)), items=items, parts=C.board(items, {}, list(cards)),
                notes=[], unplaced=[], evidence=dict(not_filed=dict(count=0)))


class ExportTests(unittest.TestCase):
    def setUp(self):
        shared = [line('a', description='=HYPERLINK("http://x")'), line('b', proof='p3')]
        leads = [lead('reaching_direct', shared, before_authority=True), lead('round_amounts', shared[:1], check='round_amounts')]
        self.items, _ = C.money_items(leads)
        self.cards = C.look_for(matter(), self.items, {}, NO_KINDS)
        self.parts, self.lines = X.export_rows(built(self.items, self.cards), {'s1': 'statement-april.pdf'})

    def test_every_item_names_its_source_and_each_line_is_listed_once(self):
        self.assertEqual([p['heading'] for p in self.parts], list(E.PARTS.values()))
        self.assertTrue(all(r['source'] for p in self.parts for r in p['rows']))
        self.assertEqual(len(self.lines), 2)
        self.assertEqual({(l['file'], l['page']) for l in self.lines}, {('statement-april.pdf', 2)})
        self.assertEqual([l['counted'] for l in self.lines], ['Yes', 'No: the statement figures do not prove it'])
        self.assertTrue(all(r['group'] for p in self.parts for r in p['rows']))
        plain, _ = X.export_rows(built(self.items, brief=False), {})
        self.assertFalse(any(r['group'] for p in plain for r in p['rows']))

    def test_the_workbook_holds_the_same_rows_and_printed_words_stay_words(self):
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(X.case_workbook('The case', self.parts, self.lines, [], grouped=True, made='now')))
        self.assertEqual(len(book.sheetnames), 6)
        first = [c.value for row in book['The case'].iter_rows() for c in row]
        self.assertIn(C.FIXED_SENTENCE, first)
        cell = next(c for row in book['Statement lines'].iter_rows() for c in row if str(c.value).startswith('=HYPER'))
        self.assertEqual(cell.data_type, 's')
        taken = book[E.PARTS[3][:31]]
        self.assertEqual(taken.max_row - 1, len(self.parts[2]['rows']) + len(self.parts[2]['look_for']))

    def test_the_pdf_page_holds_the_fixed_sentence_the_cards_and_escaped_words(self):
        html = X.case_html('The <case>', self.parts, self.lines, ['A note'], grouped=True, made='now')
        self.assertIn(C.FIXED_SENTENCE, html)
        self.assertIn('Look for: ', html)
        self.assertNotIn('<case>', html)
        for word in BANNED:
            self.assertNotIn(word, html.lower())


if __name__ == '__main__':
    unittest.main()
