"""Naming the other side of a payment from its matching payment in another account of the case. Every fixture
is invented: names, accounts, amounts and dates are made up for the test."""
import unittest
import uuid
from types import SimpleNamespace

from services.financial.payment_party_matches import banks_in, compatible, match_parties


def _id():
    return str(uuid.uuid4())


ACCOUNTS = dict(
    alpha=dict(account_id=_id(), holder='ALPHA EJEMPLO SA DE CV', institution='Banco Santander Mexico', identifier='65-11111111-1'),
    beta=dict(account_id=_id(), holder='BETA PRUEBA SA DE CV', institution='Banco Santander Mexico', identifier='65-22222222-2'),
    gamma=dict(account_id=_id(), holder='ALPHA EJEMPLO SA DE CV', institution='BBVA Mexico', identifier='0100000001'),
    card=dict(account_id=_id(), holder='JANE EXAMPLE', institution='Capital One', identifier='****0001'),
    bank=dict(account_id=_id(), holder='JANE EXAMPLE / JOHN EXAMPLE', institution='Truist Bank', identifier='Share 0001'),
    # a bank in no list: two accounts at it, one at another such bank, one with no bank recorded
    kp1=dict(account_id=_id(), holder='EXAMPLE AUTO LLC', institution='Kestrel Point Bank', identifier='8847'),
    kp2=dict(account_id=_id(), holder='JOHN EXAMPLE', institution='KESTREL POINT BANK', identifier='8830'),
    of=dict(account_id=_id(), holder='JOHN EXAMPLE', institution='Old Ferrow Savings Bank', identifier='1234'),
    nobank=dict(account_id=_id(), holder='JOHN EXAMPLE', institution='', identifier='9999'),
)


def row(account, description, direction, amount=1234567, day='2024-03-05', name=None, reason='', currency='MXN'):
    return dict(id=_id(), source_document_id=_id(), amount_minor=amount, currency=currency, direction=direction,
                ordering_date=day, ordering_date_source='transaction', transaction_date=day, description=description,
                name=name, reason=reason, **ACCOUNTS[account])


