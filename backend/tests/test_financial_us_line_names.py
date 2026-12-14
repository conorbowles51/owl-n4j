"""Names and check numbers read from common US statement wording (fraud plan U1 D).

The readers run only on lines that no earlier reader names or gives a reason for, so a line that has a name or a
reason keeps it. Every name below is invented; none comes from a case or from the known-answer cases.
"""
import re
import unittest
from pathlib import Path

from services.financial import payment_parties
from services.financial.payment_inference import infer_payment_labels, VERSION


def labels(description, direction='debit', kind='checking', institution='Example Bank'):
    return infer_payment_labels(description, direction=direction, account_type=kind, institution=institution)


def party(description, direction='debit', **kw):
    found = labels(description, direction, **kw).get('counterparty')
    if found:
        assert found['source'] == 'description' and found['version'] == VERSION and found['explanation']
    return (found['value'], found['rule']) if found else None


class UsWordingTests(unittest.TestCase):
    def test_ach_originator_and_payee(self):
        self.assertEqual(party('ACH CREDIT BLUEFIN WIDGETS PAYROLL INDN J DOE', 'credit'), ('BLUEFIN WIDGETS', 'ach-company'))
        self.assertEqual(party('ACH CREDIT QUARRY HILL CLINIC', 'credit'), ('QUARRY HILL CLINIC', 'ach-company'))
        self.assertEqual(party('ACH DEBIT NORTHWIND MOTORS LEASE'), ('NORTHWIND MOTORS', 'ach-company'))
        self.assertEqual(party('ACH DEBIT OAKRIDGE PAYROLL SVCS'), ('OAKRIDGE PAYROLL SVCS', 'ach-company'))
        self.assertEqual(party('ACH PAYROLL K ORTIZ'), ('K ORTIZ', 'ach-company'))
        # The wording of one side never names the other.
        self.assertIsNone(party('ACH DEBIT NORTHWIND MOTORS', 'credit'))

    def test_online_transfer_name_without_its_masked_number(self):
        self.assertEqual(party('ONLINE TRANSFER TO Q RIVERS XXXX1234'), ('Q RIVERS', 'named-payment-party'))
        self.assertEqual(party('ONLINE TRANSFER TO Q RIVERS LOAN REPAY'), ('Q RIVERS', 'named-payment-party'))
        self.assertEqual(party('ONLINE TRANSFER FROM BRAMBLE HOLDINGS', 'credit'), ('BRAMBLE HOLDINGS', 'named-payment-party'))
        # An account named only by its kind keeps its number: that is all the line prints.
        self.assertEqual(party('ONLINE TRANSFER FROM CHK XXXX9876', 'credit'), ('CHK XXXX9876', 'named-payment-party'))
        self.assertIsNone(party('ONLINE TRANSFER TO Q RIVERS XXXX1234', 'credit'))

    def test_bill_pay_zelle_wire_refund_and_card(self):
        self.assertEqual(party('ONLINE PMT FERNHILL PROPERTIES RENT'), ('FERNHILL PROPERTIES', 'bill-payee'))
        self.assertEqual(party('ZELLE TO M STONE RENT'), ('M STONE', 'zelle-party'))
        self.assertEqual(party('WIRE IN ORIG PEBBLE MUTUAL CO REF CLM 11-2233', 'credit'), ('PEBBLE MUTUAL CO', 'wire-party'))
        self.assertEqual(party('WIRE OUT BNF A NOVAK SELLER PROCEEDS'), ('A NOVAK', 'wire-party'))
        # PAYOFF split by a wrapped line in the stored description
        self.assertEqual(party('WIRE OUT BNF FIRSTSTATE MORTGAGE PAY OFF'), ('FIRSTSTATE MORTGAGE', 'wire-party'))
        self.assertEqual(party('WIRE OUT BNF FIRSTSTATE MORTGAGE PAYOFF'), ('FIRSTSTATE MORTGAGE', 'wire-party'))
        self.assertEqual(party('REFUND CORNERSTONE DENTAL OVERPAYMENT'), ('CORNERSTONE DENTAL', 'refund-party'))
        self.assertEqual(party('DEBIT CARD CORNER BAKERY SPRINGVALE'), ('CORNER BAKERY SPRINGVALE', 'debit-card-descriptor'))
        self.assertEqual(party('IOLTA INTEREST REMIT EXAMPLE BAR FOUNDATION'), ('EXAMPLE BAR FOUNDATION', 'iolta-interest-payee'))

    def test_treasury_tax_cash_and_the_banks_own_fees(self):
        self.assertEqual(party('SSA TREAS 310 XXSOC SEC', 'credit'), ('SSA TREAS', 'social-security-payer'))
        self.assertEqual(party('USATAXPYMT IRS ESTIMATED TAX'), ('IRS', 'tax-authority-payee'))
        self.assertEqual(party('MONTHLY MAINTENANCE FEE'), ('Example Bank', 'bank-charge'))
        self.assertEqual(party('RETURNED ITEM FEE ACH BLUEFIN WIDGETS NSF'), ('Example Bank', 'bank-charge'))
        self.assertEqual(party('BRANCH DEPOSIT CASH', 'credit'), ('Cash', 'cash-deposit'))
        self.assertEqual(party('CASH DEPOSIT SPRINGVALE BRANCH', 'credit'), ('Cash', 'cash-deposit'))
        self.assertEqual(party('ATM WITHDRAWAL SPRINGVALE ELM ST'), ('Cash', 'cash-withdrawal'))
        # A name printed on an ATM line is not taken for cash.
        self.assertIsNone(party('ATM WITHDRAWAL FOR JOHN QUILL'))
        # A bank fee with no bank recorded names nobody.
        self.assertIsNone(party('MONTHLY MAINTENANCE FEE', institution=None))

    def test_purpose_words_and_generic_text_are_never_a_name(self):
        self.assertIsNone(party('ACH DEBIT INSURANCE PREMIUM'))
        self.assertIsNone(party('ONLINE PMT RENT'))
        self.assertIsNone(party('ZELLE TO RENT'))

    def test_two_entries_run_together_name_neither(self):
        self.assertIsNone(party('ACH DEBIT NORTHWIND MOTORS ATM WITHDRAWAL SPRINGVALE ELM ST'))
        self.assertIsNone(party('ONLINE TRANSFER TO Q RIVERS XXXX1234 ACH DEBIT NORTHWIND MOTORS'))
        self.assertIsNone(party('TRANSFER FROM SAVINGS XXXX0001 ACH DEBIT NORTHWIND MOTORS', 'credit'))

    def test_a_card_account_is_not_read_by_these_layouts(self):
        self.assertIsNone(party('ACH DEBIT NORTHWIND MOTORS', kind='credit_card'))


