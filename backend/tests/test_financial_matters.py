"""Whose money a case is about (fraud plan U1): matters a person builds, and Loupe's suggestions for them.

Every name, bank and address here is invented for the test. The rules are general: no rule may name a bank or a
person of the known-answer cases (test_no_rule_names_a_known_answer_case)."""
import re
import unittest
from unittest import mock
import uuid
from datetime import date
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import select

from postgres.base import Base
from postgres.models.evidence import EvidenceFile
from postgres.models.financial import AdjudicationEvent, FinancialAccount
from postgres.models.financial_matters import FinancialMatter, FinancialMatterBuild, FinancialMatterSuggestion
from services.financial import matter_suggestions as S
from services.financial import matters as M
from services.financial.decisions import Actor
from tests.test_financial_duplicates import DuplicateTestCase


def account(id, holder, institution='Example Bank', number='1111 2222 3333', account_type='checking'):
    return dict(id=id, holder_as_recorded=holder, institution=institution, identifier_as_printed=number,
                account_type=account_type, effective_holder_parties=[])


def statement(account_id, lines, start='2025-01-01', holder=None, doc=None):
    return dict(source_document_id=doc or str(uuid.uuid4()), evidence_file_id=None, account_id=account_id, holder=holder,
                period_start=start, period_end=start[:8] + '28', lines=[dict(text=t, page=1) for t in lines])


def row(account_id, description, minor, direction='debit', day='2025-03-03'):
    return dict(key=str(uuid.uuid4()), chronology_date=day, amount_minor=minor, currency='USD', direction=direction,
                description=description, account_id=account_id, account_label='acct', source_document_id=str(uuid.uuid4()),
                locator=dict(kind='page_only', page=2), proof_class='p2')


A, B, C = 'a' * 8, 'b' * 8, 'c' * 8


class NameReadingTests(unittest.TestCase):
    def test_person_forms_are_full_name_and_initial_with_surname(self):
        key, forms = S.name_forms('Mara Quill (example)')
        self.assertEqual(key, 'MARA QUILL')
        self.assertIn(('M QUILL', 'initial and surname'), forms)
        self.assertEqual(S.find_form(forms, 'ONLINE TRANSFER TO M QUILL XXXX4321'), ('M QUILL', 'initial and surname'))
        self.assertIsNone(S.find_form(forms, 'ONLINE TRANSFER TO M QUILLON'))

    def test_business_form_stops_at_the_legal_form(self):
        self.assertEqual(S.name_forms('Fernhill Advisory LLC')[1], [('FERNHILL ADVISORY', 'business name')])

    def test_joint_holders_split_only_between_people(self):
        self.assertEqual(S.split_holders('Ann Byrd and Tom Hale'), ['Ann Byrd', 'Tom Hale'])
        self.assertEqual(S.split_holders('Account holders: Ann Byrd & Tom Hale'), ['Ann Byrd', 'Tom Hale'])
        self.assertEqual(S.split_holders('Kestrel Power and Light Co'), ['Kestrel Power and Light Co'])

    def test_street_addresses_compare_by_number_and_street(self):
        self.assertEqual(S.street_address('14 Fern Court, Suite B, Oakham, OH 43002')[0], S.street_address('14 Fern Ct, Oakham')[0])
        self.assertNotEqual(S.street_address('14 Fern Court')[0], S.street_address('16 Fern Court')[0])
        self.assertIsNone(S.street_address('Statement period: March 1 to March 31'))
        self.assertEqual(S.care_of('c/o Tom Hale, 9 Mill Lane, Oakham'), 'TOM HALE')

    def test_receiver_name_is_read_after_indn(self):
        self.assertEqual(S.receiver_name('ACH CREDIT ACME FOODS PAYROLL INDN T VOSS'), 'T VOSS')
        self.assertEqual(S.receiver_name('ACH CREDIT ACME FOODS PAYROLL INDN T VOSS CO ID 99881'), 'T VOSS')
        self.assertIsNone(S.receiver_name('ACH CREDIT ACME FOODS PAYROLL'))


