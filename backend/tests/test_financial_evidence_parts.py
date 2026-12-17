"""Evidence by part (fraud plan U10): searches from the matter, filing rules, coverage, Loupe's readings of documents.

Every name, bank and document here is invented for the test."""
import re
import unittest
from types import SimpleNamespace
import uuid
from unittest import mock

from sqlalchemy import select

from postgres.models.financial_matters import FinancialMatterSuggestion
from services.financial import evidence_parts as E
from services.financial import matter_suggestions as S
from services.financial import matters as M
from services.financial.decisions import Actor
from tests.test_financial_matters import MatterBase

# rule id -> (words it files, words it must not file)
FILING_FIXTURES = {
    'appointment': ('I appoint my nephew as my agent under this power of attorney.', 'The meeting was moved to Tuesday.'),
    'employment': ('Her duties as bookkeeper include the weekly payroll.', 'The weather was fine all week.'),
    'handled': ('No one else at the firm handled settlement money.', 'He handled the meeting well.'),
    'signatory': ('He is an authorized signer on the operating account.', 'She signed the birthday card.'),
    'held_for': ('Settlement statement: funds held in trust for the client.', 'The trust fall exercise went well.'),
    'owed': ('Net to client after fees and costs.', 'The client called twice.'),
    'holder': ('The account holder is listed as both of them on a joint account.', 'Hold the line please.'),
    'cash': ('Cash takings for the day per the receipt book.', 'The cashew harvest came in.'),
    'money_moved': ('The invoice was paid by transfer on Friday.', 'We talked about the garden.'),
    'property': ('Bill of sale for the vehicle, bought by the buyer named below.', 'The sale of ideas went nowhere.'),
    'allowance': ('Gifts are allowed only of the kind the principal made before.', 'Nothing was decided.'),
    'hiding': ("Don't tell your mum about the account, and delete this.", 'Tell me when you arrive.'),
    'address': ('Please send statements to my new address from June.', 'The speech was well addressed... no.'),
    'altered': ('This copy was altered: the amount was changed the amount after signing.', 'Altering course was not needed.'),
    'owner_event': ('Edna was admitted to the care home on 1 June.', 'The admissions office was closed.'),
}


class FilingRuleTests(unittest.TestCase):
    def test_every_rule_has_a_fitting_and_a_non_fitting_fixture(self):
        self.assertEqual(set(FILING_FIXTURES), {r[0] for r in E.FILING_RULES})
        for rule, (fits, does_not) in FILING_FIXTURES.items():
            with self.subTest(rule=rule):
                self.assertIn(rule, [r for r, _, _ in E.file_hit(fits)])
                self.assertNotIn(rule, [r for r, _, _ in E.file_hit(does_not)])

    def test_a_deleted_record_is_filed_under_part_four_whatever_its_words(self):
        self.assertEqual(E.file_hit('See you at six'), [])
        self.assertEqual([(r, p) for r, p, _ in E.file_hit('See you at six', deleted=True)], [('hiding', 4)])

    def test_the_parts_are_plain_headings(self):
        self.assertEqual(list(E.PARTS.values()), ['Trusted with it', 'Belonged to someone else', 'Taken as their own',
                                                  'Without permission and on purpose'])
        words = ' '.join(list(E.PARTS.values()) + [r[2] for r in E.FILING_RULES] + list(E.MISSING_WORDS.values())
                         + list(E.READING_RULES.values()) + [E.READING_LIMITATION]).lower()
        for banned in ('embezzl', 'element', 'misappropriat', 'theft', 'fraud', '—'):
            self.assertNotIn(banned, words)


def hit(source_key, words, kind='document'):
    return dict(kind=kind, source_key=source_key, title='letter.pdf', page=1, cite='doc://x/1', opens='the document',
                words=words, form='ruth lowe', how='full name', record_label=None, deleted=False, read_by=None,
                file_id='x')


