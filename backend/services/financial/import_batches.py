"""Case-scoped folder batches. Preparation and imports survive browser navigation."""
import asyncio
import json
import logging
import os
import re
import time
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4, uuid5
from types import SimpleNamespace
from sqlalchemy import func, select, update
from pydantic import ValidationError
from postgres.models.financial_import_batches import FinancialImportBatch as Batch, FinancialImportBatchItem as Item, FinancialImportOperation as Operation
from postgres.models.evidence import EvidenceFile
from services.financial.pdf_candidates import PdfMappingError, _digest
from services.financial.decisions import Actor
from services.process_shutdown import shutdown_requested
from services.financial.evidence_intake import resolve_financial_selection, prepare_existing_financial_file
from services.financial.statement_import import read_statement_import, StatementImportRequest, check_import_request, confirm_statement_import, _date_roles, _primary_date_role
from services.financial.review_arithmetic import check_proposed_rows, arithmetic_problems, accepted_difference
from services.financial.model_work import actor_record, origin_field, origin_of

log = logging.getLogger(__name__)
TERMINAL_FILES = {'checked', 'error'}
REVIEW_MODEL = 'reconciled-statement-v1'
IMPORTS_PER_TURN = 4
FILES_PER_TURN = 4
TURN_SECONDS = 30


def batch_for(session, case_id, batch_id, lock=False):
    query = select(Batch).where(Batch.id == batch_id, Batch.case_id == case_id)
    batch = session.scalar(query.with_for_update() if lock else query)
    if batch is None:
        raise PdfMappingError('Financial processing batch not found in this case.', 404)
    if batch.status == 'removed':
        raise PdfMappingError('This batch was removed. Return to statement files to start a fresh batch.', 409)
    return batch


def create_batch(session, *, case_id, request_id, file_ids, folder_ids, actor, start_new=False):
    from services.case_row_lock import lock_case_row
    lock_case_row(session, case_id).all()
    selection = resolve_financial_selection(session, case_id=case_id, file_ids=file_ids, folder_ids=folder_ids)
    existing = session.get(Batch, request_id)
    if existing:
        if existing.status == 'removed':
            raise PdfMappingError('This batch was removed. Start a new preparation run.', 409)
        if existing.case_id != case_id or existing.created_by != actor.user_id:
            raise PdfMappingError('This request belongs to another batch.', 409)
        from services.financial.source_lineage import lineage_id
        existing_files = session.scalars(select(EvidenceFile).where(EvidenceFile.case_id == case_id,
            EvidenceFile.id.in_([UUID(f['source_id']) for f in existing.files])))
        if {lineage_id(f) for f in existing_files} != {f['root_file_id'] for f in selection['files']}:
            raise PdfMappingError('The selection changed. Start a new batch for these files.', 409)
        return existing.id
    if not selection['files']:
        if selection['skipped_removed']:
            raise PdfMappingError('Every PDF in this selection was removed from Financial. Restore them, or choose the '
                                  'files themselves, to read them again.', 422)
        raise PdfMappingError('No PDF files were found in this selection.', 422)
    selected_ids = {f['id'] for f in selection['files']}
    if not any(f.get('financial_removed') for f in selection['files']):
        # Preparing an unchanged selection resumes the existing work, including
        # its corrections, choices and import receipts. An explicit new reading
        # has new evidence IDs and therefore gets a fresh preparation.
        for previous in session.scalars(select(Batch).where(Batch.case_id == case_id,
                Batch.status != 'removed').order_by(Batch.created_at.desc(), Batch.id)):
            if any(f.get('standalone_import') for f in previous.files):
                continue  # A single accepted period is not a whole-file selection.
            if {f['file_id'] for f in previous.files} == selected_ids:
                return previous.id
        if not start_new:
            # Files already in an unfinished batch continue that batch by
            # default; a fresh preparation of the same files is an explicit choice.
            from services.financial.batch_selection_preview import open_batches
            covering = [b for b in open_batches(session, case_id, {str(i) for i in selected_ids}) if b['covers_selection']]
            if covering:
                return UUID(covering[0]['id'])
    session.add(Batch(id=request_id, case_id=case_id, created_by=actor.user_id, status='preparing',
        actor=dict(name=actor.name, email=actor.email, user_id=str(actor.user_id), **origin_field(actor)),
        files=[dict(source_id=f['id'], file_id=f['id'], filename=f['original_filename'],
                    expected_revision=f['financial_visibility_revision'], status='waiting') for f in selection['files']]))
    session.commit()
    return request_id


def initial_request(proposal):
    metadata = proposal['metadata']
    # A closing-only statement's printed closing date, and a start that its
    # source establishes, fill only dates the printed header left empty.
    dates = proposal.get('period_dates') or {}
    # A movement query trimmed where a saved statement already counts its days (statement_overlap_trim).
    trim = proposal.get('overlap_trim') if (proposal.get('overlap_trim') or {}).get('status') == 'trimmed' else {}
    return dict(expected_revision=proposal['revision'], statement_id=proposal.get('statement_id'),
        currency=proposal['currency'], holder=metadata.get('holder',''), account_number=metadata.get('account_number',''),
        institution=metadata.get('institution',''),
        period_start=trim.get('period_start') or metadata.get('period_start','') or dates.get('period_start') or '',
        period_end=trim.get('period_end') or metadata.get('period_end','') or dates.get('period_end') or '',
        rows=[dict(id=r['id'], excluded=r['excluded'], date=r['fields'].get('date') or r['fields'].get('booking_date') or r['fields'].get('value_date') or '',
            date_unprinted=r['fields'].get('date_basis') == 'statement_end_ordering_only',
            date_values={role:r['fields'].get(role,'') for role in _date_roles(r['fields']) if role != _primary_date_role(r['fields'])},
            description=r['fields'].get('description',''), counterparty=r['fields'].get('counterparty',''),
            amount_minor=r['fields'].get('amount_minor') or ('0' if r['excluded'] else ''), direction=r['fields'].get('direction'),
            balance_minor=r['fields'].get('balance'), reason=r.get('assignment_reason') or r.get('covered_reason') or '')
            for r in proposal['rows']])


# Statement details kept from corrections saved on an earlier reading; rows
# are never carried over, their ids belong to the earlier reading.
EARLIER_READING_FIELDS = ('holder', 'account_number', 'institution', 'period_start', 'period_end')
EARLIER_READING_MESSAGE = ('Your saved corrections were made on an earlier reading of this statement, and it has been '
                           'read again since. They are not applied to the new reading. Check its rows against the PDF '
                           'and save the statement again.')


def assess(proposal, request=None):
    """Preparation remains saveable; ledger admission requires reconciliation."""
    problems = []
    can_import = True
    raw = request or initial_request(proposal)
    earlier_reading = False
    if request and request.get('expected_revision') and request['expected_revision'] != proposal['revision']:
        # Corrections saved on an earlier reading whose rows the new reading no
        # longer has. Checking them against the new rows used to fail with a
        # misleading message ('A manually added transaction needs a page'):
        # the new reading is checked as read, with the saved statement
        # details, and held until the investigator saves a review of it.
        from services.financial.review_upgrade import upgrade_request
        upgraded = upgrade_request(request, proposal)
        if upgraded is not None:
            raw = upgraded
        else:
            earlier_reading = True
            raw = {**initial_request(proposal), **{key: request[key] for key in EARLIER_READING_FIELDS
                                                   if str(request.get(key) or '').strip()}}
    rows = proposal['rows']
    current = proposal.get('current_import')
    if proposal.get('document_review'):
        can_import = False
        problems.append(dict(message='This is a receipt or payment document. Open its document review.', row_id=None))
    if proposal.get('reading_failure'):
        can_import = False
        problems.append(dict(message=proposal['reading_failure'], row_id=None))
    printed_copies = proposal.get('printed_copies')
    if printed_copies and not printed_copies['identical'] and not (raw.get('coverage_review_reason') or '').strip():
        # Never pick one printing silently when their money differs.
        can_import = False
        problems.append(dict(kind='printed_copies', row_id=None, message=(
            'This statement period is printed more than once in this PDF and the printed copies read differently. '
            'Compare the copies in the PDF before importing either.')))
    recovery = proposal.get('review_recovery')
    if recovery and recovery['required'] and not recovery['acknowledged']:
        problems.append(dict(message='Compare the earlier saved reviews for this file before importing. Saved corrections may belong to different statement periods in the new reading.', row_id=None))
    if not proposal['currency']:
        problems.append(dict(message='Choose the currency printed on these statements.', row_id=None))
    from services.financial.review_carry import conflict_problems
    carry_conflicts = conflict_problems(proposal, request)
    if carry_conflicts:
        can_import = False
        problems.extend(carry_conflicts)
    try:
        validated = StatementImportRequest.model_validate(raw)
        check_import_request(proposal, validated)
    except (ValidationError, PdfMappingError) as error:
        can_import = False
        if isinstance(error, ValidationError):
            for issue in error.errors(include_url=False, include_input=False)[:30]:
                path = issue['loc']
                row_id = raw['rows'][path[1]]['id'] if len(path)>1 and path[0]=='rows' and isinstance(path[1],int) and path[1]<len(raw['rows']) else None
                label = {'holder':'account holder','account_number':'account number','currency':'statement currency','amount_minor':'amount','date':'date'}.get(str(path[-1]) if path else '', 'statement details')
                message=issue['msg'].removeprefix('Value error, ')
                if path == ('rows',) and not raw['rows']:
                    if not proposal['currency']:
                        continue  # The currency action already explains the next step.
                    message='No transactions or balances were identified. Open the statement to add its printed balances or missing transactions.'
                elif 'isoformat' in message:
                    message='Enter the complete date shown on the statement.'
                elif issue['type']=='string_pattern_mismatch':
                    message=f'Check the {label} against the statement and enter a usable value.'
                elif issue['type'] in ('string_too_short','missing'):
                    message=f'Enter the {label} shown on the statement.'
                problems.append(dict(message=message, row_id=row_id))
        else:
            problems.append(dict(message=str(error), row_id=None))
    reviewed = {r['id']:r for r in raw['rows']}
    from services.financial.import_issues import row_reviewed
    for row in rows:
        edit = reviewed.get(row['id'],{})
        if row['issues'] and not edit.get('excluded', row['excluded']) and not row_reviewed(row, edit):
            problems.append(dict(message=' '.join(row['issues']),row_id=row['id'],page=row['page_number'],
                                 **({'engine_hold': row['engine_hold']} if row.get('engine_hold') else {})))
    balance = check_proposed_rows(proposal, raw['rows'])
    if can_import:
        from services.financial.import_issues import retained_issues
        for issue in retained_issues(proposal, validated):
            if not any(p.get('row_id') == issue.get('row_id') and p['message'] == issue['message'] for p in problems):
                problems.append(issue)
    problems.extend(arithmetic_problems(balance))
    if earlier_reading:
        can_import = False
        problems.insert(0, dict(kind='earlier_reading_review', row_id=None, message=EARLIER_READING_MESSAGE))
    admission = None
    if can_import:
        from services.financial.statement_admission import assess_admission
        admission = assess_admission(proposal, validated, balance)
        can_import = admission['can_import']
        for blocker in admission['blockers']:
            if not any(p.get('row_id') == blocker.get('row_id') and p['message'] == blocker['message'] for p in problems):
                problems.append(blocker)
    # One link per affected row, with all explanations beside it.
    combined=[]
    for problem in problems:
        matching=next((p for p in combined if problem.get('row_id') and p.get('row_id')==problem['row_id']),None)
        if matching:
            if problem['message'] not in matching['message']:
                matching['message']+=' '+problem['message']
            if problem.get('page'): matching['page']=problem['page']
        elif problem not in combined:
            combined.append(problem)
    problems=combined
    summary = dict(revision=proposal['revision'], page_number=min((r.get('page_number', 1) for r in rows if not r['excluded']), default=min(proposal.get('page_numbers') or [1])), transaction_count=sum(not r['excluded'] for r in raw['rows']), currency=proposal['currency'],
        holder=raw.get('holder',''), institution=raw.get('institution',''), account=raw.get('account_number',''), period_start=raw.get('period_start',''),period_end=raw.get('period_end',''),
        balance_status=balance['balance_status'], checks=balance['checks'],
        can_import=can_import, admission=admission, balance_exception=False, problems=problems[:50], problem_count=len(problems))
    summary['review_model'] = REVIEW_MODEL
    if proposal.get('identity_memory'):
        # Which identity facts came from a person's layout confirmation (layout_memory), so a
        # withdrawal re-reads this period without them.
        summary['identity_memory'] = proposal['identity_memory']
    if (recovery or {}).get('split_release'):
        # Released from a split file whose other periods hold an investigator's uncarried work (audit).
        summary['split_from_held_work'] = recovery['split_release']
    if proposal.get('period_dates'):
        summary['closing_only_period'] = True
    if proposal.get('printed_currency') and not proposal['currency']:
        # Cited for the currency proposal (field_proposals); the reading stays without a currency.
        summary['printed_currency'] = proposal['printed_currency']
    if not proposal['currency'] and isinstance(proposal.get('currency_marks'), list):
        # Every currency marker the file prints: the case's usual currency is assumed only when each allows it.
        summary['currency_marks'] = proposal['currency_marks']
    if proposal.get('brokerage_cash_ledger'):
        # Its currency is printed only in its holdings, or taken from its account (field_proposals).
        summary['brokerage_cash_ledger'] = True
    if proposal.get('statement_form'):
        # A movement query ranks with other queries of its account for the overlap trim (statement_overlap_trim).
        summary['statement_form'] = proposal['statement_form']
    if proposal.get('overlap_trim'):
        trim = proposal['overlap_trim']
        summary['overlap_trim'] = {key: trim[key] for key in ('status', 'code', 'message', 'period_start', 'period_end',
                                                              'printed_period_start', 'printed_period_end') if key in trim}
        if trim['status'] == 'held' and trim.get('code') == 'fully_covered':
            # Every movement is in saved statements already: saving it would count them twice.
            summary['can_import'] = False
            problems.insert(0, dict(kind='overlap_trim', row_id=None, message=trim['message']))
            summary['problems'] = problems[:50]
            summary['problem_count'] = summary.get('problem_count', 0) + 1
        if trim['status'] == 'trimmed':
            summary['overlap_trim']['covered_movements'] = len(trim['before']) + len(trim['after'])
            summary['overlap_trim']['covered_by'] = [c['source_document_id'] for c in trim['covers']]
    summary['account_type'] = proposal['metadata'].get('account_type') or ''
    if proposal.get('chain_contradicted'):
        # Read by the duplicate comparison: this printing does not hold the one the file continues from.
        summary['chain_contradicted'] = True
    # The pages this period is read from: which saved periods of its file its
    # readiness depends on (_relevant_admitted).
    summary['source_pages'] = sorted({source['page_number'] for source in proposal.get('sources') or []
                                      if type(source.get('page_number')) is int})
    if proposal['metadata'].get('account_reference_kind'):
        summary['account_reference_kind'] = proposal['metadata']['account_reference_kind']
    from services.financial.auto_save_guard import section_currencies
    sections = section_currencies(proposal.get('sources'))
    if sections:
        # The currencies this statement's own section headings print (auto_save_guard).
        summary['section_currencies'] = sections
    if proposal.get('currency') and not proposal.get('detected_currency') and proposal.get('sources'):
        # A currency the reader did not find (a saved choice): what the pages name, for the guard.
        from services.financial.statement_currency import currency_marks
        summary['page_currencies'] = sorted({str(mark[0]).upper() for mark in currency_marks(proposal['sources'])
                                             if isinstance(mark, list) and len(mark) == 1 and mark[0] != '?'})
    summary['unclassified_count'] = sum(row['kind'] == 'unclassified' and reviewed.get(row['id'], {}).get('excluded', row['excluded']) for row in rows)
    if admission is not None:
        from services.financial.import_issues import incomplete_records
        incomplete = len(incomplete_records(proposal, validated))
        summary.update(record_count=summary['transaction_count'], incomplete_count=incomplete,
            transaction_count=summary['transaction_count'] - incomplete)
    duplicate = proposal.get('duplicate_disposition')
    from services.financial.pending_statement_duplicates import decision_signed
    if (duplicate and duplicate.get('current') and duplicate['status'] == 'ignored'
            and decision_signed(proposal, raw, duplicate)):
        summary.update(duplicate_disposition=duplicate, can_import=False, problems=[], problem_count=0)
        return 'duplicate_ignored', summary
    if current and current.get('excluded_as_duplicate') and current.get('duplicate_disposition'):
        # A saved copy set aside as a duplicate after admission counts nothing.
        summary.update(duplicate_disposition=current['duplicate_disposition'], can_import=False, problems=[],
            problem_count=0, transaction_count=0, record_count=0, incomplete_count=0)
        return 'duplicate_ignored', summary
    if proposal.get('not_payment_statement') and not current and not any(
            not row.get('excluded') and str(row.get('amount_minor') or '0').strip('0-') for row in raw['rows']):
        # A fund statement (not_payment_statements): never saved, not waiting for anyone; put back on request.
        summary.update(not_payment_statement=proposal['not_payment_statement'], can_import=False, problems=[],
                       problem_count=0)
        return 'attention', summary
    if current:
        retained = current.get('issues', problems)
        details = current.get('details', {})
        summary.update({key: details[key] for key in ('holder', 'institution', 'period_start', 'period_end') if key in details})
        if 'account_number' in details:
            summary['account'] = details['account_number']
        summary.update(transaction_count=current['transaction_count'], record_count=current.get('record_count', current['transaction_count']),
            incomplete_count=current.get('incomplete_count', 0), problems=retained[:50], problem_count=len(retained), can_import=False,
            source_document_id=current['source_document_id'], account_id=current['account_id'])
        return 'imported', summary
    if proposal.get('assignment_only'):
        remaining = [row for row in rows if row['kind'] in ('transaction', 'unresolved')]
        summary['assignment_only'] = True
        summary['can_import'] = False
        summary['account'] = 'Unassigned payments · main account ' + proposal.get('printed_main_account', '')
        if not remaining:
            summary.update(transaction_count=0, problems=[], problem_count=0)
            return 'assigned', summary
        assignment_problem = dict(message='Choose the correct account and period for these payments. Open the review and use Assign payments to a statement.', row_id=None)
        summary['problems'] = [assignment_problem, *[p for p in summary['problems'] if p.get('row_id')]][:50]
        summary['problem_count'] = 1 + len([p for p in problems if p.get('row_id')])
        return 'attention', summary
    return ('attention' if problems else 'ready'), summary


# A file review holds the case row FOR UPDATE, and every statement import of
# the case waits for that row. Reading a large PDF under it held the case for
# minutes (one 286-statement file: ~95 s to build its reading, then ~0.4 s a
# statement), so an investigator's Import appeared to do nothing. The worker's
# review therefore builds a file's reading before it locks, and once it has held
# the case this long it gives it back at the next statement boundary whenever
# another transaction is waiting for it.
REVIEW_LOCK_SLICE_SECONDS = 1.0

# A batch told to pause (by a person or by a release) stops at the next statement
# boundary of the file it is reviewing, not only between files: 1 Nov two batches
# re-reviewing one 217-statement file under contention took over an hour each,
# and every release waited behind their 'pausing' leases. The work done so far
# is committed exactly as at a lock slice; the file stays where it was and the
# next turn resumes it (statements already prepared are not prepared again).
REVIEW_STOP_CHECK_SECONDS = 5.0


class ReviewStopped(Exception):
    """A file review stopped at a statement boundary because its batch was told to stop."""


def _stop_check(stopped):
    """The review's stop check: a check that fails (no free connection, the batch removed) never fails the file;
    the review carries on and the turn's own checks decide as before."""
    def check():
        if shutdown_requested():
            return True
        try:
            return stopped()
        except Exception:
            log.warning('Financial preparation could not check whether its batch was told to stop', exc_info=True)
            return False
    return check
_READING_KEYS = ('printed_header', 'geometry_pages')
_READING_DERIVED_KEYS = ('catalog', 'currencies', 'checks')


def _reading_entry(key, case_id):
    """Whether a statement-reading cache entry depends only on stored text/geometry.

    Those entries are keyed by the text's content hash and stay valid across
    transactions. Everything else (saved reviews, assignments, layout memory,
    loaded rows) may be changed by another save once the case is released.
    """
    if not isinstance(key, tuple) or not key:
        return False
    if key[0] in _READING_KEYS:
        return True
    if key[0] in _READING_DERIVED_KEYS:
        return len(key) > 1 and _reading_entry(key[1], case_id)
    return len(key) == 3 and key[0] == str(case_id) and all(isinstance(part, str) for part in key)


class _ReviewLock:
    """The case/file locks of one file review, held in slices when `seconds` is set.

    Unsliced (the default) it locks once and keeps the review one transaction.
    Sliced, a file's reading is built before the lock is taken; and when another
    transaction waits, the per-statement writes so far are committed at a
    statement boundary, the case is released, and both rows are locked again
    before the next statement. Only reading-only cache entries survive a release.
    """
    def __init__(self, session, case_id, file_id, cache, seconds=None):
        self.session, self.case_id, self.file_id, self.cache, self.seconds = session, case_id, file_id, cache, seconds
        self.since = None
        self.releases = 0

    def lock(self):
        # FOR NO KEY UPDATE: a phone sweep adding texts to the case no longer holds preparation up (case_row_lock.py)
        from services.case_row_lock import lock_case_row
        lock_case_row(self.session, self.case_id).all()
        self.session.execute(select(EvidenceFile).where(EvidenceFile.id == self.file_id,
            EvidenceFile.case_id == self.case_id).with_for_update().execution_options(populate_existing=True)).all()
        self.since = time.monotonic()

    def _release(self):
        self.session.flush()
        self.session.commit()
        kept = {key: value for key, value in self.cache.items() if _reading_entry(key, self.case_id)}
        self.cache.clear()
        self.cache.update(kept)
        self.releases += 1

    def _wanted(self):
        # Releasing costs the review its per-transaction caches (the duplicate
        # comparison snapshot is rebuilt), so it gives the case back only when
        # another transaction is actually waiting for a lock it holds.
        if self.session.get_bind().dialect.name != 'postgresql':
            return True
        from sqlalchemy import text
        return bool(self.session.scalar(text('SELECT EXISTS (SELECT 1 FROM pg_stat_activity '
            'WHERE pg_backend_pid() = ANY (pg_blocking_pids(pid)))')))

    def yield_case(self):
        """At a statement boundary: after the slice, release and relock if another save waits."""
        if self.seconds is None or time.monotonic() - self.since < self.seconds or not self._wanted():
            return False
        self._release()
        self.lock()
        return True

    def warm(self, file_id, currency=None):
        """Build a file's reading without holding the case (sliced reviews only).

        Returns True when the case was released to do it.
        """
        if self.seconds is None or any(_reading_entry(key, self.case_id) and key[1] == str(file_id)
                                       for key in self.cache if isinstance(key, tuple) and len(key) == 3):
            return False
        held = self.since is not None
        if held:
            self._release()
        else:
            self.session.commit()
        try:
            read_statement_import(self.session, case_id=self.case_id, evidence_file_id=file_id,
                                  currency=currency, _cache=self.cache)
        except PdfMappingError:
            pass  # Read again under the lock, where the failure is reported.
        finally:
            self.session.rollback()
            kept = {key: value for key, value in self.cache.items() if _reading_entry(key, self.case_id)}
            self.cache.clear()
            self.cache.update(kept)
        self.lock()
        return held