class NamedTransferTests(unittest.TestCase):
    def test_memo_after_a_masked_number_is_not_the_name(self):
        self.assertEqual(party('TRANSFER FROM TRUST XXXX9876 FEE QUILL', 'credit')[0], 'TRUST XXXX9876')
        self.assertEqual(party('TRANSFER TO OPERATING XXXX5432 INV MORROW-LEE')[0], 'OPERATING XXXX5432')
        self.assertEqual(party('TRANSFER TO OPERATING XXXX5432')[0], 'OPERATING XXXX5432')
        # Words after the number that are not a memo stay.
        self.assertEqual(party('TRANSFER TO SAVINGS XXXX5432 JOINT')[0], 'SAVINGS XXXX5432 JOINT')

    def test_credit_union_before_a_person_is_that_persons_bank(self):
        self.assertEqual(party('TRANSFER FROM BRAMBLE CU J QUILL', 'credit')[0], 'J QUILL')
        self.assertEqual(party('TRANSFER FROM BRAMBLE FCU XXXX1111', 'credit')[0], 'BRAMBLE FCU XXXX1111')

    def test_a_late_fee_included_in_a_payment_is_not_the_banks_fee(self):
        self.assertEqual(party('ACH DEBIT MAPLEWOOD CARE HOME INCL LATE FEE'), ('MAPLEWOOD CARE HOME', 'ach-company'))
        self.assertEqual(party('LATE FEE'), ('Example Bank', 'bank-charge'))


