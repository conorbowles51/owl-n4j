"""Fraud scenario 2 (synthetic) statements: a description wrapped above and below its dated amount line is read
on its own payment without a bank profile (E10 plain), and 'Account holders: A and B' gives both holders (A8).
The fixture is the stored page reading of two synthetic statements of that case."""
import json
import os
import unittest
from unittest import mock

from services.financial import statement_engine as E
from services.financial.statement_engine import read_statements

FIXTURE = os.path.join(os.path.dirname(__file__), 'fixtures', 'financial_engine_fraud_scenario_2.json')


def sources(name):
    with open(FIXTURE) as handle:
        return json.load(handle)[name]


def payments(statement):
    return [((r['fields'].get('debit') or r['fields'].get('credit')), r['fields'].get('description'))
            for r in statement['_rows'] if r.get('kind') == 'transaction']


class WrappedDescriptionsTest(unittest.TestCase):
    def test_each_wrapped_description_stays_on_its_own_payment(self):
        [statement] = read_statements(sources('riverbend_2025_08'))
        self.assertTrue(statement['engine']['proved'])
        got = payments(statement)
        self.assertEqual(got[:6], [
            ('186000', 'ACH CREDIT LINDEN COUNTY TEACHERS PENSION'),
            ('40000', 'ONLINE TRANSFER TO D PRENTISS XXXX8812'),
            ('214000', 'SSA TREAS 310 XXSOC SEC'),
            ('750000', 'TRANSFER FROM SAVINGS XXXX0457'),
            ('28640', 'ACH DEBIT HEARTHSTONE HEALTH INS PREMIUM'),
            ('40000', 'ATM WITHDRAWAL TALLOWMERE FCU HADLEY 07'),
        ])
        self.assertEqual(len(got), 21)
        self.assertFalse(any(text in ('07', 'PENSION') for _, text in got))

    def test_switch_off_reads_as_before(self):
        E._LIVE_READINGS.clear()
        E._READINGS.clear()
        with mock.patch.object(E, 'ENTRY_BLOCKS_PLAIN', False):
            [statement] = read_statements(sources('riverbend_2025_08'))
        E._LIVE_READINGS.clear()
        E._READINGS.clear()
        self.assertEqual(payments(statement)[0], ('186000', 'PENSION'))


class LoneCentredEntryTest(unittest.TestCase):
    """Tallowmere 8812, May 2025: entries on one line, except the 30 May debit, printed centred."""

    def setUp(self):
        E._LIVE_READINGS.clear()
        E._READINGS.clear()

    tearDown = setUp

    def test_the_line_above_the_debit_is_the_debits(self):
        [statement] = read_statements(sources('tallowmere_8812_2025_05'))
        self.assertTrue(statement['engine']['proved'])
        got = payments(statement)
        self.assertIn(('198236', 'ACH CREDIT HADLEY SCHOOL DIST PAYROLL'), got)
        self.assertIn(('200000', 'ACH DEBIT WILLOWMERE CARE RESIDENCE DEPOSIT'), got)
        self.assertFalse(any(text == 'DEPOSIT' for _, text in got))

    def test_other_one_line_entries_read_as_before(self):
        # BARE_DATED_CENTRED reads this entry too (its dated line prints no words): both off is the old reading.
        with mock.patch.object(E, 'LONE_CENTRED_ENTRIES', False), mock.patch.object(E, 'BARE_DATED_CENTRED', False):
            [old] = read_statements(sources('tallowmere_8812_2025_05'))
        E._LIVE_READINGS.clear()
        E._READINGS.clear()
        [new] = read_statements(sources('tallowmere_8812_2025_05'))
        changed = [(a, b) for a, b in zip(payments(old), payments(new)) if a != b]
        self.assertEqual(len(payments(old)), len(payments(new)))
        self.assertEqual(len(changed), 2)
        self.assertIn(('200000', 'DEPOSIT'), payments(old))

    def test_riverbend_reading_is_unchanged_by_the_switch(self):
        [on] = read_statements(sources('riverbend_2025_08'))
        E._LIVE_READINGS.clear()
        E._READINGS.clear()
        with mock.patch.object(E, 'LONE_CENTRED_ENTRIES', False), mock.patch.object(E, 'BARE_DATED_CENTRED', False):
            [off] = read_statements(sources('riverbend_2025_08'))
        self.assertEqual(payments(on), payments(off))