class QuoteTests(unittest.TestCase):
    def test_a_reading_quotes_the_page_as_printed(self):
        page = 'Edith Varga will pay Dale Prentiss $400.00 a month\nfor care visits and errands, from April 2025.'
        quotes = [r['quote'] for r in E.read_page(page) if r['rule'] == 'doc_agreed_pay']
        self.assertEqual(quotes, ['Edith Varga will pay Dale Prentiss $400.00 a month for care visits and errands, from April 2025.'])
        self.assertEqual(E.as_written('Don\u2019t  Tell', "don't tell"), 'Don\u2019t Tell')
        self.assertEqual(E.as_written('nothing here', 'other words'), 'other words')


class GraphSourceTests(unittest.TestCase):
    """A graph fact opens on the document page it was read from; when the graph cannot be read, the user is told."""

    def hit(self):
        return dict(kind='graph', graph_key='5:x:1', cite='/cases/c/graph', opens='the graph fact', page=None)

    def test_a_graph_fact_opens_on_its_page(self):
        loc = '[{"source_document_id": "f1", "source_file": "poa.pdf", "page_start": 1, "page_end": 2, "quote_start_char": 120}]'
        session = mock.MagicMock()
        session.__enter__.return_value.run.return_value = [dict(id='5:x:1', loc=loc)]
        conn = mock.MagicMock()
        conn.execute.return_value = [('f1', [dict(page_number=1, start_char=0, end_char=100),
                                             dict(page_number=2, start_char=100, end_char=200)])]
        hit = self.hit()
        with mock.patch('services.neo4j.driver.driver') as driver:
            driver.session.return_value = session
            self.assertIsNone(E._graph_sources(conn, 'c', [hit]))
        self.assertEqual((hit['cite'], hit['page']), ('doc://f1/2', 2))
        self.assertEqual(hit['opens'], 'the page it was read from (poa.pdf, page 2)')

    def test_an_unreadable_graph_keeps_the_graph_link_and_says_so(self):
        hit = self.hit()
        with mock.patch('services.neo4j.driver.driver') as driver:
            driver.session.side_effect = RuntimeError('graph store down')
            why = E._graph_sources(mock.MagicMock(), 'c', [hit])
        self.assertIn('could not be looked up', why)
        self.assertEqual(hit['cite'], '/cases/c/graph')