class KeepsWhatExistsTests(unittest.TestCase):
    def test_a_line_with_a_reason_keeps_it(self):
        found = labels('CHECK 1043')
        self.assertNotIn('counterparty', found)
        self.assertEqual(found['counterparty_reason']['rule'], 'cheque-number-only')
        self.assertIn('counterparty_reason', labels('MOBILE DEPOSIT', 'credit'))

    def test_a_line_named_by_an_earlier_reader_keeps_its_name(self):
        self.assertEqual(party('ZELLE PAYMENT TO M STONE PAYMENT ID 12345'), ('M STONE', 'zelle-party'))
        self.assertEqual(party('DEBIT CARD PURCHASE CORNER BAKERY')[1], 'debit-card-descriptor')


class CheckNumberTests(unittest.TestCase):
    def test_check_number_is_read_from_a_check_line(self):
        for text, number in (('CHECK 1043', '1043'), ('CHECK # 1043', '1043'), ('CHQ 0071', '71'), ('CHECK NUMBER 2210', '2210')):
            found = labels(text).get('check_number')
            self.assertEqual(found['value'], number, text)
            self.assertEqual((found['source'], found['rule']), ('description', 'check-number'))
            self.assertIn('read from the line as printed', found['explanation'])

    def test_no_check_number_elsewhere(self):
        self.assertNotIn('check_number', labels('CHECK 1043', 'credit'))
        self.assertNotIn('check_number', labels('CHECK 1043 ACH DEBIT NORTHWIND MOTORS'))
        self.assertNotIn('check_number', labels('MOBILE DEPOSIT CHECK 1043', 'credit'))


class CheckNumberViewTests(unittest.TestCase):
    def test_a_payment_view_carries_the_check_number_and_its_reading(self):
        import uuid
        from types import SimpleNamespace
        from services.financial.payment_labels import payment_label_view
        from services.financial.transaction_query import TransactionView
        row = SimpleNamespace(id=uuid.uuid4(), case_id=uuid.uuid4(), account_id=uuid.uuid4(), description='CHECK 1043',
                              direction='debit', counterparty_raw=None, metadata_={})
        view = payment_label_view(row, None, stored=None)
        self.assertEqual(view['check_number']['value'], '1043')
        self.assertIn('check_number', TransactionView.__dataclass_fields__)
        row.description = 'ACH DEBIT NORTHWIND MOTORS'
        self.assertIsNone(payment_label_view(row, None, stored=None)['check_number'])


class SourceTests(unittest.TestCase):
    def test_no_reader_names_a_known_answer_case(self):
        source = Path(payment_parties.__file__).read_text().upper()
        start = source.index('_PURPOSE_TAIL')
        reader = source[start:]
        for word in ('COPPERLINE', 'NORTHGATE', 'RIVERBEND', 'TALLOWMERE', 'GRANITE RIDGE', 'LAKEMONT', 'HARROW', 'PRENTISS',
                     'VARGA', 'ABELARD', 'MARSH', 'BRENNAN', 'LMS', 'HADLEY', 'WILLOWMERE', 'GREENLEAF', 'LARKFIELD', 'GUSTAV',
                     'WHITCOMBE', 'GARVEY', 'QUINLAN', 'DELACROIX', 'HADDAD'):
            self.assertIsNone(re.search(rf'\b{word}\b', reader), word)


if __name__ == '__main__':
    unittest.main()