# A refreshed preparation retires the untouched items of periods the current reader no longer finds in the file
# (switch: False keeps them listed beside the new periods, as before).
RETIRE_VANISHED_PERIODS = True
VANISHED_PERIOD_MESSAGE = ('This file was read again and the statement periods were found differently. This earlier '
                           'preparation is retained in history; review the periods listed now.')


# A statement already in the ledger whose saved review was made on an earlier reading no longer stops its whole
# file from being prepared again: the review cannot feed an import (the period is imported), it stays recorded and
# listed in the recovery panel, and this batch's item follows the new reading. Not yet imported: refused as before.
# Switch: LOUPE_FINANCIAL_IMPORTED_STALE_REVIEW (default on).
IMPORTED_STALE_REVIEW_FOLLOWS_READING = os.environ.get('LOUPE_FINANCIAL_IMPORTED_STALE_REVIEW', '1') != '0'


CARRIED_REVIEW_MESSAGE = ('This file was read again and its statement period is now named. Your saved corrections '
                          'were carried to that statement, which is listed now.')


# A person's "leave unimported" (skip) of a file's statement applies to that statement in every batch of the case:
# a statement waiting in another batch with no review and no decision of its own starts skipped, carrying the
# person's decision, reason and name unchanged plus where it came from (``carried_from``). Restore works as for any
# skip. Learnt from people's corrections (fin-lessons, manual-change pattern batch_item_skip): Alexandra skipped
# "03 FACTUAL INGENIEROS PAGO COT COLOCACION DE PISO OFICINA 701.pdf" (a transfer receipt: "not a bank statement")
# and "001274-001276 Application.Payments.pdf" (a card application export: "Not a fin statement"), and each came
# back for review in a later batch. A model's skip (with its origin) and a carried skip are never carried.
# Switch: LOUPE_FINANCIAL_CARRY_PERSON_SKIP (default on). Off: a skip stays on its own batch item, as before.
CARRY_PERSON_SKIP = os.environ.get('LOUPE_FINANCIAL_CARRY_PERSON_SKIP', '1') != '0'


def _own_person_skip(item):
    decision = (item.summary or {}).get('import_decision') or {}
    if item.status != 'skipped' or decision.get('action') != 'skip' or decision.get('carried_from'):
        return None
    actor = decision.get('actor') or {}
    if origin_of(actor) or origin_of(decision):
        return None
    # A rule acting as "System" (receipt settlement) has no account: only a signed-in person's skip is carried.
    if str(actor.get('user_id') or '') in ('', 'None') or _NOT_A_PERSON.search(str(actor.get('name') or '')):
        return None
    return decision


_NOT_A_PERSON = re.compile(r'\b(system|batch review)\b', re.I)


def withdraw_carried_skips(session, case_id, source, actor, reason):
    """The source's skip was restored: copies carried from it are restored too (each re-assessed), with the history."""
    restored = []
    for item in session.scalars(select(Item).join(Batch, Batch.id == Item.batch_id).where(
            Batch.case_id == case_id, Batch.status != 'removed', Item.file_id == source.file_id,
            Item.statement_key == source.statement_key, Item.batch_id != source.batch_id, Item.status == 'skipped')
            .order_by(Item.id).with_for_update(of=Item)):
        decision = (item.summary or {}).get('import_decision') or {}
        if (decision.get('carried_from') or {}).get('item_id') != str(source.id):
            continue
        entry = dict(action='restore', reason=reason, actor=actor_record(actor),
                     at=datetime.now(timezone.utc).isoformat(), carried_from=decision['carried_from'])
        history = list(item.summary.get('import_decision_history') or []) + [entry]
        proposal = read_statement_import(session, case_id=case_id, evidence_file_id=item.file_id,
            currency=item.summary.get('currency'), statement_id=item.statement_key or None)
        state, summary = assess(proposal, item.review_request)
        item.status = state
        item.summary = {**item.summary, **summary, 'import_decision': entry, 'import_decision_history': history}
        restored.append(item.id)
    return restored


def _takes_carried_skip(item):
    return item.status in ('ready', 'attention') and not item.review_request and \
        not (item.summary or {}).get('import_decision')


def _carry_skip(item, source, decision):
    carried = {**decision, 'carried_from': dict(batch_id=str(source.batch_id), item_id=str(source.id))}
    history = list((item.summary or {}).get('import_decision_history') or []) + [carried]
    item.summary = {**(item.summary or {}), 'import_decision': carried, 'import_decision_history': history}
    item.status = 'skipped'


def person_skip_elsewhere(session, case_id, item):
    """(source item, decision) of the latest person's own skip of this file's statement in another batch, or None."""
    if not CARRY_PERSON_SKIP:
        return None
    found = None
    for other in session.scalars(select(Item).join(Batch, Batch.id == Item.batch_id).where(
            Batch.case_id == case_id, Batch.status != 'removed', Item.file_id == item.file_id,
            Item.statement_key == item.statement_key, Item.batch_id != item.batch_id, Item.status == 'skipped')):
        decision = _own_person_skip(other)
        if decision and (found is None or str(decision.get('at') or '') > str(found[1].get('at') or '')):
            found = (other, decision)
    return found


def carry_skip_to_other_batches(session, case_id, source):
    """A person's own skip on ``source`` applied to the same statement waiting in the case's other batches."""
    decision = _own_person_skip(source) if CARRY_PERSON_SKIP else None
    if not decision:
        return []
    carried = []
    for item in session.scalars(select(Item).join(Batch, Batch.id == Item.batch_id).where(
            Batch.case_id == case_id, Batch.status != 'removed', Item.file_id == source.file_id,
            Item.statement_key == source.statement_key, Item.batch_id != source.batch_id,
            Item.status.in_(('ready', 'attention'))).order_by(Item.id).with_for_update(of=Item)):
        if _takes_carried_skip(item):
            _carry_skip(item, source, decision)
            carried.append(item.id)
    return carried


def carry_person_skips(session, case_id, *, apply=False):
    """Every person's own skip in the case carried to the same statement waiting in its other batches (the live
    path's rule, for skips saved before it existed). Dry run unless ``apply``; returns what would change."""
    changes = []
    for source in session.scalars(select(Item).join(Batch, Batch.id == Item.batch_id).where(
            Batch.case_id == case_id, Batch.status != 'removed', Item.status == 'skipped').order_by(Item.id)):
        if not _own_person_skip(source):
            continue
        for item in session.scalars(select(Item).join(Batch, Batch.id == Item.batch_id).where(
                Batch.case_id == case_id, Batch.status != 'removed', Item.file_id == source.file_id,
                Item.statement_key == source.statement_key, Item.batch_id != source.batch_id)):
            if _takes_carried_skip(item):
                best = person_skip_elsewhere(session, case_id, item)
                if best and best[0].id == source.id:
                    changes.append(dict(item_id=str(item.id), batch_id=str(item.batch_id), file_id=str(item.file_id),
                                        filename=(item.summary or {}).get('filename'), was=item.status,
                                        from_batch=str(source.batch_id), reason=best[1].get('reason')))
                    if apply:
                        _carry_skip(item, *best)
    if apply:
        session.commit()
    return changes


def batch_item(session, batch_id, file_id, key):
    """The batch item of one statement of one file. Its id is derived from the three (uuid5), but a case copy made
    before the copy derived item ids gave them fresh ones, so a miss also looks the item up by its unique key:
    otherwise preparing the file again added a second item for the statement and failed on uq_financial_batch_period
    (every held statement of the two Fraud scenario 2 copies, 18 Dec)."""
    item = session.get(Item, uuid5(batch_id, str(file_id) + ':' + key))
    if item is None:
        item = session.scalar(select(Item).where(Item.batch_id == batch_id, Item.file_id == file_id,
                                                 Item.statement_key == key))
    return item


def prepare_reviews(session, batch, file, *, lock_slice=None, stop=None):
    """``stop``: called (at most every REVIEW_STOP_CHECK_SECONDS) at statement boundaries; when it returns
    True the work so far is committed and ReviewStopped is raised."""
    cache = {}
    fid = UUID(file['file_id'])
    batch_id, case_id = batch.id, batch.case_id
    review_lock = _ReviewLock(session, case_id, fid, cache, lock_slice)
    if not review_lock.warm(fid, file.get('currency')):
        review_lock.lock()
    batch = SimpleNamespace(id=batch_id, case_id=case_id)
    first = read_statement_import(session,case_id=batch.case_id,evidence_file_id=fid,currency=file.get('currency'),_cache=cache)
    choices = first.get('statement_choices',[])
    identifiers = [c['id'] for c in choices]
    if not identifiers: identifiers=[None]
    produced = set()
    carried_from_file_level = False
    fund_statement = False
    checked_stop = time.monotonic()
    for position, statement_id in enumerate(identifiers):
        if stop is not None and position and time.monotonic() - checked_stop >= REVIEW_STOP_CHECK_SECONDS:
            checked_stop = time.monotonic()
            if stop():
                session.flush()
                session.commit()
                raise ReviewStopped()
        review_lock.yield_case()
        proposal = read_statement_import(session,case_id=batch.case_id,evidence_file_id=fid,currency=file.get('currency') or None,statement_id=statement_id,_cache=cache)
        key = statement_id or proposal.get('statement_id') or ''
        produced.add(key)
        if file.get('standalone_import') and key != (file.get('statement_id') or ''):
            continue
        identifier = uuid5(batch.id, str(fid)+':'+key)
        existing = batch_item(session, batch.id, fid, key)
        if existing and existing.status in ('imported','pending_import','skipped','duplicate_ignored'):
            continue
        if not proposal.get('saved_review') and key:
            # A review saved on an earlier file-level reading of this file is
            # carried to the one period this reading names (review_carry).
            from services.financial.review_carry import carry_file_level_review
            evidence = session.get(EvidenceFile, fid)
            record = carry_file_level_review(evidence, proposal, identifiers) if evidence is not None else None
            if record:
                proposal = {**proposal, 'saved_review': record}
                carried_from_file_level = True
        progress = proposal.get('saved_review') or proposal.get('previous_saved_review')
        if existing and existing.review_request and not progress:
            continue  # An independent saved batch draft is never reset by refresh.
        draft = progress.get('request') if progress else None
        from services.financial.effective_statement_review import resolve_review, conflict_summary
        conflict = False
        if existing:
            draft, conflict = resolve_review(existing.review_request, progress, baseline=initial_request(proposal))
        if draft and draft.get('expected_revision') != proposal['revision']:
            if proposal.get('saved_review') and not (IMPORTED_STALE_REVIEW_FOLLOWS_READING and proposal.get('current_import')):
                raise PdfMappingError('This file has saved corrections from an earlier reading. Open its individual statement review, compare them and save progress before adding it to bulk import.', 409)
            # Keep the new reading editable while earlier values stay in the
            # recovery panel. Assessment holds import until comparison is saved.
            if not (existing and existing.review_request):
                draft = None
        status,summary = assess(proposal, draft)
        fund_statement = fund_statement or bool(summary.get('not_payment_statement'))
        from services.financial.held_reprepare import ASSESSED, assessment_digest
        summary[ASSESSED] = assessment_digest(status, summary)
        if conflict:
            status, summary = 'attention', conflict_summary(summary)
        summary.update(filename=file['filename'], currency=proposal['currency'], source_id=file['source_id'])
        if existing:
            summary = {**existing.summary, **summary}
            if existing.review_request and existing.review_request != draft:
                summary = deepcopy(summary)
                summary.setdefault('review_upgrade_history', []).append(dict(request=existing.review_request,
                    at=datetime.now(timezone.utc).isoformat(), reason='shared_saved_review'))
            existing.status=status; existing.summary=summary; existing.review_request=draft
            target = existing
        else:
            target = Item(id=identifier,batch_id=batch.id,file_id=fid,statement_key=key,status=status,summary=summary,review_request=draft)
            session.add(target)
        if _takes_carried_skip(target):
            skipped_elsewhere = person_skip_elsewhere(session, case_id, target)
            if skipped_elsewhere:
                _carry_skip(target, *skipped_elsewhere)
    # A former file-level currency question is replaced by its actual periods.
    if choices:
        stale = batch_item(session, batch.id, fid, '')
        if stale and stale.status=='attention' and not stale.review_request:
            session.delete(stale)
        elif stale and carried_from_file_level and stale.status in ('ready', 'attention'):
            # Its saved review now lives on the named period; history keeps this one.
            stale.status = 'superseded_reading'
            stale.summary = {**stale.summary, 'can_import': False, 'superseded_by_reading': str(fid),
                             'recovery_message': CARRIED_REVIEW_MESSAGE}
    if RETIRE_VANISHED_PERIODS and not file.get('standalone_import'):
        # The file was read again (refresh from its saved reading) and the current reader no longer finds a
        # period an earlier preparation listed: that untouched item is retired to history, never deleted, so
        # the queue does not list both readings. Items with saved review work or decisions are kept.
        for item in session.scalars(select(Item).where(Item.batch_id == batch.id, Item.file_id == fid,
                                                       Item.status.in_(('ready', 'attention')))):
            if item.statement_key not in produced and not item.review_request:
                item.status = 'superseded_reading'
                item.summary = {**item.summary, 'can_import': False, 'superseded_by_reading': str(fid),
                                'recovery_message': VANISHED_PERIOD_MESSAGE}
    session.flush()
    if fund_statement:
        # A fund statement set aside on its first reading: nothing assesses it again later, so its unit movements and
        # positions are read into Trades & holdings here (lx-adam-fieldtest, 17 Dec: they were never read).
        from services.financial.brokerage_ledger import after_fund_statement_assessed
        after_fund_statement_assessed(session, fid)
    from services.financial.pending_statement_duplicates import prepare_batch_dispositions
    prepare_batch_dispositions(session, batch, fid, cache=cache, review_lock=review_lock)
    session.commit()


# 2026-10-25 (fin-queue, Neil: build the queue's lessons in): a question carried onto a
# newer reading ("you entered X, the statement now reads Y: choose which is right")
# is answered by the person's next save of that statement, whatever it keeps. Before,
# only a save whose values differed from the carried ones answered it, and the save
# kept the question, so choosing the reading's value (already in the carried
# request) could never be confirmed (BNB2 10 MONETA SANTANDER OCT 25 DOLARES).
# A System or batch save answers nothing. Off: only a changed save answers it.
PERSON_SAVE_ANSWERS_CARRY = os.environ.get('LOUPE_FINANCIAL_PERSON_SAVE_ANSWERS_CARRY', '1') != '0'
CARRIED_QUESTIONS = ('carry_conflicts', 'carry_row_conflicts')


def _answers_carried_question(saved, actor):
    from services.financial.field_proposals import SYSTEM_NAME
    return bool(PERSON_SAVE_ANSWERS_CARRY and saved and actor is not None and actor.name != SYSTEM_NAME
                and any(saved.get(key) for key in CARRIED_QUESTIONS))


def import_available(item):
    return item.status in ('ready', 'attention') and item.summary.get('can_import', item.status == 'ready')


def project_list_items(session, case_id, items):
    """The case batch list's items: stored state, plus the read-time holds on importable ones.

    Overlap and duplicate holds, pending comparisons and pending readiness are
    applied when a batch is read and only ever remove availability, so only an
    item its stored summary counts as importable can be overstated. Those go
    through the batch detail's own projection (stored readings only, no write);
    every other item is listed as stored.
    """
    candidates = [item for item in items if isinstance(item, Item) and import_available(item)]
    if not candidates:
        return items
    checked = {item.id: item for item in checked_batch_items(session, case_id, candidates)}
    return [SimpleNamespace(id=item.id, batch_id=item.batch_id, file_id=item.file_id,
            statement_key=item.statement_key, status=checked[item.id].status, summary=checked[item.id].summary,
            review_request=checked[item.id].review_request) if item.id in checked else item for item in items]


def ready_revision(items):
    return _digest(sorted((str(i.id),i.summary['revision'],_digest(i.review_request or {}),
                          (i.summary.get('coverage_review') or {}).get('revision')) for i in items if import_available(i)))


def _sort_statements(session, case_id, items):
    missing = {item.file_id for item in items if item.summary.get('filename') is None}
    names = dict(session.execute(select(EvidenceFile.id, EvidenceFile.original_filename).where(
        EvidenceFile.case_id == case_id, EvidenceFile.id.in_(missing))).all()) if missing else {}
    # Files whose every statement is a copy the system set aside go last: they
    # hold nothing to review, so the to-do order never starts with them.
    from services.financial.batch_file_overview import copy_files
    copies = copy_files(items)
    items.sort(key=lambda item: (item.file_id in copies,
        item.summary.get('filename') if item.summary.get('filename') is not None else names.get(item.file_id, 'Source unavailable'),
        item.summary.get('account') or '', item.summary.get('period_start') or '', str(item.id)))


# Item states a batch read projects from stored data rather than taking as-is.
PROJECTED_STATUSES = ('ready', 'attention', 'duplicate_ignored')
READING_MODES = ('stored', 'targets', 'all')
READINESS_VERSION = 'batch-readiness-v1'
READINESS_PENDING_MESSAGE = ('Readiness for this statement is being updated from its saved reading in the background. '
    'No action is needed. Saved work is unchanged, and the statement can be imported when the update finishes.')
COMPARISON_PENDING_MESSAGE = ('Statement dates cannot be compared yet because {count} older statement review{plural} in this case '
    '{verb} being updated in the background. No action is needed. Saved work is unchanged.')


def _json_copy(value, without=None):
    """Independent copy of a stored JSON value; several times faster than deepcopy."""
    if without is not None:
        value = {name: item for name, item in value.items() if name != without}
    return json.loads(json.dumps(value))


class _AdmittedSource(SimpleNamespace):
    """An admitted saved period of a file: id, statement id, source pages (None if unknown), recovery section."""


# The keys a period's readiness reads from each admitted saved period, reused while the row is unchanged
# (row_versions): reading them detoasted every saved period's whole metadata on each readiness check.
_ADMITTED_VALUES = None


def _admitted_values(values):
    sources, pages = values['sources'], None
    if isinstance(sources, list) and sources and all(isinstance(source, dict) and type(source.get('page_number')) is int
                                                     for source in sources):
        pages = frozenset(source['page_number'] for source in sources)
    return dict(statement_id=values['statement_id'] or '', pages=pages, recovery=bool(values['recovery']))


def _admitted_sources(session, case_id, file_ids):
    """{file id: [admitted saved periods, by id]}, with only the keys a period's readiness can depend on."""
    global _ADMITTED_VALUES
    from postgres.models.financial import FinancialSourceDocument
    from services.financial.row_versions import RowValues
    if _ADMITTED_VALUES is None:
        _ADMITTED_VALUES = RowValues(FinancialSourceDocument)
    metadata = FinancialSourceDocument.metadata_
    result = {}
    if file_ids:
        rows = _ADMITTED_VALUES.rows(session, (FinancialSourceDocument.id, FinancialSourceDocument.evidence_file_id), (
                metadata['statement_import_statement_id'].as_string().label('statement_id'),
                metadata['statement_import_original']['sources'].label('sources'),
                metadata['statement_recovery_parent_id'].as_string().label('recovery')),
            (FinancialSourceDocument.case_id == case_id, FinancialSourceDocument.status == 'admitted',
             FinancialSourceDocument.evidence_file_id.in_(list(file_ids))), transform=_admitted_values)
        for row in rows:
            result.setdefault(row.evidence_file_id, []).append(_AdmittedSource(id=str(row.id),
                statement_id=row.statement_id, pages=row.pages, recovery=row.recovery))
    return {key: sorted(value, key=lambda source: source.id) for key, value in result.items()}


# Readiness of one period depends on the file's other saved periods only where
# a reading consults them: the same statement (or a whole-file import), a
# saved period sharing one of its pages (the overlap check of
# statement_import._existing_statement), a recovered section (it changes the
# file's catalogue) and a copy decision's retained source. Every admission
# used to make every other period of its file stale, so the readiness sweep
# re-read the whole file after each import (a 217-period production: every
# period, after every import). Items prepared before their source pages were
# recorded keep the whole-file dependency. Switch off to restore it everywhere.
RELEVANT_ADMISSIONS_ONLY = True


def _relevant_admitted(entries, item, summary, decision):
    pages = summary.get('source_pages')
    if not RELEVANT_ADMISSIONS_ONLY or not isinstance(pages, list):
        return [entry.id for entry in entries]
    pages = set(pages)
    key = item.statement_key or ''
    retained = str(((decision or {}).get('retained') or {}).get('source_document_id') or '')
    return [entry.id for entry in entries if entry.recovery or entry.statement_id in ('', key) or entry.pages is None
            or entry.pages & pages or entry.id == retained]