class MatchPartiesTests(unittest.TestCase):
    def test_unique_enlace_pair_names_both_sides(self):
        out = row('alpha', '0000000 CARGO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'debit')
        into = row('beta', '0000000 ABONO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'credit')
        found = match_parties([out, into])
        self.assertEqual(found[out['id']]['value'], 'BETA PRUEBA SA DE CV · Banco Santander Mexico 65-22222222-2')
        self.assertEqual(found[out['id']]['source'], 'matched_payment')
        self.assertEqual(found[out['id']]['matched_transaction_id'], into['id'])
        self.assertIn('only payment in the case that matches', found[out['id']]['explanation'])
        self.assertEqual(found[into['id']]['value'], 'ALPHA EJEMPLO SA DE CV · Banco Santander Mexico 65-11111111-1')

    def test_two_candidates_name_nobody(self):
        out = row('alpha', 'CARGO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'debit')
        first = row('beta', 'ABONO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'credit')
        second = row('gamma', 'ABONO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'credit', day='2024-03-06')
        self.assertEqual(match_parties([out, first, second]), {})

    def test_far_apart_payment_of_the_same_amount_does_not_compete(self):
        out = row('alpha', 'CARGO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'debit')
        into = row('beta', 'ABONO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'credit')
        later = row('beta', 'ABONO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'credit', day='2024-09-05')
        self.assertIn(out['id'], match_parties([out, into, later]))

    def test_named_rows_are_not_renamed(self):
        out = row('alpha', 'CARGO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'debit', name='BETA PRUEBA SA DE CV')
        into = row('beta', 'ABONO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'credit')
        found = match_parties([out, into])
        self.assertNotIn(out['id'], found)
        self.assertIn(into['id'], found)
        # A matching line that names a third party is not this payment's other leg.
        out['name'] = 'SOMEONE ELSE SA DE CV'
        self.assertEqual(match_parties([out, into]), {})

    def test_line_naming_another_bank_does_not_match(self):
        out = row('gamma', 'T17 SPEI ENVIADO INBURSA 0000001PAGO Ref. 0000000001', 'debit')
        into = row('alpha', 'ABONO TRANSFERENCIA SPEI RECIBIDO', 'credit')
        self.assertEqual(match_parties([out, into]), {})

    def test_matching_line_that_names_someone_else_does_not_match(self):
        out = row('gamma', 'T17 SPEI ENVIADO SANTANDER 0000001PAGO Ref. 0000000001', 'debit', amount=1234561)
        into = row('beta', 'ABONO TRANSFERENCIA SPEI RECIBIDO DE BBVA MEXICO', 'credit', amount=1234561, name='OTRA EMPRESA SA DE CV')
        self.assertEqual(match_parties([out, into]), {})
        into['name'] = 'ALPHA EJEMPLO SA DE CV'
        self.assertIn(out['id'], match_parties([out, into]))

    def test_cheque_deposit_only_matches_a_cheque(self):
        out = row('gamma', 'W01 TRASPASO A TERCEROS PAGO BMRCASH', 'debit')
        into = row('alpha', 'M97 DEPOSITO CHEQUE BBVA', 'credit')
        self.assertEqual(compatible(into, out), 'a cheque deposit can only match a cheque')

    def test_transfer_inside_one_bank_needs_that_bank_or_a_shared_reference(self):
        out = row('gamma', 'W01 TRASPASO A TERCEROS GASTOS BMRCASH Ref. REFX0012345', 'debit', amount=1234561)
        into = row('alpha', 'ABONO TRANSFERENCIA ENLACE prestamo', 'credit', amount=1234561)
        self.assertEqual(match_parties([out, into]), {})
        into['description'] = 'Deposito Concepto: REFX0012345 DEPOSITO DE TERCERO'
        self.assertIn(out['id'], match_parties([out, into]))

    def test_round_amount_between_different_holders_needs_something_in_common(self):
        out = row('alpha', 'CARGO TRANSFERENCIA ENLACE PAGO F1', 'debit', amount=5000000)
        into = row('beta', 'ABONO TRANSFERENCIA ENLACE PAGO F1', 'credit', amount=5000000)
        self.assertEqual(match_parties([out, into]), {})
        out['description'] = 'CARGO TRANSFERENCIA ENLACE PAGO FACTURA 90210'
        into['description'] = 'ABONO TRANSFERENCIA ENLACE PAGO FACTURA 90210'
        self.assertIn(out['id'], match_parties([out, into]))

    def test_card_payment_names_the_paying_account(self):
        paid = row('card', 'CAPITAL ONE MOBILE PYMT', 'credit', amount=12345, currency='USD', reason='Card payment (from the holder’s bank)')
        paying = row('bank', 'Withdrawal ACH CAPITAL ONE TYPE: MOBILE PMT', 'debit', amount=12345, currency='USD',
                     day='2024-03-06', name='CAPITAL ONE')
        found = match_parties([paid, paying])
        self.assertEqual(found[paid['id']]['value'], 'JANE EXAMPLE / JOHN EXAMPLE · Truist Bank Share 0001')
        self.assertTrue(found[paid['id']]['own_account'])
        self.assertIn('1 day apart', found[paid['id']]['explanation'])
        # A payment that names its own bank (a fee) is not the other leg.
        paying['name'] = 'Truist'
        self.assertEqual(match_parties([paid, paying]), {})

    def test_account_with_disputed_holder_is_shown_without_a_holder(self):
        from services.financial.payment_party_matches import disputed_holders
        conflicts = [dict(field='holder_name', stored='BETA PRUEBA SA DE CV', offered='DELTA OTRA SA DE CV'),
                     dict(field='holder_name', stored='BETA PRUEBA SA DE CV', offered='DELTA OTRA SA DE CV')]
        self.assertEqual(disputed_holders('BETA PRUEBA SA DE CV', conflicts), ['DELTA OTRA SA DE CV'])
        self.assertEqual(disputed_holders('BETA PRUEBA SA DE CV', [dict(field='currency', offered='USD')]), [])
        out = row('alpha', 'CARGO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'debit')
        into = row('beta', 'ABONO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'credit')
        into['other_holders'] = ['DELTA OTRA SA DE CV']
        found = match_parties([out, into])[out['id']]
        self.assertEqual(found['value'], 'Banco Santander Mexico 65-22222222-2')
        self.assertIn('more than one holder name', found['explanation'])
        self.assertFalse(found['own_account'])

    def test_holder_prefix_must_end_on_a_word(self):
        from services.financial.payment_party_matches import _same_holder
        self.assertFalse(_same_holder('ANA', 'ANALYTICS EJEMPLO SA'))
        self.assertTrue(_same_holder('ALPHA EJEMPLO', 'ALPHA EJEMPLO SA DE CV'))

    def test_line_printing_another_case_account_names_it(self):
        from services.financial.payment_party_matches import printed_accounts
        into = row('alpha', '(NB) RECEPCION DE CUENTA: 0100000001', 'credit')
        other = row('gamma', 'ABONO TRANSFERENCIA ENLACE', 'credit', amount=1)
        found = printed_accounts([into, other])[into['id']]
        self.assertEqual(found['value'], 'ALPHA EJEMPLO SA DE CV · BBVA Mexico 0100000001')
        self.assertEqual(found['source'], 'printed_account')
        self.assertTrue(found['own_account'])
        self.assertIn('The line prints account 0100000001', found['explanation'])
        # Its own account, a number no account has, an unlabelled number and a named line name nothing.
        own = row('gamma', 'PAGO CUENTA: 0100000001', 'debit')
        self.assertEqual(printed_accounts([own]), {})
        self.assertEqual(printed_accounts([row('alpha', 'PAGO CUENTA: 9999999999', 'debit'), other]), {})
        self.assertEqual(printed_accounts([row('alpha', 'PAGO 0100000001', 'debit'), other]), {})
        self.assertEqual(printed_accounts([row('alpha', 'PAGO CUENTA: 0100000001', 'debit', name='OTRA SA'), other]), {})

    def test_printed_account_with_two_holders_is_shown_without_a_holder(self):
        from services.financial.payment_party_matches import printed_accounts
        into = row('alpha', 'RECEPCION DE CUENTA: 0100000001', 'credit')
        first = row('gamma', 'ABONO', 'credit', amount=1)
        second = dict(row('gamma', 'ABONO', 'credit', amount=2), account_id=_id(), holder='DELTA OTRA SA DE CV')
        found = printed_accounts([into, first, second])[into['id']]
        self.assertEqual(found['value'], 'BBVA Mexico 0100000001')
        self.assertIn('more than one holder name', found['explanation'])
        self.assertFalse(found['own_account'])

    def test_cash_and_bank_charges_never_match(self):
        out = row('alpha', 'RETIRO EN EFECTIVO CAJERO', 'debit', amount=1234561)
        into = row('beta', 'ABONO TRANSFERENCIA ENLACE', 'credit', amount=1234561)
        self.assertEqual(match_parties([out, into]), {})

    def test_two_accounts_at_one_unlisted_bank_are_at_one_bank(self):
        # task walk 8 Dec (T12): both statements name Kestrel Point Bank, yet the pair was graded weak because 'an
        # account has no recognisable bank'
        out = row('kp1', 'OWNER DRAW TO J EXAMPLE', 'debit', currency='USD')
        into = row('kp2', 'TRANSFER FROM EXAMPLE AUTO', 'credit', currency='USD')
        self.assertIsNone(compatible(out, into))
        self.assertEqual(compatible(out, row('nobank', 'TRANSFER FROM EXAMPLE AUTO', 'credit', currency='USD')),
                         'an account has no bank recorded')
        # a transfer inside one bank still needs the other account at that bank, now named or not
        inside = row('kp1', 'CARGO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'debit', currency='USD')
        self.assertIsNone(compatible(inside, row('kp2', 'ABONO TRANSFERENCIA ENLACE PAGO DE PRUEBA', 'credit', currency='USD')))
        self.assertEqual(compatible(row('kp1', 'CARGO TRANSFERENCIA ENLACE', 'debit', currency='USD'),
                                    row('of', 'ABONO TRANSFERENCIA ENLACE', 'credit', currency='USD')),
                         'a transfer inside one bank cannot be paid to or from another bank')

    def test_banks_in(self):
        self.assertEqual(banks_in('T17 SPEI ENVIADO BMONEX 0000001'), {'MONEX'})
        self.assertEqual(banks_in('BBVA BANCOMER'), {'BBVA'})
        self.assertEqual(banks_in('CITI TRENDS #123'), set())


class LabelViewTests(unittest.TestCase):
    def _row(self, labels=None, raw=None, description='CARGO TRANSFERENCIA ENLACE PAGO'):
        return SimpleNamespace(id=uuid.uuid4(), account_id=uuid.uuid4(), case_id=uuid.uuid4(), direction='debit',
                               description=description, counterparty_raw=raw,
                               metadata_={'investigation_labels': labels or {}}, provenance={})

    def test_match_fills_only_an_empty_other_side(self):
        from services.financial.payment_labels import payment_label_view
        matched = dict(value='BETA PRUEBA SA DE CV · Banco Santander Mexico 65-22222222-2', source='matched_payment',
                       rule='matched-payment', version='matched-payment/1', explanation='Named from the matching payment.')
        view = payment_label_view(self._row(), stored=None, matched=matched)
        self.assertEqual(view['to_name'], matched['value'])
        self.assertEqual(view['label_sources']['to_name']['source'], 'matched_payment')
        # The statement's recorded counterparty and a person's label both win.
        self.assertEqual(payment_label_view(self._row(raw='PRINTED NAME'), stored=None, matched=matched)['to_name'], 'PRINTED NAME')
        view = payment_label_view(self._row(labels={'to_name': 'Chosen Name', 'version': 1}), stored=None, matched=matched)
        self.assertEqual((view['to_name'], view['label_sources']['to_name']['source']), ('Chosen Name', 'investigator'))
        # A name the description prints wins too.
        printed = self._row(description='PAGO TRANSFERENCIA SPEI HORA 10:00:00 ENVIADO A BBVA MEXICO A LA CUENTA 012180000000000001 AL CLIENTE GAMMA EJEMPLO SA DE CV')
        self.assertEqual(payment_label_view(printed, stored=None, matched=matched)['label_sources']['to_name']['source'], 'description')

    def test_saved_label_shows_who_saved_it_and_why(self):
        from services.financial.payment_labels import payment_label_view
        row = self._row(labels={'to_name': 'GAMMA EJEMPLO SA DE CV', 'version': 1})
        row.metadata_['investigation_label_history'] = [dict(
            at='2024-05-01T10:00:00+00:00', actor_name='Example Reviewer', after={'to_name': 'GAMMA EJEMPLO SA DE CV'},
            reason='Printed on the next statement page.')]
        source = payment_label_view(row, stored=None)['label_sources']['to_name']
        self.assertEqual(source['explanation'], 'Saved by Example Reviewer on 2024-05-01. Printed on the next statement page.')
        row.metadata_['investigation_label_history'] = []
        self.assertEqual(payment_label_view(row, stored=None)['label_sources']['to_name']['explanation'], 'Saved by an investigator.')


class AskTheBankTests(unittest.TestCase):
    def test_csv_keeps_accents_and_never_runs_a_formula(self):
        from services.financial.party_requests import COLUMNS, requests_csv, _ask
        line = dict.fromkeys(COLUMNS, '')
        line.update({'Printed line': '=HYPERLINK("x") DEPÓSITO', 'Amount': '-12.50'})
        text = requests_csv([line]).decode('utf-8')
        self.assertTrue(text.startswith('\ufeffBank,'))
        self.assertIn("'=HYPERLINK", text)
        self.assertIn('DEPÓSITO', text)
        self.assertIn("'-12.50", text)
        self.assertEqual(_ask('cheque-number-only', 'debit', '* 1234'), 'Image of cheque 1234 (front and back): payee and endorsement')
        self.assertEqual(_ask(None, 'credit', 'DEPOSIT'), 'Sender name and account of this deposit')


class CoverageTests(unittest.TestCase):
    def test_matched_payment_counts_as_named(self):
        from services.financial.party_coverage import tally
        rows = [dict(id='a', case_id='c', description='XQZ 123', direction='debit', institution_name='Example Bank',
                     account_type='checking', counterparty_raw=None, labels=None)]
        self.assertEqual(tally(rows)['total']['bare'], 1)
        self.assertEqual(tally(rows, {'a'})['total']['named'], 1)


if __name__ == '__main__':
    unittest.main()


def test_other_legs_list_the_ambiguous_and_the_far_candidates_graded_and_never_name_them():
    """lx-matchgrades C: an unnamed payment with two possible other legs is left unnamed by match_parties (as
    before), and other_leg_candidates lists both, plus one 20 days away, each graded with its reasons."""
    from datetime import date as _d
    from unittest.mock import MagicMock, patch
    from services.financial import payment_party_matches as P
    base = dict(currency='MXN', amount_minor=1234567, ordering_date_source='transaction', posted_date=None,
                value_date=None, effective_date=None, reason='', other_holders=[], name=None,
                description='SPEI ENVIADO', identifier='1234567890', institution='BBVA Mexico')
    rows = [
        dict(base, id='00000000-0000-0000-0000-000000000001', account_id='00000000-0000-0000-0000-0000000000a1',
             source_document_id='00000000-0000-0000-0000-0000000000d1', direction='debit', holder='ALPHA ONE SA',
             ordering_date=_d(2024, 3, 1), transaction_date=_d(2024, 3, 1)),
        dict(base, id='00000000-0000-0000-0000-000000000002', account_id='00000000-0000-0000-0000-0000000000a2',
             source_document_id='00000000-0000-0000-0000-0000000000d2', direction='credit', holder='BRAVO DOS',
             institution='Santander', ordering_date=_d(2024, 3, 1), transaction_date=_d(2024, 3, 1),
             description='SPEI RECIBIDO'),
        dict(base, id='00000000-0000-0000-0000-000000000003', account_id='00000000-0000-0000-0000-0000000000a3',
             source_document_id='00000000-0000-0000-0000-0000000000d3', direction='credit', holder='CHARLIE TRES',
             institution='Santander', ordering_date=_d(2024, 3, 2), transaction_date=_d(2024, 3, 2),
             description='SPEI RECIBIDO'),
        dict(base, id='00000000-0000-0000-0000-000000000004', account_id='00000000-0000-0000-0000-0000000000a4',
             source_document_id='00000000-0000-0000-0000-0000000000d4', direction='credit', holder='DELTA CUATRO',
             institution='Santander', ordering_date=_d(2024, 3, 21), transaction_date=_d(2024, 3, 21),
             description='SPEI RECIBIDO'),
    ]
    assert P.match_parties(rows) == {}  # ambiguous: two legs within 3 days, nothing named (unchanged)
    session = MagicMock()
    session.execute.return_value.first.return_value = ('MXN', 1234567)
    with patch.object(P, 'case_rows', return_value=rows):
        out = P.other_leg_candidates(session, 'case', rows[0]['id'])
    assert out['named_from'] is None
    got = [(c['transaction_id'][-1], c['gap_days'], c['level']) for c in out['candidates']]
    assert got == [('2', 0, 'weak'), ('3', 1, 'weak'), ('4', 20, 'weak')]
    assert out['by_level'] == {'strong': 0, 'moderate': 0, 'weak': 3, 'faint': 0}
    assert all(c['reasons']['match'] and not c['is_the_named_leg'] for c in out['candidates'])
    assert '20 days apart' in out['candidates'][2]['reasons']['match']