class AssembleTests(unittest.TestCase):
    search = dict(id='person:1', origin='person', label='Ruth Lowe', forms=[dict(form='ruth lowe', how='full name')])

    def test_a_hit_no_rule_fits_is_counted_as_not_filed(self):
        found = {'person:1': [hit('a', 'Ruth Lowe came for lunch.'), hit('b', 'Ruth Lowe was appointed guardian.')]}
        view = E.assemble([dict(self.search)], found, {'document': dict(items=2, read=2)})
        self.assertEqual(view['total'], 2)
        self.assertEqual(view['not_filed']['count'], 1)
        self.assertEqual(view['parts'][0]['count'], 1)
        self.assertEqual(view['parts'][0]['hits'][0]['matched'][0]['how'], 'full name')

    def test_a_graph_fact_read_from_a_listed_page_is_shown_under_that_page(self):
        # case 4edc2ba8 on 14 Dec: 103 of 112 hits were graph facts, every one read from one of 8 listed pages
        fact = dict(hit('graph:7', 'Ruth Lowe was appointed guardian.', kind='graph'), title='APPOINTED',
                    read_by='Read by a model, not confirmed by a person', graph_key='7')
        elsewhere = dict(fact, source_key='graph:8', cite='doc://y/3', words='Ruth Lowe signed the gift letter.')
        found = {'person:1': [hit('page:x:1', 'Ruth Lowe came for lunch.'), fact, elsewhere]}
        view = E.assemble([dict(self.search)], found, {'graph': dict(items=2, read=2)})
        self.assertEqual(view['total'], 2)
        page = view['parts'][0]['hits'][0]
        self.assertEqual((page['kind'], page['cite']), ('document', 'doc://x/1'))
        self.assertEqual([f['words'] for f in page['graph_facts']], ['Ruth Lowe was appointed guardian.'])
        self.assertEqual(page['graph_facts'][0]['read_by'], 'Read by a model, not confirmed by a person')
        # the page is filed where its fact is, so part 1 keeps the hit
        self.assertEqual(page['parts'], [1])
        self.assertTrue(page['rules'][0]['label'].endswith('(in a graph fact read from this page)'))
        alone = [h for h in view['parts'][3]['hits'] if h['kind'] == 'graph']
        self.assertEqual([h['cite'] for h in alone], ['doc://y/3'])
        graph = next(k for k in view['kinds'] if k['kind'] == 'graph')
        self.assertEqual((graph['matched'], graph['grouped']), (2, 1))

    def test_a_page_printing_the_trusted_persons_home_address_is_filed_under_part_four(self):
        # 4edc2ba8: the LMS Consulting invoice prints 14 Alder Court, the address on Lee Marsh's own statements
        address = dict(key='14 ALDER CT', accounts=["Northgate 5521: the trusted person's own account"])
        searches = [s for s in E.build_searches(dict(roles=[], accounts=[]), [], addresses=[address]) if s['origin'] == 'address']
        self.assertEqual([(s['label'], sorted(f['form'] for f in s['forms'])) for s in searches],
                         [('14 Alder Ct', ['14 alder court', '14 alder ct'])])
        self.assertIn("Northgate 5521", searches[0]['why'])
        page = dict(hit('page:inv:1', 'LMS Consulting LLC, 14 Alder Court. Invoice 1007.'), form='14 alder court',
                    how='street address')
        view = E.assemble(searches, {searches[0]['id']: [page]}, {})
        filed = view['parts'][3]['hits']
        self.assertEqual(len(filed), 1)
        self.assertEqual(filed[0]['rules'][-1]['rule'], 'trusted_address')
        self.assertEqual(view['not_filed']['count'], 0)
        self.assertEqual(E._address_forms('PO BOX 12'), [])

    def test_a_hit_in_two_parts_is_one_item_with_one_id(self):
        found = {'person:1': [hit('a', 'Ruth Lowe was appointed and gifts are allowed.')]}
        view = E.assemble([dict(self.search)], found, {})
        one, four = view['parts'][0]['hits'][0], view['parts'][3]['hits'][0]
        self.assertEqual(one['id'], four['id'])
        self.assertEqual(view['total'], 1)

    def test_a_kind_the_case_does_not_hold_is_reported(self):
        view = E.assemble([dict(self.search)], {}, {'document': dict(items=1, read=0, not_read=['policy.pdf'])})
        kinds = {k['kind']: k for k in view['kinds']}
        self.assertEqual(kinds['phone']['missing'], 'No phones in this case.')
        self.assertEqual(kinds['document']['not_read'], ['policy.pdf'])
        self.assertIn('1 document is not read yet', view['parts'][0]['empty'])
        self.assertIn('No phones in this case.', view['parts'][0]['empty'])

    def test_a_part_pages_its_hits_and_counts_them_all(self):
        found = {'person:1': [hit(str(i), f'Ruth Lowe paid invoice {i}.') for i in range(7)]}
        view = E.assemble([dict(self.search)], found, {}, part=3, offset=5, limit=5)
        self.assertEqual((view['parts'][2]['count'], view['parts'][2]['shown']), (7, 2))


def matter(roles=(), accounts=(), authority=(), brief_points=()):
    return dict(roles=list(roles), accounts=list(accounts), authority=list(authority), brief_points=list(brief_points))