class RuleTests(unittest.TestCase):
    def run_rules(self, accounts, statements=(), rows=()):
        return S.suggest(list(accounts), list(statements), list(rows))

    def test_a_payee_who_holds_another_account_is_suggested_as_trusted(self):
        found = self.run_rules([account(A, 'Ruth Lowe'), account(B, 'Mara Quill', number='9999 8888 4321')],
                               rows=[row(A, 'ONLINE TRANSFER TO M QUILL XXXX4321', 50000),
                                     row(A, 'ONLINE TRANSFER TO M QUILL XXXX4321', 70000)])
        self.assertEqual([s['rule_id'] for s in found], ['payee_holds_account'])
        evidence = found[0]['evidence']
        self.assertEqual((evidence['line_count'], evidence['totals']), (2, {'USD': 120000}))
        self.assertEqual(evidence['proposal']['role'], 'trusted')
        self.assertTrue(any('ends 4321' in r for r in evidence['reasons']))
        self.assertTrue(any('more than one person' in r for r in evidence['reasons']))
        self.assertIn('1,200.00', found[0]['summary'])

    def test_honest_payments_suggest_nothing(self):
        accounts = [account(A, 'Ruth Lowe'), account(B, 'Ruth Lowe', number='9999 8888 4321'), account(C, 'Mara Quill')]
        found = self.run_rules(accounts, rows=[
            row(A, 'ONLINE TRANSFER TO R LOWE XXXX4321', 50000),        # her own other account
            row(A, 'ONLINE TRANSFER TO M QUILLON', 50000),              # a different name
            row(A, 'ONLINE TRANSFER FROM M QUILL', 50000, 'credit'),    # money in, not a payment to her
        ])
        self.assertEqual(found, [])

    def test_a_business_payee_is_proposed_as_who_else_benefited(self):
        found = self.run_rules([account(A, 'Ruth Lowe'), account(B, 'Fernhill Advisory LLC')],
                               rows=[row(A, 'ACH DEBIT FERNHILL ADVISORY LLC INV', 245000)])
        self.assertEqual(found[0]['evidence']['proposal']['role'], 'beneficiary')

    def test_two_holders_at_one_street_are_suggested(self):
        found = self.run_rules([account(A, 'Ruth Lowe'), account(B, 'Fernhill Advisory LLC')], statements=[
            statement(A, ['Example Bank', 'Account holder: Ruth Lowe', '14 Fern Court, Oakham, OH 43002']),
            statement(B, ['Example Bank', 'Account holder: Fernhill Advisory LLC', '14 Fern Court, Suite B, Oakham, OH 43002'])])
        self.assertEqual([s['rule_id'] for s in found], ['shared_address'])
        self.assertEqual(len(found[0]['evidence']['pages']), 2)

    def test_different_streets_or_the_same_holder_suggest_nothing(self):
        found = self.run_rules([account(A, 'Ruth Lowe'), account(B, 'Mara Quill'), account(C, 'Ruth Lowe')], statements=[
            statement(A, ['Account holder: Ruth Lowe', '14 Fern Court, Oakham']),
            statement(B, ['Account holder: Mara Quill', '16 Fern Court, Oakham']),
            statement(C, ['Account holder: Ruth Lowe', '14 Fern Court, Oakham'])])
        self.assertEqual(found, [])

    def test_statements_moving_to_another_holders_address_are_suggested_once(self):
        found = self.run_rules([account(A, 'Ruth Lowe'), account(B, 'Tom Hale')], statements=[
            statement(A, ['Account holder: Ruth Lowe', '27 Elm Row, Oakham'], start='2025-04-01'),
            statement(A, ['Account holder: Ruth Lowe', 'c/o Tom Hale, 9 Mill Lane, Hadfield'], start='2025-06-01'),
            statement(B, ['Account holder: Tom Hale', '9 Mill Lane, Hadfield'], start='2025-01-01')])
        self.assertEqual([s['rule_id'] for s in found], ['address_moved'])
        self.assertIn('From June 2025', found[0]['summary'])
        self.assertIn('Tom Hale prints', found[0]['summary'])
        self.assertEqual(len(found[0]['evidence']['pages']), 3)

    def test_a_credit_naming_someone_else_as_receiver_is_suggested(self):
        found = self.run_rules([account(A, 'Ruth Lowe')], rows=[
            row(A, 'ACH CREDIT ACME FOODS PAYROLL INDN T VOSS', 174000, 'credit'),
            row(A, 'ACH CREDIT ACME FOODS PAYROLL INDN R LOWE', 161240, 'credit')])
        self.assertEqual([s['rule_id'] for s in found], ['credit_other_name'])
        self.assertEqual(found[0]['evidence']['line_count'], 1)
        self.assertIn('T VOSS', found[0]['summary'])

    def test_a_joint_account_is_suggested_as_held_in_several_names(self):
        found = self.run_rules([account(A, 'Ann Byrd and Tom Hale'), account(B, 'Ann Byrd'),
                                account(C, 'Kestrel Power and Light Co')])
        self.assertEqual([s['rule_id'] for s in found], ['joint_holders'])
        self.assertEqual(found[0]['evidence']['proposal'], dict(kind='account_kind', account_id=A, account_kind='joint'))
        self.assertTrue(any('Ann Byrd also holds' in r for r in found[0]['evidence']['reasons']))

    def test_client_money_wording_is_suggested_and_a_trust_bank_is_not(self):
        found = self.run_rules([account(A, 'Hale Law PLLC IOLTA Client Trust Account'),
                                account(B, 'Ruth Lowe', institution='Oakham Trust Company')],
                               statements=[statement(B, ['Oakham Trust Company', 'Personal checking statement'])])
        self.assertEqual([(s['rule_id'], s['evidence']['proposal']['account_id']) for s in found], [('client_money_wording', A)])

    def test_every_suggestion_says_it_is_not_counted_until_confirmed(self):
        found = self.run_rules([account(A, 'Ann Byrd and Tom Hale')])
        self.assertIn('not counted anywhere until you confirm it', found[0]['evidence']['limitation'])

    def test_no_rule_names_a_known_answer_case(self):
        source = Path(S.__file__).read_text().upper() + Path(M.__file__).read_text().upper()
        for word in ('COPPERLINE', 'NORTHGATE', 'RIVERBEND', 'TALLOWMERE', 'GRANITE RIDGE', 'LAKEMONT', 'HARROW', 'PRENTISS',
                     'VARGA', 'ABELARD', 'MARSH', 'BRENNAN', 'LMS CONSULTING', 'FOUNDRY', 'ALDER COURT', 'LINDEN'):
            self.assertNotIn(word, source, word)

    def test_no_em_dash_in_any_sentence(self):
        source = Path(S.__file__).read_text() + Path(M.__file__).read_text()
        self.assertNotIn('—', source)