def _reading_guards(session, files):
    """Identify each file's current reading without loading text or geometry payloads."""
    from postgres.models.evidence import EvidenceDocumentText, EvidenceTableGeometry
    ids = list(files)
    if not ids:
        return {}
    texts = {row[0]: [row[1], str(row[2]), str(row[3])] for row in session.execute(select(
        EvidenceDocumentText.evidence_file_id, EvidenceDocumentText.content_sha256,
        EvidenceDocumentText.engine_job_id, EvidenceDocumentText.extracted_at)
        .where(EvidenceDocumentText.evidence_file_id.in_(ids)))}
    pages = {}
    for file_id, page, job, extracted in session.execute(select(EvidenceTableGeometry.evidence_file_id,
            EvidenceTableGeometry.page_number, EvidenceTableGeometry.engine_job_id, EvidenceTableGeometry.extracted_at)
            .where(EvidenceTableGeometry.evidence_file_id.in_(ids))
            .order_by(EvidenceTableGeometry.evidence_file_id, EvidenceTableGeometry.page_number)):
        pages.setdefault(file_id, []).append([page, str(job), str(extracted)])
    return {file_id: _digest(dict(sha256=file.sha256, status=file.status, job=str(file.engine_job_id),
        text=texts.get(file_id), pages=pages.get(file_id, []),
        reading={key: value for key, value in (file.metadata_ or {}).items() if key.startswith('statement_')}))
        for file_id, file in files.items()}


def _needs_duplicate_projection(item, file):
    from services.financial.pending_statement_duplicates import METADATA_KEY
    decision = ((file.metadata_ or {}).get(METADATA_KEY, {}).get(item.statement_key or '') if file else None) or {}
    return item.status == 'duplicate_ignored' or decision.get('status') in ('ignored', 'restored')


class _ProjectionInputs:
    """Everything a batch read consults for its items, loaded in bulk.

    `fingerprint` digests every stored input of an item's projection. A
    readiness record written by the write side is only reused while its
    fingerprint still matches, so a later save, import, duplicate decision or
    new reading makes it stale instead of silently trusted.
    """

    def __init__(self, session, case_id, items):
        self.session, self.case_id = session, case_id
        from services.financial.source_lineage import case_wide_files
        self.files = {file.id: file for file in session.scalars(case_wide_files().where(
            EvidenceFile.case_id == case_id, EvidenceFile.id.in_({item.file_id for item in items})))}
        self.admitted = _admitted_sources(session, case_id, {item.file_id for item in items})
        self._guards = None
        self._duplicates = None
        self._items = items

    @property
    def guards(self):
        if self._guards is None:
            self._guards = _reading_guards(self.session, self.files)
        return self._guards

    @property
    def duplicate_context(self):
        """Duplicate guards for decision files and their retained sources only."""
        if self._duplicates is None:
            from services.financial.pending_statement_duplicates import METADATA_KEY
            from services.financial.pending_duplicate_projection import load_projection_context
            ids = set()
            for item in self._items:
                file = self.files.get(item.file_id)
                if file is None or not _needs_duplicate_projection(item, file):
                    continue
                ids.add(file.id)
                decision = (file.metadata_ or {}).get(METADATA_KEY, {}).get(item.statement_key or '') or {}
                retained = (decision.get('retained') or {}).get('evidence_file_id')
                if retained:
                    try:
                        ids.add(UUID(str(retained)))
                    except ValueError:
                        pass
            shared = getattr(self, 'shared_duplicates', None)
            if shared is not None and all(str(identifier) in shared.get('files', {}) for identifier in ids):
                # The batch comparison already fingerprinted these files (each
                # file's guard is independent, so a superset answers the same).
                self._duplicates = shared
                return self._duplicates
            files = list(self.session.scalars(select(EvidenceFile).where(
                EvidenceFile.case_id == self.case_id, EvidenceFile.id.in_(ids)))) if ids else []
            self._duplicates = load_projection_context(self.session, self.case_id, files)
        return self._duplicates

    def fingerprint(self, item, status, summary):
        from services.financial.statement_progress import review_progress
        from services.financial.pending_statement_duplicates import METADATA_KEY
        file = self.files.get(item.file_id)
        key = item.statement_key or ''
        metadata = (file.metadata_ or {}) if file else {}
        projection = None
        if file is not None and (status == 'duplicate_ignored' or _needs_duplicate_projection(item, file)):
            from services.financial.pending_duplicate_projection import cached_disposition
            try:
                projection = cached_disposition(self.duplicate_context, file, item.statement_key)
            except PdfMappingError as error:
                projection = dict(error=str(error))
        return _digest(dict(version=READINESS_VERSION, model=REVIEW_MODEL, item=str(item.id), file=str(item.file_id),
            statement=key, status=status, request=item.review_request,
            summary={name: value for name, value in summary.items() if name != 'readiness'},
            progress=review_progress(file, item.statement_key) if file else None,
            visibility=metadata.get('financial_file_visibility'), decision=metadata.get(METADATA_KEY, {}).get(key),
            duplicate=projection, admitted=_relevant_admitted(self.admitted.get(item.file_id, []), item, summary,
                metadata.get(METADATA_KEY, {}).get(key)),
            reading=self.guards.get(item.file_id),
            **({'saved_in_case': self.saved_mark} if self._trims(summary) else {})))

    @staticmethod
    def _trims(summary):
        """A movement query's reading depends on the saved statements of its account (statement_overlap_trim)."""
        from services.financial.statement_overlap_trim import TRIM_OVERLAPS
        from services.financial.statement_import_santander_query import FORM
        return TRIM_OVERLAPS and (summary or {}).get('statement_form') == FORM

    @property
    def saved_mark(self):
        if getattr(self, '_saved_mark', None) is None:
            from services.financial.field_proposals import _fingerprint
            self._saved_mark = _fingerprint(self.session, self.case_id)
        return self._saved_mark

    def stored_readiness(self, item):
        """(state, summary, request) from a still-current readiness record, or None."""
        record = item.summary.get('readiness')
        if (not isinstance(record, dict) or record.get('version') != READINESS_VERSION
                or item.status not in PROJECTED_STATUSES
                or record.get('inputs') != self.fingerprint(item, item.status, item.summary)):
            return None
        summary = _json_copy(item.summary, without='readiness')
        request = deepcopy(record.get('request')) if record.get('request_changed') else item.review_request
        return record['state'], summary, request

    @staticmethod
    def outdated_projection(item):
        """An outdated record whose summary describes a state the item status cannot.

        A stored ready/attention assessment is an ordinary summary once its
        inputs change; an imported or duplicate projection is not, so it is
        held until the write side recomputes it.
        """
        record = item.summary.get('readiness')
        return isinstance(record, dict) and record.get('state') not in ('ready', 'attention', item.status)


def _project_item(session, case_id, item, file, *, read, saved_files, duplicate_context, validate_reviews):
    """Duplicate and review assessment of one item, before coverage comparison.

    `read` reconstructs the statement from its PDF, or raises ReadingDeferred
    when the caller only allows stored data.
    """
    from services.financial.pending_statement_duplicates import METADATA_KEY, read_duplicate_disposition
    summary = _json_copy(item.summary, without='readiness')
    state = item.status
    projected_request = item.review_request
    stored_duplicate = (file.metadata_ or {}).get(METADATA_KEY, {}).get(item.statement_key or '') if file else None
    if state in ('ready', 'attention', 'duplicate_ignored') and (state == 'duplicate_ignored' or
            (stored_duplicate or {}).get('status') in ('ignored', 'restored')):
        try:
            from services.financial.pending_duplicate_projection import cached_disposition
            context = duplicate_context
            duplicate = cached_disposition(context, file, item.statement_key) if context is not None else None
            # Legacy decisions without guards require a full check. Current
            # guards cover source bytes, geometry, edits and retained work.
            proposal = None
            if duplicate is None or not duplicate.get('current'):
                proposal = read(item)
                duplicate = read_duplicate_disposition(session, file, proposal, projected_request)
            summary['duplicate_disposition'] = duplicate
            if duplicate and duplicate.get('current') and duplicate['status'] == 'ignored':
                state = 'duplicate_ignored'
                summary.update(can_import=False, problems=[], problem_count=0)
            elif state == 'duplicate_ignored':
                proposal = proposal or read(item)
                state, assessment = assess({**proposal, 'duplicate_disposition': duplicate}, projected_request)
                summary.update(assessment)
        except PdfMappingError as error:
            state = 'attention'
            summary.update(can_import=False, problems=[dict(message=str(error), row_id=None)], problem_count=1)
    if state in ('ready', 'attention'):
        from services.financial.statement_progress import review_progress
        progress = review_progress(file, item.statement_key) if file else None
        conflict = False
        cached_assessment = (progress or {}).get('assessment') or {}
        can_reuse = (progress and not validate_reviews and item.file_id not in saved_files
            and cached_assessment.get('revision') == summary.get('revision')
            and summary.get('review_model') == REVIEW_MODEL
            and cached_assessment.get('review_model') == REVIEW_MODEL)
        if can_reuse:
            from services.financial.effective_statement_review import resolve_review, conflict_summary
            projected_request, conflict = resolve_review(projected_request, progress)
            if not conflict:
                summary.update(cached_assessment)
                state = progress['assessment_status']
            else:
                state, summary = 'attention', conflict_summary(summary)
        elif (progress or validate_reviews or item.file_id in saved_files or 'can_import' not in summary
              or summary.get('review_model') != REVIEW_MODEL or _ProjectionInputs._trims(summary)):
            # A movement query's reading depends on its account's saved statements (the overlap trim): its
            # projection is read again whenever its stored readiness is not current.
            try:
                proposal = read(item)
                from services.financial.review_upgrade import upgrade_request
                projected_request = upgrade_request(item.review_request, proposal) or item.review_request
                from services.financial.effective_statement_review import resolve_review, conflict_summary
                projected_request, conflict = resolve_review(projected_request, proposal.get('saved_review'),
                    baseline=initial_request(proposal))
                state, assessment = assess(proposal, None if proposal.get('current_import') else projected_request)
                summary.update(assessment)
                if conflict and not proposal.get('current_import'):
                    state, summary = 'attention', conflict_summary(summary)
            except PdfMappingError as error:
                summary.update(can_import=False, problems=[dict(message=str(error), row_id=None)], problem_count=1)
    return state, summary, projected_request


def stored_copy_dispositions(session, case_id, items):
    """{item id: disposition} for system-ignored copies whose stored readiness is still current.

    The same test a batch read applies before showing an item as a copy: the
    readiness record the write side stored must match every current input
    (reading, saved review, duplicate decision, retained source). Nothing is
    read from a PDF and nothing is written; an outdated or missing record
    leaves the item out, so it stays work rather than being hidden.
    """
    items = [item for item in items if item.status == 'duplicate_ignored'
             and isinstance(item.summary.get('readiness'), dict)]
    if not items:
        return {}
    inputs = _ProjectionInputs(session, case_id, items)
    result = {}
    for item in items:
        stored = inputs.stored_readiness(item)
        if stored is None:
            continue
        state, summary, _ = stored
        disposition = summary.get('duplicate_disposition') or {}
        if state == 'duplicate_ignored' and disposition.get('status') == 'ignored' and disposition.get('current') is True:
            result[item.id] = disposition
    return result


def _readiness_pending(item):
    """Hold an item whose projection needs a reading the read path may not do."""
    summary = _json_copy(item.summary, without='readiness')
    retained = [p for p in summary.get('problems', []) if p.get('kind') not in ('coverage', 'coverage_load', 'readiness_pending')]
    extra = max(0, summary.get('problem_count', 0) - len(summary.get('problems', [])))
    problems = [dict(kind='readiness_pending', row_id=None, message=READINESS_PENDING_MESSAGE), *retained]
    summary.update(can_import=False, readiness_pending=True, problems=problems, problem_count=len(problems) + extra,
        coverage_review=dict(available=False, candidates=[], revision=None, matching_statement=False,
            reason=READINESS_PENDING_MESSAGE))
    # A held duplicate is shown for review too: its ignored status is no
    # longer established by current inputs.
    state = 'attention' if item.status in PROJECTED_STATUSES else item.status
    return state, summary, item.review_request


def _statement_reader(session, case_id, target_ids, allowed):
    """One request-local reader; `allowed(item)` decides whether a PDF may be re-read."""
    from services.financial.statement_import_overlap import ReadingDeferred
    from services.financial.request_timing import count
    cache, proposals = {}, {}
    def read_pending(item, *, include_duplicate_disposition=True):
        # This read owns one fresh projection. Legacy coverage hydration and
        # current batch assessment must not reconstruct the same statement
        # twice; no result survives this request or replaces an import check.
        if not allowed(item):
            raise ReadingDeferred()
        full_review = item.id in target_ids
        currency = item.summary.get('currency') or None
        key = (item.file_id, currency, item.statement_key, full_review, include_duplicate_disposition)
        if key not in proposals:
            count('statement_reads')
            try:
                proposals[key] = read_statement_import(session, case_id=case_id, evidence_file_id=item.file_id,
                    currency=currency, statement_id=item.statement_key or None, _cache=cache,
                    _include_period_checks=full_review, _include_duplicate_disposition=include_duplicate_disposition)
            except PdfMappingError as error:
                proposals[key] = error
        result = proposals[key]
        if isinstance(result, PdfMappingError):
            raise result
        return result
    return read_pending


def _pending_with_files(session, case_id):
    """(item, evidence file) for every prepared, unsaved period of the case.

    One evidence row per PDF, not one per prepared period: joining the file to
    every item transferred and decoded its metadata once per period (about
    100 MB and 16 s on a case with 3,000 prepared periods). Same rows, same
    order of filters as the join it replaces.
    """
    items = session.scalars(select(Item).join(Batch, Batch.id == Item.batch_id)
        .join(EvidenceFile, EvidenceFile.id == Item.file_id).where(Batch.case_id == case_id,
        EvidenceFile.case_id == case_id, Batch.status != 'removed',
        Item.status.in_(('ready', 'attention', 'pending_import')))).all()
    if not items:
        return []
    # Read-only copies for the comparison, reused per row while unchanged.
    from services.financial.source_lineage import case_files
    owners = case_files(session, case_id)
    return [(item, owners[item.file_id]) for item in items if item.file_id in owners]


def checked_batch_items(session, case_id, items, *, validate_reviews=False, reading='stored'):
    """Project batch items for display, navigation and admission.

    `reading` sets which statements may be reconstructed from their PDFs:
    'stored' (list reads, default) none; 'targets' only the requested items
    (opening one review); 'all' everything the projection needs (the write
    side and admission). A read never writes. An item whose projection needs
    a reading it may not do uses the readiness the write side stored for its
    current inputs, or is held as pending that update.
    """
    return _checked_batch_items(session, case_id, items, validate_reviews=validate_reviews, reading=reading)[0]


def _checked_batch_items(session, case_id, items, *, validate_reviews=False, reading='stored'):
    if reading not in READING_MODES:
        raise ValueError(f'Unknown batch reading mode: {reading}')
    from services.financial.request_timing import stage
    items = [item for item in items if item.status not in ('removed', 'superseded_reading')]
    # Failed/queued files have no statement reviews to compare. Do not rebuild
    # unrelated case statements while the investigator opens their recovery.
    if not items:
        return [], None
    from services.financial.statement_import_overlap import (coverage_review, summary_request, requires_decision,
        comparison_sources, duplicate_hold, duplicate_matches, ReadingDeferred, BOUNDARY_DAY_MESSAGE)
    from services.financial.repeated_activity import HOLD_MESSAGE as REPEATED_HOLD
    with stage('batch_pending'):
        pending = _pending_with_files(session, case_id)
    target_ids = {item.id for item in items}
    read_pending = _statement_reader(session, case_id, target_ids,
        lambda item: reading == 'all' or (reading == 'targets' and item.id in target_ids))
    with stage('batch_comparison'):
        sources, prepared = comparison_sources(session, case_id, pending, read_pending=read_pending)
    with stage('batch_inputs'):
        inputs = _ProjectionInputs(session, case_id, items)
        inputs.shared_duplicates = getattr(sources, 'duplicate_context', None)
    use_stored = reading != 'all' and not validate_reviews
    unhydrated = set(getattr(sources, 'unhydrated', ()) or ())
    projected = []
    with stage('batch_projection'):
        for item in items:
            file = inputs.files.get(item.file_id)
            held = False
            stored = inputs.stored_readiness(item) if use_stored and 'readiness' in item.summary else None
            if stored is not None:
                state, summary, projected_request = stored
            elif use_stored and inputs.outdated_projection(item):
                state, summary, projected_request = _readiness_pending(item)
                held = True
            else:
                try:
                    state, summary, projected_request = _project_item(session, case_id, item, file, read=read_pending,
                        saved_files=inputs.admitted, duplicate_context=getattr(sources, 'duplicate_context', None),
                        validate_reviews=validate_reviews)
                except ReadingDeferred:
                    state, summary, projected_request = _readiness_pending(item)
                    held = True
            projected.append((item, state, summary, projected_request, held))
    knowledge = {}
    with stage('batch_coverage'):
        for index, (item, state, summary, projected_request, held) in enumerate(projected):
            if held or state not in ('ready', 'attention'):
                continue
            raw = {**(projected_request or prepared.get(item.id) or summary_request(summary)),
                'statement_id': item.statement_key or None,
                'account_type': summary.get('account_type', (prepared.get(item.id) or {}).get('account_type', '')),
                # Where the statement starts in its file: a second printed statement
                # for the same account and dates in the same file is compared.
                'page_number': summary.get('page_number') or item.summary.get('page_number')}
            if (summary.get('duplicate_disposition') or {}).get('status'):
                # The copy rule's decision for this projection (statement_import_overlap._copy_of_retained).
                raw['_copy_rule_status'] = summary['duplicate_disposition']['status']
            if not projected_request and _ProjectionInputs._trims(summary):
                # The dates of this projection's own reading (a trimmed query's kept dates), not the stored ones.
                raw.update(period_start=summary.get('period_start', ''), period_end=summary.get('period_end', ''))
            review = coverage_review(session, case_id=case_id, file_id=item.file_id, request=raw, sources=sources,
                                     repeated=True)
            from services.financial.statement_import_overlap import later_queries_trim_themselves
            review = later_queries_trim_themselves(review, raw, file_id=item.file_id, statement_id=item.statement_key,
                                                   summary=summary)
            problems = [p for p in summary.get('problems', []) if p.get('kind') not in ('coverage', 'coverage_load', 'readiness_pending')]
            extra_count = max(0, summary.get('problem_count', 0) - len(summary.get('problems', [])))
            if raw.get('_coverage_error'):
                problems.append(dict(kind='coverage_load', row_id=None, message=raw['_coverage_error']))
            if requires_decision(review, raw):
                problems.append(dict(kind='coverage', matching_statement=duplicate_hold(review, raw), row_id=None,
                    message=(REPEATED_HOLD if review.get('repeated_activity') else
                        'This file prints another statement for the same bank, full account, holder, currency and statement period on a different page. Compare the two before importing either.'
                        if duplicate_hold(review, raw) and review.get('same_file_statement') else
                        BOUNDARY_DAY_MESSAGE if duplicate_hold(review, raw) and review.get('boundary_day') else
                        'A separate file matches this bank, full account, holder, currency and statement period. Compare the existing statement before importing another copy.'
                        if duplicate_hold(review, raw) else 'Another statement covers some of these dates. You can compare their payments now or after importing.'
                        + ((' ' + summary['overlap_trim']['message']) if (summary.get('overlap_trim') or {}).get('message') else '')),
                    # The statements the copy check matched (the same candidates the statement screen names), so the
                    # review queue can name each copy's original and say whether it is imported.
                    **(dict(matches=duplicate_matches(review)) if duplicate_hold(review, raw) else {})))
            if duplicate_hold(review, raw):
                summary['can_import'] = False
            conflict = _account_currency_conflict(session, case_id, summary, raw, knowledge)
            if conflict:
                problems.append(dict(kind='statement_detail', field='currency', row_id=None,
                    message=f"This statement prints {raw.get('currency')}, but its account's saved statements are in "
                            f"{conflict}. Check which currency applies before saving."))
                summary['can_import'] = False
            if unhydrated:
                # A comparison missing older pending statements could hide a
                # duplicate. Hold until the write side stores their identity.
                waiting = len(unhydrated)
                problems.insert(0, dict(kind='readiness_pending', row_id=None, message=COMPARISON_PENDING_MESSAGE.format(
                    count=waiting, plural='' if waiting == 1 else 's', verb='is' if waiting == 1 else 'are')))
                summary.update(can_import=False, comparison_pending=True)
            summary.update(coverage_review=review, problems=problems, problem_count=len(problems) + extra_count)
            # A fund statement set aside as not a payment statement has no problem and is never saveable: it stays
            # held (attention), the state its assessment stored, so the queue lists it as not a payment statement.
            held_aside = bool(summary.get('not_payment_statement')) and _not_payment_enabled()
            projected[index] = (item, 'attention' if problems or held_aside else 'ready', summary, projected_request, held)
    with stage('batch_finish'):
        result = _finish_projection(session, case_id, projected, inputs.files)
    return result, sources


def _not_payment_enabled():
    from services.financial import not_payment_statements
    return not_payment_statements.ENABLED


def _account_currency_conflict(session, case_id, summary, raw, knowledge):
    """The other currencies of a brokerage cash ledger's account when its own differs (field_proposals)."""
    from services.financial import field_proposals
    if not field_proposals.ACCOUNT_CURRENCY or not summary.get('brokerage_cash_ledger') or not raw.get('currency'):
        return ''
    if 'case' not in knowledge:
        knowledge['case'] = field_proposals.case_knowledge(session, case_id)
    values = dict(field_proposals.summary_values(summary), currency=raw.get('currency') or '',
                  institution=raw.get('institution') or summary.get('institution') or '',
                  holder=raw.get('holder') or summary.get('holder') or '',
                  account_number=raw.get('account_number') or summary.get('account') or '')
    return field_proposals.account_currency_conflict(values, knowledge['case'])


def _auto_save_hold(session, case_id, item, summary, file, ledger):
    """{reason, sentence} when the System may not save this ready statement on its own, else None.

    Only statements the System would save (no person's review, or details the
    System filled) are checked: a person's save stands on the person's look.
    """
    from services.financial import auto_save_guard
    from services.financial.queue_save import system_filled_only
    from services.financial.statement_progress import review_progress
    if not auto_save_guard.enabled():
        return None
    untouched = not item.review_request and not (file is not None and review_progress(file, item.statement_key))
    if not (untouched or system_filled_only(item, file)):
        return None
    if 'periods' not in ledger:
        ledger['periods'] = auto_save_guard.load_ledger(session, case_id)
    held = auto_save_guard.hold(summary, ledger=ledger['periods'],
        currency_basis=auto_save_guard.system_currency_basis(file, item.statement_key, summary.get('currency')),
        filename=file.original_filename if file is not None else '',
        named_currencies=summary.get('page_currencies') or ())
    return dict(reason=held[0], sentence=held[1]) if held else None