class SearchTests(unittest.TestCase):
    def test_the_database_pattern_finds_a_name_wrapped_across_a_printed_line(self):
        def finds(form, page):  # the database regex, read with Python's (the classes used here mean the same)
            return re.search(E._sql_pattern(form).replace('[[:space:]]', r'\s'), page.lower()) is not None
        self.assertTrue(finds('lee marsh', 'Paid by Lee\nMarsh on 4 July'))
        self.assertTrue(finds('t hale', 'Signed T.  Hale'))
        self.assertTrue(finds("don't tell", 'please don\u2019t tell her'))
        self.assertTrue(finds('2,500.00', 'under $2,500.00 alone'))
        self.assertFalse(finds('2,500.00', 'under $2x500y00 alone'))
        self.assertFalse(finds('lee marsh', 'Lee Marshall'.replace('Marshall', 'Marsden')))

    base = matter(
        roles=[dict(role='trusted', party=dict(name='Tomas Hale (example)'), effective_from='2025-03-14'),
               dict(role='owner', party=dict(name='her clients'))],
        accounts=[dict(account_id='a1', kind='owner')],
        authority=[dict(kind='approval_limit', amount_minor=250000, currency='USD', source={}),
                   dict(kind='life_event', event='moved_into_care', date_from='2025-06-01', source={}),
                   dict(kind='dates', date_to='2025-12-01', not_in_production=True)],
        brief_points=[dict(kind='trusted', decision='confirmed', as_written=dict(quote='his cousin Mira Vance'),
                           value=dict(party=dict(name='Mira Vance'))),
                      dict(kind='figure', decision='confirmed', as_written=dict(quote='about $9,000'),
                           value=dict(amount_minor=900000)),
                      dict(kind='figure', decision='dropped', value=dict(amount_minor=700000))])
    accounts = [dict(id='a1', number='XXXX-XXXX-4321', label='Example Bank 4321')]
    leads = [dict(amount_minor='1234500', title='Money reaching Tomas Hale', status='open'),
             dict(amount_minor='999900', title='Explained', status='explained')]

    def test_searches_cover_people_accounts_dates_amounts_and_part_words(self):
        searches = E.build_searches(self.base, self.accounts, self.leads, brief=False)
        labels = {(s['origin'], s['label']) for s in searches}
        self.assertIn(('person', 'Tomas Hale (example)'), labels)
        self.assertIn(('account', 'Account ending 4321'), labels)
        self.assertIn(('date', '1 June 2025'), labels)
        self.assertIn(('date', '14 March 2025'), labels)
        self.assertIn(('amount', '2,500.00'), labels)
        self.assertIn(('amount', '12,345.00'), labels)
        self.assertNotIn(('amount', '9,999.00'), labels)       # an explained lead is not searched again
        self.assertNotIn(('date', '1 December 2025'), labels)   # an item not in the production is no fact
        self.assertFalse(any(s['origin'] == 'person' and 'client' in s['label'] for s in searches))
        self.assertEqual({s['part'] for s in searches if s['origin'] == 'part'}, {1, 2, 3, 4})
        hale = next(s for s in searches if s['label'] == 'Tomas Hale (example)')
        self.assertEqual([f['how'] for f in hale['forms']], ['full name', 'initial and surname', 'surname only'])
        self.assertNotIn('tomas', [f['form'] for f in hale['forms']])   # a first name alone is never a search
        june = next(s for s in searches if s['label'] == '1 June 2025')
        self.assertIn('june 1, 2025', [f['form'] for f in june['forms']])
        self.assertIn('06/01/2025', [f['form'] for f in june['forms']])

    def test_searches_with_a_brief_are_a_superset(self):
        without = E.build_searches(self.base, self.accounts, self.leads, brief=False)
        with_brief = E.build_searches(self.base, self.accounts, self.leads, brief=True)
        self.assertTrue({s['id'] for s in without} < {s['id'] for s in with_brief})
        added = [s for s in with_brief if s['origin'] == 'brief']
        self.assertEqual([s['label'] for s in added], ['Mira Vance', '9,000.00'])
        self.assertTrue(all(s['why'].startswith('From your brief') for s in added))
        # the brief's points do not change what the matter and the checks search for
        no_points = dict(self.base, brief_points=[])
        self.assertEqual(E.build_searches(no_points, self.accounts, self.leads, brief=True), without)

    def test_matching_is_whole_words_and_says_which_form_matched(self):
        search = E.build_searches(self.base, self.accounts, (), brief=False)[0]
        spans = E._match_spans(E._regexes(search), 'Paid to T. Hale; then T Hale again; Haleigh is someone else.')
        self.assertEqual([(form, how) for _, _, form, how in spans], [('t hale', 'initial and surname'),
                                                                     ('t hale', 'initial and surname')])
        spans = E._match_spans(E._regexes(search), 'Mr Hale and Tomas Hale (example) met.')
        self.assertEqual([how for _, _, _, how in spans], ['surname only', 'full name'])