class MatterBase(DuplicateTestCase):
    def setUp(self):
        super().setUp()
        Base.metadata.create_all(self.engine, tables=[FinancialMatter.__table__, FinancialMatterSuggestion.__table__,
                                                      FinancialMatterBuild.__table__])
        self.file = EvidenceFile(id=uuid.uuid4(), case_id=self.case.id, original_filename='power-of-attorney.pdf',
                                 stored_path='/x', size=1, sha256='0' * 64)
        self.other_file = EvidenceFile(id=uuid.uuid4(), case_id=self.other_case.id, original_filename='elsewhere.pdf',
                                       stored_path='/y', size=1, sha256='1' * 64)
        self.db.add_all([self.file, self.other_file])
        self.db.commit()

    def new(self):
        return M.create_matter(self.db, case_id=self.case.id, request=M.NewMatter(), actor=self.actor)

    def change(self, matter, actor=None, **kw):
        return M.change_matter(self.db, case_id=self.case.id, matter_id=uuid.UUID(matter['id']),
                               request=M.MatterChange(expected_revision=matter['revision'], reason='From the instrument', **kw),
                               actor=actor or self.actor)

    def events(self):
        return list(self.db.scalars(select(AdjudicationEvent).where(AdjudicationEvent.subject_type == 'matter')
                                    .order_by(AdjudicationEvent.subject_sequence)))