def _saved_from_other_files(session, case_id, projected, files):
    """The projection with every prepared statement (ready or attention) whose exact bytes and statement are already
    saved in this case from another file shown as that saved statement: 'imported', not offered for saving again.

    The review queue's rule (anything saved is never queue work: review_queue._saved_scopes, the same scopes,
    removals and empty shells included). d5b330d1 batch 30231f0a showed '3 prepared reviews ready · 76 transactions
    to import' while the queue held nothing to save: the 3 were byte-identical copies of statements two other files
    had saved (19, 0 and 57 payments), 2026-11-01. A copy saved from the same file is left to its own receipt."""
    open_items = [entry for entry in projected if entry[1] in ('ready', 'attention') and files.get(entry[0].file_id) is not None]
    if not open_items:
        return projected
    from services.financial.review_queue import _saved_scopes
    _, saved = _saved_scopes(session, case_id)
    matches = {}
    for item, _, _, _, _ in open_items:
        scope = (files[item.file_id].sha256, item.statement_key or '')
        saved_file = saved.get(scope)
        if saved_file is not None and saved_file != item.file_id:
            matches[item.id] = (saved_file, *scope)
    if not matches:
        return projected
    from postgres.models.financial import FinancialSourceDocument as Source
    sources = {}
    for source_id, file_id, sha, key, removal in session.execute(select(Source.id, Source.evidence_file_id,
            Source.sha256_at_ingestion, Source.metadata_['statement_import_statement_id'].as_string(),
            Source.metadata_['financial_import_removal']).where(
            Source.case_id == case_id, Source.status == 'admitted', Source.document_type == 'statement_review',
            Source.evidence_file_id.in_({saved_file for saved_file, _, _ in matches.values()}))):
        if not removal:
            sources.setdefault((file_id, sha, key or ''), []).append(source_id)
    result = []
    for entry in projected:
        item, state, summary, request, rest = entry
        found = sources.get(matches.get(item.id), []) if item.id in matches else []
        if len(found) != 1:
            result.append(entry)
            continue
        result.append((item, 'imported', {**summary, 'can_import': False, 'source_document_id': str(found[0]),
                       'saved_from_file_id': str(matches[item.id][0])}, request, rest))
    return result


def _finish_projection(session, case_id, projected, files):
    projected = _saved_from_other_files(session, case_id, projected, files)
    # A ready item may have been imported through its individual review. Resolve
    # all such receipts together rather than querying its saved rows per item.
    from services.financial.batch_import_history import current_imports
    from services.financial.batch_review_summary import tagged_problems
    from services.financial.effective_statement_review import batch_review_revision
    from services.financial.statement_progress import review_progress
    retained = current_imports(session, case_id, [UUID(summary['source_document_id'])
        for _, state, summary, _, _ in projected if state == 'imported' and summary.get('source_document_id')])
    result, ledger = [], {}
    for item, state, summary, projected_request, _ in projected:
        if state == 'imported' and summary.get('source_document_id') in retained:
            current = retained[summary['source_document_id']]
            issues, records, review = current['issues'], current['records'], current['review']
            summary.update(source_document_id=current['source_document_id'], account_id=current['account_id'], currency=current['currency'],
                balance_status=current['balance_status'], admission=current['admission'], checks=current['checks'])
            details = review.get('details', {})
            if details:
                summary.update(holder=details.get('holder', ''), account=details.get('account_number', ''),
                    institution=details.get('institution', ''), period_start=details.get('period_start', ''),
                    period_end=details.get('period_end', ''))
            unresolved = sum(not r.get('resolved_transaction_id') for r in records)
            summary.update(problems=issues[:50], problem_count=len(issues), incomplete_count=unresolved,
                transaction_count=current['transaction_count'], record_count=current['transaction_count'] + unresolved)
        if state not in ('ready', 'attention'):
            summary['can_import'] = False
        summary.pop('readiness', None)
        summary['disposition_revision'] = _digest(dict(status=item.status, request=item.review_request,
            decision=item.summary.get('import_decision')))
        summary['currency_revision'] = currency_revision(item, summary)
        summary['problems'] = tagged_problems(summary)
        # Older saved summaries can contain explicit JSON nulls for unknown
        # header fields. Keep the stored reading untouched, but do not let
        # comparing None with strings break the batch and its Next navigation.
        if summary.get('filename') is None:
            source = files.get(item.file_id)
            summary['filename'] = source.original_filename if source else 'Source unavailable'
        for key in ('currency', 'holder', 'account', 'institution', 'account_type', 'period_start', 'period_end'):
            if key in summary and summary[key] is None:
                summary[key] = ''
        summary.pop('auto_save_hold', None)
        if state == 'ready' and summary.get('can_import'):
            hold = _auto_save_hold(session, case_id, item, summary, files.get(item.file_id), ledger)
            if hold:
                # What the System could not prove: it does not save this statement on its own (auto_save_guard).
                summary['auto_save_hold'] = hold
        result.append(SimpleNamespace(id=item.id, file_id=item.file_id, statement_key=item.statement_key,
            status=state, summary=summary, review_request=projected_request,
            review_revision=batch_review_revision(item.review_request,
                review_progress(files[item.file_id], item.statement_key) if item.file_id in files else None)))
    return result


def _json_value(value):
    """The value exactly as the JSON column will return it."""
    return json.loads(json.dumps(value, default=str))


def _active_items(session, case_id, statuses, *conditions):
    return list(session.scalars(select(Item).join(Batch, Batch.id == Item.batch_id).where(
        Batch.case_id == case_id, Batch.status != 'removed', Item.status.in_(statuses), *conditions)
        .order_by(Item.id)))


def hydrate_comparison_inputs(session, *, case_id, item_ids=None, budget_seconds=None):
    """Write side: store the bank/product identity older pending summaries lack.

    Uses the same reading the batch comparison used to repeat on every GET,
    once per statement, then keeps it on the item. Returns counts.
    """
    from services.financial.statement_import_overlap import needs_hydration, HYDRATION_ERROR_KEY
    conditions = (Item.id.in_(list(item_ids)),) if item_ids is not None else ()
    # Never pending imports: the worker compares their summary with the
    # accepted request before writing the receipt.
    candidates = [item for item in _active_items(session, case_id, ('ready', 'attention'), *conditions)
                  if needs_hydration(item) and not item.summary.get(HYDRATION_ERROR_KEY)]
    started, cache, updates = time.monotonic(), {}, {}
    for item in candidates:
        if budget_seconds is not None and time.monotonic() - started >= budget_seconds:
            break
        snapshot = (item.status, deepcopy(item.summary), deepcopy(item.review_request))
        try:
            proposal = read_statement_import(session, case_id=case_id, evidence_file_id=item.file_id,
                currency=item.summary.get('currency') or None, statement_id=item.statement_key or None,
                _cache=cache, _include_period_checks=False)
            fields = {}
            if not item.review_request and 'institution' not in item.summary:
                fields['institution'] = proposal['metadata'].get('institution', '')
            if 'account_type' not in item.summary:
                fields['account_type'] = proposal['metadata'].get('account_type') or ''
        except PdfMappingError as error:
            fields = {HYDRATION_ERROR_KEY: str(error)}
        updates[item.id] = (snapshot, fields)
    written = _write_items(session, updates, lambda item, fields: setattr(item, 'summary', {**item.summary, **fields}))
    return dict(hydrated=written, skipped=len(updates) - written, remaining=len(candidates) - written)


READS_OUTSIDE_TRANSACTION = 'reads_outside_transaction'


def _read_outside_transaction(session):
    """For a session marked by the background sweep: its next reads run each in their own transaction.

    Postgres here runs READ COMMITTED, so every statement already reads its own snapshot and an open transaction
    gives the sweep no consistency. It did hold the tables' locks for as long as the Python work between reads
    took (measured 31 Oct 02:45: one batch_rounds transaction 270-337 s on financial_import_batches, which made a
    release's VACUUM FULL skip). Writes still go through _write_items' locked, checked transaction.
    """
    if session.info.get(READS_OUTSIDE_TRANSACTION):
        session.connection(execution_options={'isolation_level': 'AUTOCOMMIT'})


def _write_items(session, updates, apply):
    """Apply computed changes only to items nobody changed meanwhile, then commit."""
    if session.info.get(READS_OUTSIDE_TRANSACTION):
        # Leave the reading connection; the lock, the check and the write below share one real transaction.
        session.commit()
    written = _write_checked(session, updates, apply)
    _read_outside_transaction(session)
    return written


def _write_checked(session, updates, apply):
    if not updates:
        session.commit()
        return 0
    locked = {item.id: item for item in session.scalars(select(Item).where(Item.id.in_(list(updates)))
        .with_for_update(skip_locked=True).execution_options(populate_existing=True))}
    written = 0
    for item_id, (snapshot, change) in updates.items():
        item = locked.get(item_id)
        if item is None or (item.status, item.summary, item.review_request) != snapshot:
            continue  # Changed or locked by another writer; a later refresh retries.
        apply(item, change)
        written += 1
    session.commit()
    return written


def refresh_readiness(session, *, case_id, item_ids, budget_seconds=None):
    """Write side: store the readiness a batch read cannot compute without a PDF.

    Runs the same per-item projection a batch read used to run on every GET,
    re-reading each statement once, and stores the result with a fingerprint of
    its inputs. Stored item status and summary therefore stay current for every
    view, and the next read reuses them until an input changes.
    """
    items = _active_items(session, case_id, PROJECTED_STATUSES, Item.id.in_(list(item_ids))) if item_ids else []
    if not items:
        return dict(refreshed=0, skipped=0, remaining=0)
    inputs = _ProjectionInputs(session, case_id, items)
    target_ids = {item.id for item in items}
    read = _statement_reader(session, case_id, target_ids, lambda item: True)
    started, updates = time.monotonic(), {}
    for item in items:
        if budget_seconds is not None and time.monotonic() - started >= budget_seconds:
            break
        snapshot = (item.status, deepcopy(item.summary), deepcopy(item.review_request))
        try:
            projection = _project_item(session, case_id, item, inputs.files.get(item.file_id),
                read=read, saved_files=inputs.admitted, duplicate_context=inputs.duplicate_context, validate_reviews=False)
        except Exception:
            # One unexpected failure must not stop the rest; it stays held.
            log.exception('Stored readiness could not be computed for one batch item')
            continue
        updates[item.id] = (snapshot, _readiness_change(inputs, item, *projection))
    written = _write_items(session, updates, _apply_readiness)
    return dict(refreshed=written, skipped=len(updates) - written, remaining=len(items) - written)


def _readiness_change(inputs, item, state, summary, projected_request):
    """The stored (status, summary) for one projection, with its input fingerprint."""
    status = state if item.status in ('ready', 'attention') and state in ('ready', 'attention') else item.status
    body = _json_value(summary)
    changed = projected_request != item.review_request
    record = dict(version=READINESS_VERSION, state=state, request_changed=changed,
        request=_json_value(projected_request) if changed else None)
    # The fingerprint covers the values exactly as they will be stored.
    record['inputs'] = inputs.fingerprint(SimpleNamespace(id=item.id, file_id=item.file_id,
        statement_key=item.statement_key, status=status, review_request=item.review_request), status, body)
    return status, {**body, 'readiness': record}


def _apply_readiness(item, change):
    item.status, item.summary = change


def readiness_backlog(session, case_id, items=None):
    """Items a list read would hold, and older summaries awaiting identity, without reading PDFs."""
    if items is None:
        items = _active_items(session, case_id, PROJECTED_STATUSES)
    projected, sources = _checked_batch_items(session, case_id, items)
    stale = [item.id for item in projected if item.summary.get('readiness_pending')]
    return stale, sorted(getattr(sources, 'unhydrated', ()) or (), key=str)


def refresh_case_readiness(session, *, case_id, budget_seconds=None, items=None):
    """Bring a case's stored batch readiness up to date: identity first, then projections."""
    started = time.monotonic()
    def left():
        return None if budget_seconds is None else max(0.0, budget_seconds - (time.monotonic() - started))
    hydrated = hydrate_comparison_inputs(session, case_id=case_id, budget_seconds=left())
    if items is None:
        items = _active_items(session, case_id, PROJECTED_STATUSES)
    else:
        items = _active_items(session, case_id, PROJECTED_STATUSES, Item.id.in_([item.id for item in items])) if items else []
    refreshed = _store_current_readiness(session, case_id, items, budget_seconds=left()) if left() != 0.0 else \
        dict(refreshed=0, skipped=0, remaining=len(items))
    return dict(hydrated=hydrated['hydrated'], hydration_remaining=hydrated['remaining'], **refreshed)


def refresh_batch_readiness(session, *, case_id, batch_id, budget_seconds=None):
    """Refresh the stored readiness one batch's list read depends on."""
    batch = batch_for(session, case_id, batch_id)
    items = list(session.scalars(select(Item).where(Item.batch_id == batch.id, Item.status.in_(PROJECTED_STATUSES))))
    return refresh_case_readiness(session, case_id=case_id, budget_seconds=budget_seconds, items=items)


def _store_current_readiness(session, case_id, items, *, budget_seconds=None):
    """Store readiness for every item whose stored record is not current.

    Views that read stored summaries (the case's batch list) never project, so
    every such item is written: from stored inputs when they suffice, without
    reading its PDF, otherwise by re-reading that statement once. Items whose
    record is still current are left alone, so a repeat changes nothing.
    """
    from services.financial.statement_import_overlap import ReadingDeferred
    started = time.monotonic()
    def left():
        return None if budget_seconds is None else max(0.0, budget_seconds - (time.monotonic() - started))
    if not items:
        return dict(refreshed=0, skipped=0, remaining=0)
    inputs = _ProjectionInputs(session, case_id, items)
    stale, current, unvisited = [], {}, 0
    for item in items:
        if left() == 0.0:
            unvisited += 1
            continue
        if 'readiness' in item.summary and inputs.stored_readiness(item) is not None:
            continue
        if inputs.outdated_projection(item):
            stale.append(item.id)
            continue
        snapshot = (item.status, deepcopy(item.summary), deepcopy(item.review_request))
        try:
            projection = _project_item(session, case_id, item, inputs.files.get(item.file_id), read=_never_read,
                saved_files=inputs.admitted, duplicate_context=inputs.duplicate_context, validate_reviews=False)
        except ReadingDeferred:
            stale.append(item.id)
            continue
        current[item.id] = (snapshot, _readiness_change(inputs, item, *projection))
    written = _write_items(session, current, _apply_readiness)
    result = dict(refreshed=written, skipped=len(current) - written, remaining=len(current) - written + unvisited)
    if stale and left() != 0.0:
        reread = refresh_readiness(session, case_id=case_id, item_ids=stale, budget_seconds=left())
        result = {key: result[key] + reread[key] for key in result}
    elif stale:
        result['remaining'] += len(stale)
    return result


def refresh_file_readiness(session, *, case_id, file_id, statement_key=None):
    """After a write that changed one file's inputs, store every item it made stale.

    Best effort: a failure leaves those items held as pending, and the
    background sweep retries them. It never fails the write that called it.
    """
    try:
        conditions = [Item.file_id == file_id]
        if statement_key is not None:
            conditions.append(Item.statement_key == (statement_key or ''))
        items = _active_items(session, case_id, PROJECTED_STATUSES, *conditions)
        if not items:
            return dict(refreshed=0, skipped=0, remaining=0)
        return _store_current_readiness(session, case_id, items)
    except Exception:
        session.rollback()
        log.exception('Refreshing stored batch readiness failed; the background sweep will retry')
        return dict(refreshed=0, skipped=0, remaining=None)


def _never_read(item, **_):
    from services.financial.statement_import_overlap import ReadingDeferred
    raise ReadingDeferred()


def refresh_stale_readiness(factory, *, budget_seconds=20.0, max_cases=50):
    """Background sweep: refresh stored readiness case by case within a time budget."""
    started = time.monotonic()
    with factory() as db:
        cases = list(db.scalars(select(Batch.case_id).join(Item, Item.batch_id == Batch.id).where(
            Batch.status.notin_(('removed', 'preparing', 'pausing')), Item.status.in_(PROJECTED_STATUSES))
            .group_by(Batch.case_id).order_by(func.max(Batch.updated_at).desc()).limit(max_cases)))
    results = {}
    for case_id in cases:
        left = budget_seconds - (time.monotonic() - started)
        if left <= 0:
            break
        try:
            with factory() as db:
                db.info[READS_OUTSIDE_TRANSACTION] = True
                _read_outside_transaction(db)
                outcome = refresh_case_readiness(db, case_id=case_id, budget_seconds=left)
            if outcome['hydrated'] or outcome['refreshed']:
                results[str(case_id)] = outcome
        except Exception:
            log.exception('Stored batch readiness sweep failed for one case; other cases continue')
    return results


def currency_revision(item, summary=None):
    return _digest(dict(status=item.status, revision=(summary if summary is not None else item.summary).get('revision'), request=item.review_request))


def rebase_review_currency(old, new, raw, currency):
    """Keep row corrections and printed values when a draft currency changes."""
    from services.financial.currency_correction import rescale_minor
    baseline = initial_request(old)
    merged = initial_request(new)
    old_rows = {r['id']: r for r in baseline['rows']}
    new_rows = {r['id']: r for r in merged['rows']}
    for row in raw['rows']:
        changes = {key: value for key, value in row.items() if value != old_rows.get(row['id'], {}).get(key)}
        if row['id'] not in new_rows:
            if row.get('manual_page'):
                manual = deepcopy(row)
                if old['currency']:
                    for key in ('amount_minor', 'balance_minor'):
                        if manual.get(key) is not None:
                            manual[key] = rescale_minor(manual[key], old['currency'], currency)
                merged['rows'].append(manual)
            elif changes:
                raise PdfMappingError('The new currency changes a corrected row. Open that statement to compare it; no selected currencies were changed.', 409)
        else:
            new_rows[row['id']].update(changes)
            if old['currency']:
                # Preserve readable and manually corrected amounts even
                # when the selected label differs from printed symbols.
                for key in ('amount_minor', 'balance_minor'):
                    value = row.get(key)
                    if isinstance(value, str) and value.lstrip('-').isdigit():
                        new_rows[row['id']][key] = rescale_minor(value, old['currency'], currency)
                if row.get('direction'):
                    new_rows[row['id']]['direction'] = row['direction']
    for key, value in raw.items():
        if key not in ('rows', 'currency', 'expected_revision', 'statement_id', 'balance_exception_revision', 'coverage_review_revision') and value != baseline.get(key):
            merged[key] = deepcopy(value)
    merged.update(currency=currency, expected_revision=new['revision'], statement_id=new.get('statement_id'))
    check_proposed_rows(new, merged['rows'])
    return merged


def set_selected_currency(session, *, case_id, batch_id, selections, currency, actor, request_id=None):
    """Change unimported statements atomically; preserve all saved corrections."""
    from services.financial.currency_correction import currency_code
    try:
        currency = currency_code(currency)
    except ValueError as exc:
        raise PdfMappingError(str(exc), 422) from exc
    try:
        batch = batch_for(session, case_id, batch_id, True)
        if batch.worker_token and batch.lease_until and batch.lease_until.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc):
            raise PdfMappingError('The batch is still processing. Your selection is kept; retry when processing finishes.', 409)
        expected = {str(selection.id): selection.revision for selection in selections}
        if len(expected) != len(selections):
            raise PdfMappingError('Select each statement once.', 422)
        items = list(session.scalars(select(Item).where(Item.batch_id == batch.id, Item.id.in_([UUID(i) for i in expected])).order_by(Item.file_id, Item.id).with_for_update()))
        if len(items) != len(expected):
            raise PdfMappingError('A selected statement is not in this batch. Refresh the selection.', 404)
        request_key = str(request_id) if request_id else None
        fingerprint = _digest(dict(currency=currency, selections=expected, actor=str(actor.user_id)))
        if request_key:
            receipts = [next((entry for entry in item.summary.get('currency_history', [])
                if entry.get('request_id') == request_key), None) for item in items]
            if any(receipts):
                if not all(receipt and receipt.get('request_fingerprint') == fingerprint for receipt in receipts):
                    raise PdfMappingError('This currency request was already used for different changes. Refresh the saved result before starting another change.', 409)
                return dict(case_id=str(case_id), batch_id=str(batch_id), updated=len(items), currency=currency, already_applied=True)
        cache = {}
        for item in items:
            if item.status not in ('ready', 'attention'):
                raise PdfMappingError('A selected statement changed or was already imported. Refresh the selection; no currencies were changed.', 409)
            file = session.scalar(select(EvidenceFile).where(EvidenceFile.id == item.file_id, EvidenceFile.case_id == case_id).with_for_update().execution_options(populate_existing=True))
            if file is None:
                raise PdfMappingError('A selected file is not in this case.', 404)
            old = read_statement_import(session, case_id=case_id, evidence_file_id=item.file_id,
                currency=item.summary.get('currency') or None, statement_id=item.statement_key or None, _cache=cache)
            if old.get('current_import') or currency_revision(item, old) != expected[str(item.id)]:
                raise PdfMappingError('A selected statement reading changed or was imported. Refresh the selection.', 409)
            saved = old.get('saved_review')
            raw = item.review_request or (saved or {}).get('request') or initial_request(old)
            from services.financial.review_upgrade import upgrade_request
            raw = upgrade_request(raw, old) or raw
            if saved and item.review_request and saved['request'] != raw:
                raise PdfMappingError('A selected statement has different saved reviews. Open it to compare those corrections first.', 409)
            if raw['expected_revision'] != old['revision']:
                raise PdfMappingError('A selected statement has corrections from an earlier reading. Open its saved review first.', 409)
            new = read_statement_import(session, case_id=case_id, evidence_file_id=item.file_id,
                currency=currency, statement_id=item.statement_key or None, _cache=cache)
            merged = rebase_review_currency(old, new, raw, currency)
            # A currency decision also saves the current draft for individual
            # review, so leaving the batch cannot restore the old currency.
            record = dict(request=merged, review_revision=_digest(merged), saved_at=datetime.now(timezone.utc).isoformat(),
                saved_by=dict(user_id=str(actor.user_id), name=actor.name, **origin_field(actor)))
            metadata = deepcopy(file.metadata_ or {})
            previous = metadata.get('financial_review_progress', {}).get(item.statement_key or '')
            if previous:
                metadata.setdefault('financial_review_history', []).append(previous)
            metadata.setdefault('financial_review_progress', {})[item.statement_key or ''] = record
            file.metadata_ = metadata
            new['saved_review'] = record
            state, summary = assess(new, merged)
            history = list(item.summary.get('currency_history', []))
            history.append(dict(before=old['currency'], after=currency, at=record['saved_at'], actor=record['saved_by'],
                request_id=request_key, request_fingerprint=fingerprint))
            item.status = state
            item.review_request = merged
            item.summary = {**item.summary, **summary, 'currency_history': history}
        session.commit()
        for item in items:
            refresh_file_readiness(session, case_id=case_id, file_id=item.file_id, statement_key=item.statement_key or '')
        return dict(case_id=str(case_id), batch_id=str(batch_id), updated=len(items), currency=currency)
    except Exception:
        session.rollback()
        raise