class JointHoldersTest(unittest.TestCase):
    def test_account_holders_label_gives_both_names_in_printed_order(self):
        from services.financial.statement_import_catalog import statement_catalog
        [statement] = statement_catalog(sources('tallowmere_joint_2025_07'))['statements']
        self.assertEqual(statement['holder'], 'Edith Varga (synthetic)\nDale Prentiss (synthetic)')

    def test_single_holder_label_is_unchanged(self):
        from services.financial.statement_import_catalog import statement_catalog
        [statement] = statement_catalog(sources('riverbend_2025_08'))['statements']
        self.assertEqual(statement['holder'], 'Edith Varga (synthetic)')

    def test_joint_names_never_split_on_a_comma(self):
        self.assertEqual(E._joint_names('VARGA, EDITH'), 'VARGA, EDITH')
        self.assertEqual(E._joint_names('A ONE & B TWO'), 'A ONE\nB TWO')
        self.assertEqual(E._joint_names('A ONE AND B TWO'), 'A ONE\nB TWO')


if __name__ == '__main__':
    unittest.main()


class BareDatedCentredTest(unittest.TestCase):
    """Fraud scenario 3 (synthetic), Granite Ridge trust 2201, Jul 2025: one-line entries print their description on
    the dated line; two-line entries print one line above a dated line with no words and one below it."""

    def setUp(self):
        E._LIVE_READINGS.clear()
        E._READINGS.clear()

    tearDown = setUp

    @staticmethod
    def trust():
        with open(os.path.join(os.path.dirname(__file__), 'fixtures', 'financial_engine_fraud_scenario_3.json')) as handle:
            return json.load(handle)['trust_2201_2025_07']

    def test_each_entry_keeps_the_lines_printed_around_its_bare_dated_line(self):
        [statement] = read_statements(self.trust())
        self.assertTrue(statement['engine']['proved'])
        self.assertEqual(payments(statement), [
            ('120000', 'ACH DEBIT ASHGROVE COUNTRY CLUB DUES'),
            ('733300', 'TRANSFER TO OPERATING XXXX2207 FEE BRANDT'),
            ('197500', 'TRANSFER TO OPERATING XXXX2207 INV MERROW'),
            ('1466700', 'CHECK 5014'),
            ('750000', 'TRANSFER TO OPERATING XXXX2207'),
            ('5776', 'INTEREST CREDIT'),
            ('5776', 'IOLTA INTEREST REMIT LARKFIELD BAR FOUNDATION'),
        ])

    def test_switch_off_reads_as_before(self):
        with mock.patch.object(E, 'BARE_DATED_CENTRED', False):
            [statement] = read_statements(self.trust())
        self.assertEqual(payments(statement)[1], ('733300', 'BRANDT TRANSFER TO OPERATING XXXX2207 INV'))


class HyphenWrapTest(unittest.TestCase):
    """Fraud scenario 3 (synthetic), Granite Ridge trust 2201, Mar 2025: the 5 Mar entry prints 'INV RUIZ-' above its
    bare dated line and 'TAN' below it; the printed name is RUIZ-TAN."""

    def setUp(self):
        E._LIVE_READINGS.clear()
        E._READINGS.clear()

    tearDown = setUp

    @staticmethod
    def trust():
        with open(os.path.join(os.path.dirname(__file__), 'fixtures', 'financial_engine_fraud_scenario_3.json')) as handle:
            return json.load(handle)['trust_2201_2025_03']

    def test_a_word_broken_at_its_hyphen_reads_as_one_word(self):
        [statement] = read_statements(self.trust())
        self.assertIn(('140000', 'TRANSFER TO OPERATING XXXX2207 INV RUIZ-TAN'), payments(statement))

    def test_switch_off_reads_as_before(self):
        with mock.patch.object(E, 'HYPHEN_WRAP_JOIN', False):
            [statement] = read_statements(self.trust())
        self.assertIn(('140000', 'TRANSFER TO OPERATING XXXX2207 INV RUIZ- TAN'), payments(statement))

    def test_only_a_letter_word_at_a_line_end_joins_a_line_starting_with_a_letter(self):
        def line(*words):
            return [dict(t=w, line=0) for w in words]
        self.assertEqual(E._description_words([(1, line('INV', 'RUIZ-')), (2, line('TAN'))]), 'INV RUIZ-TAN')
        self.assertEqual(E._description_words([(1, line('RUIZ-', 'TAN'))]), 'RUIZ- TAN')
        self.assertEqual(E._description_words([(1, line('REF', '12-')), (2, line('AB'))]), 'REF 12- AB')
        self.assertEqual(E._description_words([(1, line('PAY', '-')), (2, line('AB'))]), 'PAY - AB')
        self.assertEqual(E._description_words([(1, line('INV', 'CO-')), (2, line('42'))]), 'INV CO- 42')