class MatterTests(MatterBase):
    def test_a_matter_is_built_from_decisions_and_keeps_its_history(self):
        matter = self.new()
        self.assertNotIn('relationship', matter)
        matter = self.change(matter, add_role=M.RoleInput(role='owner', party=M.PartyChoice(name='Ruth Lowe')))
        matter = self.change(matter, add_role=M.RoleInput(role='trusted', party=M.PartyChoice(name='Tom Hale'), label='agent'))
        role = next(r for r in matter['roles'] if r['role'] == 'trusted')
        self.assertEqual((role['set_by'], role['basis']), ('Investigator', 'investigator_knowledge'))
        matter = self.change(matter, remove_role=uuid.UUID(role['id']))
        self.assertEqual([r['party']['name'] for r in matter['roles']], ['Ruth Lowe'])
        self.assertEqual([e.decision for e in self.events()], ['set_matter'] * 3)
        self.assertEqual(len(matter['history']), 3)
        self.assertEqual(matter['history'][1]['after'][-1]['party']['name'], 'Tom Hale')  # the removed role stays in history
        listed = M.list_matters(self.db, case_id=self.case.id)['matters']
        self.assertEqual(listed[0]['roles'], matter['roles'])

    def test_a_stale_revision_is_refused(self):
        matter = self.new()
        self.change(matter, title='Care of Ruth Lowe')
        with self.assertRaises(M.MatterError) as caught:
            self.change(matter, title='Another title')
        self.assertEqual(caught.exception.status_code, 409)

    def test_an_authority_item_needs_its_document_or_not_in_the_production(self):
        with self.assertRaises(ValidationError):
            M.AuthorityInput(kind='dates', date_from=date(2025, 3, 14))
        matter = self.new()
        matter = self.change(matter, add_authority=M.AuthorityInput(
            kind='dates', date_from=date(2025, 3, 14), what='power of attorney signed',
            source=M.PageSource(evidence_file_id=self.file.id, page=1)))
        item = matter['authority'][0]
        self.assertEqual((item['source']['file'], item['source']['page'], item['not_in_production']), ('power-of-attorney.pdf', 1, False))
        matter = self.change(matter, add_authority=M.AuthorityInput(kind='allowed_gifts', habit_before_date=True, not_in_production=True))
        self.assertTrue(matter['authority'][1]['not_in_production'])
        with self.assertRaises(M.MatterError) as caught:
            self.change(matter, add_authority=M.AuthorityInput(kind='approval_limit', amount_minor=250000, currency='USD',
                                                               source=M.PageSource(evidence_file_id=self.other_file.id, page=1)))
        self.assertEqual(caught.exception.status_code, 404)

    def test_amounts_are_whole_minor_units(self):
        with self.assertRaises(ValidationError):
            M.AuthorityInput(kind='allowed_pay', amount_minor=400.0, currency='USD', cadence='monthly', not_in_production=True)

    def test_only_a_person_writes_a_matter(self):
        matter = self.new()
        model = Actor(name='Claude (for Investigator)', email=self.user.email, user_id=self.user.id,
                      origin=dict(kind='model', model='Claude', for_name='Investigator', citation={}))
        with self.assertRaises(M.MatterError) as caught:
            self.change(matter, actor=model, title='Set by a model')
        self.assertEqual(caught.exception.status_code, 403)

    def check(self, matter, key):
        return next(t for t in matter['tests']['tests'] if t['key'] == key)

    def test_a_fact_switches_its_check_on_and_removing_it_switches_it_off(self):
        matter = self.new()
        self.assertTrue(all(t['on'] for t in matter['tests']['tests'] if t['group'] == 'every'))
        self.assertFalse(any(t['on'] for t in matter['tests']['tests'] if t['group'] == 'fact'))
        limit = self.check(matter, 'under_limit')
        self.assertEqual((limit['on'], limit['facts'], limit['switched_by']), (False, [], 'an approval limit'))
        matter = self.change(matter, add_authority=M.AuthorityInput(kind='approval_limit', amount_minor=250000, currency='USD',
                                                                    source=M.PageSource(evidence_file_id=self.file.id, page=2)))
        limit = self.check(matter, 'under_limit')
        self.assertTrue(limit['on'])
        self.assertEqual(limit['facts'][0]['text'], 'Approval limit 2,500.00')
        self.assertEqual((limit['facts'][0]['source']['file'], limit['facts'][0]['source']['page']), ('power-of-attorney.pdf', 2))
        matter = self.change(matter, remove_authority=uuid.UUID(matter['authority'][0]['id']))
        self.assertFalse(self.check(matter, 'under_limit')['on'])

    def test_a_fact_marked_not_in_the_production_switches_nothing_on(self):
        matter = self.change(self.new(), add_authority=M.AuthorityInput(kind='allowed_gifts', habit_before_date=True,
                                                                        not_in_production=True))
        self.assertFalse(self.check(matter, 'gifts')['on'])

    def test_account_facts_switch_on_the_joint_and_several_owners_checks(self):
        matter = self.new()
        matter = self.change(matter, account_kind=M.AccountKindInput(account_id=self.account.id, kind='joint'))
        self.assertTrue(self.check(matter, 'contribution')['on'])
        self.assertFalse(self.check(matter, 'owed')['on'])
        self.assertIn('held in several names', self.check(matter, 'contribution')['facts'][0]['text'])
        matter = self.change(matter, account_kind=M.AccountKindInput(account_id=self.account.id, kind='pooled'))
        self.assertEqual((self.check(matter, 'contribution')['on'], self.check(matter, 'owed')['on']), (False, True))
        matter = self.change(matter, account_kind=M.AccountKindInput(account_id=self.account.id, kind=None))
        self.assertFalse(self.check(matter, 'owed')['on'])

    def test_a_joint_or_pooled_account_holds_the_owners_money_for_every_check(self):
        """Plan rule 6: money in a joint account, or an account holding several people's money, stays the owner's.
        A case whose owner money sits only in such an account (a client trust account) needs no other owner account."""
        for kind in ('joint', 'pooled', 'owner'):
            matter = self.change(self.new(), account_kind=M.AccountKindInput(account_id=self.account.id, kind=kind))
            self.assertNotIn("the owner's accounts", self.check(matter, 'cash')['missing'], kind)
        matter = self.change(self.new(), account_kind=M.AccountKindInput(account_id=self.account.id, kind='trusted_own'))
        self.assertIn("the owner's accounts", self.check(matter, 'cash')['missing'])

    def test_a_dates_item_switches_after_end_on_only_with_an_end_date(self):
        matter = self.change(self.new(), add_authority=M.AuthorityInput(
            kind='dates', date_from=date(2025, 3, 14), source=M.PageSource(evidence_file_id=self.file.id, page=1)))
        self.assertFalse(self.check(matter, 'after_end')['on'])
        self.assertEqual(self.check(matter, 'before_after')['missing'], ["the owner's accounts"])
        matter = self.change(matter, add_authority=M.AuthorityInput(
            kind='dates', date_to=date(2025, 11, 1), source=M.PageSource(evidence_file_id=self.file.id, page=3)))
        self.assertTrue(self.check(matter, 'after_end')['on'])

    def test_a_relationship_is_no_longer_accepted(self):
        with self.assertRaises(ValidationError):
            M.NewMatter(relationship='care')
        with self.assertRaises(ValidationError):
            M.MatterChange(expected_revision=0, reason='x', relationship='employer')
        self.assertNotIn('relationships', M.list_matters(self.db, case_id=self.case.id)['choices'])

    def test_no_code_path_reads_the_relationship(self):
        """A matter that stored a relationship before it was removed keeps it in its history; its checks are exactly
        those of the same matter without one."""
        from services.financial.decisions import record
        plain = self.new()
        old = self.new()
        matter_row = self.db.get(FinancialMatter, uuid.UUID(old['id']))
        record(self.db, case_id=self.case.id, subject=matter_row, subject_type=M.AdjudicationSubject.matter,
               decision=M.AdjudicationDecision.set_matter, reason='Started a matter', actor=self.actor,
               before={'relationship': None}, after={'relationship': dict(kind='employer', set_by='Investigator')})
        self.db.commit()
        listed = {m['id']: m for m in M.list_matters(self.db, case_id=self.case.id)['matters']}
        self.assertEqual(listed[old['id']]['tests'], listed[plain['id']]['tests'])
        self.assertNotIn('relationship', listed[old['id']])
        self.assertEqual(listed[old['id']]['history'][0]['after']['kind'], 'employer')  # kept in history
        # No module reads a matter's relationship: only the replay names the part, to keep the history whole.
        root = Path(M.__file__).resolve().parents[2]
        readers = []
        for path in list((root / 'services').rglob('*.py')) + list((root / 'routers').rglob('*.py')):
            text = path.read_text(errors='replace')
            if re.search(r"\[['\"]relationship['\"]\]|\.get\(['\"]relationship['\"]|relationship_label|RELATIONSHIP_TESTS", text):
                if path.name in ('matters.py', 'matter_brief.py', 'matter_suggestions.py', 'financial_matters.py'):
                    readers.append(path.name)
        self.assertEqual(readers, [])

    def test_account_kinds_are_recorded_per_account(self):
        matter = self.new()
        matter = self.change(matter, account_kind=M.AccountKindInput(account_id=self.account.id, kind='owner'))
        self.assertEqual([(a['account_id'], a['kind']) for a in matter['accounts']], [(str(self.account.id), 'owner')])
        matter = self.change(matter, account_kind=M.AccountKindInput(account_id=self.account.id, kind=None))
        self.assertEqual(matter['accounts'], [])
        with self.assertRaises(M.MatterError):
            self.change(matter, account_kind=M.AccountKindInput(account_id=self.other_account.id, kind='owner'))


