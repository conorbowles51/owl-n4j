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