def next_problem(session, *, case_id, batch_id, item_id, direction="next", review_group=None):
    from services.financial.batch_review_summary import matches_group, validate_group
    validate_group(review_group)
    batch_for(session, case_id, batch_id)
    items = checked_batch_items(session, case_id, list(session.scalars(select(Item).where(Item.batch_id == batch_id))))
    _sort_statements(session, case_id, items)
    index = next((n for n, item in enumerate(items) if item.id == item_id), None)
    if index is None:
        raise PdfMappingError('Statement not found in this batch.', 404)
    ordered = items[index+1:] + items[:index]
    if direction == 'previous':
        ordered.reverse()
    # Only statements with something to act on: never a saved statement's check
    # history, a copy, or a note that asks nothing (the "next problem" that
    # opened with nothing to fix).
    from services.financial.batch_review_summary import needs_decision
    remaining = [i for i in ordered if needs_decision(i) and matches_group(i, review_group)]
    following = remaining[0] if remaining else None
    from services.financial.review_queue import actionable_problems
    from services.financial.batch_review_summary import REASONS
    problems = actionable_problems(following.summary) if following else []
    if review_group in REASONS:
        problems = [p for p in problems if p.get('review_reason') == review_group] or problems
    return dict(case_id=str(case_id), batch_id=str(batch_id), remaining=len(remaining),
        item_id=str(following.id) if following else None,
        row_id=next((p.get('row_id') for p in problems if p.get('row_id')), None))


def next_statement(session, *, case_id, batch_id, item_id, direction="next", review_group=None):
    from services.financial.batch_review_summary import matches_group, validate_group
    validate_group(review_group)
    batch_for(session, case_id, batch_id)
    from services.financial.batch_file_overview import is_system_copy
    items = list(session.scalars(select(Item).where(Item.batch_id == batch_id,
        Item.status.notin_(('removed', 'superseded_reading')))))
    items = checked_batch_items(session, case_id, items)
    _sort_statements(session, case_id, items)
    if not review_group:
        # Unfiltered Previous/Next still steps over copies the system set aside;
        # they stay listed (and openable) in the batch, but are not work.
        items = [i for i in items if i.id == item_id or not is_system_copy(i)]
    index = next((n for n, item in enumerate(items) if item.id == item_id), None)
    if index is None:
        raise PdfMappingError('Statement not found in this batch.', 404)
    if review_group:
        matching = [i for i in items if matches_group(i, review_group)]
        ordered = list(reversed(items[:index])) if direction == 'previous' else items[index+1:]
        following = next((i for i in ordered if matches_group(i, review_group)), None)
        return dict(case_id=str(case_id), batch_id=str(batch_id), item_id=str(following.id) if following else None,
            row_id=None, position=matching.index(following)+1 if following else 0, total=len(matching))
    target = index + (-1 if direction == 'previous' else 1)
    following = items[target] if 0 <= target < len(items) else None
    return dict(case_id=str(case_id), batch_id=str(batch_id), item_id=str(following.id) if following else None,
                row_id=None, position=(target if following else index) + 1, total=len(items))


def available_batch_references(session, case_id, files):
    referenced = {UUID(f[key]) for f in files for key in ('source_id', 'file_id') if f.get(key)}
    return {str(id) for id in session.scalars(select(EvidenceFile.id).where(EvidenceFile.case_id == case_id, EvidenceFile.id.in_(referenced)))}


def project_batch_files(files, available):
    """Keep batch list, detail and recovery consistent without writes on GET."""
    files = deepcopy(files)
    for file in files:
        recovery = file.get('recovery') or {}
        if recovery.get('action') == 'source_unavailable':
            identifier = recovery.get('review_file_id')
            file['review_file_id'] = identifier if identifier in available else None
            file['error'] = recovery['message']
            file['status'] = 'error'
            continue
        file['review_file_id'] = file.get('file_id') if file.get('file_id') in available else file.get('source_id') if file.get('source_id') in available else None
        if file.get('file_id') not in available:
            file['error'] = ('The prepared reading is unavailable. The original PDF is retained; Retry this file prepares a new reading without removing saved payments.' if file.get('source_id') in available else 'The original PDF is not available in this case. Restore the original evidence before retrying; existing payment history is retained.')
            if file['status'] in TERMINAL_FILES:
                file['status'] = 'error'
    return files


def batch_file_ids(session, case_id, batch_id):
    """The evidence ids of a batch's files, as its detail lists them (``files[].file_id``): the review queue's
    filter for "this batch", sent as one batch id instead of hundreds of file ids in an address."""
    return [UUID(file['file_id']) for file in batch_for(session, case_id, batch_id).files or [] if file.get('file_id')]


def batch_failed_source_ids(session, case_id, batch_id):
    """The sources this batch failed to prepare (``files[].source_id``, else the file id, of its 'error' files):
    which of the review queue's per-file records (couldn't read, copies, removed) are this batch's
    (review_queue.case_review_queue). Only failures: a source this batch prepared that failed in another batch
    is that batch's record (d5b330d1 batch 35443127, no failures, would have counted 12 removed)."""
    return [file.get('source_id') or file['file_id'] for file in batch_for(session, case_id, batch_id).files or []
            if file.get('status') == 'error' and (file.get('source_id') or file.get('file_id'))]


def batch_status(session, *, case_id, batch_id, offset=0, limit=100, only_problems=False, review_group=None, queue=True):
    """Batch list read: stored projections only, no PDF reading and no writes.

    ``queue=False``: everything but the review queue's lists (statement_summary.queue stays None, unread files are not
    marked from the queue), with the open statements those lists need under ``_queue_items``; ``with_queue_lists``
    adds them. Without the queue the view is a function of rows only, so the page keeps it (routers: batch-base)."""
    from services.financial.batch_review_summary import validate_group
    from services.financial.request_timing import stage
    validate_group(review_group)
    with stage('batch_load'):
        batch = batch_for(session,case_id,batch_id)
        items=list(session.scalars(select(Item).where(Item.batch_id==batch.id).order_by(Item.file_id,Item.statement_key)))
    items=checked_batch_items(session, case_id, items)
    with stage('batch_summaries'):
        return _batch_view(session, case_id, batch_id, batch, items, offset=offset, limit=limit,
            only_problems=only_problems, review_group=review_group, queue=queue)


# Every statement of a batch: the page keeps this one view and answers each filter and page from it
# (page_of_batch_view).
WHOLE_BATCH = 1_000_000


def page_of_batch_view(view, *, offset=0, limit=100, only_problems=False, review_group=None):
    """``view`` (batch_status with limit=WHOLE_BATCH) narrowed in place to one filter and page, as batch_status gives
    them: only these five fields depend on the filter, and matches_group reads only an item's status and summary."""
    from types import SimpleNamespace
    from services.financial.batch_review_summary import group_label, matches_group
    if 'items' not in view:
        return view
    shown = [item for item in view['items']
             if matches_group(SimpleNamespace(status=item['status'], summary=item), review_group)
             and (not only_problems or item.get('problem_count', 0))]
    view.update(review_group=review_group, review_group_label=group_label(review_group), total=len(shown),
                offset=offset, items=shown[offset:offset + limit])
    return view


def with_queue_lists(session, case_id, view):
    """``view`` (batch_status(queue=False)) with the review queue's lists added in place, as batch_status gives them."""
    from types import SimpleNamespace
    open_items = [SimpleNamespace(id=entry[0], file_id=entry[1], statement_key=entry[2], status=entry[3])
                  for entry in view.pop('_queue_items')]
    view['statement_summary']['queue'] = _as_the_queue_lists(session, case_id, open_items, view['files'])
    return view


# Queue lists a statement can stand in when it is not the investigator's work: named on the progress line by what
# it is, not counted as "still to finish". Every other list (waiting, unexplained, or no queue entry) stays work.
SETTLED_QUEUE_LISTS = ('ready', 'filled', 'saving', 'rechecking', 'reader_fix', 'unreadable', 'copies', 'not_payment',
                       'left_unimported', 'imported', 'assigned')


def _as_the_queue_lists(session, case_id, items, files):
    """What the review queue says about this batch's unsaved statements and unread files, or None.

    d5b330d1 batch 30231f0a, 1 Nov: the page said "11 prepared reviews still to finish" (+14 possible duplicates)
    and "7 files still need reading" while the queue held nothing waiting: the 25 statements were copies (15), fund
    statements (7), waiting for a reader fix (2) and unreadable (1); 6 of the 7 files had been read in other batches
    and the 7th was a copy of a file already read. Read from the queue's current view only (never built here: the
    page keeps its own words until the queue exists); each statement is matched by file and statement key, and a
    statement the queue does not list stays "still to finish". When the case changed since the queue's last view,
    that view is used and ``updating`` says so (current_view(latest=True)).

    Files: an unread (failed) file is marked on ``files`` with set_aside 'read_elsewhere' when the queue lists a
    statement from it, or 'copy' when the queue links it to identical bytes read from another upload."""
    open_items = [item for item in items if item.status in ('ready', 'attention')]
    unread = [file for file in files if file.get('status') == 'error' and not file.get('set_aside')]
    if not open_items and not unread:
        return None
    from services.financial.review_queue import current_view, _rechecked_by_recovery, REREAD_BUCKETS
    # Never inside a cached view: the queue's view is the queue's own cache, not a row (missing or an earlier copy
    # now, current later at the same rows), so the batch page adds these lists to its kept part on every open.
    try:
        view, updating = current_view(session, case_id, latest=True)
    except Exception:
        session.rollback()
        return None
    if view is None:
        return None
    by_statement, by_file = {}, {}
    for entry in view['entries']:
        for file_id in entry.get('file_ids') or ():
            by_file.setdefault(file_id, []).append(entry)
            by_statement.setdefault((file_id, entry.get('statement_id') or ''), []).append(entry)
    copies = {record.get('file_id') for record in view.get('copy_files') or ()} | {
        record.get('source_id') for record in view.get('copy_files') or ()}
    wanted = {}
    for item in open_items:
        found = by_statement.get((str(item.file_id), item.statement_key or ''), [])
        if len({entry['bucket'] for entry in found}) == 1:
            wanted[str(item.id)] = dict(found[0])
    moved = _rechecked_by_recovery(session, case_id, [entry for entry in wanted.values()
                                                      if entry['bucket'] in REREAD_BUCKETS]) if wanted else []
    moved = {entry['id']: entry['bucket'] for entry in moved or ()}
    result = dict(still_to_finish=0, updating=updating, **{name: 0 for name in SETTLED_QUEUE_LISTS})
    for item in open_items:
        entry = wanted.get(str(item.id))
        bucket = moved.get(entry['id'], entry['bucket']) if entry else None
        result[bucket if bucket in SETTLED_QUEUE_LISTS else 'still_to_finish'] += 1
    for file in unread:
        ids = {file.get('file_id'), file.get('source_id')} - {None}
        if any(by_file.get(i) for i in ids):
            file['set_aside'] = 'read_elsewhere'
        elif ids & copies:
            file['set_aside'] = 'copy'
    return result


def _batch_view(session, case_id, batch_id, batch, items, *, offset, limit, only_problems, review_group, queue=True):
    from services.financial.import_operations import operations_for
    from services.financial.batch_review_summary import matches_group, review_summary, statement_summary, group_label, needs_decision
    from services.financial.review_queue import actionable_problems
    _sort_statements(session, case_id, items)
    shown=[i for i in items if matches_group(i, review_group) and (not only_problems or i.summary.get('problem_count', 0))]
    counts={state:sum(i.status==state for i in items) for state in ('ready','attention','pending_import','imported','skipped','assigned','duplicate_ignored')}
    file_ids = {UUID(f['file_id']) for f in batch.files if f.get('file_id')}
    job_ids = list(session.scalars(select(EvidenceFile.engine_job_id).where(EvidenceFile.case_id == case_id, EvidenceFile.id.in_(file_ids), EvidenceFile.engine_job_id.is_not(None)))) if file_ids else []
    files = project_batch_files(batch.files, available_batch_references(session, case_id, batch.files))
    # A file that failed and was since removed from Financial (or left the case) is not reading work, as the review
    # queue counts it ('removed files'); the page names it instead of counting it as still to read.
    from services.financial.review_queue import _set_aside_reason
    for file in files:
        if file.get('status') == 'error':
            reason = _set_aside_reason(session, case_id, file)
            if reason:
                file['set_aside'] = reason
    summary = statement_summary(items)
    summary['queue'] = _as_the_queue_lists(session, case_id, items, files) if queue else None
    from services.financial.batch_file_overview import file_overview
    later = {} if queue else dict(_queue_items=[[str(i.id), str(i.file_id), i.statement_key, i.status] for i in items
                                                if i.status in ('ready', 'attention')])
    return dict(**later,id=str(batch.id),case_id=str(case_id),status=batch.status,files=files,counts=counts, reading_job_ids=job_ids,
        statement_summary=summary, file_overview=file_overview(items),
        review_summary=review_summary(items), review_group=review_group, review_group_label=group_label(review_group),
        operations=operations_for(session, case_id, batch_id),
        statements_with_issues=sum(needs_decision(i) for i in items),
        available_statements=sum(import_available(i) for i in items),
        available_records=sum(i.summary.get('record_count', i.summary.get('transaction_count', 0)) for i in items if import_available(i)),
        available_transactions=sum(i.summary.get('transaction_count', 0) for i in items if import_available(i)),
        available_incomplete=sum(i.summary.get('incomplete_count', 0) for i in items if import_available(i)),
        issues_count=sum(len(actionable_problems(i.summary)) for i in items if needs_decision(i)),
        needs_decision=sum(needs_decision(i) for i in items),
        ready_transactions=sum(i.summary.get('transaction_count',0) for i in items if i.status=='ready'),
        ready_revision=ready_revision(items),total=len(shown),offset=offset,
        readiness_pending=sum(bool(i.summary.get('readiness_pending')) for i in items),
        comparison_pending=sum(bool(i.summary.get('comparison_pending')) for i in items),
        items=[dict(id=str(i.id),file_id=str(i.file_id),statement_id=i.statement_key or None,status=i.status,**i.summary) for i in shown[offset:offset+limit]])


# Neil's decision (2026-10-26, fin-queue3 L24): the first save of the current reading over a review saved on an
# older reading is assessed as it stands once saved (it is then the statement's saved review), not against the
# review it replaces, which import admission refuses as an older reading. Off: that first save is held
# ('attention') and only a second save reaches the reading's real state, as before.
SAVE_OVER_OLDER = os.environ.get('LOUPE_FINANCIAL_SAVE_OVER_OLDER_READING', '1').strip().lower() not in (
    '0', 'false', 'no', 'off')


def _assessed_against(proposal, saved, payload):
    """The reading save_review assesses ``payload`` against: when the saved review it replaces belongs to an older
    reading and the draft is on the current one, the draft is that statement's saved review."""
    if not (SAVE_OVER_OLDER and saved and saved['request'].get('expected_revision') != proposal['revision']
            and payload.get('expected_revision') == proposal['revision']):
        return proposal
    replaced = {key: value for key, value in saved.items() if key not in CARRIED_QUESTIONS}
    return {**proposal, 'saved_review': {**replaced, 'request': payload}}


def save_review(session, *, case_id, batch_id, item_id, request, expected_review_revision, actor=None):
    """Persist the selected draft and return its local assessment.

    Current batch reads and import admission separately check competing sources.
    Saving progress must not parse all pending case statements under these locks.
    """
    batch=batch_for(session,case_id,batch_id,True)
    file_id = session.scalar(select(Item.file_id).where(Item.id == item_id, Item.batch_id == batch.id))
    if file_id is not None:
        session.execute(select(EvidenceFile).where(EvidenceFile.id == file_id,
            EvidenceFile.case_id == case_id).with_for_update().execution_options(populate_existing=True)).all()
    item=session.scalar(select(Item).where(Item.id==item_id,Item.batch_id==batch.id).with_for_update())
    if item is None or item.status == 'removed': raise PdfMappingError('Statement not found in this batch.',404)
    if item.status == 'superseded_reading':
        raise PdfMappingError('This reading was replaced by a newer one. Return to the batch to open its current statements. Your earlier review remains in history.', 409)
    from services.financial.statement_progress import review_progress
    from services.financial.effective_statement_review import batch_review_revision, resolve_review, request_signature
    file = session.get(EvidenceFile, file_id)
    saved = review_progress(file, item.statement_key)
    if batch_review_revision(item.review_request, saved) != expected_review_revision:
        raise PdfMappingError('Another user saved changes to this review. Reopen it from the batch before saving.',409)
    if item.status in ('pending_import','imported'): raise PdfMappingError('This statement is already being imported or was imported.',409)
    if item.status == 'skipped': raise PdfMappingError('Restore this statement to review from the batch before saving further changes.',409)
    if request.statement_id != (item.statement_key or None): raise PdfMappingError('Open this statement period from the batch again.',409)
    if request.replaces_source_document_id: raise PdfMappingError('Replace a previous import through its individual review, not bulk import.',422)
    proposal=read_statement_import(session,case_id=case_id,evidence_file_id=item.file_id,currency=request.currency,statement_id=request.statement_id)
    if item.status == 'duplicate_ignored':
        # The stored status lags an explicit restore until the batch re-reads;
        # refuse only while the ignore decision is still current, as batch_status projects it.
        from services.financial.pending_statement_duplicates import read_duplicate_disposition
        duplicate = read_duplicate_disposition(session, file, proposal, item.review_request)
        if duplicate and duplicate.get('current') and duplicate['status'] == 'ignored':
            raise PdfMappingError('Restore this duplicate explicitly before saving further changes.',409)
    if request.expected_revision != proposal['revision']:
        raise PdfMappingError('The saved reading changed. Reopen this statement before saving corrections.', 409)
    # Save incomplete edits without discarding their source rows or page references.
    check_proposed_rows(proposal, [r.model_dump() for r in request.rows])
    from services.financial.judgements import stamp_checks
    request = stamp_checks(request, (saved or {}).get('request') or item.review_request, actor)
    payload = request.model_dump(mode='json')
    _, conflict = resolve_review(item.review_request, saved, baseline=initial_request(proposal))
    if conflict and request_signature(payload) != request_signature(saved['request']):
        raise PdfMappingError('The individual statement and batch have different saved edits. Load the saved individual review or explicitly compare both before saving.', 409)
    answered = _answers_carried_question(saved, actor)
    if answered:
        # The person's save is the answer: the reading is assessed without the carried question.
        proposal = {**proposal, 'saved_review': {k: v for k, v in (proposal.get('saved_review') or {}).items()
                                                 if k not in CARRIED_QUESTIONS}}
    status,summary=assess(_assessed_against(proposal, saved, payload),payload)
    summary.update(filename=item.summary['filename'],source_id=item.summary['source_id'])
    for key in ('import_decision','import_decision_history'):
        if key in item.summary: summary[key] = item.summary[key]
    item.status=status;item.summary=summary;item.review_request=payload
    if not saved or payload != saved['request'] or answered:
        metadata = deepcopy(file.metadata_ or {})
        if saved:
            metadata.setdefault('financial_review_history', []).append(saved)
        updated = {**(saved or {}), 'request': payload, 'review_revision': _digest(payload),
            'saved_at': datetime.now(timezone.utc).isoformat(), 'assessment': summary, 'assessment_status': status,
            'initial_request_signature': (saved or {}).get('initial_request_signature') or request_signature(initial_request(proposal)),
            'superseded_request_signatures': sorted(set([*(saved or {}).get('superseded_request_signatures', []),
                *([request_signature(saved['request'])] if saved else [])]))}
        updated['saved_by'] = (dict(user_id=str(actor.user_id), name=actor.name, **origin_field(actor)) if actor else
            dict(name='Batch review', batch_id=str(batch_id)))
        if answered:
            # The carried record with its question stays in the review history (appended above).
            for key in CARRIED_QUESTIONS:
                updated.pop(key, None)
        metadata.setdefault('financial_review_progress', {})[item.statement_key or ''] = updated
        file.metadata_ = metadata
        from services.financial.manual_change_kinds import record_review_edit
        record_review_edit(session, kind='statement_review_edit', case_id=case_id, evidence_file_id=item.file_id,
                           before=saved['request'] if saved else initial_request(proposal), after=payload,
                           actor=actor, proposal=proposal)
        saved = updated
    session.commit()
    result = dict(status=item.status, review_revision=batch_review_revision(item.review_request, saved))
    # Keep the stored readiness of this period current for every batch view.
    refresh_file_readiness(session, case_id=case_id, file_id=item.file_id, statement_key=item.statement_key)
    return result