class ReadingTests(unittest.TestCase):
    def rules(self, words):
        return [(r['rule'], r['value']) for r in E.read_page(words)]

    def test_an_approval_limit_is_read_with_its_amount(self):
        self.assertIn(('doc_approval_limit', dict(kind='approval_limit', amount_minor=250000, currency='USD')),
                      self.rules('Any payment over $2,500.00 needs approval from a second signer.'))
        self.assertEqual(self.rules('The office closes at five.'), [])

    def test_agreed_pay_needs_an_amount_a_cadence_and_pay_words(self):
        self.assertIn(('doc_agreed_pay', dict(kind='allowed_pay', amount_minor=40000, currency='USD', cadence='monthly')),
                      self.rules('The carer is paid $400.00 per month for this work.'))
        self.assertEqual(self.rules('Rainfall was 400.00 mm per month.'), [])

    def test_agreed_pay_is_the_amount_beside_the_pay_word_and_never_a_bill(self):
        for words in (
                "The monthly fee is $6,850.00, due on the 5th of each month by direct debit from Mrs Roe's account.",
                'Each month you pay the minimum. You will end up paying an estimated total of $7,199 over 3 years.',
                'Spousal support: you will pay me $10,000 per month.',
                'The tenant will pay $1,900.00 a month in rent.',
                'She will pay Willow Care Residence $6,850.00 a month.',
                'I have paid out of my pocket a minimum of $277.68 a month for you.',
                'The contractor was paid $105 an hour and up to $20,000 a year for hotel costs.'):
            self.assertEqual([r for r in self.rules(words) if r[0] == 'doc_agreed_pay'], [], words)
        for words, minor, cadence in (
                ('Edna Roe will pay Dan Poe $400.00 a month for care visits.', 40000, 'monthly'),
                ('She said she had agreed to pay Dan $400 a month for his help.', 40000, 'monthly'),
                ('In 2013, the salary was raised to $175,000 a year, plus an allowance.', 17500000, 'yearly'),
                ("The agent's fee is $500.00 per month.", 50000, 'monthly'),
                ('He receives $450.00 a week in wages.', 45000, 'weekly')):
            self.assertIn(('doc_agreed_pay', dict(kind='allowed_pay', amount_minor=minor, currency='USD', cadence=cadence)),
                          self.rules(words), words)

    def test_a_move_into_care_takes_the_date_beside_the_event(self):
        def day(words):
            return [v['date_from'] for rule, v in self.rules(words) if rule == 'doc_life_event']
        letter = ('Willow Care Residence\n410 Hill Road\n20 May 2025\nDan Poe, attorney-in-fact\nAdmission of Edna Roe\n'
                  'Dear Mr Poe,\nWe confirm that Edna Roe will be admitted to Willow Care Residence on 1 June 2025, to a\n'
                  'long-term room.')
        self.assertEqual(day(letter), ['2025-06-01'])
        self.assertEqual(day('Edna Roe moved into a care home on 2 June 2025.'), ['2025-06-02'])
        self.assertEqual(day('On 2 June 2025 Edna Roe moved into a care home.'), ['2025-06-02'])
        head = 'Oak Nursing and Rehabilitation Center. '
        self.assertEqual(day(head + 'Location: 325 B Admission: 10/25/2024 Date of birth: 3/1/1950'), ['2024-10-25'])
        for words in (head + 'Effective Date Range: 10/16/2024 to 11/16/2024 Type: Admission assessment',
                      head + 'Admission date: Date of birth: 3/1/1950',
                      'City Hospital. Admitted as Inpatient 07/15/2025. Plan: a nursing facility.',
                      'City Hospital. Date of Admission: 9/8/2025 Attending Physician: A Poe',
                      head + 'Primary Diagnosis 10/25/2024 Secondary 1 Admission 10/28/2024 update',
                      head + 'He took ownership on 12/31/2020 but has not moved in.',
                      'They moved into the flat on 3 May 2025.'):
            self.assertEqual(day(words), [], words)

    def test_a_day_printed_at_the_head_of_every_page_is_one_reading_that_counts_its_pages(self):
        pages = ['Oak Nursing and Rehabilitation Center. Admission: 10/25/2024 Note %d.' % n for n in range(3)]
        locations, at = [], 0
        for n, words in enumerate(pages):
            locations.append(dict(page_number=n + 4, start_char=at, end_char=at + len(words)))
            at += len(words) + 1
        doc = SimpleNamespace(id='f1', original_filename='notes.pdf', content='\n'.join(pages), source_locations=locations)
        conn = SimpleNamespace(execute=lambda *a, **k: SimpleNamespace(fetchall=lambda: [doc]))
        with mock.patch.object(E, '_statement_file_ids', return_value=set()):
            (item,) = E.document_readings(conn, 'c')
        self.assertEqual((item['page'], item['other_pages']), (4, [5, 6]))
        self.assertTrue(item['summary'].endswith('(notes.pdf, page 4 and 2 other pages)'), item['summary'])

    def test_a_gift_clause_reads_the_habit_or_the_cap(self):
        self.assertEqual(self.rules('My agent may make gifts of the kind I made before this power was signed.'),
                         [('doc_gifts', dict(kind='allowed_gifts', habit_before_date=True))])
        self.assertEqual(self.rules('Gifts may not exceed $1,000.00 in a year.')[0][1]['amount_minor'], 100000)

    def test_a_signing_date_and_a_move_into_care_are_read_with_their_dates(self):
        signed = self.rules('Durable power of attorney. Signed on 14 March 2025 by the principal.')
        self.assertIn(('doc_signed', dict(kind='dates', date_from='2025-03-14', what='Power of attorney signed')), signed)
        self.assertEqual(self.rules('Dated 2 May 2025.'), [])  # no agreement or appointment on the page
        self.assertIn(('doc_life_event', dict(kind='life_event', event='moved_into_care', date_from='2025-06-01')),
                      self.rules('Resident: Edna Roe. Admitted: 1 June 2025. Room 14.'))

    def test_what_a_client_is_owed_is_read(self):
        self.assertEqual(self.rules('Net to client: $12,500.00')[0][1], dict(kind='owed', amount_minor=1250000, currency='USD'))

    def test_a_check_image_pairs_by_number_amount_and_date(self):
        check = E.read_check(E.fold('Check No. 1042  March 3, 2025  Pay to the order of Tomas Hale  $1,500.00'))
        self.assertEqual((check['number'], check['amount_minor'], check['date']), ('1042', 150000, '2025-03-03'))
        rows = [dict(key='k1', amount_minor=150000, direction='debit', description='CHECK 1042', chronology_date='2025-03-07'),
                dict(key='k2', amount_minor=150000, direction='debit', description='CHECK 1043', chronology_date='2025-03-07'),
                dict(key='k3', amount_minor=150000, direction='debit', description='CHECK 1042', chronology_date='2025-09-07'),
                dict(key='k4', amount_minor=150001, direction='debit', description='CHECK 1042', chronology_date='2025-03-07')]
        self.assertEqual([r['key'] for r in E.pair_check(check, rows)], ['k1'])
        self.assertIsNone(E.read_check('a letter with no check on it'))