class SuggestionStorageTests(MatterBase):
    def gatherer(self, found_rows):
        accounts = [account(str(self.account.id), 'Ruth Lowe'), account(B, 'Mara Quill', number='9999 8888 4321'),
                    account(C, 'Ann Byrd and Tom Hale')]
        return lambda session, case_id: (accounts, [], found_rows, None)

    def build(self, found_rows, force=True):
        S.build(self.db, case_id=self.case.id, force=force, gatherer=self.gatherer(found_rows))
        self.db.commit()
        return {r.rule_id: r for r in self.db.scalars(select(FinancialMatterSuggestion))}

    def test_a_rejected_suggestion_stays_rejected_and_one_no_longer_found_is_kept(self):
        rows = [row(str(self.account.id), 'ONLINE TRANSFER TO M QUILL XXXX4321', 50000)]
        built = self.build(rows)
        self.assertEqual({r: s.status for r, s in built.items()}, {'payee_holds_account': 'open', 'joint_holders': 'open'})
        S.reject(self.db, case_id=self.case.id, suggestion_id=built['joint_holders'].id, actor=self.actor, reason='Checked')
        built = self.build(rows)
        self.assertEqual(built['joint_holders'].status, 'rejected')
        built = self.build([])
        self.assertEqual(built['payee_holds_account'].status, 'gone')
        built = self.build(rows)
        self.assertEqual(built['payee_holds_account'].status, 'open')
        self.assertEqual(self.db.scalar(select(FinancialMatterSuggestion).where(
            FinancialMatterSuggestion.rule_id == 'joint_holders')).evidence['history'][0]['by'], 'Investigator')

    def test_an_unchanged_ledger_is_not_rebuilt(self):
        self.build([])
        calls = []
        S.build(self.db, case_id=self.case.id, gatherer=lambda s, c: calls.append(1))
        self.assertEqual(calls, [])

    def test_confirming_writes_the_persons_decision_into_the_matter(self):
        built = self.build([row(str(self.account.id), 'ONLINE TRANSFER TO M QUILL XXXX4321', 50000)])
        matter = self.new()
        self.assertEqual(matter['roles'], [])  # nothing exists that a person did not set
        result = S.confirm(self.db, case_id=self.case.id, suggestion_id=built['payee_holds_account'].id,
                           matter_id=uuid.UUID(matter['id']), actor=self.actor)
        self.assertEqual(result['status'], 'confirmed')
        matter = M.list_matters(self.db, case_id=self.case.id)['matters'][0]
        role = matter['roles'][0]
        self.assertEqual((role['role'], role['party']['name'], role['basis'], role['set_by']),
                         ('trusted', 'Mara Quill', 'suggestion', 'Investigator'))
        self.assertEqual(matter['history'][-1]['reason_kind'], 'standard')
        self.assertEqual(result['adjudication_id'], matter['history'][-1]['id'])
        S.confirm(self.db, case_id=self.case.id, suggestion_id=built['joint_holders'].id,
                  matter_id=uuid.UUID(matter['id']), actor=self.actor)
        matter = M.list_matters(self.db, case_id=self.case.id)['matters'][0]
        self.assertEqual([(a['account_id'], a['kind']) for a in matter['accounts']], [(C, 'joint')])
        with self.assertRaises(S.SuggestionError):
            S.confirm(self.db, case_id=self.case.id, suggestion_id=built['joint_holders'].id,
                      matter_id=uuid.UUID(matter['id']), actor=self.actor)

    def test_a_model_cannot_confirm_a_suggestion(self):
        built = self.build([])
        matter = self.new()
        model = Actor(name='Claude (for Investigator)', email=self.user.email, user_id=self.user.id,
                      origin=dict(kind='model', model='Claude', for_name='Investigator', citation={}))
        with self.assertRaises(M.MatterError):
            S.confirm(self.db, case_id=self.case.id, suggestion_id=built['joint_holders'].id,
                      matter_id=uuid.UUID(matter['id']), actor=model)
        self.assertEqual(self.db.get(FinancialMatterSuggestion, built['joint_holders'].id).status, 'open')