def confirm_review(*, session_factory, case_id, batch_id, item_id, request,
        expected_review_revision, actor, resolve_path):
    """Save and import one reviewed statement, retaining the batch's durable job.

    Other ready statements remain untouched. Retrying the same submitted values
    resumes the pending job or returns its receipt without importing twice.
    """
    raw = request.model_dump(mode='json')
    with session_factory() as session:
        batch = batch_for(session, case_id, batch_id, True)
        item = session.scalar(select(Item).where(Item.id == item_id, Item.batch_id == batch.id).with_for_update())
        if item is None:
            raise PdfMappingError('Statement not found in this batch.', 404)
        if item.status in ('pending_import', 'imported'):
            if item.review_request != raw:
                raise PdfMappingError('This statement is already being imported or was imported with different values. Reopen it to check the result.', 409)
        else:
            require_running(batch)
            from services.financial.effective_statement_review import batch_review_revision, request_signature
            from services.financial.statement_progress import review_progress
            shared = review_progress(session.get(EvidenceFile, item.file_id), item.statement_key)
            unchanged_retry = item.review_request == raw and (
                not shared or request_signature(shared['request']) == request_signature(raw))
            save_review(session, case_id=case_id, batch_id=batch_id, item_id=item_id,
                request=request, expected_review_revision=(batch_review_revision(item.review_request, shared)
                    if unchanged_retry else expected_review_revision), actor=actor)
            batch = batch_for(session, case_id, batch_id, True)
            item = session.scalar(select(Item).where(Item.id == item_id, Item.batch_id == batch.id)
                .with_for_update().execution_options(populate_existing=True))
            if item.review_request != raw:
                raise PdfMappingError('Another reviewer changed these values. Reopen the statement before importing.', 409)
            if item.status != 'imported':
                if not import_available(item):
                    raise PdfMappingError('This statement cannot be imported yet. ' + ' '.join(
                        p['message'] for p in item.summary.get('problems', [])[:3]), 422)
                item.status = 'pending_import'
                item.summary = {**item.summary, 'import_actor':dict(name=actor.name, email=actor.email, user_id=str(actor.user_id), **origin_field(actor))}
                batch.status = 'preparing'
        session.commit()
    with session_factory() as session:
        if session.get(Item, item_id).status != 'imported':
            require_running(batch_for(session, case_id, batch_id))
    _import_item(session_factory, case_id, batch_id, item_id, resolve_path)
    with session_factory() as session:
        item = session.scalar(select(Item).where(Item.id == item_id, Item.batch_id == batch_id))
        if item.status != 'imported':
            raise PdfMappingError(' '.join(p['message'] for p in item.summary.get('problems', [])[:3]) or
                'The import is still running. Reopen this statement to check its result.', 409)
        from services.financial.batch_import_history import current_imports
        current = current_imports(session, case_id, [UUID(item.summary['source_document_id'])])[item.summary['source_document_id']]
        unresolved = sum(not row.get('resolved_transaction_id') for row in current['records'])
        return dict(case_id=str(case_id), evidence_file_id=str(item.file_id), source_document_id=current['source_document_id'],
            account_id=current['account_id'], transaction_count=current['transaction_count'], incomplete_count=unresolved,
            record_count=current['transaction_count'] + unresolved, applied=True)


def queue_import(session, *, case_id,batch_id,expected_revision,actor,request_id=None):
    from services.financial.import_operations import operation_view
    batch=batch_for(session,case_id,batch_id,True)
    operation_id = request_id or uuid5(batch_id, 'import:' + expected_revision)
    existing = session.get(Operation, operation_id)
    if existing:
        if existing.case_id != case_id or existing.batch_id != batch_id or existing.expected_revision != expected_revision:
            raise PdfMappingError('This import request belongs to a different selection. Refresh the batch.', 409)
        return dict(queued=existing and len(existing.outcomes), operation=operation_view(existing))
    require_running(batch)
    items=list(session.scalars(select(Item).where(Item.batch_id==batch.id).with_for_update()))
    # Serialize the effective draft snapshot with standalone saves. That path
    # locks only the file and reads pending items without locking them, avoiding
    # a reverse item/file lock dependency.
    session.execute(select(EvidenceFile).where(EvidenceFile.case_id == case_id,
        EvidenceFile.id.in_({item.file_id for item in items})).order_by(EvidenceFile.id)
        .with_for_update().execution_options(populate_existing=True)).all()
    # First preserve the scope the user actually saw, including a newly ready
    # item that fresh validation might subsequently hold. Then validate that
    # same scope against current source readings before accepting the job.
    displayed = checked_batch_items(session, case_id, items)
    if ready_revision(displayed) != expected_revision:
        raise PdfMappingError('The ready statements changed. Refresh the batch before confirming.', 409)
    checked=checked_batch_items(session, case_id, items, validate_reviews=True, reading='all')
    if ready_revision(checked)!=expected_revision: raise PdfMappingError('The ready statements changed. Refresh the batch before confirming.',409)
    ready_ids={i.id for i in checked if import_available(i)}
    ready=[i for i in items if i.id in ready_ids]
    if not ready: raise PdfMappingError('There are no new statement records available to import.',422)
    operation = claim_ready(session, case_id=case_id, batch=batch, ready=ready, checked=checked,
        operation_id=operation_id, expected_revision=expected_revision, actor=actor)
    if operation is None:
        existing = session.get(Operation, operation_id)
        if existing and (existing.case_id, existing.batch_id, existing.expected_revision) == (case_id, batch_id, expected_revision):
            return dict(queued=len(existing.outcomes), operation=operation_view(existing))
        raise PdfMappingError('The ready statements changed. Refresh the batch before confirming.', 409)
    session.commit()
    return dict(queued=len(ready), operation=operation_view(operation))


def _actor_id(actor):
    return str(actor.user_id) if getattr(actor, 'user_id', None) else None


def claim_ready(session, *, case_id, batch, ready, checked, operation_id, expected_revision, actor):
    """Claim validated ready items for import under one receipt; the worker imports them.

    The caller holds the batch, item and evidence locks and has validated
    `ready` (rows) against `checked` (their current projections). Returns the
    receipt, or None (rolled back) when another confirmation claimed any of
    them first. Does not commit.
    """
    batch_id = batch.id
    # Claim each statement only while it is still unclaimed. In PostgreSQL the
    # batch row lock already serialises confirmations; this compare-and-set
    # keeps "imported once" independent of lock order and of databases without
    # row locks. A confirmation that loses the race claims nothing and stops.
    claimed = session.execute(update(Item).where(Item.id.in_([i.id for i in ready]),
        Item.status.in_(('ready', 'attention'))).values(status='pending_import')
        .execution_options(synchronize_session=False)).rowcount
    if claimed != len(ready):
        session.rollback()
        return None
    operation = Operation(id=operation_id, case_id=case_id, batch_id=batch_id, expected_revision=expected_revision,
        actor=dict(name=actor.name, user_id=_actor_id(actor), **origin_field(actor)),
        outcomes=[dict(item_id=str(i.id), file_id=str(i.file_id), filename=i.summary.get('filename', ''),
            period_start=i.summary.get('period_start', ''), period_end=i.summary.get('period_end', ''),
            status='queued') for i in ready])
    session.add(operation)
    for item in ready:
        item.status='pending_import'
        projection = next(i for i in checked if i.id == item.id)
        if projection.review_request != item.review_request:
            metadata = deepcopy(item.summary)
            metadata.setdefault('review_upgrade_history', []).append(dict(request=item.review_request,
                at=datetime.now(timezone.utc).isoformat(), actor_id=_actor_id(actor)))
            item.summary = metadata
            item.review_request = projection.review_request
        checked_summary = {key: value for key, value in {**item.summary, **projection.summary}.items() if key != 'readiness'}
        item.summary={**checked_summary,'import_operation_id':str(operation_id), 'import_actor':dict(name=actor.name,email=actor.email,user_id=_actor_id(actor), **origin_field(actor))}
    batch.status='preparing'
    return operation


def leave_unimported(session, *, case_id, batch_id, item_id, action, reason, expected_revision, actor):
    batch_for(session, case_id, batch_id, True)
    item = session.scalar(select(Item).where(Item.id == item_id, Item.batch_id == batch_id).with_for_update())
    if item is None:
        raise PdfMappingError('Statement not found in this batch.', 404)
    revision = _digest(dict(status=item.status, request=item.review_request, decision=item.summary.get('import_decision')))
    if item.status == 'superseded_reading':
        raise PdfMappingError('This reading was replaced by a newer one. Return to the batch to open its current statements. Your earlier review remains in history.', 409)
    if revision != expected_revision or item.status in ('imported','pending_import','assigned','removed'):
        raise PdfMappingError('The statement changed. Refresh the batch before changing its import choice.', 409)
    if (action == 'restore' and item.status != 'skipped') or (action == 'skip' and item.status == 'skipped'):
        raise PdfMappingError('The import choice has already changed. Refresh the batch.', 409)
    if action not in ('skip','restore') or not reason.strip():
        raise PdfMappingError('Choose whether to leave this statement unimported and record the reason.', 422)
    history = list(item.summary.get('import_decision_history', []))
    decision = dict(action=action, reason=reason.strip(), actor=dict(user_id=str(actor.user_id), name=actor.name, **origin_field(actor)),
                    at=datetime.now(timezone.utc).isoformat())
    history.append(decision)
    item.summary = {**item.summary, 'import_decision': decision, 'import_decision_history': history}
    if action == 'skip':
        item.status = 'skipped'
        carry_skip_to_other_batches(session, case_id, item)
    else:
        proposal = read_statement_import(session, case_id=case_id, evidence_file_id=item.file_id,
            currency=item.summary.get('currency'), statement_id=item.statement_key or None)
        state, summary = assess(proposal, item.review_request)
        item.status = state
        item.summary = {**item.summary, **summary}
        if CARRY_PERSON_SKIP:
            withdraw_carried_skips(session, case_id, item, actor, reason.strip())
    session.commit()
    return dict(applied=True, status=item.status)


def choose_currency(session, *, case_id,batch_id,source_id,currency):
    from services.financial.money import get_currency
    get_currency(currency)
    batch=batch_for(session,case_id,batch_id,True)
    require_running(batch)
    if batch.worker_token and batch.lease_until and batch.lease_until.replace(tzinfo=timezone.utc)>datetime.now(timezone.utc):
        raise PdfMappingError('This batch is still checking files. Try choosing the currency when processing finishes.',409)
    files=deepcopy(batch.files)
    target=next((f for f in files if f['source_id']==str(source_id)),None)
    if target is None: raise PdfMappingError('File not found in this batch.',404)
    if session.scalar(select(Item.id).where(Item.batch_id==batch.id,Item.file_id==UUID(target['file_id']),Item.status.in_(['imported','pending_import']))):
        raise PdfMappingError('This file already has imported statements. Use individual statement review to correct currency.',409)
    saved=list(session.scalars(select(Item).where(Item.batch_id==batch.id,Item.file_id==UUID(target['file_id']))))
    if any(item.review_request for item in saved):
        raise PdfMappingError('This file has saved corrections. Review each statement to change its currency.',409)
    target.update(currency=currency,status='processing');target.pop('error',None)
    batch.files=files;batch.status='preparing';session.commit()


PAUSED_STATES = {'pausing', 'paused'}


def require_running(batch):
    if batch.status in PAUSED_STATES:
        raise PdfMappingError('This batch is paused. Resume it before importing or preparing more statements. Saved reviews are retained.', 409)


def control_batch(session, *, case_id, batch_id, action):
    batch = batch_for(session, case_id, batch_id, True)
    now = datetime.now(timezone.utc)
    active = bool(batch.worker_token and batch.lease_until and batch.lease_until.replace(tzinfo=timezone.utc) > now)
    if (batch.actor or {}).get('release_pause'):
        # A person's own pause or resume is theirs: a release never restores this batch afterwards.
        batch.actor = {key: value for key, value in batch.actor.items() if key != 'release_pause'}
    if action == 'pause':
        if batch.status in ('preparing', 'pausing'):
            batch.status = 'pausing' if active else 'paused'
    elif action == 'resume':
        if batch.status == 'pausing' and active:
            raise PdfMappingError('The current statement is still finishing. Resume when the batch shows Paused.', 409)
        if batch.status in PAUSED_STATES:
            batch.status = 'preparing'
            batch.worker_token = None
            batch.lease_until = None
    else:
        raise PdfMappingError('Unknown batch action.', 404)
    session.commit()
    return dict(case_id=str(case_id), batch_id=str(batch_id), status=batch.status)


# A batch idle in 'preparing' that changed this recently is a start the worker has not claimed yet (a person's
# action just before or during a release); older idle batches are left paused by a release (Neil, 2026-11-01).
RELEASE_FRESH_SECONDS = 600


def release_pause(session, release_id, *, now=None):
    """Pause every 'preparing' batch for a release and stamp it ``actor.release_pause``.

    ``kind``: 'held' (a worker held a live lease), 'fresh' (idle, changed within RELEASE_FRESH_SECONDS) or 'idle'.
    Only held and fresh batches are restored by release_resume; an idle batch stays paused (it was not being worked,
    e.g. a forgotten run) and is reported. Batches paused by anyone else are never touched. Commits per batch."""
    now = now or datetime.now(timezone.utc)
    done = []
    for batch_id in list(session.scalars(select(Batch.id).where(Batch.status == 'preparing').order_by(Batch.id))):
        batch = session.scalar(select(Batch).where(Batch.id == batch_id).with_for_update())
        if batch is None or batch.status != 'preparing':
            session.rollback()
            continue
        held = bool(batch.worker_token and batch.lease_until and batch.lease_until.replace(tzinfo=timezone.utc) > now)
        changed = batch.updated_at.replace(tzinfo=batch.updated_at.tzinfo or timezone.utc) if batch.updated_at else None
        kind = 'held' if held else ('fresh' if changed and (now - changed).total_seconds() <= RELEASE_FRESH_SECONDS else 'idle')
        batch.status = 'pausing' if held else 'paused'
        batch.actor = {**(batch.actor or {}), 'release_pause': dict(release=str(release_id), kind=kind, at=now.isoformat())}
        session.commit()
        done.append(dict(case_id=str(batch.case_id), batch_id=str(batch.id), kind=kind, status=batch.status))
    return done


def release_resume(session, release_id):
    """Resume the batches this release paused from a worked state (held or fresh). An idle one is left paused and
    reported as skipped; a batch a person paused, resumed or removed since (stamp cleared or status changed) is
    never resumed. Returns one dict per stamped batch: action 'resumed' | 'skipped' | 'waiting' (still finishing)."""
    out = []
    now = datetime.now(timezone.utc)
    rows = session.scalars(select(Batch).where(Batch.status.in_(PAUSED_STATES)).order_by(Batch.id))
    for batch in [row for row in rows if ((row.actor or {}).get('release_pause') or {}).get('release') == str(release_id)]:
        stamp = batch.actor['release_pause']
        entry = dict(case_id=str(batch.case_id), batch_id=str(batch.id), kind=stamp.get('kind'))
        if stamp.get('kind') not in ('held', 'fresh'):
            batch.actor = {**batch.actor, 'release_pause': {**stamp, 'left_paused': now.isoformat()}}
            session.commit()
            out.append({**entry, 'action': 'skipped'})
            continue
        active = bool(batch.worker_token and batch.lease_until and batch.lease_until.replace(tzinfo=timezone.utc) > now)
        if batch.status == 'pausing' and active:
            out.append({**entry, 'action': 'waiting'})
            continue
        batch.status = 'preparing'
        batch.worker_token = None
        batch.lease_until = None
        batch.actor = {key: value for key, value in batch.actor.items() if key != 'release_pause'}
        session.commit()
        out.append({**entry, 'action': 'resumed'})
    return out


async def _finish_atomic(function, *args):
    # Cancellation does not stop a thread. Retain its lease until the atomic
    # statement operation has returned before acknowledging the interruption.
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


def _reading_progress(file, stage, message, **values):
    if file.get('recovery'):
        file['recovery'] = {**file['recovery'], 'stage': stage, 'message': message,
                            'updated_at': datetime.now(timezone.utc).isoformat(), **values}


async def _prepare_retry(session, *, case_id, file, actor, resolve_path, process_files):
    from services.financial.file_visibility import financial_file_visibility
    original = session.scalar(select(EvidenceFile).where(EvidenceFile.id == UUID(file['source_id']),
        EvidenceFile.case_id == case_id))
    if original is None or financial_file_visibility(original)['financial_visibility_revision'] != file['expected_revision']:
        raise PdfMappingError('The source choice changed after Retry was requested. Open its history before retrying; saved work is unchanged.', 409)
    recovery = file.get('recovery') or {}
    if recovery.get('requested_by'):
        actor = Actor(**{**recovery['requested_by'], 'user_id': UUID(recovery['requested_by']['user_id'])})
    identifier = UUID(recovery.get('read_from_file_id') or file['source_id'])
    if recovery.get('fresh_reading'):
        prior = session.get(EvidenceFile, identifier)
        from services.financial.recovery_readers import settled_sibling
        # A copy the System set aside by itself is not a decision (recovery_readers.SETTLED_SIBLINGS).
        reviewed = any(item.review_request or (item.status in ('pending_import', 'skipped', 'duplicate_ignored')
                       and not settled_sibling(item, prior)) for item in session.scalars(
            select(Item).join(Batch, Item.batch_id == Batch.id).where(
                Batch.case_id == case_id, Batch.status != 'removed', Item.file_id == identifier)))
        carrying = False
        if recovery.get('carry_work') and prior is not None:
            # An engine re-read scheduled with this exact saved work carries it onto the new reading
            # (reread_carry); any review saved since is refused as before.
            from services.financial.reread_carry import work_fingerprint
            source_file = session.get(EvidenceFile, UUID(file['source_id']))
            carrying = work_fingerprint(session, case_id, {prior.id, *([source_file.id] if source_file else [])}) \
                == recovery['carry_work']
        if not recovery.get('reset_revision') and not carrying and (reviewed or (prior and (prior.metadata_ or {}).get('financial_review_progress'))):
            raise PdfMappingError('A review decision was saved after Retry was requested. Open the statement to compare it before starting a new reading.', 409)
        from services.financial.statement_reprocessing import create_statement_version
        version = create_statement_version(session, case_id=case_id, evidence_file_id=identifier,
            request_id=UUID(recovery['attempt_id']), actor=actor, resolve_path=resolve_path,
            reading_mode=recovery.get('reading_mode', 'automatic'),
            reset_revision=recovery.get('reset_revision'),
            retained_source_recovery=recovery.get('action') == 'recover_retained_source')
        identifier = version.id
    target = session.scalar(select(EvidenceFile).where(EvidenceFile.id == identifier,
        EvidenceFile.case_id == case_id))
    if target is None:
        raise PdfMappingError('The retained reading is unavailable. Open the original statement to recover it.', 409)
    return await prepare_existing_financial_file(session, case_id=case_id, evidence_file_id=identifier,
        expected_revision=financial_file_visibility(target)['financial_visibility_revision'],
        actor=actor, resolve_path=resolve_path, process_files=process_files)


def _retryable_preparation_error(error):
    from sqlalchemy.exc import DBAPIError
    return isinstance(error, DBAPIError) and getattr(error.orig, 'sqlstate', None) in ('40P01', '40001')


# Batch turns run on the API's event loop. A lock wait there stops every
# request in the worker (a statement review can hold the case row for many
# minutes), so blocking database work runs in threads, and the one step that
# must await on the loop gives up on a held lock instead of waiting for it.
LOOP_LOCK_TIMEOUT = '1s'


def _lock_busy_error(error):
    from sqlalchemy.exc import DBAPIError
    return isinstance(error, DBAPIError) and getattr(error.orig, 'sqlstate', None) == '55P03'


class _bounded_lock_waits:
    # SET LOCAL, renewed at every transaction begin: Postgres discards it at
    # commit/rollback, so it cannot follow a connection back into the pool
    # (a session-level SET leaked there, because commits release the session's
    # connection and a later RESET can land on a different one).
    def __init__(self, db):
        self.db = db

    def _limit(self, session, transaction, connection):
        connection.exec_driver_sql(f"SET LOCAL lock_timeout = '{LOOP_LOCK_TIMEOUT}'")

    def __enter__(self):
        from sqlalchemy import event
        self.active = self.db.get_bind().dialect.name == 'postgresql'
        if self.active:
            if self.db.in_transaction():
                self.db.commit()
            event.listen(self.db, 'after_begin', self._limit)
        return self.db

    def __exit__(self, *exc):
        from sqlalchemy import event
        if self.active:
            event.remove(self.db, 'after_begin', self._limit)
        return False


def turn_batches(db, limit=100):
    """Running batches for the next loop turn: those holding saves (pending imports) first.

    An investigator's or System's save must not wait behind every batch still
    reading files (each takes a turn of up to TURN_SECONDS); otherwise oldest
    activity first, as before.
    """
    running = Batch.status.in_(('preparing', 'pausing'))
    order = (Batch.updated_at, Batch.id)
    saving = list(db.scalars(select(Batch.id).where(running, select(Item.id).where(Item.batch_id == Batch.id,
        Item.status == 'pending_import').exists()).order_by(*order).limit(limit)))
    chosen = set(saving)
    rest = [i for i in db.scalars(select(Batch.id).where(running).order_by(*order).limit(limit)) if i not in chosen]
    return (saving + rest)[:limit]