class ReadingDecisionTests(MatterBase):
    def reading(self, rule='doc_approval_limit', value=None):
        value = value or dict(kind='approval_limit', amount_minor=250000, currency='USD')
        return dict(key='k' * 64, rule=rule, rule_label=E.READING_RULES[rule], value=value,
                    quote='Any payment over $2,500.00 needs approval.', file_id=str(self.file.id), file=self.file.original_filename,
                    page=2, cite=f'doc://{self.file.id}/2', complete=True, read_from=None,
                    summary=E._reading_summary(rule, value, self.file.original_filename, 2))

    def readings(self, items):
        return mock.patch.object(E, 'document_readings', return_value=items)

    def test_a_reading_is_never_applied_without_a_person(self):
        matter = self.new()
        with self.readings([self.reading()]):
            view = E.readings_view(self.db, self.case.id)
            self.assertEqual(view['items'][0]['status'], 'open')
            self.assertEqual(self.db.scalars(select(FinancialMatterSuggestion)).all(), [])
            model = Actor(name='Claude (for Investigator)', email=self.user.email, user_id=self.user.id,
                          origin=dict(kind='model', model='Claude', for_name='Investigator', citation={}))
            with self.assertRaises(M.MatterError):
                E.confirm_reading(self.db, case_id=self.case.id, matter_id=uuid.UUID(matter['id']), key='k' * 64, actor=model)
        state = M.matter_view(self.db, self.case.id, M._matter(self.db, self.case.id, uuid.UUID(matter['id'])))
        self.assertEqual(state['authority'], [])

    def test_a_confirmed_reading_becomes_an_authority_item_citing_its_page(self):
        matter = self.new()
        with self.readings([self.reading()]):
            out = E.confirm_reading(self.db, case_id=self.case.id, matter_id=uuid.UUID(matter['id']), key='k' * 64,
                                    actor=self.actor)
            self.assertEqual(E.readings_view(self.db, self.case.id)['items'][0]['status'], 'confirmed')
        item = out['matter']['authority'][0]
        self.assertEqual((item['kind'], item['amount_minor'], item['basis']), ('approval_limit', 250000, 'reading'))
        self.assertEqual((item['source']['evidence_file_id'], item['source']['page']), (str(self.file.id), 2))
        self.assertIn('Loupe read', item['source']['note'])
        self.assertTrue(next(t for t in out['matter']['tests']['tests'] if t['key'] == 'under_limit')['on'])

    def test_a_gift_clause_with_no_cap_or_habit_is_entered_by_hand(self):
        matter = self.new()
        reading = dict(self.reading('doc_gifts', dict(kind='allowed_gifts', habit_before_date=False)), complete=False)
        with self.readings([reading]):
            with self.assertRaises(E.EvidencePartsError):
                E.confirm_reading(self.db, case_id=self.case.id, matter_id=uuid.UUID(matter['id']), key='k' * 64,
                                  actor=self.actor)

    def test_a_rejected_reading_stays_rejected_and_can_be_reopened(self):
        with self.readings([self.reading()]):
            E.reject_reading(self.db, case_id=self.case.id, key='k' * 64, actor=self.actor, reason='Wrong page')
            self.assertEqual(E.readings_view(self.db, self.case.id)['items'][0]['status'], 'rejected')
            E.reopen_reading(self.db, case_id=self.case.id, key='k' * 64, actor=self.actor)
            self.assertEqual(E.readings_view(self.db, self.case.id)['items'][0]['status'], 'open')

    def test_a_statement_build_never_touches_a_reading_and_who_is_who_does_not_list_it(self):
        with self.readings([self.reading()]):
            E.reject_reading(self.db, case_id=self.case.id, key='k' * 64, actor=self.actor)
            E.reopen_reading(self.db, case_id=self.case.id, key='k' * 64, actor=self.actor)
        S.build(self.db, case_id=self.case.id, force=True, gatherer=lambda s, c: ([], [], [], None))
        self.db.commit()
        row = self.db.scalar(select(FinancialMatterSuggestion).where(FinancialMatterSuggestion.key == 'k' * 64))
        self.assertEqual(row.status, 'open')
        listed = S.suggestions_view(self.db, case_id=self.case.id, rebuild=False)['suggestions']
        self.assertNotIn('k' * 64, [s.get('id') for s in listed] + [s['rule_id'] for s in listed])
        self.assertFalse(any(s['rule_id'] in E.READING_RULES for s in listed))


if __name__ == '__main__':
    unittest.main()