class CurrentPaymentsTests(DuplicateTestCase):
    def test_only_corrected_values_are_read(self):
        from postgres.models.financial import FinancialStatementPeriod, FinancialTransaction
        document = self.make_copy(rows=((400_00, 'aa'), (20_00, 'bb')))
        period = self.db.scalar(select(FinancialStatementPeriod).where(FinancialStatementPeriod.source_document_id == document.id))
        original = self.db.scalar(select(FinancialTransaction).where(FinancialTransaction.amount_minor == 400_00))
        replacement = self.add_row(period, document, amount=450_00, content_hash='cc' * 32)
        original.ledger_status, original.superseded_by_id = 'superseded', replacement.id
        self.db.commit()
        amounts = sorted(r['amount_minor'] for r in S.current_payments(self.db, self.case.id))
        self.assertEqual(amounts, [20_00, 450_00])


if __name__ == '__main__':
    unittest.main()


class CaseListsTests(MatterBase):
    def test_the_matters_carry_the_cases_own_accounts_without_the_directory(self):
        listed = M.list_matters(self.db, case_id=self.case.id)['case_accounts']
        ids = [a['id'] for a in listed['accounts']]
        self.assertIn(str(self.account.id), ids)
        self.assertEqual((listed['total'], listed['shown']), (len(ids), len(ids)))
        other = M.list_matters(self.db, case_id=self.other_case.id)['case_accounts']
        self.assertNotIn(str(self.account.id), [a['id'] for a in other['accounts']])

    def test_a_clipped_account_list_says_so(self):
        with mock.patch.object(M, 'MAX_LISTED_ACCOUNTS', 0):
            listed = M.case_accounts(self.db, self.case.id)
        self.assertEqual(listed['shown'], 0)
        self.assertGreaterEqual(listed['total'], 1)

    def test_parties_are_listed_by_id_and_name(self):
        found = M.list_parties(self.db, case_id=self.case.id)
        self.assertEqual(found['case_id'], str(self.case.id))
        self.assertTrue(all(set(p) == {'id', 'name'} for p in found['parties']))