async def advance_batch(factory,batch_id,resolve_path,process_files):
    token=str(uuid4());now=datetime.now(timezone.utc)
    def claim():
        with factory() as db:
            batch=db.scalar(select(Batch).where(Batch.id==batch_id).with_for_update(skip_locked=True))
            if not batch: return None
            if batch.status == 'pausing':
                if not batch.lease_until or batch.lease_until.replace(tzinfo=timezone.utc) <= now:
                    batch.status = 'paused'; batch.worker_token = None; batch.lease_until = None; db.commit()
                return None
            if batch.status != 'preparing': return None
            lease=batch.lease_until
            if lease and lease.replace(tzinfo=timezone.utc)>now: return None
            batch.worker_token=token;batch.lease_until=now+timedelta(minutes=5);db.commit()
            return batch.case_id
    case_id = await asyncio.to_thread(claim)
    if case_id is None: return
    def extend_lease():
        with factory() as db:
            active=batch_for(db,case_id,batch_id,True)
            if active.worker_token!=token: return False
            active.lease_until=datetime.now(timezone.utc)+timedelta(minutes=5)
            db.commit()
            return True
    async def renew_lease():
        while True:
            await asyncio.sleep(30)
            if not await asyncio.to_thread(extend_lease): return
    def stopped():
        with factory() as db:
            current = batch_for(db, case_id, batch_id)
            return current.worker_token != token or current.status in PAUSED_STATES
    async def should_stop():
        # A stopping process ends the turn at the next item boundary, so the
        # lease is released normally and the next start resumes at once.
        if shutdown_requested():
            return True
        return await asyncio.to_thread(stopped)
    def pending_imports():
        with factory() as db:
            return list(db.scalars(select(Item.id).where(Item.batch_id==batch_id,Item.status=='pending_import')
                .order_by(Item.updated_at, Item.id).limit(IMPORTS_PER_TURN)))
    def batch_files():
        with factory() as db:
            return deepcopy(batch_for(db,case_id,batch_id).files)
    def store_file(index, file):
        with factory() as db:
            batch=batch_for(db,case_id,batch_id,True)
            if batch.worker_token!=token: return False
            fresh=deepcopy(batch.files);fresh[index]=file;batch.files=fresh
            batch.lease_until=datetime.now(timezone.utc)+timedelta(minutes=5);db.commit()
            return True
    def release(interrupted):
        with factory() as db:
            batch=batch_for(db,case_id,batch_id,True)
            if batch.worker_token==token and not interrupted:
                has_imports=db.scalar(select(Item.id).where(Item.batch_id==batch_id,Item.status=='pending_import').limit(1))
                batch.status = 'paused' if batch.status in PAUSED_STATES else ('review' if not has_imports and all(f['status'] in TERMINAL_FILES for f in batch.files) else 'preparing')
                batch.worker_token=None;batch.lease_until=None;db.commit()
    heartbeat=asyncio.create_task(renew_lease())
    interrupted=False
    try:
        started = time.monotonic()
        # An investigator's accepted imports do not wait for every PDF in the
        # batch. Bounded turns also allow other cases to make progress.
        # Imports and preparation share the turn: while files wait, imports
        # get the first half of it (at least one import), and at least one
        # file is looked at every turn. A long import queue (each import can
        # take seconds) used to spend every turn and starve the batch's own
        # file preparation until the queue was empty.
        pending = await asyncio.to_thread(pending_imports)
        preparing = bool(_turn_candidates(await asyncio.to_thread(batch_files)))
        import_seconds = TURN_SECONDS / 2 if preparing else TURN_SECONDS
        for position, item_id in enumerate(pending):
            if await should_stop() or (position and time.monotonic() - started >= import_seconds):
                break
            await _finish_atomic(_import_item,factory,case_id,batch_id,item_id,resolve_path)
            if not await asyncio.to_thread(extend_lease): return
        files = await asyncio.to_thread(batch_files)
        candidates = _turn_candidates(files)
        for position, (index,file) in enumerate(candidates):
            if await should_stop() or (position and time.monotonic() - started >= TURN_SECONDS):
                break
            previous_status = file['status']
            busy = False
            try:
                with factory() as session, _bounded_lock_waits(session) as db:
                    batch=batch_for(db,case_id,batch_id)
                    actor=Actor(name=batch.actor['name'],email=batch.actor['email'],user_id=UUID(batch.actor['user_id']),origin=origin_of(batch.actor))
                    if file['status']=='waiting':
                        from services.financial.auto_read import detected_only, prepare_detected
                        if file.get('recovery'):
                            result=await _prepare_retry(db, case_id=case_id, file=file, actor=actor,
                                resolve_path=resolve_path, process_files=process_files)
                        elif detected_only(file):
                            # Recognised in an Evidence upload: read an internal copy, so the
                            # Evidence pipeline still processes the original as normal.
                            result=await prepare_detected(db, case_id=case_id, file=file, actor=actor,
                                resolve_path=resolve_path, process_files=process_files)
                        else:
                            result=await prepare_existing_financial_file(db,case_id=case_id,evidence_file_id=UUID(file['source_id']),expected_revision=file['expected_revision'],actor=actor,resolve_path=resolve_path,process_files=process_files)
                        file['file_id']=result['evidence_file_id'];file['status']='processing'
                        _reading_progress(file, 'reading', 'The retained reading is queued or running; statement review follows when it finishes.', reading_file_id=file['file_id'])
                    target=db.get(EvidenceFile,UUID(file['file_id']))
                    if target is not None and target.case_id != case_id:
                        raise PdfMappingError('The prepared reading is not available in this case. Retry from the original PDF.', 409)
                    if _reading_stopped(target): raise PdfMappingError(
                        (target.last_error if target else None) or 'The PDF reading failed. Retry resumes this reading; existing saved payments and reviews are retained.',422)
                    _reading_progress(file, 'checking_statements' if target.status == 'processed' else 'reading',
                        'Reading finished; preparing the statement reviews.' if target.status == 'processed' else 'The reading is queued or running; existing saved work is retained.',
                        reading_file_id=str(target.id), job_id=target.engine_job_id)
                    processed = target.status=='processed'
                    # The no-op visibility check still locks the evidence row.
                    # Release it before a second session inserts a referencing batch item.
                    db.commit()
                if processed:
                    # Before its statements are compared with the case's: a file whose
                    # pages render identically to another's is that document (page_identity).
                    await asyncio.to_thread(_record_page_identity, factory, case_id, UUID(file['file_id']), resolve_path)
                    shared = await asyncio.to_thread(_shared_preparation, factory, case_id, batch_id, deepcopy(file))
                    if shared[0] == 'wait':
                        _reading_progress(file, 'checking_statements', SHARED_PREPARATION_WAIT, prepared_in_batch=shared[1])
                    elif shared[0] == 'wait_turn':
                        _reading_progress(file, 'checking_statements', SHARED_RECOVERY_WAIT, prepared_in_batch=shared[1])
                    elif shared[0] == 'adopt':
                        await _finish_atomic(_adopt_preparation, factory, case_id, batch_id, deepcopy(file), shared[1])
                        file['status']='checked'
                        # The statement-reading code this preparation used (reader_release).
                        from services.financial.reader_release import reader_stamp
                        file['reader_stamp']=reader_stamp(); file.pop('recheck', None)
                        # And the whole backend reader it was prepared by (held_reprepare).
                        from services.financial.held_reprepare import record_preparation
                        record_preparation(file)
                        file.pop('preparation_retries', None)
                        file.pop('error', None)
                        _reading_progress(file, 'complete', SHARED_PREPARATION_DONE, review_file_id=file['file_id'], prepared_in_batch=shared[1])
                    else:
                        reviewed = await _finish_atomic(_review_file,factory,batch_id,case_id,deepcopy(file),
                                                        _stop_check(stopped))
                        if isinstance(reviewed, dict) and reviewed.get('carry_refused'):
                            # Nothing was prepared (held_reprepare: her work could not be carried now). The file
                            # keeps the stamps of the reader that did prepare it; only the mark records why.
                            from services.financial.held_reprepare import left_after_carry
                            file['status']='checked'; file.pop('recheck', None)
                            left_after_carry(file, reviewed['carry_refused'])
                            file.pop('preparation_retries', None)
                            file.pop('error', None)
                            _reading_progress(file, 'complete', 'The reading is complete. Open its statement review to check reconciliation before importing.', review_file_id=file['file_id'])
                        else:
                            file['status']='checked'
                            # Prepared with automatic save on: statements of this file
                            # that become ready later are saved by the sweep (queue_save).
                            from services.financial import queue_save
                            if queue_save.AUTO_SAVE_READY:
                                file[queue_save.AUTO_SAVE_MARK] = True
                            else:
                                file.pop(queue_save.AUTO_SAVE_MARK, None)
                            # Prepared with the page-image reader on: its held statements are
                            # read from their page images in the background (vision_reader).
                            from services.financial import vision_reader
                            if vision_reader.ENABLED:
                                file[vision_reader.MARK] = True
                            else:
                                file.pop(vision_reader.MARK, None)
                            # The statement-reading code this preparation used (reader_release).
                            from services.financial.reader_release import reader_stamp
                            file['reader_stamp']=reader_stamp(); file.pop('recheck', None)
                            # And the whole backend reader it was prepared by (held_reprepare).
                            from services.financial.held_reprepare import record_preparation
                            record_preparation(file)
                            file.pop('preparation_retries', None)
                            file.pop('error', None)
                            file['prepared_reading'] = await asyncio.to_thread(_prepared_reading, factory, case_id, UUID(file['file_id']))
                            _reading_progress(file, 'complete', 'The reading is complete. Open its statement review to check reconciliation before importing.', review_file_id=file['file_id'])
            except ReviewStopped:
                # Told to stop mid-file: what was prepared is saved, the file is left as it was and
                # the next turn resumes it. Not a failure and not a retry.
                busy = True
                log.info('Financial preparation stopped mid-file: batch %s was told to stop', batch_id)
            except Exception as error:
                retries = file.get('preparation_retries', 0)
                if _lock_busy_error(error):
                    # Another unit (usually a statement review) holds the case.
                    # Not a failure: the file waits for a later turn unchanged.
                    busy = True
                    log.info('Financial preparation deferred: case %s is busy', case_id)
                elif _retryable_preparation_error(error) and retries < 3:
                    # The failed session has rolled back. Resume retained reading
                    # on the next bounded worker turn, without re-upload or OCR.
                    file['preparation_retries'] = retries + 1
                    file.pop('error', None)
                    _reading_progress(file, 'checking_statements',
                        'Another save briefly conflicted with preparing this review. Retrying automatically; your source and saved work are retained.')
                    log.warning('Financial preparation will retry after database conflict (%s/3)', retries + 1)
                else:
                    log.exception('Financial batch file preparation failed')
                    file['status']='error';file['error']=str(error) if isinstance(error,PdfMappingError) else (
                        'Preparing this review repeatedly conflicted with another save. Retry this file to resume its retained reading; your saved work is unchanged.'
                        if _retryable_preparation_error(error) else 'This file could not be prepared. Open it to review the processing error.')
                    _reading_progress(file, 'failed', file['error'])
            file['last_checked_at'] = datetime.now(timezone.utc).isoformat()
            if file['status'] != previous_status:
                file['last_progress_at'] = file['last_checked_at']
            if not await asyncio.to_thread(store_file, index, file): return
            if busy:
                break
    except asyncio.CancelledError:
        interrupted=True
        raise
    finally:
        heartbeat.cancel()
        await asyncio.gather(heartbeat,return_exceptions=True)
        await asyncio.shield(asyncio.to_thread(release, interrupted))


def _reading_stopped(target):
    """No reading will arrive. A cancelled one counts: its file is not 'failed', and the batch would wait for ever."""
    from services.evidence_job_sync import reading_cancelled
    return not target or target.status == 'failed' or reading_cancelled(target)


def _record_page_identity(factory, case_id, file_id, resolve_path):
    """Store the prepared file's page identity once; rendered outside any lock.

    A lock that is not granted in time raises like any busy preparation step
    (the file waits for a later turn); a file that cannot be rendered simply
    has no identity.
    """
    from services.financial import page_identity
    with factory() as db:
        target = db.get(EvidenceFile, file_id)
        if target is None or target.case_id != case_id or not page_identity.needs_record(target):
            return
        path, sha = resolve_path(target.stored_path), target.sha256
    value = page_identity.identity_of_path(path, sha)
    if value is None:
        return
    with factory() as session, _bounded_lock_waits(session) as db:
        target = db.scalar(select(EvidenceFile).where(EvidenceFile.id == file_id)
                           .with_for_update().execution_options(populate_existing=True))
        if target is None or target.sha256 != sha or not page_identity.needs_record(target):
            return
        page_identity.store(target, value)
        db.commit()


# One preparation per file. The same file can be listed in several batches of
# a case (an investigator's batch and the batches that hold it from earlier
# selections). The review queue lets the newest batch's preparation stand for
# each statement, so preparing the file again in every older batch (after a
# re-read, each one a full pass over every period under the case lock) only
# repeated work nobody is shown. Only the newest batch prepares it; an older
# batch waits for that and then retires its own untouched copies of the
# file's statements. Whenever this cannot be established exactly (a paused or
# failed newest batch, saved review work in the older batch, a recovery
# reading, a reading changed since), the older batch prepares the file itself
# as before. Switch off to restore that everywhere.
# A recovery reading is still prepared in every batch that lists it, but one batch at a time: while a newer batch
# prepares the file, an older one waits its turn (SHARED_RECOVERY_TURNS). Prepared together, each batch handed the
# case lock to the other at every statement (1 Nov: three batches on one 217-period file for four hours, 383
# background waits on the case row totalling 95 minutes). Switch off to prepare them together again.
SHARED_PREPARATION = True
SHARED_RECOVERY_TURNS = True
SHARED_RECOVERY_WAIT = ('This file is also listed in a newer batch, which is preparing it now. '
    'This batch prepares it when that finishes; no action is needed.')
SHARED_PREPARATION_WAIT = ('This file is also listed in a newer batch, which is preparing it now. '
    'Its statements are prepared once, there; no action is needed.')
SHARED_PREPARATION_DONE = ('This file was prepared in a newer batch, which stands for its statements in the review queue. '
    'Saved work in this batch is unchanged.')
SHARED_PREPARATION_RETIRED = ('This statement is prepared in a newer batch, which stands for it in the review queue. '
    'This earlier preparation is retained in history.')


def _prepared_reading(factory, case_id, file_id):
    """The reading guard of a file as its preparation left it (None if unavailable)."""
    with factory() as db:
        file = db.scalar(select(EvidenceFile).where(EvidenceFile.id == file_id, EvidenceFile.case_id == case_id))
        return _reading_guards(db, {file.id: file}).get(file.id) if file else None


def _shared_preparation(factory, case_id, batch_id, entry):
    """('prepare', None), ('wait', newest batch id) or ('adopt', newest batch id) for this file entry."""
    if not SHARED_PREPARATION or entry.get('standalone_import') or (entry.get('recovery') and not SHARED_RECOVERY_TURNS):
        return 'prepare', None
    file_id = entry['file_id']
    with factory() as db:
        batches = list(db.execute(select(Batch.id, Batch.created_at, Batch.status, Batch.files).where(
            Batch.case_id == case_id, Batch.status != 'removed')))
        holders = [(created, str(identity), identity, status, other) for identity, created, status, files in batches
            for other in (files or []) if other.get('file_id') == file_id and not other.get('standalone_import')]
        if entry.get('recovery'):
            mine = next(((created, str(identity)) for identity, created, _, _ in batches if identity == batch_id), None)
            busy = [holder for holder in holders if mine is not None and holder[:2] > mine
                    and holder[3] == 'preparing' and holder[4].get('status') == 'processing']
            return ('wait_turn', str(max(busy, key=lambda holder: holder[:2])[2])) if busy else ('prepare', None)
        if not holders:
            return 'prepare', None
        _, _, newest, status, other = max(holders, key=lambda holder: (holder[0], holder[1]))
        if newest == batch_id or status in PAUSED_STATES or other.get('recovery'):
            return 'prepare', None
        if any(item.review_request for item in db.scalars(select(Item).where(Item.batch_id == batch_id,
                Item.file_id == UUID(file_id), Item.status.in_(('ready', 'attention'))))):
            return 'prepare', None  # saved review work in this batch is resolved by its own preparation
        if other.get('status') in ('waiting', 'processing') and status == 'preparing':
            return 'wait', str(newest)
        if other.get('status') != 'checked' or not other.get('prepared_reading'):
            return 'prepare', None
        file = db.scalar(select(EvidenceFile).where(EvidenceFile.id == UUID(file_id), EvidenceFile.case_id == case_id))
        if file is None or _reading_guards(db, {file.id: file}).get(file.id) != other['prepared_reading']:
            return 'prepare', None
        return 'adopt', str(newest)


def _adopt_preparation(factory, case_id, batch_id, entry, newest):
    """Retire this batch's untouched ready/attention copies of the file's statements."""
    with factory() as db:
        batch_for(db, case_id, batch_id)
        for item in db.scalars(select(Item).where(Item.batch_id == batch_id, Item.file_id == UUID(entry['file_id']),
                Item.status.in_(('ready', 'attention'))).with_for_update()):
            if item.review_request:
                continue
            item.status = 'superseded_reading'
            item.summary = {**item.summary, 'can_import': False, 'prepared_in_batch': newest,
                'recovery_message': SHARED_PREPARATION_RETIRED}
        db.commit()


def _turn_candidates(files):
    """Files this turn works on. Automatic reading keeps few readings in flight.

    Files added by automatic reading start their reading only while fewer than
    ``auto_read.IN_FLIGHT`` of them are queued or running; files already
    reading are always looked at first, so a waiting file never starves them.
    """
    from services.financial.auto_read import IN_FLIGHT
    pending = sorted(((index, file) for index, file in enumerate(files) if file['status'] not in TERMINAL_FILES),
        key=lambda pair: (pair[1].get('last_checked_at', ''), pair[0]))
    automatic = lambda file: 'auto_read' in file
    if not any(automatic(file) for _, file in pending):
        return pending[:FILES_PER_TURN]
    started = [pair for pair in pending if pair[1]['status'] != 'waiting' or not automatic(pair[1])]
    waiting = sorted((pair for pair in pending if pair[1]['status'] == 'waiting' and automatic(pair[1])),
        key=lambda pair: pair[0])
    in_flight = sum(file['status'] == 'processing' for _, file in started)
    chosen = started[:FILES_PER_TURN]
    room = max(0, min(IN_FLIGHT - in_flight, FILES_PER_TURN - len(chosen)))
    return chosen + waiting[:room]


def _review_file(factory,batch_id,case_id,file,stop=None):
    with factory() as db:
        # held_reprepare with investigator work: carried onto the current reading first (reprepare_carry). When it
        # cannot be carried now, nothing is prepared and the file's statements stay exactly as they are.
        from services.financial.held_reprepare import carry_before_preparing
        refused = carry_before_preparing(db, case_id, batch_id, file)
        if refused:
            return dict(carry_refused=refused)
        prepare_reviews(db,batch_for(db,case_id,batch_id),file,lock_slice=REVIEW_LOCK_SLICE_SECONDS,stop=stop)
        # Saved reviews, earlier imports or duplicate decisions on this file can
        # leave its periods needing a reading at list time. Store it now.
        refresh_file_readiness(db, case_id=case_id, file_id=UUID(file['file_id']))
        _refresh_closing_only_neighbours(db, case_id, batch_id, UUID(file['file_id']))
        carried_keys = set()
        recovery = file.get('recovery') or {}
        if recovery.get('fresh_reading') and recovery.get('carry_work') and recovery.get('read_from_file_id') \
                and recovery['read_from_file_id'] != file['file_id']:
            carried_keys = _carry_reread_work(db, batch_id, case_id, file)
        if recovery.get('fresh_reading'):
            previous = list(db.scalars(select(Item).where(Item.batch_id == batch_id,
                Item.file_id != UUID(file['file_id']), Item.status.in_(('ready', 'attention')))))
            for item in previous:
                if item.summary.get('source_id') == file['source_id'] and item.review_request \
                        and str(item.file_id) == recovery.get('read_from_file_id') and (item.statement_key or '') in carried_keys:
                    # Her work now lives on the new reading (carried, unchanged); this draft stays in history.
                    item.status = 'superseded_reading'
                    item.summary = {**item.summary, 'can_import': False, 'superseded_by_reading': file['file_id'],
                        'recovery_message': 'A newer reading of this original carries this saved work. This earlier preparation is retained in history.'}
                    continue
                if item.summary.get('source_id') == file['source_id'] and not item.review_request:
                    item.status = 'superseded_reading'
                    item.summary = {**item.summary, 'can_import': False,
                        'superseded_by_reading': file['file_id'],
                        'recovery_message': 'A newer reading of this original is available. This earlier preparation is retained in history.'}
            db.commit()
        # Statements that check out completely (no check, no edit) are saved
        # as System when their file's preparation ends (flag AUTO_SAVE_READY).
        from services.financial.queue_save import auto_save_prepared
        auto_save_prepared(db, case_id=case_id, batch_id=batch_id, file_id=UUID(file['file_id']))


def _carry_reread_work(db, batch_id, case_id, file):
    """Carry the earlier reading's saved work onto this fresh reading, then prepare its periods again so the
    carried reviews take effect. Returns the earlier statement keys carried. Never raises: a failure leaves
    every period held by the comparison step, as without carrying."""
    from services.financial.reread_carry import carry_reread_work
    recovery = file['recovery']
    try:
        outcome = carry_reread_work(db, case_id=case_id, batch_id=batch_id,
            prior_id=UUID(recovery['read_from_file_id']), new_id=UUID(file['file_id']))
        db.commit()
    except Exception:
        db.rollback()
        log.exception('Carrying saved work onto a new reading failed; its periods stay held for comparison')
        return set()
    if any(value['carried'] or value.get('released') for value in outcome.values()):
        prepare_reviews(db, batch_for(db, case_id, batch_id), file, lock_slice=REVIEW_LOCK_SLICE_SECONDS)
    held = {value['new_statement_id'] for value in outcome.values() if value['carried'] and value['new_statement_id'] is not None}
    # Details carried with a payment match (reread_carry.DETAILS_MATCHED), per new statement: basis, the earlier
    # statement and the count of payments the new reading has beyond hers.
    details = {new_key: dict(info, carried_from=key) for key, value in outcome.items()
               for new_key, info in (value.get('released') or {}).items()}
    held |= set(details)
    reasons = {key: value['reason'] for key, value in outcome.items() if not value['carried']}
    for item in db.scalars(select(Item).where(Item.batch_id == batch_id, Item.file_id == UUID(file['file_id']))):
        if item.statement_key in held or reasons:
            item.summary = {**item.summary, 'reread_carry': dict(carried=item.statement_key in held,
                not_carried=reasons, **({'details': details[item.statement_key]}
                                        if item.statement_key in details else {}))}
    db.commit()
    return {key for key, value in outcome.items() if value['carried']}


def _waiting_for_previous_statement(item):
    from services.financial.closing_only_period import HOLD_MESSAGES
    return (item.status == 'attention' and not item.review_request and item.summary.get('closing_only_period')
            and any(problem.get('field') == 'period_start' and problem.get('source_check') in HOLD_MESSAGES
                    for problem in item.summary.get('problems', [])))


def _refresh_closing_only_neighbours(db, case_id, batch_id, file_id):
    """A newly prepared closing-only statement can establish another one's start.

    Statements prepared earlier in this batch whose start was held for want of
    their previous statement are prepared again from their own sources. Items
    with saved edits are left to their reviewer. Best effort: a failure keeps
    the held state, never the file just prepared.
    """
    try:
        items = list(db.scalars(select(Item).where(Item.batch_id == batch_id)))
        if not any(item.file_id == file_id and item.summary.get('closing_only_period') for item in items):
            return
        waiting = sorted({item.file_id for item in items if item.file_id != file_id and _waiting_for_previous_statement(item)}, key=str)
        if not waiting:
            return
        batch = batch_for(db, case_id, batch_id)
        entries = {UUID(entry['file_id']): entry for entry in batch.files if entry.get('status') == 'checked'}
        for other in waiting:
            if other in entries:
                prepare_reviews(db, batch_for(db, case_id, batch_id), deepcopy(entries[other]))
                refresh_file_readiness(db, case_id=case_id, file_id=other)
        db.commit()
    except Exception:
        db.rollback()
        log.exception('Refreshing closing-only statements after a neighbouring file failed; they stay held')


def _accepted_import_snapshot(item):
    return dict(file_id=item.file_id, statement_key=item.statement_key,
        summary=deepcopy(item.summary), request=deepcopy(item.review_request))


def _failed_import_summary(summary, message):
    return {**summary, 'can_import': False, 'import_failed': True, 'problem_count': 1,
        'problems': [dict(message=message, row_id=None)]}


def _same_failed_import(item, accepted):
    """Allow a successful concurrent receipt to resolve only this failed attempt."""
    problems = item.summary.get('problems', [])
    if item.status != 'attention' or len(problems) != 1:
        return False
    failed = {**accepted, 'summary': _failed_import_summary(accepted['summary'], problems[0].get('message'))}
    return _accepted_import_snapshot(item) == failed


def _import_item(factory,case_id,batch_id,item_id,resolve_path):
    """Import one claimed statement; logs one line with the time of each step (IMPORT_TIMING)."""
    from services.financial.request_timing import count_sql, recording, summary
    count_sql()
    with recording() as recorder:
        outcome = _import_item_steps(factory, case_id, batch_id, item_id, resolve_path)
    if outcome and IMPORT_TIMING:
        log.info('Financial import timing (item %s, %s): %s', str(item_id)[:8], outcome, summary(recorder))
    return None


# One log line per import with the seconds of each step (fixed step names,
# no case or financial values), so a live import reports its end-to-end time.
IMPORT_TIMING = True


def _import_item_steps(factory,case_id,batch_id,item_id,resolve_path):
    from services.financial.import_operations import record_outcome
    from services.financial.request_timing import lap
    from sqlalchemy.exc import OperationalError, TimeoutError as DatabaseTimeout
    # Never retain an Item lock while a second session confirms the import.
    # Save/removal can own Evidence/Case before waiting for this Item, forming
    # an application-level cycle that PostgreSQL cannot detect as a deadlock.
    with factory() as db:
        item=db.scalar(select(Item).join(Batch, Item.batch_id == Batch.id).where(Item.id==item_id,Item.batch_id==batch_id,
            Batch.case_id == case_id).with_for_update(of=Item, skip_locked=True))
        if not item or item.status!='pending_import': return None
        retry_after = item.summary.get('automatic_import_retry_after')
        if retry_after and datetime.fromisoformat(retry_after) > datetime.now(timezone.utc):
            return None
        accepted = _accepted_import_snapshot(item)
        db.commit()
    lap('claim')
    receipt, error_message, transient_failure = None, None, False
    try:
        with factory() as db:
            proposal=read_statement_import(db,case_id=case_id,evidence_file_id=accepted['file_id'],
                currency=accepted['summary'].get('currency'),statement_id=accepted['statement_key'] or None)
            raw=accepted['request'] or initial_request(proposal)
            if raw['expected_revision']!=accepted['summary']['revision'] or proposal['revision']!=accepted['summary']['revision']:
                raise PdfMappingError('The statement changed after the batch was checked. Open it and review the new reading.',409)
            request=StatementImportRequest.model_validate(raw)
            actor=accepted['summary']['import_actor'];actor=Actor(**{**actor,'user_id':UUID(actor['user_id']) if actor.get('user_id') else None})
        lap('accept_read')
        # The strict writer rechecks the current source, removal, reading,
        # duplicate and reconciliation state under its Case/Evidence locks.
        # Concurrent retries of this same accepted request reuse its receipt.
        receipt=confirm_statement_import(session_factory=factory,case_id=case_id,evidence_file_id=accepted['file_id'],
            request=request,actor=actor,resolve_path=resolve_path)
    except Exception as error:
        log.exception('Financial batch import failed')
        # Retry only infrastructure failures, never admission/source problems.
        # The same immutable request reaches the idempotent strict writer.
        transient_failure = isinstance(error, (OperationalError, DatabaseTimeout, TimeoutError, ConnectionError))
        error_message = str(error) if isinstance(error,PdfMappingError) else 'Import could not be confirmed. Open this statement to check its current import before retrying.'
    lap('writer_rest' if receipt else 'writer_failed')
    with factory() as db:
        batch = db.scalar(select(Batch).where(Batch.id == batch_id, Batch.case_id == case_id).with_for_update())
        item = db.scalar(select(Item).where(Item.id == item_id, Item.batch_id == batch_id).with_for_update())
        # A later removal, review, accepted request or completed receipt wins.
        # In particular a late failure must not reset another worker's success.
        if batch is None or batch.status == 'removed' or item is None:
            return 'superseded'
        same_pending = item.status == 'pending_import' and _accepted_import_snapshot(item) == accepted
        if not same_pending and not (receipt and _same_failed_import(item, accepted)):
            return 'superseded'
        if receipt:
            item.summary = deepcopy(accepted['summary'])
            item.summary.pop('automatic_import_retry_after', None)
        resolved_failure = {} if same_pending and not accepted['summary'].get('automatic_import_retry_count') else {'message': ''}
        if receipt and receipt.get('outcome') == 'duplicate_ignored':
            item.status = 'duplicate_ignored'
            item.summary = {**item.summary, 'duplicate_disposition': receipt['duplicate_disposition'],
                'can_import': False, 'problems': [], 'problem_count': 0}
            record_outcome(db, case_id, item, 'duplicate_ignored', transaction_count=0,
                duplicate_disposition=receipt['duplicate_disposition'], **resolved_failure)
        elif receipt:
            retained = receipt.get('issues', item.summary.get('problems', []))
            item.status='imported';item.summary={**item.summary,'transaction_count':receipt['transaction_count'],
                'record_count':receipt.get('record_count', receipt['transaction_count']),
                'incomplete_count':receipt.get('incomplete_count', 0), 'problems':retained[:50], 'problem_count':len(retained), 'can_import':False,
                'source_document_id':receipt['source_document_id'],'account_id':receipt['account_id']}
            record_outcome(db, case_id, item, 'imported' if receipt.get('created', True) else 'already_present',
                source_document_id=receipt['source_document_id'], transaction_count=receipt['transaction_count'],
                incomplete_count=receipt.get('incomplete_count', 0), **resolved_failure)
        else:
            retries = accepted['summary'].get('automatic_import_retry_count', 0)
            if transient_failure and retries < 2:
                delay = 15 * (2 ** retries)
                retry_at = (datetime.now(timezone.utc) + timedelta(seconds=delay)).isoformat()
                item.summary = {**item.summary, 'automatic_import_retry_count': retries + 1,
                    'automatic_import_retry_after': retry_at}
                record_outcome(db, case_id, item, 'queued', retry_after=retry_at,
                    message=f'Temporary connection or database failure. Automatic retry {retries + 1} of 2 is scheduled; no action is needed.')
            else:
                item.status='attention';item.summary=_failed_import_summary(item.summary, error_message)
                record_outcome(db, case_id, item, 'failed', message=item.summary['problems'][0]['message'])
        final = item.status if receipt or item.status != 'pending_import' else 'retry'
        db.commit()
    lap('record_outcome')
    return final


READINESS_SWEEP_SECONDS = 60
READINESS_SWEEP_BUDGET = 20.0


VISION_SWEEP_PAUSE_SECONDS = 30


async def _vision_forever(resolve_path):
    from postgres.session import _get_background_session_local as _get_session_local
    from services.financial import vision_reader, vision_rounds
    # One child process per host runs the rounds (vision_rounds); here only without a lock location.
    if await vision_rounds.run_in_child_forever():
        return
    while vision_reader.ENABLED:
        try:
            await asyncio.to_thread(vision_reader.sweep, _get_session_local(), resolve_path)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception('Page-image reading round failed; it will retry')
        await asyncio.sleep(VISION_SWEEP_PAUSE_SECONDS)


async def run_batches_forever():
    from postgres.session import _get_background_session_local as _get_session_local
    from routers.evidence import _resolve_stored_path
    from services.evidence_processing_service import process_db_files
    # Held statements read from their page images: its own task, so a slow
    # image reading never delays batch turns (vision_reader; switch
    # LOUPE_FINANCIAL_VISION_FALLBACK).
    vision_task = asyncio.create_task(_vision_forever(_resolve_stored_path))
    # Automatic reading, release re-checks, held re-preparation, reader gaps,
    # readiness and the save sweeps: one child process per host (batch_rounds).
    from services.financial import batch_rounds
    # Decided once, before either loop starts: with a lock location the rounds and the graph follow-ups run in
    # the host's child, and this worker's requests are handed to it. Taken here, without yielding to the loop
    # (one directory check), so no request is recorded and no graph round runs before it.
    child = batch_rounds.decide_child_mode()
    rounds_task = asyncio.create_task(batch_rounds.rounds_forever(_get_session_local, _resolve_stored_path,
                                                                  _finish_atomic, child))
    try:
        await _turns_forever(_get_session_local, _resolve_stored_path, process_db_files)
    finally:
        # Stopping the worker stops the rounds too: their running step finishes (in this worker) or the child is
        # asked to stop and given the same bounded time (batch_rounds).
        rounds_task.cancel()
        await asyncio.gather(rounds_task, return_exceptions=True)


async def _turns_forever(_get_session_local, _resolve_stored_path, process_db_files):
    next_prewarm = time.monotonic() + READINESS_SWEEP_SECONDS
    while True:
        try:
            factory=_get_session_local()
            with factory() as db:
                ids=turn_batches(db)
            capacity = asyncio.Semaphore(2)
            async def advance(identifier):
                async with capacity:
                    try:
                        await advance_batch(factory,identifier,_resolve_stored_path,process_db_files)
                    except Exception:
                        log.exception('A financial batch turn failed; other batches continue')
            async def graph_follow_up():
                # Ledger to graph projection for cases whose imports committed
                # (requested by confirm_statement_import). Isolated: a graph
                # failure is recorded and retried with backoff, and never
                # interrupts batch progress. Not here when the host's batch-rounds
                # child runs them (this worker hands its requests over).
                from services.financial.graph_followup import follow_up_round, handing_off
                if handing_off():
                    return
                try:
                    await follow_up_round(factory)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception('Financial graph follow-up round failed; it will retry')
            await asyncio.gather(*(advance(identifier) for identifier in ids), graph_follow_up())
            if time.monotonic() >= next_prewarm:
                # Precompute the review queue of recently opened cases whose
                # inputs changed, so the next open reads it from the cache
                # (this worker's own cache: stays here, not in batch_rounds).
                next_prewarm = time.monotonic() + READINESS_SWEEP_SECONDS
                try:
                    from services.financial.review_queue import prewarm
                    await _finish_atomic(prewarm, factory)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception('Review queue precompute failed; queues are built on open instead')
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception('Financial batch processing interrupted; will resume')
        await asyncio.sleep(5)


def retry_file(session, *, case_id, batch_id, source_id, _commit=True, _prepared_readings=None):
    from services.financial.file_visibility import financial_file_visibility
    from services.financial.reading_recovery import inspect_completed_reading, retry_reference_problem, persist_unavailable_retry
    batch=batch_for(session,case_id,batch_id,True)
    require_running(batch)
    files=deepcopy(batch.files)
    target=next((f for f in files if f['source_id']==str(source_id)),None)
    if target is None: raise PdfMappingError('File not found in this batch.',404)
    prepared = session.scalar(select(EvidenceFile).where(EvidenceFile.case_id == case_id,
        EvidenceFile.id == UUID(target['file_id']))) if target.get('file_id') else None
    source=session.scalar(select(EvidenceFile).where(EvidenceFile.id==source_id,EvidenceFile.case_id==case_id))
    problem = retry_reference_problem(session, case_id=case_id, source_id=source_id, source=source, prepared=prepared)
    if problem:
        return persist_unavailable_retry(session, batch=batch, files=files, target=target, problem=problem, commit=_commit)
    previous = target.get('recovery') or {}

    def receipt(action, stage, message, *, queued=False, fresh_reading=False, read_from=None, check_only=False):
        # The attempt identity is durable before dispatch; a lost response and
        # repeated click do not create extra reading versions or engine jobs.
        attempt_id = previous.get('attempt_id') or str(uuid4())
        if queued and previous.get('stage') in ('failed', 'complete', 'statement_review', 'source_unavailable'):
            attempt_id = str(uuid4())
        result = dict(attempt_id=attempt_id, action=action, stage=stage, message=message,
            review_file_id=str(prepared.id if prepared else source.id),
            reading_file_id=str(prepared.id if prepared else source.id),
            fresh_reading=fresh_reading, read_from_file_id=str((read_from or prepared or source).id),
            updated_at=datetime.now(timezone.utc).isoformat())
        if fresh_reading:
            result['reading_mode'] = 'page_images'
        target['recovery'] = result
        batch.files = files
        if queued:
            target.update(status='processing' if check_only else 'waiting', expected_revision=financial_file_visibility(source)['financial_visibility_revision'])
            target.pop('error', None)
            target.pop('preparation_retries', None)
            batch.status = 'preparing'
        session.commit() if _commit else session.flush()
        return dict(queued=queued, status=target['status'], **result)

    if target['status'] in ('waiting', 'processing') or (prepared or source).status == 'processing':
        if previous:
            return {**previous, 'queued': False, 'status': target['status'], 'action': 'already_running',
                'message': 'This reading is already queued or running. Its existing attempt has been retained; no second job was started.'}
        return receipt('already_running', previous.get('stage', 'reading'),
            'This reading is already queued or running. Its existing attempt has been retained; no second job was started.')
    missing_prepared = prepared is None
    if prepared and prepared.status == 'processed':
        if _prepared_readings is None:
            diagnosis = inspect_completed_reading(session, case_id=case_id, file=prepared, currency=target.get('currency'))
        else:
            diagnosis = _prepared_readings.get((str(prepared.id), target.get('currency')))
            if diagnosis is None:
                raise PdfMappingError('This retained reading changed while recovery was preparing it. Retry will check its current state.', 409)
        if diagnosis['action'] == 'review_required':
            if (target['status'] == 'error' and diagnosis.get('review_available')
                    and not any(financial_file_visibility(file)['financial_imports_removed'] for file in (source, prepared))):
                return receipt('check_statements', 'checking_statements',
                    'Retry accepted. The saved reading is available; its statement reviews will be prepared again. Saved corrections remain in place and no new reading job was started.',
                    queued=True, check_only=True)
            return receipt(diagnosis['action'], diagnosis['stage'], diagnosis['message'])
        if (prepared.metadata_ or {}).get('statement_pdf_reading_mode') == 'page_images':
            return receipt('review_required', 'statement_review',
                'The image reading is complete but still has unreadable statement values. Open its review to compare the source; repeating the same reading will not repair those values automatically.')
        protected = any(item.review_request or item.status in ('pending_import', 'skipped', 'duplicate_ignored') for item in session.scalars(
            select(Item).join(Batch, Item.batch_id == Batch.id).where(Batch.case_id == case_id,
                Batch.status != 'removed', Item.file_id.in_([source.id, prepared.id]))))
        if protected or (prepared.metadata_ or {}).get('financial_review_progress'):
            return receipt('review_required', 'statement_review',
                'This reading has saved review or import decisions. Open the review and compare a new reading there; Retry has kept those decisions unchanged.')
        return receipt('read_again', 'queued', diagnosis['message'], queued=True, fresh_reading=True)
    if target['status'] not in ('error', 'checked') and not missing_prepared:
        return receipt('already_read', 'complete', 'The reading is available. Open its statement review.')
    # A failed retained version must be retried itself, not replaced by an older
    # successful original (which made Retry appear to succeed without new work).
    read_from = prepared or source
    target['file_id'] = str(read_from.id)
    result = receipt('retry_reading', 'queued',
        'Retry accepted. The failed or missing reading will be prepared again; saved payments and reviews are retained.',
        queued=True, read_from=read_from)
    return result


def recover_retained_sources(session, *, case_id, files, actor):
    """Read several retained PDFs afresh under one explicit request.

    Each file goes through recover_retained_source with the revision the
    investigator was shown, so every one is checked and byte-verified exactly
    as a single request; one refused file does not stop the others.
    """
    queued = already = 0
    refused = []
    for file in files:
        try:
            result = recover_retained_source(session, case_id=case_id, batch_id=UUID(str(file['batch_id'])),
                source_id=UUID(str(file['source_id'])), expected_revision=file['expected_revision'], actor=actor)
        except PdfMappingError as error:
            session.rollback()
            refused.append(dict(batch_id=str(file['batch_id']), source_id=str(file['source_id']), message=str(error)))
            continue
        if result.get('queued'):
            queued += 1
        else:
            already += 1
    return dict(requested=len(files), queued=queued, already=already, refused=refused)


def recover_retained_source(session, *, case_id, batch_id, source_id, expected_revision, actor):
    """Explicitly start a new reading from the selected PDF, not a stale pointer."""
    from services.financial.file_visibility import financial_file_visibility
    from services.financial.reading_recovery import retry_reference_problem
    batch = batch_for(session, case_id, batch_id, True)
    require_running(batch)
    files = deepcopy(batch.files)
    target = next((f for f in files if f['source_id'] == str(source_id)), None)
    source = session.scalar(select(EvidenceFile).where(EvidenceFile.id == source_id,
        EvidenceFile.case_id == case_id).with_for_update())
    if target is None or source is None:
        raise PdfMappingError('The selected source is unavailable in this case.', 404)
    previous = target.get('recovery') or {}
    if previous.get('action') == 'recover_retained_source' and target['status'] in ('waiting', 'processing', 'checked'):
        return dict(queued=False, status=target['status'], **previous)
    reset = (source.metadata_ or {}).get('financial_import_removal') or {}
    if (source.status == 'processing' or target['status'] != 'error' or not reset.get('id')
            or financial_file_visibility(source)['financial_visibility_revision'] != expected_revision):
        raise PdfMappingError('The source changed or is already processing. Refresh this batch before preparing it again.', 409)
    prepared = session.scalar(select(EvidenceFile).where(EvidenceFile.id == UUID(target['file_id']),
        EvidenceFile.case_id == case_id)) if target.get('file_id') else None
    if not retry_reference_problem(session, case_id=case_id, source_id=source_id, source=source, prepared=prepared):
        raise PdfMappingError('The source link is available again. Use Retry this file to resume its existing work.', 409)
    result = dict(attempt_id=str(uuid4()), action='recover_retained_source', stage='queued',
        message='Preparing a new reading from this retained PDF. Its bytes will be verified before reading; earlier removals and reviews remain in history.',
        fresh_reading=True, read_from_file_id=str(source.id), reading_file_id=str(source.id),
        review_file_id=None, reading_mode='automatic', reset_revision=reset['id'],
        requested_by=dict(name=actor.name, email=actor.email, user_id=str(actor.user_id), **origin_field(actor)))
    target.update(status='waiting', expected_revision=expected_revision, recovery=result)
    target.pop('error', None)
    batch.files = files
    batch.status = 'preparing'
    session.commit()
    return dict(queued=True, status='waiting', **result)


def refresh_files(session, *, case_id, files):
    """Check the listed files again from their saved readings, keeping reviews.

    The narrow form of refresh_statement_list: only these files, in their own
    batches, are prepared again with the current reader. Nothing is re-read by
    the engine and nothing is imported; edited and imported items are kept.
    """
    wanted = {}
    for file in files:
        wanted.setdefault(str(file['batch_id']), set()).add(str(file['file_id']))
    queued, skipped = 0, []
    for batch_id, ids in sorted(wanted.items()):
        try:
            batch = batch_for(session, case_id, UUID(batch_id), True)
            require_running(batch)
        except PdfMappingError as error:
            session.rollback()
            skipped.append(dict(batch_id=batch_id, message=str(error)))
            continue
        if batch.status == 'preparing':
            session.rollback()
            skipped.append(dict(batch_id=batch_id, message='This batch is already being prepared; check again when it finishes.'))
            continue
        changed = deepcopy(batch.files)
        count = 0
        for file in changed:
            if file['status'] == 'checked' and ({file.get('file_id'), file.get('source_id')} & ids):
                file['status'] = 'processing'
                count += 1
        if count:
            batch.files = changed
            batch.status = 'preparing'
            session.commit()
            queued += count
        else:
            session.rollback()
    return dict(requested=len(files), queued=queued, skipped=skipped)


def refresh_statement_list(session, *, case_id, batch_id):
    """Discover newly supported periods from saved geometry, keeping reviews."""
    batch = batch_for(session, case_id, batch_id, True)
    require_running(batch)
    if batch.status == 'preparing':
        return dict(queued=True, already_processing=True)
    files = deepcopy(batch.files)
    count = 0
    for file in files:
        if file['status'] == 'checked':
            # Processing skips Evidence intake; the worker reuses the existing
            # text/geometry and prepare_reviews keeps edited/imported items.
            file['status'] = 'processing'
            count += 1
    if count:
        batch.files = files
        batch.status = 'preparing'
        session.commit()
    return dict(queued=bool(count), files=count, already_processing=False)


def main(argv=None):
    """``python -m services.financial.import_batches --carry-skips [--apply] [case_id ...]``: a person's own skip
    carried to the same statement waiting in the case's other batches (carry_person_skips). Dry run by default."""
    import argparse
    from sqlalchemy import text as sql_text
    from postgres.session import _get_session_local
    parser = argparse.ArgumentParser()
    parser.add_argument('--carry-skips', action='store_true', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('case_ids', nargs='*')
    args = parser.parse_args(argv)
    with _get_session_local()() as session:
        cases = [UUID(c) for c in args.case_ids] or [row[0] for row in session.execute(sql_text(
            "select distinct case_id from financial_import_batches where status <> 'removed'"))]
        total = 0
        for case_id in cases:
            for change in carry_person_skips(session, case_id, apply=args.apply):
                total += 1
                print(json.dumps(dict(case_id=str(case_id), **change)))
        print(json.dumps(dict(applied=args.apply, items=total)))


if __name__ == '__main__':
    main()
