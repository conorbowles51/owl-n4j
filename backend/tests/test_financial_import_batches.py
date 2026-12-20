import asyncio
from copy import deepcopy
from pathlib import Path
from unittest import TestCase
from unittest import mock
from unittest.mock import AsyncMock
from uuid import uuid4, UUID
from sqlalchemy import select, update
from postgres.base import Base
from postgres.models.financial import FinancialTransaction
from postgres.models.financial_import_batches import FinancialImportBatch as Batch, FinancialImportBatchItem as Item
from postgres.models.evidence import EvidenceFile, EvidenceFolder, IngestionLog
from services.financial import import_batches as service
from services.financial.statement_import import StatementImportRequest, StatementReviewDraft
from services.financial.pdf_candidates import PdfMappingError
from services.financial.effective_statement_review import batch_review_revision
from services.financial.statement_progress import review_progress
from tests import test_financial_statement_import as _test_financial_statement_import


class BatchImportTests(TestCase):
    def test_unread_batch_status_does_not_reconstruct_unrelated_case_statements(self):
        from unittest.mock import patch
        batch = self.create()
        with patch('services.financial.statement_import_overlap.comparison_sources',
                   side_effect=AssertionError('No reviews in this batch require comparison')):
            state = self.status(batch)
        self.assertEqual(state['total'], 0)
        self.assertEqual(len(state['files']), 1)
        self.assertEqual(state['files'][0]['status'], 'waiting')

    def test_choose_unknown_currency_and_repeat_after_lost_response(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        # No explicit symbols: an unknown-currency statement must be reparsed
        # after selection. Euro-prefixed fixture values deliberately reject USD.
        from postgres.models.evidence import EvidenceTableGeometry
        import json
        with self.f.SessionLocal() as db:
            geometry = db.scalar(select(EvidenceTableGeometry).where(EvidenceTableGeometry.evidence_file_id == self.f.file.id))
            geometry.payload = json.loads(json.dumps(geometry.payload, ensure_ascii=False).replace('€', ''))
            db.commit()
        with patch('services.financial.statement_currency.detect_statement_currency', return_value=''):
            batch = self.create(); self.advance(batch)
            with self.f.SessionLocal() as db:
                item = db.scalar(select(Item).where(Item.batch_id == batch))
                self.assertEqual(item.summary['currency'], '')
                selection = SimpleNamespace(id=item.id, revision=service.currency_revision(item))
                request_id = uuid4()
                first = service.set_selected_currency(db, case_id=self.f.case.id, batch_id=batch,
                    selections=[selection], currency='USD', actor=self.f.actor, request_id=request_id)
                repeated = service.set_selected_currency(db, case_id=self.f.case.id, batch_id=batch,
                    selections=[selection], currency='USD', actor=self.f.actor, request_id=request_id)
                self.assertEqual(first['updated'], 1)
                self.assertTrue(repeated['already_applied'])
                self.assertEqual(item.review_request['currency'], 'USD')
                self.assertEqual(len(item.summary['currency_history']), 1)
                self.assertEqual(item.summary['transaction_count'], 12)
                with self.assertRaisesRegex(PdfMappingError, 'different changes'):
                    service.set_selected_currency(db, case_id=self.f.case.id, batch_id=batch,
                        selections=[selection], currency='EUR', actor=self.f.actor, request_id=request_id)
        self.assertEqual(self.f.preview()['currency'], 'USD')

    def test_reason_counts_filters_and_navigation_cover_the_whole_batch(self):
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            original = db.scalar(select(Item).where(Item.batch_id == batch))
            added = []
            for number in range(101):
                extra = Item(id=uuid4(), batch_id=batch, file_id=original.file_id,
                    statement_key=f'synthetic-period-{number}', status='attention',
                    summary={**original.summary, 'filename': f'{number:03d}-synthetic.pdf', 'holder': '',
                        'problems': [dict(kind='statement_detail', field='holder', row_id=None, message='The account holder has not been identified.')], 'problem_count': 1})
                db.add(extra); added.append(extra)
            db.commit()
            first = service.batch_status(db, case_id=self.f.case.id, batch_id=batch, review_group='holder', limit=100)
            self.assertEqual(first['total'], 101)
            self.assertEqual(len(first['items']), 100)
            self.assertEqual(next(g for g in first['review_summary']['groups'] if g['id']=='holder')['statement_count'], 101)
            self.assertEqual(first['review_group_label'], 'Missing account holder')
            self.assertEqual(first['items'][0]['problems'][0]['review_reason'], 'holder')
            self.assertNotIn('review_reason', added[0].summary['problems'][0])
            second = service.batch_status(db, case_id=self.f.case.id, batch_id=batch, review_group='holder', offset=100)
            self.assertEqual(len(second['items']), 1)
            self.assertEqual(second['review_summary'], first['review_summary'])
            self.assertEqual(service.next_statement(db, case_id=self.f.case.id, batch_id=batch,
                item_id=added[0].id, review_group='holder')['item_id'], str(added[1].id))
            added[0].summary = {**added[0].summary, 'holder': 'Reviewed synthetic holder', 'problems': [], 'problem_count': 0}
            db.commit()
            self.assertEqual(service.next_statement(db, case_id=self.f.case.id, batch_id=batch,
                item_id=added[0].id, review_group='holder')['item_id'], str(added[1].id))
            remaining = service.batch_status(db, case_id=self.f.case.id, batch_id=batch, review_group='holder')
            self.assertEqual(remaining['total'], 100)
            self.assertEqual(next(g for g in remaining['review_summary']['groups'] if g['id']=='holder')['statement_count'], 100)
            added[1].summary = {**added[1].summary, 'problem_count': 2, 'problems': [
                dict(kind='reading', row_id='other-row', message='Check an unrelated row.'),
                *added[1].summary['problems']]}
            db.commit()
            next_problem = service.next_problem(db, case_id=self.f.case.id, batch_id=batch,
                item_id=added[0].id, review_group='holder')
            self.assertEqual(next_problem['item_id'], str(added[1].id))
            self.assertIsNone(next_problem['row_id'])
            with self.assertRaises(PdfMappingError):
                service.batch_status(db, case_id=uuid4(), batch_id=batch, review_group='holder')

    def test_pending_holder_directory_is_case_scoped_and_explains_unimported_statements(self):
        from services.financial.candidate_store import list_candidate_accounts
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            item = db.scalar(select(Item).where(Item.batch_id == batch))
            item.review_request = {**(item.review_request or {}), 'holder': 'Second synthetic company'}
            db.commit()
            state = list_candidate_accounts(db, case_id=self.f.case.id, include_pending=True)
            self.assertIn({'name':'Second synthetic company', 'count':1}, state['pending_holders'])
            self.assertFalse(list_candidate_accounts(db, case_id=uuid4(), include_pending=True)['pending_holders'])
            item.status = 'imported'; db.commit()
            self.assertFalse(list_candidate_accounts(db, case_id=self.f.case.id, include_pending=True)['pending_holders'])

    def test_next_statement_includes_imported_and_skipped_without_wrapping(self):
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            first = db.scalar(select(Item).where(Item.batch_id == batch))
            first.summary = {**first.summary, 'filename': 'A.pdf'}
            first_id = first.id
            second_id = uuid4()
            db.add(Item(id=second_id, batch_id=batch, file_id=first.file_id, statement_key='synthetic-second',
                status='imported', summary={**first.summary, 'filename': 'B.pdf'}))
            db.commit()
            result = service.next_statement(db, case_id=self.f.case.id, batch_id=batch, item_id=first_id)
            self.assertEqual(result['item_id'], str(second_id))
            self.assertEqual(result['position'], 2)
            self.assertIsNone(service.next_statement(db, case_id=self.f.case.id, batch_id=batch, item_id=second_id)['item_id'])
            self.assertEqual(service.next_statement(db, case_id=self.f.case.id, batch_id=batch, item_id=second_id, direction='previous')['item_id'], str(first_id))

    def test_unfinished_navigation_skips_imported_and_decided_without_wrapping(self):
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            first = db.scalar(select(Item).where(Item.batch_id == batch))
            first.summary = {**first.summary, 'filename': 'A.pdf'}
            following = []
            for name, status in [('B.pdf', 'imported'), ('C.pdf', 'skipped'),
                                 ('E.pdf', 'attention')]:
                extra = Item(id=uuid4(), batch_id=batch, file_id=first.file_id,
                    statement_key='synthetic-' + name, status=status,
                    summary={**first.summary, 'filename': name})
                db.add(extra); following.append(extra)
            db.commit()
            result = service.next_statement(db, case_id=self.f.case.id, batch_id=batch,
                item_id=first.id, review_group='unfinished')
            self.assertEqual(result['item_id'], str(following[-1].id))
            self.assertEqual(result['total'], 2)
            self.assertIsNone(service.next_statement(db, case_id=self.f.case.id, batch_id=batch,
                item_id=following[-1].id, review_group='unfinished')['item_id'])
            following[-1].status = 'imported'; db.commit()
            current = service.batch_status(db, case_id=self.f.case.id, batch_id=batch,
                review_group='unfinished')
            self.assertEqual([r['id'] for r in current['items']], [str(first.id)])
            self.assertEqual(current['statement_summary']['imported'], 2)
            saved = service.batch_status(db, case_id=self.f.case.id, batch_id=batch, review_group='saved')
            self.assertEqual(saved['total'], 2)

    def test_missing_prepared_reference_recovers_only_from_case_original(self):
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            record = db.get(Batch, batch)
            original = record.files[0]['source_id']
            files = deepcopy(record.files)
            files[0].update(file_id=str(uuid4()), status='error', error='Statement not found in this case.')
            record.files = files; db.commit()
            status = service.batch_status(db, case_id=self.f.case.id, batch_id=batch)
            self.assertEqual(status['files'][0]['review_file_id'], original)
            self.assertIn('original PDF is retained', status['files'][0]['error'])
            service.retry_file(db, case_id=self.f.case.id, batch_id=batch, source_id=UUID(original))
            db.refresh(record)
            self.assertEqual(record.files[0]['file_id'], original)
        self.advance(batch)
        self.assertEqual(self.status(batch)['files'][0]['status'], 'checked')

    def test_retry_failed_file_during_another_worker_turn_preserves_lease(self):
        from postgres.models.evidence import EvidenceFile
        from datetime import datetime, timedelta, timezone
        batch = self.create(); self.advance(batch)
        token = str(uuid4())
        with self.f.SessionLocal() as db:
            record = db.get(Batch, batch)
            files = deepcopy(record.files)
            files[0].update(status='error', error='A transient reading failure')
            db.get(EvidenceFile, UUID(files[0]['file_id'])).status = 'failed'
            record.files = files
            record.status = 'preparing'
            record.worker_token = token
            record.lease_until = datetime.now(timezone.utc) + timedelta(minutes=5)
            db.commit()
            result = service.retry_file(db, case_id=self.f.case.id, batch_id=batch, source_id=UUID(files[0]['source_id']))
            self.assertTrue(result['queued'])
            db.refresh(record)
            self.assertEqual(record.worker_token, token)
            self.assertEqual(record.files[0]['status'], 'waiting')
            again = service.retry_file(db, case_id=self.f.case.id, batch_id=batch, source_id=UUID(files[0]['source_id']))
            self.assertFalse(again['queued'])

    def test_retry_recovers_a_checked_file_when_its_prepared_reference_is_missing(self):
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            record = db.get(Batch, batch)
            files = deepcopy(record.files)
            original = UUID(files[0]['source_id'])
            files[0].update(file_id=str(uuid4()), status='checked')
            record.files = files
            db.commit()
            shown = service.batch_status(db, case_id=self.f.case.id, batch_id=batch)
            self.assertEqual(shown['files'][0]['status'], 'error')
            self.assertEqual(shown['files'][0]['review_file_id'], str(original))
            result = service.retry_file(db, case_id=self.f.case.id, batch_id=batch, source_id=original)
            self.assertTrue(result['queued'])
            self.assertEqual(result['status'], 'waiting')
            self.assertEqual(result['action'], 'retry_reading')
            self.assertFalse(service.retry_file(db, case_id=self.f.case.id, batch_id=batch, source_id=original)['queued'])
        self.advance(batch)
        shown = self.status(batch)
        self.assertEqual(shown['files'][0]['status'], 'checked')
        self.assertEqual(shown['available_statements'], 1)
        self.assertEqual(shown['ready_transactions'], 12)
        self.assertEqual(len(shown['items']), 1)

    def test_retry_missing_reference_preserves_saved_payments_and_review(self):
        from routers.financial_statement_import import list_financial_batches
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            service.queue_import(db, case_id=self.f.case.id, batch_id=batch,
                expected_revision=self.status(batch)['ready_revision'], actor=self.f.actor)
        self.advance(batch)
        with self.f.SessionLocal() as db:
            before = set(db.scalars(select(FinancialTransaction.id)))
            item = db.scalar(select(Item).where(Item.batch_id == batch))
            item.review_request = {**service.initial_request(self.f.preview()), 'holder': 'Investigator reviewed holder'}
            reviewed = deepcopy(item.review_request)
            record = db.get(Batch, batch)
            record.files = [{**record.files[0], 'file_id': str(uuid4()), 'status': 'checked'}]
            db.commit()
            listed = list_financial_batches(case_id=self.f.case.id, db=db)['batches'][0]
            self.assertFalse(listed['completed'])
            self.assertEqual(listed['failed_files'], 1)
            self.assertEqual(listed['checked_files'], 0)
            service.retry_file(db, case_id=self.f.case.id, batch_id=batch, source_id=self.f.file.id)
        self.advance(batch)
        with self.f.SessionLocal() as db:
            self.assertEqual(set(db.scalars(select(FinancialTransaction.id))), before)
            item = db.scalar(select(Item).where(Item.batch_id == batch))
            self.assertEqual(item.status, 'imported')
            self.assertEqual(item.review_request, reviewed)
            self.assertEqual(self.status(batch)['files'][0]['status'], 'checked')
            self.assertEqual(list_financial_batches(case_id=self.f.case.id, db=db)['batches'][0]['failed_files'], 0)

    def test_retry_missing_reference_never_uses_another_cases_original(self):
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            record = db.get(Batch, batch)
            foreign = self.f.evidence('f' * 64)
            foreign.case_id = self.f.other_case.id
            self.f.db.commit()
            record.files = [{**record.files[0], 'source_id': str(foreign.id),
                'file_id': str(uuid4()), 'status': 'checked'}]
            db.commit()
            result = service.retry_file(db, case_id=self.f.case.id, batch_id=batch, source_id=foreign.id)
            self.assertFalse(result['queued'])
            self.assertEqual(result['action'], 'source_unavailable')
            self.assertIsNone(result['review_file_id'])
            db.refresh(record)
            self.assertEqual(record.files[0]['status'], 'error')
            self.assertIn('Restore the original in Evidence', record.files[0]['error'])

    def test_retry_failed_engine_reading_submits_once_then_waits_for_completion(self):
        from postgres.models.evidence import EvidenceFile
        batch = self.create()
        with self.f.SessionLocal() as db:
            record = db.get(Batch, batch)
            record.files = [{**record.files[0], 'status': 'error', 'error': 'Reading interrupted'}]
            record.status = 'review'
            db.get(EvidenceFile, self.f.file.id).status = 'failed'
            db.commit()
            service.retry_file(db, case_id=self.f.case.id, batch_id=batch, source_id=self.f.file.id)
        async def process(db, **kwargs):
            self.assertEqual(kwargs['preparation_mode'], 'pdf_review')
            self.assertEqual(kwargs['file_ids'], [self.f.file.id])
            db.get(EvidenceFile, self.f.file.id).status = 'processing'
            db.commit()
            return {'job_ids': ['synthetic-retry-job']}
        worker = AsyncMock(side_effect=process)
        asyncio.run(service.advance_batch(self.f.SessionLocal, batch, Path, worker))
        worker.assert_awaited_once()
        self.assertEqual(self.status(batch)['files'][0]['status'], 'processing')
        with self.f.SessionLocal() as db:
            self.assertFalse(service.retry_file(db, case_id=self.f.case.id, batch_id=batch, source_id=self.f.file.id)['queued'])
            db.get(EvidenceFile, self.f.file.id).status = 'processed'
            db.commit()
        self.advance(batch)
        self.assertEqual(self.status(batch)['ready_transactions'], 12)

    def test_check_specific_import_request_before_during_and_after_execution(self):
        from services.financial.import_operations import check_operation
        batch = self.create(); self.advance(batch)
        request_id = uuid4()
        def check(case_id=None):
            with self.f.SessionLocal() as db:
                return check_operation(db, case_id=case_id or self.f.case.id,
                    batch_id=batch, request_id=request_id)
        self.assertIsNone(check()['operation'])
        with self.f.SessionLocal() as db:
            service.queue_import(db, case_id=self.f.case.id, batch_id=batch,
                expected_revision=self.status(batch)['ready_revision'], actor=self.f.actor, request_id=request_id)
        self.assertEqual(check()['operation']['status'], 'in_progress')
        self.advance(batch)
        self.assertEqual(check()['operation']['transaction_count'], 12)
        self.assertEqual(check()['operation']['status'], 'complete')
        with self.assertRaises(PdfMappingError):
            check(uuid4())

    def test_accepted_import_runs_before_unfinished_pdf_preparation_and_turn_is_bounded(self):
        from unittest.mock import patch
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            service.queue_import(db, case_id=self.f.case.id, batch_id=batch,
                expected_revision=self.status(batch)['ready_revision'], actor=self.f.actor)
            record = db.get(Batch, batch)
            record.files = [{**{k: v for k, v in record.files[0].items() if not k.startswith('last_')}, 'status': 'waiting', 'source_id': str(uuid4())} for _ in range(7)]
            db.commit()
        events = []
        actual_import = service._import_item
        def importing(*args):
            events.append('import')
            return actual_import(*args)
        async def preparing(*args, **kwargs):
            events.append('prepare')
            return dict(outcome='processing', evidence_file_id=str(self.f.file.id))
        with patch.object(service, '_import_item', side_effect=importing), patch.object(service, 'prepare_existing_financial_file', side_effect=preparing):
            self.advance(batch)
        self.assertEqual(events[0], 'import')
        self.assertLessEqual(events.count('prepare'), service.FILES_PER_TURN)
        shown = self.status(batch)
        self.assertEqual(shown['operations'][0]['status'], 'complete')
        self.assertEqual(shown['status'], 'preparing')
        self.assertEqual(sum('last_checked_at' in f for f in shown['files']), service.FILES_PER_TURN)

    def test_a_long_import_queue_does_not_starve_file_preparation(self):
        from unittest.mock import patch
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            service.queue_import(db, case_id=self.f.case.id, batch_id=batch,
                expected_revision=self.status(batch)['ready_revision'], actor=self.f.actor)
            record = db.get(Batch, batch)
            record.files = [{**{k: v for k, v in record.files[0].items() if not k.startswith('last_')}, 'status': 'waiting', 'source_id': str(uuid4())} for _ in range(3)]
            db.commit()
        events = []
        actual_import = service._import_item
        def importing(*args):
            events.append('import')
            return actual_import(*args)
        async def preparing(*args, **kwargs):
            events.append('prepare')
            return dict(outcome='processing', evidence_file_id=str(self.f.file.id))
        # A turn already spent by its first import still looks at one file.
        with patch.object(service, 'TURN_SECONDS', 0), patch.object(service, '_import_item', side_effect=importing), \
                patch.object(service, 'prepare_existing_financial_file', side_effect=preparing):
            self.advance(batch)
        self.assertEqual(events, ['import', 'prepare'])

    def two_batches_holding_the_file(self):
        """An investigator's batch and a newer batch listing the same file, both queued to prepare it again."""
        from datetime import timedelta
        older = self.create(); self.advance(older)
        with self.f.SessionLocal() as db:
            record = db.get(Batch, older)
            entry = {k: v for k, v in record.files[0].items() if not k.startswith('last_') and k not in ('stage', 'progress')}
            record.files = [{**entry, 'status': 'waiting'}]
            record.status = 'preparing'
            newer = uuid4()
            db.add(Batch(id=newer, case_id=self.f.case.id, created_by=record.created_by, status='preparing',
                actor=deepcopy(record.actor), files=[{**entry, 'status': 'waiting'}],
                created_at=record.created_at + timedelta(seconds=5)))
            db.commit()
        return older, newer

    def test_a_file_held_by_several_batches_is_prepared_once(self):
        from unittest.mock import patch
        older, newer = self.two_batches_holding_the_file()
        prepared = []
        actual = service.prepare_reviews
        def spy(session, batch, file, **kwargs):
            prepared.append(batch.id)
            return actual(session, batch, file, **kwargs)
        with patch.object(service, 'prepare_reviews', side_effect=spy):
            self.advance(older)  # the newer batch has not prepared it yet: wait
            self.assertEqual(prepared, [])
            self.assertEqual(self.status(older)['status'], 'preparing')
            self.advance(newer)
            self.assertEqual(prepared, [newer])
            self.advance(older)  # adopts the newer batch's preparation
            self.assertEqual(prepared, [newer])
        with self.f.SessionLocal() as db:
            self.assertEqual(db.get(Batch, older).status, 'review')
            self.assertEqual(db.get(Batch, older).files[0]['status'], 'checked')
            old_items = list(db.scalars(select(Item).where(Item.batch_id == older)))
            new_items = list(db.scalars(select(Item).where(Item.batch_id == newer)))
        self.assertEqual({i.status for i in old_items}, {'superseded_reading'})
        self.assertEqual({i.summary['prepared_in_batch'] for i in old_items}, {str(newer)})
        self.assertEqual({i.status for i in new_items}, {'ready'})
        # The review queue still lists each statement once, from the newer batch.
        from services.financial.review_queue import _build
        with self.f.SessionLocal() as db:
            built = _build(db, self.f.case.id)
        self.assertEqual([e['batch_id'] for e in built], [str(newer)])

    def test_shared_preparation_falls_back_to_preparing_where_it_cannot_be_proved(self):
        from unittest.mock import patch
        # Switched off: every batch prepares the file, as before.
        older, newer = self.two_batches_holding_the_file()
        prepared = []
        actual = service.prepare_reviews
        def spy(session, batch, file, **kwargs):
            prepared.append(batch.id)
            return actual(session, batch, file, **kwargs)
        with patch.object(service, 'SHARED_PREPARATION', False), patch.object(service, 'prepare_reviews', side_effect=spy):
            self.advance(older); self.advance(newer)
        self.assertEqual(sorted(map(str, prepared)), sorted([str(older), str(newer)]))
        # A reading changed after the newer batch prepared it: the older batch prepares it itself.
        with self.f.SessionLocal() as db:
            for identity in (older, newer):
                record = db.get(Batch, identity)
                record.files = [{**record.files[0], 'status': 'waiting'}]; record.status = 'preparing'
            db.commit()
        prepared.clear()
        with patch.object(service, 'prepare_reviews', side_effect=spy):
            self.advance(newer)
            with self.f.SessionLocal() as db:
                text = db.get(service.EvidenceFile, self.f.file.id)
                text.metadata_ = {**(text.metadata_ or {}), 'statement_reading_note': 'changed'}
                db.commit()
            self.advance(older)
        self.assertEqual(prepared, [newer, older])
        # Saved review work in the older batch is resolved by its own preparation.
        with self.f.SessionLocal() as db:
            for identity in (older, newer):
                record = db.get(Batch, identity)
                record.files = [{**record.files[0], 'status': 'waiting'}]; record.status = 'preparing'
            item = db.scalar(select(Item).where(Item.batch_id == older))
            item.status = 'attention'
            item.review_request = {'expected_revision': item.summary['revision']}
            db.commit()
        prepared.clear()
        with patch.object(service, 'prepare_reviews', side_effect=spy):
            self.advance(newer); self.advance(older)
        self.assertEqual(prepared, [newer, older])

    def test_a_recovery_reading_held_by_several_batches_is_prepared_one_batch_at_a_time(self):
        # 1 Nov: three batches prepared one re-read file together and handed the case lock to each other at every
        # statement for four hours. Each still prepares it, but an older batch waits while a newer one does.
        from datetime import timedelta
        from unittest.mock import patch
        older, newer = self.two_batches_holding_the_file()
        with self.f.SessionLocal() as db:
            first = db.get(Batch, older)
            recovery = {'fresh_reading': True, 'read_from_file_id': str(uuid4())}
            entry = {**first.files[0], 'status': 'processing', 'recovery': recovery}
            first.files = [entry]
            db.get(Batch, newer).files = [dict(entry)]
            middle = uuid4()
            db.add(Batch(id=middle, case_id=self.f.case.id, created_by=first.created_by, status='preparing',
                actor=deepcopy(first.actor), files=[dict(entry)], created_at=first.created_at + timedelta(seconds=2)))
            db.commit()
        turn = lambda batch: service._shared_preparation(self.f.SessionLocal, self.f.case.id, batch, deepcopy(entry))
        prepared = []
        with patch.object(service, 'prepare_reviews', side_effect=lambda session, batch, file, **kw: prepared.append(batch.id)):
            self.advance(older)  # a newer batch is preparing it: this turn waits
        self.assertEqual(prepared, [])
        with self.f.SessionLocal() as db:
            waiting = db.get(Batch, older).files[0]
        self.assertEqual(waiting['status'], 'processing')
        self.assertIn(service.SHARED_RECOVERY_WAIT, str(waiting))
        self.assertEqual(turn(newer), ('prepare', None))
        self.assertEqual(turn(middle), ('wait_turn', str(newer)))
        self.assertEqual(turn(older), ('wait_turn', str(newer)))
        with self.f.SessionLocal() as db:
            db.get(Batch, newer).files = [{**entry, 'status': 'checked'}]
            db.commit()
        # The newest finished: the next one prepares it itself (a recovery reading is never adopted).
        self.assertEqual(turn(middle), ('prepare', None))
        self.assertEqual(turn(older), ('wait_turn', str(middle)))
        with self.f.SessionLocal() as db:
            db.get(Batch, middle).status = 'paused'
            db.commit()
        self.assertEqual(turn(older), ('prepare', None))  # a paused batch never holds others up
        with self.f.SessionLocal() as db:
            db.get(Batch, middle).status = 'preparing'
            db.get(Batch, middle).files = [{**entry, 'status': 'waiting'}]
            db.commit()
        self.assertEqual(turn(older), ('prepare', None))  # only a batch working on this reading holds others up
        with patch.object(service, 'SHARED_RECOVERY_TURNS', False):
            with self.f.SessionLocal() as db:
                db.get(Batch, middle).status = 'preparing'
                db.commit()
            self.assertEqual(turn(older), ('prepare', None))

    def test_an_import_leaves_the_readiness_of_its_files_unrelated_periods_current(self):
        from unittest.mock import patch
        choices = self.f.install_two_card_periods()
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            items = {i.statement_key: i for i in db.scalars(select(Item).where(Item.batch_id == batch))}
        self.assertEqual(set(items), {c['id'] for c in choices})
        first, second = choices
        self.assertEqual(items[second['id']].summary['source_pages'], [2])
        self.f.confirm_legacy(self.f.card_period_request(first)[1])
        def current(switch=True):
            with self.f.SessionLocal() as db, patch.object(service, 'RELEVANT_ADMISSIONS_ONLY', switch):
                item = db.get(Item, items[second['id']].id)
                return service._ProjectionInputs(db, self.f.case.id, [item]).stored_readiness(item) is not None
        # The other period is read from another page: its readiness is still current.
        self.assertTrue(current())
        # Switched off, every admission in the file makes it stale (the earlier rule).
        self.assertFalse(current(False))
        # An item prepared before its pages were recorded keeps the whole-file dependency.
        with self.f.SessionLocal() as db:
            item = db.get(Item, items[second['id']].id)
            item.summary = {k: v for k, v in item.summary.items() if k != 'source_pages'}
            db.commit()
        self.assertFalse(current())

    def test_relevant_admissions_are_the_same_statement_a_shared_page_a_recovery_or_a_retained_copy(self):
        from types import SimpleNamespace as S
        entry = lambda identity, statement='other', pages=frozenset({9}), recovery=False: S(id=identity, statement_id=statement, pages=pages, recovery=recovery)
        entries = [entry('a', statement='mine'), entry('b', statement=''), entry('c', pages=frozenset({2, 3})),
                   entry('d'), entry('e', recovery=True), entry('f', pages=None), entry('g')]
        item = S(statement_key='mine')
        decision = dict(retained=dict(source_document_id='g'))
        self.assertEqual(service._relevant_admitted(entries, item, dict(source_pages=[3]), decision), ['a', 'b', 'c', 'e', 'f', 'g'])
        self.assertEqual(service._relevant_admitted(entries, item, dict(), None), list('abcdefg'))

    def test_import_receipt_survives_response_loss_and_reopening_without_duplicates(self):
        from services.financial.batch_transaction_scope import imported_batch_scope
        from postgres.models.financial_import_batches import FinancialImportOperation
        batch = self.create(); self.advance(batch)
        revision = self.status(batch)['ready_revision']
        request_id = uuid4()
        def submit(case_id=None):
            with self.f.SessionLocal() as db:
                return service.queue_import(db, case_id=case_id or self.f.case.id, batch_id=batch,
                    expected_revision=revision, actor=self.f.actor, request_id=request_id)
        first = submit()
        self.assertEqual(submit()['operation']['id'], first['operation']['id'])
        self.advance(batch)
        complete = submit()['operation']
        self.assertEqual(complete['status'], 'complete')
        self.assertEqual(complete['transaction_count'], 12)
        self.assertEqual(self.status(batch)['operations'][0], complete)
        with self.f.SessionLocal() as db:
            self.assertEqual(len(list(db.scalars(select(FinancialImportOperation)))), 1)
            result = imported_batch_scope(db, case_id=self.f.case.id, batch_id=batch, operation_id=request_id)
            self.assertEqual(result['transaction_count'], 12)
            with self.assertRaisesRegex(PdfMappingError, 'not found'):
                imported_batch_scope(db, case_id=self.f.case.id, batch_id=batch, operation_id=uuid4())
        with self.assertRaisesRegex(PdfMappingError, 'not found'):
            submit(uuid4())

    def test_failed_import_has_a_durable_actionable_receipt_and_is_not_reoffered(self):
        from unittest.mock import patch
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            service.queue_import(db, case_id=self.f.case.id, batch_id=batch,
                expected_revision=self.status(batch)['ready_revision'], actor=self.f.actor)
        with patch.object(service, 'confirm_statement_import', side_effect=PdfMappingError('Check the statement currency.', 409)):
            self.advance(batch)
        shown = self.status(batch)
        self.assertEqual(shown['operations'][0]['status'], 'needs_review')
        self.assertEqual(shown['operations'][0]['outcomes'][0]['message'], 'Check the statement currency.')
        self.assertEqual(shown['available_statements'], 0)
        self.assertEqual(shown['counts']['imported'], 0)

    def test_one_review_saves_payments_and_returns_exact_batch_result_idempotently(self):
        from services.financial.batch_transaction_scope import imported_batch_scope
        from services.financial.transaction_query import list_transactions
        batch = self.create(); self.advance(batch)
        item = self.status(batch)['items'][0]
        raw = service.initial_request(self.f.preview())
        raw['holder'] = 'Reviewed account holder'
        args = dict(session_factory=self.f.SessionLocal, case_id=self.f.case.id, batch_id=batch,
            item_id=UUID(item['id']), request=StatementReviewDraft.model_validate(raw),
            expected_review_revision=service._digest({}), actor=self.f.actor, resolve_path=Path)
        with self.assertRaisesRegex(PdfMappingError, 'not found'):
            service.confirm_review(**{**args, 'case_id': uuid4()})
        with self.assertRaisesRegex(PdfMappingError, 'Another user'):
            service.confirm_review(**{**args, 'expected_review_revision': '0'*64})
        receipt = service.confirm_review(**args)
        self.assertEqual(receipt['transaction_count'], 12)
        self.assertEqual(service.confirm_review(**args), receipt)
        self.assertEqual(self.status(batch)['counts']['imported'], 1)
        with self.f.SessionLocal() as db:
            scope = imported_batch_scope(db, case_id=self.f.case.id, batch_id=batch)
            self.assertEqual(scope['source_document_ids'], [receipt['source_document_id']])
            self.assertEqual(scope['transaction_count'], 12)
            rows = list_transactions(db, self.f.case.id)
            self.assertEqual(len(rows), 12)
            self.assertTrue(all(str(row.source_document_id) == receipt['source_document_id'] for row in rows))
        changed = {**raw, 'holder': 'Different later edit'}
        with self.assertRaisesRegex(PdfMappingError, 'different values'):
            service.confirm_review(**{**args, 'request': StatementReviewDraft.model_validate(changed)})

    def test_a_statement_saved_from_an_identical_file_is_shown_saved_not_offered_again(self):
        # d5b330d1 batch 30231f0a (1 Nov): '3 prepared reviews ready · 76 transactions to import' while the review
        # queue held nothing to save: the 3 were byte-identical copies of statements other files had saved.
        from postgres.models.financial import FinancialSourceDocument as Source
        batch = self.create(); self.advance(batch)
        self.assertEqual(self.status(batch)['available_statements'], 1)
        receipt = self.f.confirm(service.initial_request(self.f.preview()))
        copy = self.f.evidence(self.f.file.sha256)
        self.f.db.commit()
        with self.f.SessionLocal() as db:
            # The saved statement belongs to the other file of the same bytes, as if saved from its own batch.
            db.get(Source, UUID(receipt['source_document_id'])).evidence_file_id = copy.id
            db.commit()
        shown = self.status(batch)
        self.assertEqual(shown['available_statements'], 0, shown)
        self.assertEqual(shown['available_transactions'], 0)
        self.assertEqual(shown['statement_summary']['imported'], 1, (shown['items'][0]['status'], shown['statement_summary'], shown['items'][0].get('problems')))
        self.assertEqual(shown['items'][0]['status'], 'imported')
        self.assertEqual(shown['items'][0]['source_document_id'], receipt['source_document_id'])
        self.assertEqual(shown['items'][0]['saved_from_file_id'], str(copy.id))
        with self.f.SessionLocal() as db:
            # A saved statement recovered from another (statement_recovery_parent_id) left the saved scopes' files
            # replaced by a set of ids: the batch detail then failed (review 1 Nov).
            source = db.get(Source, UUID(receipt['source_document_id']))
            source.metadata_ = {**source.metadata_, 'statement_recovery_parent_id': str(uuid4())}
            db.commit()
        self.assertEqual(self.status(batch)['items'][0]['saved_from_file_id'], str(copy.id))
        with self.f.SessionLocal() as db:
            # The batch's own record is not changed: the projection only shows it.
            self.assertIn(db.get(Item, UUID(shown['items'][0]['id'])).status, ('ready', 'attention'))
            # Removed from Financial: the copy no longer counts as saved, and the statement is offered again.
            source = db.get(Source, UUID(receipt['source_document_id']))
            source.metadata_ = {**source.metadata_, 'financial_import_removal': {'removed_at': '2026-11-01T00:00:00Z'}}
            db.commit()
        self.assertNotEqual(self.status(batch)['items'][0].get('saved_from_file_id'), str(copy.id))

    def test_a_failed_file_removed_from_financial_is_marked_set_aside_not_left_to_read(self):
        # d5b330d1 batch 30231f0a (1 Nov): '214 files still need reading' while the review queue counted 208 of them
        # as removed from Financial.
        batch = self.create()
        with self.f.SessionLocal() as db:
            saved = db.get(Batch, batch)
            saved.files = [{**saved.files[0], 'status': 'error', 'error': 'Reading failed'}]
            db.commit()
        self.assertNotIn('set_aside', self.status(batch)['files'][0])
        with self.f.SessionLocal() as db:
            file = db.get(EvidenceFile, self.f.file.id)
            file.metadata_ = {**(file.metadata_ or {}), 'financial_file_visibility': {'removed': True}}
            db.commit()
        self.assertEqual(self.status(batch)['files'][0]['set_aside'], 'removed')

    def test_individual_import_updates_an_older_batch_without_resaving_its_bad_draft(self):
        from services.financial.batch_transaction_scope import imported_batch_scope
        batch = self.create(); self.advance(batch)
        item = self.status(batch)['items'][0]
        raw = service.initial_request(self.f.preview())
        with self.f.SessionLocal() as db:
            saved = db.get(Item, UUID(item['id']))
            saved.review_request = {**raw, 'rows': [*raw['rows'], dict(id='manual:bad', manual_page=999)]}
            saved.status = 'attention'
            saved.summary = {**saved.summary, 'can_import':False, 'review_model':service.REVIEW_MODEL,
                'balance_status':'unavailable', 'problems':[dict(message='Old invalid page')], 'problem_count':1}
            db.commit()
        receipt = self.f.confirm(raw)
        from services.financial.statement_details import read_statement_details, update_statement_details, StatementDetailsRequest
        with self.f.SessionLocal() as db:
            source_id = UUID(receipt['source_document_id'])
            details = read_statement_details(db, case_id=self.f.case.id, source_id=source_id)
            net = sum(int(row['amount_minor']) * (1 if row['direction'] == 'credit' else -1)
                for row in raw['rows'] if not row['excluded'])
            update_statement_details(db, case_id=self.f.case.id, source_id=source_id, actor=self.f.actor,
                request=StatementDetailsRequest(expected_revision=details['revision'],
                    **{key:details['details'][key] for key in ('holder', 'account_number', 'institution')}, opening=dict(amount_minor='0', page=1), closing=dict(amount_minor=str(net), page=1)))
        shown = self.status(batch)
        self.assertEqual(shown['counts']['imported'], 1, shown)
        self.assertEqual(shown['available_statements'], 0)
        self.assertEqual(shown['items'][0]['source_document_id'], receipt['source_document_id'])
        self.assertNotIn('Old invalid page', str(shown['items'][0]['problems']))
        # The edited opening/closing pair adds up, but zeroing the opening
        # conflicts with the first printed running balance. The current batch
        # projection must explain that real issue rather than keep old issues
        # or certify the period from the closing identity alone.
        self.assertEqual(shown['items'][0]['balance_status'], 'difference')
        self.assertEqual(shown['items'][0]['admission']['calculation']['difference_minor'], '0')
        self.assertTrue(any(p.get('check') == 'running_balance' for p in shown['items'][0]['problems']))
        with self.f.SessionLocal() as db:
            scope = imported_batch_scope(db, case_id=self.f.case.id, batch_id=batch)
            self.assertEqual(scope['transaction_count'], 12)
            self.assertEqual(scope['source_document_ids'], [receipt['source_document_id']])
            self.assertEqual(db.get(Item, UUID(item['id'])).status, 'attention')
            from routers.financial_statement_import import list_financial_batches
            from unittest.mock import patch
            with patch.object(service, 'read_statement_import', side_effect=AssertionError('List must not rebuild OCR reviews')):
                listed = list_financial_batches(case_id=self.f.case.id, db=db)['batches'][0]
            self.assertEqual(listed['statement_summary']['imported'], 1)
            self.assertEqual(listed['available_statements'], 0)
            self.assertEqual(listed['statements_with_checks'], 0)
            self.assertTrue(listed['completed'])
            # Completion means saved, not a claim that saved payments have no
            # remaining reconciliation checks. Full detail still shows those.
            self.assertEqual(db.get(Item, UUID(item['id'])).status, 'attention')
            self.assertFalse(db.dirty)

    def test_batch_list_receipt_requires_same_version_bytes_and_statement(self):
        from services.financial.batch_import_history import project_individual_receipts
        from postgres.models.financial import FinancialSourceDocument
        batch = self.create(); self.advance(batch)
        receipt = self.f.confirm(service.initial_request(self.f.preview()))
        with self.f.SessionLocal() as db:
            item = db.scalar(select(Item).where(Item.batch_id == batch))
            source = db.get(FinancialSourceDocument, UUID(receipt['source_document_id']))
            self.assertEqual(project_individual_receipts(db, self.f.case.id, [item])[0].status, 'imported')
            original = deepcopy(source.metadata_)
            for change in ({'financial_import_removal': {'reason': 'Synthetic removal'}},
                           {'statement_import_statement_id': 'different-period'}):
                source.metadata_ = {**original, **change}; db.flush()
                self.assertEqual(project_individual_receipts(db, self.f.case.id, [item])[0].status, item.status)
            source.metadata_ = original
            digest = source.sha256_at_ingestion
            source.sha256_at_ingestion = '0' * 64; db.flush()
            self.assertEqual(project_individual_receipts(db, self.f.case.id, [item])[0].status, item.status)
            source.sha256_at_ingestion = digest
            source.status = 'superseded'; db.flush()
            self.assertEqual(project_individual_receipts(db, self.f.case.id, [item])[0].status, item.status)
            source.status = 'admitted'; db.flush()
            self.assertEqual(project_individual_receipts(db, uuid4(), [item])[0].status, item.status)
            # A duplicate exclusion remains a decision, not another import.
            item.status = 'duplicate_ignored'; db.flush()
            self.assertEqual(project_individual_receipts(db, self.f.case.id, [item])[0].status, 'duplicate_ignored')

    def test_refresh_statement_list_keeps_saved_review_and_imports(self):
        batch = self.create(); self.advance(batch)
        item = self.status(batch)['items'][0]
        raw = service.initial_request(self.f.preview())
        raw['holder'] = 'Saved reviewer wording'
        with self.f.SessionLocal() as db:
            service.save_review(db, case_id=self.f.case.id, batch_id=batch, item_id=UUID(item['id']),
                request=StatementReviewDraft.model_validate(raw), expected_review_revision=service._digest({}))
            with self.assertRaisesRegex(PdfMappingError, 'not found'):
                service.refresh_statement_list(db, case_id=uuid4(), batch_id=batch)
            self.assertEqual(service.refresh_statement_list(db, case_id=self.f.case.id, batch_id=batch)['files'], 1)
            self.assertTrue(service.refresh_statement_list(db, case_id=self.f.case.id, batch_id=batch)['already_processing'])
        self.advance(batch)
        status = self.status(batch)
        self.assertEqual(status['items'][0]['holder'], raw['holder'])
        self.assertEqual(status['total'], 1)
        with self.f.SessionLocal() as db:
            service.queue_import(db, case_id=self.f.case.id, batch_id=batch, expected_revision=status['ready_revision'], actor=self.f.actor)
        self.advance(batch)
        with self.f.SessionLocal() as db:
            service.refresh_statement_list(db, case_id=self.f.case.id, batch_id=batch)
        self.advance(batch)
        self.assertEqual(self.status(batch)['counts']['imported'], 1)
        with self.f.SessionLocal() as db:
            self.assertEqual(len(list(db.scalars(select(FinancialTransaction)))), 12)

    def test_refresh_retires_untouched_items_of_periods_the_reader_no_longer_finds(self):
        batch = self.create(); self.advance(batch)
        item = self.status(batch)['items'][0]
        with self.f.SessionLocal() as db:
            current = db.get(Item, UUID(item['id']))
            summary = dict(current.summary, can_import=False)
            gone = Item(id=uuid4(), batch_id=current.batch_id, file_id=current.file_id, statement_key='an-earlier-period',
                        status='attention', summary=summary)
            kept = Item(id=uuid4(), batch_id=current.batch_id, file_id=current.file_id, statement_key='an-edited-period',
                        status='attention', summary=summary, review_request={'holder': 'Saved reviewer wording'})
            db.add_all([gone, kept]); db.commit()
            gone_id, kept_id = gone.id, kept.id
            service.refresh_statement_list(db, case_id=self.f.case.id, batch_id=batch)
        self.advance(batch)
        with self.f.SessionLocal() as db:
            self.assertEqual(db.get(Item, gone_id).status, 'superseded_reading')
            self.assertEqual(db.get(Item, gone_id).summary['recovery_message'], service.VANISHED_PERIOD_MESSAGE)
            self.assertEqual(db.get(Item, kept_id).status, 'attention')
            self.assertEqual(db.get(Item, UUID(item['id'])).status, item['status'])
        with mock.patch.object(service, 'RETIRE_VANISHED_PERIODS', False), self.f.SessionLocal() as db:
            again = Item(id=uuid4(), batch_id=db.get(Item, kept_id).batch_id, file_id=db.get(Item, kept_id).file_id,
                         statement_key='another-earlier-period', status='attention', summary=summary)
            db.add(again); db.commit()
            again_id = again.id
            service.refresh_statement_list(db, case_id=self.f.case.id, batch_id=batch)
            self.advance(batch)
            self.assertEqual(db.get(Item, again_id).status, 'attention')

    def test_reread_file_command_dry_run_writes_nothing_and_apply_refreshes_every_batch(self):
        from scripts import financial_reread_file as command
        first = self.create(); self.advance(first)
        report = command.dry_run(self.f.SessionLocal, self.f.case.id, self.f.file.id)
        self.assertEqual([b['file_status'] for b in report['batches']], ['checked'])
        self.assertEqual(sum(report['items'].values()), 1)
        self.assertIn('general_reader', report['current_reader'])
        with self.f.SessionLocal() as db:
            self.assertEqual(db.get(Batch, first).files[0]['status'], 'checked')
            held_status = db.get(Batch, first).status
            db.get(Batch, first).status = 'paused'
            db.commit()
        with self.assertRaises(SystemExit):
            command.apply(self.f.SessionLocal, self.f.case.id, self.f.file.id)
        with self.f.SessionLocal() as db:
            self.assertEqual(db.get(Batch, first).files[0]['status'], 'checked')
            db.get(Batch, first).status = held_status
            db.commit()
        self.assertEqual(command.apply(self.f.SessionLocal, self.f.case.id, self.f.file.id), [str(first)[:8]])
        with self.f.SessionLocal() as db:
            entry = db.get(Batch, first).files[0]
            self.assertEqual((entry['status'], entry['reread_requests'][0]['actor']), ('processing', command.ACTOR))
        with self.assertRaises(SystemExit):  # already being read: refused, nothing written
            command.apply(self.f.SessionLocal, self.f.case.id, self.f.file.id)
        self.advance(first)
        with self.f.SessionLocal() as db:
            self.assertEqual(db.get(Batch, first).files[0]['status'], 'checked')
        self.assertEqual(self.status(first)['total'], 1)

    def test_legacy_saved_review_upgrades_and_imports_without_losing_edits(self):
        from unittest.mock import patch
        from services.financial.statement_progress import save_progress
        batch = self.create(); self.advance(batch)
        with patch('services.financial.statement_import.VERSION', 'statement-review-v28'):
            old = self.f.preview()
            raw = service.initial_request(old)
            raw['holder'] = 'Saved investigator correction'
            raw['account_number'] = '00123456789'
            next(row for row in raw['rows'] if not row['excluded'])['description'] = 'Saved description'
            with self.f.SessionLocal() as db:
                save_progress(db, case_id=self.f.case.id, evidence_file_id=self.f.file.id,
                    request=StatementReviewDraft.model_validate(raw), expected_review_revision='initial', actor=self.f.actor)
                item = db.scalar(select(Item).where(Item.batch_id == batch))
                item.review_request = raw
                item.summary = {**item.summary, **service.assess(old, raw)[1], 'review_model': 'older'}
                db.commit()
        current = self.f.preview()
        self.assertNotEqual(current['revision'], old['revision'])
        self.assertEqual(current['saved_review']['request']['expected_revision'], current['revision'])
        self.assertEqual(current['saved_review']['request']['holder'], raw['holder'])
        # The legacy summary is held until the write side reassesses it.
        self.assertEqual(self.status(batch)['readiness_pending'], 1)
        with self.f.SessionLocal() as db:
            service.refresh_batch_readiness(db, case_id=self.f.case.id, batch_id=batch)
        status = self.status(batch)
        self.assertTrue(status['items'][0]['can_import'])
        with self.f.SessionLocal() as db:
            service.queue_import(db, case_id=self.f.case.id, batch_id=batch, expected_revision=status['ready_revision'], actor=self.f.actor)
        self.advance(batch)
        self.assertEqual(self.status(batch)['counts']['imported'], 1)
        with self.f.SessionLocal() as db:
            from postgres.models.financial import FinancialSourceDocument
            imported = db.scalar(select(FinancialSourceDocument).where(FinancialSourceDocument.document_type == 'statement_review'))
            self.assertEqual(imported.metadata_['statement_import_request']['holder'], raw['holder'])
            self.assertTrue(any(row.description == 'Saved description' for row in db.scalars(select(FinancialTransaction))))

    def test_saved_holder_correction_clears_the_batch_warning_for_balance_only_statement(self):
        batch = self.create(); self.advance(batch)
        item = self.status(batch)['items'][0]
        raw = service.initial_request(self.f.preview())
        for row in raw['rows']:
            row['excluded'] = True
        raw['holder'] = ''
        with self.f.SessionLocal() as db:
            first = service.save_review(db, case_id=self.f.case.id, batch_id=batch, item_id=UUID(item['id']),
                request=StatementReviewDraft.model_validate(raw), expected_review_revision=service._digest({}))
            self.assertTrue(any(p.get('field') == 'holder' for p in self.status(batch)['items'][0]['problems']))
            raw['holder'] = 'Manually confirmed holder'
            service.save_review(db, case_id=self.f.case.id, batch_id=batch, item_id=UUID(item['id']),
                request=StatementReviewDraft.model_validate(raw), expected_review_revision=first['review_revision'])
        saved = self.status(batch)['items'][0]
        self.assertEqual(saved['holder'], raw['holder'])
        self.assertFalse(any(p.get('field') == 'holder' for p in saved['problems']))
        self.assertFalse(saved['can_import'])
        self.assertEqual(saved['transaction_count'], 0)

    def test_a_persons_save_answers_a_carried_question_even_when_it_keeps_the_reading(self):
        # 2026-10-25 fin-queue: choosing the reading's value (already in the carried request) left
        # "you entered X, the statement now reads Y" standing forever (BNB2 10 MONETA OCT 25 DOLARES).
        from unittest.mock import patch
        from services.financial.effective_statement_review import batch_review_revision
        from services.financial.statement_progress import review_progress
        def carried(batch):
            raw = StatementReviewDraft.model_validate(service.initial_request(self.f.preview())).model_dump(mode='json')
            with self.f.SessionLocal() as db:
                item = db.scalar(select(Item).where(Item.batch_id == batch))
                file = db.get(EvidenceFile, item.file_id)
                record = dict(request=raw, review_revision=service._digest(raw), saved_by=dict(user_id=None, name='System'),
                              carry_conflicts=dict(holder=dict(yours='Her earlier holder', reading=raw['holder'])))
                file.metadata_ = {**(file.metadata_ or {}), 'financial_review_progress': {item.statement_key or '': record}}
                item.review_request = raw
                db.commit()
                service.refresh_file_readiness(db, case_id=self.f.case.id, file_id=item.file_id, statement_key=item.statement_key)
                return item.id, raw, batch_review_revision(raw, record)
        asked = lambda batch: [p for p in self.status(batch)['items'][0]['problems'] if p.get('kind') == 'carry_conflict']
        batch = self.create(); self.advance(batch)
        item_id, raw, revision = carried(batch)
        self.assertTrue(asked(batch))
        with patch.object(service, 'PERSON_SAVE_ANSWERS_CARRY', False), self.f.SessionLocal() as db:
            service.save_review(db, case_id=self.f.case.id, batch_id=batch, item_id=item_id,
                request=StatementReviewDraft.model_validate(raw), expected_review_revision=revision, actor=self.f.actor)
        self.assertTrue(asked(batch))
        with self.f.SessionLocal() as db:
            result = service.save_review(db, case_id=self.f.case.id, batch_id=batch, item_id=item_id,
                request=StatementReviewDraft.model_validate(raw), expected_review_revision=revision, actor=self.f.actor)
            file = db.get(EvidenceFile, db.get(Item, item_id).file_id)
            saved = review_progress(file, db.get(Item, item_id).statement_key)
            self.assertNotIn('carry_conflicts', saved)
            self.assertEqual(saved['saved_by']['name'], self.f.actor.name)
            # The carried question stays in the history.
            self.assertTrue(any(h.get('carry_conflicts') for h in file.metadata_['financial_review_history']))
        self.assertFalse(asked(batch))
        self.assertEqual(result['status'], self.status(batch)['items'][0]['status'])

    def test_bulk_currency_uses_refreshed_reading_for_unreviewed_legacy_batch(self):
        from types import SimpleNamespace
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            item = db.scalar(select(Item).where(Item.batch_id == batch))
            item.summary = {**item.summary, 'revision': 'f'*64, 'review_model': 'older'}
            db.commit()
            # Held for the write side, which stores the refreshed reading.
            self.assertTrue(service.batch_status(db, case_id=self.f.case.id, batch_id=batch)['items'][0]['readiness_pending'])
            service.refresh_batch_readiness(db, case_id=self.f.case.id, batch_id=batch)
            current = service.batch_status(db, case_id=self.f.case.id, batch_id=batch)['items'][0]
            self.assertNotEqual(current['revision'], 'f'*64)
            service.set_selected_currency(db, case_id=self.f.case.id, batch_id=batch,
                selections=[SimpleNamespace(id=item.id, revision=current['currency_revision'])], currency='USD', actor=self.f.actor)
            self.assertEqual(db.get(Item, item.id).review_request['currency'], 'USD')

    def test_bulk_currency_keeps_corrections_reopens_and_imports_in_selected_currency(self):
        from types import SimpleNamespace
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            item = db.scalar(select(Item).where(Item.batch_id == batch))
            proposal = self.f.preview()
            raw = service.initial_request(proposal)
            raw['account_number'] = '00123456789'
            raw['holder'] = 'Manually checked holder'
            next(r for r in raw['rows'] if not r['excluded'])['description'] = 'Saved wording'
            item.review_request = raw
            db.commit()
            selection = SimpleNamespace(id=item.id, revision=service.currency_revision(item))
            result = service.set_selected_currency(db, case_id=self.f.case.id, batch_id=batch,
                selections=[selection], currency='MXN', actor=self.f.actor)
            self.assertEqual(result['updated'], 1)
            db.refresh(item)
            self.assertEqual(item.review_request['currency'], 'MXN')
            self.assertEqual(item.review_request['holder'], raw['holder'])
            self.assertEqual(item.review_request['account_number'], '00123456789')
            self.assertEqual(next(r for r in item.review_request['rows'] if not r['excluded'])['description'], 'Saved wording')
            self.assertEqual([r['amount_minor'] for r in item.review_request['rows']], [r['amount_minor'] for r in raw['rows']])
            with self.assertRaisesRegex(PdfMappingError, 'changed'):
                service.set_selected_currency(db, case_id=self.f.case.id, batch_id=batch,
                    selections=[selection], currency='USD', actor=self.f.actor)
        self.assertEqual(self.f.preview()['currency'], 'MXN')
        status = self.status(batch)
        with self.f.SessionLocal() as db:
            service.queue_import(db, case_id=self.f.case.id, batch_id=batch,
                expected_revision=status['ready_revision'], actor=self.f.actor)
        self.advance(batch)
        self.assertEqual(self.status(batch)['counts']['imported'], 1)
        with self.f.SessionLocal() as db:
            self.assertEqual({r.currency for r in db.scalars(select(FinancialTransaction))}, {'MXN'})

    def test_bulk_currency_preserves_manual_amounts_across_scales(self):
        from types import SimpleNamespace
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            item = db.scalar(select(Item).where(Item.batch_id == batch))
            raw = service.initial_request(self.f.preview())
            row = next(r for r in raw['rows'] if not r['excluded'])
            row['amount_minor'] = '12300'
            row['reason'] = 'Reviewed amount'
            raw['rows'].append(dict(id='manual:opening-balance', excluded=True, manual_page=1,
                date='', description='opening balance', counterparty='', amount_minor='0', direction=None,
                balance_minor='25000', reason=''))
            item.review_request = raw
            db.commit()
            for code, amount, balance in [('GBP','12300','25000'), ('JPY','123','250'), ('KWD','123000','250000')]:
                service.set_selected_currency(db, case_id=self.f.case.id, batch_id=batch,
                    selections=[SimpleNamespace(id=item.id, revision=service.currency_revision(item))], currency=code, actor=self.f.actor)
                db.refresh(item)
                self.assertEqual(next(r for r in item.review_request['rows'] if r['id']==row['id'])['amount_minor'], amount)
                self.assertEqual(item.review_request['rows'][-1]['balance_minor'], balance)
            status = self.status(batch)
            self.assertFalse(status['items'][0]['can_import'])
            with self.assertRaisesRegex(PdfMappingError, 'no new statement records'):
                service.queue_import(db, case_id=self.f.case.id, batch_id=batch, expected_revision=status['ready_revision'], actor=self.f.actor)
            self.assertEqual(list(db.scalars(select(FinancialTransaction))), [])

    def test_bulk_currency_cannot_touch_imported_or_cross_case_items(self):
        from types import SimpleNamespace
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            item = db.scalar(select(Item).where(Item.batch_id == batch))
            selection = SimpleNamespace(id=item.id, revision=service.currency_revision(item))
            with self.assertRaises(PdfMappingError):
                service.set_selected_currency(db, case_id=uuid4(), batch_id=batch, selections=[selection], currency='USD', actor=self.f.actor)
            item.status = 'pending_import'; db.commit()
            with self.assertRaisesRegex(PdfMappingError, 'changed'):
                service.set_selected_currency(db, case_id=self.f.case.id, batch_id=batch, selections=[selection], currency='USD', actor=self.f.actor)
            self.assertEqual(db.get(Item, item.id).summary['currency'], 'EUR')

    def test_bulk_currency_rolls_back_prior_items_if_a_later_period_is_unavailable(self):
        from types import SimpleNamespace
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            first = db.scalar(select(Item).where(Item.batch_id == batch))
            last = Item(id=UUID(int=2**128-1), batch_id=batch, file_id=first.file_id,
                statement_key='unavailable-period', status='attention', summary=deepcopy(first.summary))
            db.add(last); db.commit()
            selections = [SimpleNamespace(id=item.id, revision=service.currency_revision(item)) for item in (first, last)]
            with self.assertRaises(PdfMappingError):
                service.set_selected_currency(db, case_id=self.f.case.id, batch_id=batch,
                    selections=selections, currency='USD', actor=self.f.actor)
            db.refresh(first)
            self.assertEqual(first.summary['currency'], 'EUR')
            self.assertIsNone(first.review_request)
        self.assertEqual(self.f.preview()['currency'], 'EUR')

    def test_pause_retains_import_receipt_and_resume_runs_it_once(self):
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            service.queue_import(db, case_id=self.f.case.id, batch_id=batch,
                expected_revision=self.status(batch)['ready_revision'], actor=self.f.actor)
            service.control_batch(db, case_id=self.f.case.id, batch_id=batch, action='pause')
        self.advance(batch)
        paused = self.status(batch)
        self.assertEqual(paused['status'], 'paused')
        self.assertEqual(paused['counts']['pending_import'], 1)
        self.assertEqual(paused['counts']['imported'], 0)
        with self.f.SessionLocal() as db:
            with self.assertRaisesRegex(PdfMappingError, 'paused'):
                service.refresh_statement_list(db, case_id=self.f.case.id, batch_id=batch)
            service.control_batch(db, case_id=self.f.case.id, batch_id=batch, action='resume')
        self.advance(batch); self.advance(batch)
        self.assertEqual(self.status(batch)['counts']['imported'], 1)
        self.assertEqual(self.status(batch)['operations'][0]['transaction_count'], 12)

    def test_pause_during_reading_finishes_current_statement_then_stops(self):
        from unittest.mock import patch
        batch = self.create()
        actual = service._review_file
        calls = []
        def reviewed(*args):
            calls.append(args[3]['file_id'])  # (factory, batch_id, case_id, file, stop)
            with self.f.SessionLocal() as db:
                state = service.control_batch(db, case_id=self.f.case.id, batch_id=batch, action='pause')
                self.assertEqual(state['status'], 'pausing')
                with self.assertRaisesRegex(PdfMappingError, 'still finishing'):
                    service.control_batch(db, case_id=self.f.case.id, batch_id=batch, action='resume')
            return actual(*args)
        with patch.object(service, '_review_file', side_effect=reviewed):
            self.advance(batch)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.status(batch)['status'], 'paused')
        self.assertEqual(self.status(batch)['files'][0]['status'], 'checked')
        self.assertEqual(len(self.status(batch)['items']), 1)

    def test_expired_pause_after_process_restart_does_not_run_pending_work(self):
        from datetime import datetime, timedelta, timezone
        batch = self.create()
        with self.f.SessionLocal() as db:
            record = db.get(Batch, batch)
            record.status = 'pausing'; record.worker_token = str(uuid4())
            record.lease_until = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()
        self.advance(batch)
        self.assertEqual(self.status(batch)['status'], 'paused')
        self.assertEqual(self.status(batch)['total'], 0)

    def test_a_killed_worker_leaves_work_that_resumes_when_its_lease_runs_out(self):
        from datetime import datetime, timedelta, timezone
        # A worker killed mid-turn (uvicorn's health check) runs no release:
        # its token and lease stay, the file it was preparing reads
        # "processing", and an accepted import is still queued.
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            service.queue_import(db, case_id=self.f.case.id, batch_id=batch,
                expected_revision=self.status(batch)['ready_revision'], actor=self.f.actor)
            record = db.get(Batch, batch)
            record.files = [{**record.files[0], 'status': 'processing'}]
            record.status = 'preparing'; record.worker_token = str(uuid4())
            record.lease_until = datetime.now(timezone.utc) + timedelta(minutes=4)
            db.commit()
        # While the dead worker's lease runs, no other worker takes the batch.
        self.advance(batch)
        shown = self.status(batch)
        self.assertEqual((shown['files'][0]['status'], shown['counts'].get('imported', 0)), ('processing', 0))
        # Once it has run out (5 minutes after the last renewal), the next turn
        # resumes both: the import is saved once and the file is prepared.
        with self.f.SessionLocal() as db:
            db.get(Batch, batch).lease_until = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()
        self.advance(batch)
        shown = self.status(batch)
        self.assertEqual(shown['files'][0]['status'], 'checked')
        self.assertEqual(shown['counts']['imported'], 1)
        self.assertEqual(shown['status'], 'review')
        with self.f.SessionLocal() as db:
            record = db.get(Batch, batch)
            self.assertIsNone(record.worker_token)
            self.assertEqual(len(list(db.scalars(select(FinancialTransaction)))), 12)

    def test_shutdown_waits_for_atomic_statement_thread_before_acknowledgement(self):
        from threading import Event
        entered, release, finished = Event(), Event(), Event()
        def writing():
            entered.set(); release.wait(5); finished.set()
        async def scenario():
            task = asyncio.create_task(service._finish_atomic(writing))
            while not entered.is_set(): await asyncio.sleep(.001)
            task.cancel(); await asyncio.sleep(.01)
            self.assertFalse(task.done())
            release.set()
            with self.assertRaises(asyncio.CancelledError): await task
            self.assertTrue(finished.is_set())
        asyncio.run(scenario())

    def test_process_shutdown_ends_the_turn_and_releases_the_lease_for_the_next_start(self):
        from services import process_shutdown
        batch = self.create()
        process_shutdown._reset_for_tests()
        process_shutdown.requested.set()
        try:
            self.advance(batch)
        finally:
            process_shutdown._reset_for_tests()
        with self.f.SessionLocal() as db:
            record = db.get(Batch, batch)
            self.assertEqual(record.status, 'preparing')
            self.assertIsNone(record.worker_token)
            self.assertIsNone(record.lease_until)
        self.assertEqual(self.status(batch)['files'][0]['status'], 'waiting')
        # The next process resumes immediately, without waiting out a lease.
        self.advance(batch)
        self.assertEqual(self.status(batch)['files'][0]['status'], 'checked')

    def setUp(self):
        self.f = _test_financial_statement_import.StatementImportTests('test_existing_import_and_same_request_keep_the_saved_account_for_navigation')
        self.f.setUp()
        self.f.file.status="processed"
        Base.metadata.create_all(self.f.db.connection(), tables=[Batch.__table__, Item.__table__, IngestionLog.__table__])
        self.f.db.commit()

    def tearDown(self):
        self.f.tearDown()

    def create(self, folder_ids=None, request_id=None):
        f=self.f
        with f.SessionLocal() as db:
            return service.create_batch(db,case_id=f.case.id,request_id=request_id or uuid4(),
                file_ids=[] if folder_ids else [f.file.id],folder_ids=folder_ids or [],actor=f.actor)

    def status(self,batch,**kwargs):
        with self.f.SessionLocal() as db:
            return service.batch_status(db,case_id=self.f.case.id,batch_id=batch,**kwargs)

    def advance(self,batch):
        process=AsyncMock(side_effect=AssertionError('Existing geometry must be reused'))
        asyncio.run(service.advance_batch(self.f.SessionLocal,batch,Path,process))
        process.assert_not_awaited()

    def test_folder_preparation_bulk_confirmation_and_repeat_do_not_duplicate(self):
        f=self.f
        folder=EvidenceFolder(id=uuid4(),case_id=f.case.id,name='Financial batch fixture')
        f.db.add(folder);f.db.flush();f.file.folder_id=folder.id;f.db.commit()
        batch=self.create([folder.id])
        self.advance(batch)
        before=self.status(batch)
        self.assertEqual(before['status'],'review')
        self.assertEqual(before['counts']['ready'],1,before)
        self.assertEqual(before['ready_transactions'],12)
        with f.SessionLocal() as db:
            service.queue_import(db,case_id=f.case.id,batch_id=batch,expected_revision=before['ready_revision'],actor=f.actor)
        self.advance(batch)
        after=self.status(batch)
        self.assertEqual(after['counts']['imported'],1,after)
        self.assertEqual(after['items'][0]['transaction_count'],12)
        self.advance(batch)
        # A second folder batch recognises the existing import too.
        second=self.create([folder.id]);self.advance(second)
        self.assertEqual(self.status(second)['counts']['imported'],1)
        with f.SessionLocal() as db:
            self.assertEqual(len(list(db.scalars(select(FinancialTransaction)))),12)

    def test_bulk_import_saves_balance_only_statement_and_file_status_without_payments(self):
        from services.financial.statement_file_status import statement_file_status
        from postgres.models.workspace_entry import WorkspaceEntry, WorkspaceEntryLink
        Base.metadata.create_all(self.f.db.connection(), tables=[WorkspaceEntry.__table__, WorkspaceEntryLink.__table__])
        self.f.db.commit()
        from tests.financial_reconciled_fixture import install_reconciled_source
        from services.financial.statement_admission import assess_admission
        install_reconciled_source(self.f, quiet=True)
        batch = self.create()
        self.advance(batch)
        before = self.status(batch)
        self.assertEqual(before['ready_transactions'], 0)
        self.assertFalse(before['items'][0]['can_import'])
        proposal = self.f.preview(); raw = service.initial_request(proposal)
        assessment = assess_admission(proposal, StatementImportRequest.model_validate(raw))
        raw.update(no_activity_confirmed=True, no_activity_revision=assessment['revision'])
        with self.f.SessionLocal() as db:
            service.save_review(db, case_id=self.f.case.id, batch_id=batch, item_id=UUID(before['items'][0]['id']),
                request=StatementReviewDraft.model_validate(raw), expected_review_revision=service._digest({}))
        before = self.status(batch)
        self.assertTrue(before['items'][0]['can_import'])
        with self.f.SessionLocal() as db:
            queued = service.queue_import(db, case_id=self.f.case.id, batch_id=batch,
                expected_revision=before['ready_revision'], actor=self.f.actor)
        self.assertEqual(queued['queued'], 1)
        self.advance(batch)
        self.assertEqual(self.status(batch)['counts']['imported'], 1)
        with self.f.SessionLocal() as db:
            status = statement_file_status(db, case_id=self.f.case.id)
            self.assertEqual(status['files'][0]['current_transactions'], 0)
            self.assertEqual(len(status['files'][0]['periods']), 1)
            self.assertEqual(list(db.scalars(select(FinancialTransaction))), [])
        repeated = self.create()
        self.advance(repeated)
        self.assertEqual(self.status(repeated)['counts']['imported'], 1)

    def test_readiness_separates_flagged_rows_and_balance_differences(self):
        proposal=self.f.preview()
        status,clean=service.assess(proposal)
        self.assertEqual(status,'ready',clean)
        changed=deepcopy(proposal)
        payment=next(r for r in changed['rows'] if not r['excluded'])
        payment['issues']=['Check the date against the PDF.']
        status,summary=service.assess(changed)
        self.assertEqual(status,'attention')
        self.assertIn(payment['id'],[p['row_id'] for p in summary['problems']])
        self.assertFalse(any(p['row_id'] is None for p in summary['problems']))
        self.assertEqual(summary['problems'][0]['page'], payment['page_number'])
        raw=service.initial_request(changed)
        next(r for r in raw['rows'] if r['id']==payment['id'])['reason']='Checked against the PDF.'
        self.assertEqual(service.assess(changed,raw)[0],'ready')
        edited=service.initial_request(proposal)
        next(r for r in edited['rows'] if r['id']==payment['id'])['description']='Corrected description'
        status,summary=service.assess(proposal,edited)
        self.assertEqual(status,'ready')
        self.assertTrue(summary['can_import'])
        self.assertEqual(summary['problems'], [])
        # An arithmetical mismatch never joins ready statements.
        changed=deepcopy(proposal)
        changed['rows'].append(dict(id='end',kind='balance',excluded=True,issues=[],page_number=1,fields=dict(description='Closing balance',balance='1')))
        self.assertEqual(service.assess(changed)[0],'attention')

    def test_corrections_from_an_earlier_reading_hold_the_new_reading_with_a_plain_reason(self):
        """Live: 16 statements said 'A manually added transaction needs a page' for stale excluded rows."""
        from services.financial.batch_review_summary import reason
        proposal = self.f.preview()
        earlier = service.initial_request(proposal)
        earlier.update(expected_revision='an-earlier-reading', holder='Holder from the review')
        for row in earlier['rows']:
            row['id'] = 'old-' + row['id']
            row['excluded'] = True
        status, summary = service.assess(proposal, earlier)
        self.assertEqual(status, 'attention')
        self.assertFalse(summary['can_import'])
        first = summary['problems'][0]
        self.assertEqual(first['kind'], 'earlier_reading_review')
        self.assertEqual(reason(first), 'saved_review')
        self.assertNotIn('manually added', ' '.join(p['message'] for p in summary['problems']))
        # The statement details entered on the earlier reading are kept; rows come from the new reading.
        self.assertEqual(summary['holder'], 'Holder from the review')
        self.assertEqual(summary['transaction_count'], service.assess(proposal)[1]['transaction_count'])
        # A request on the current reading is unaffected.
        self.assertEqual(service.assess(proposal, service.initial_request(proposal))[0], 'ready')

    def test_a_stale_saved_review_of_an_imported_statement_does_not_stop_its_file(self):
        """Andrews 820433320 Pt 1 2021-10: imported, its saved review made on the reading before a reader change.
        The whole file then failed to prepare again in 4 batches. Not imported: still refused."""
        from unittest.mock import patch
        real = service.read_statement_import

        def reading(imported):
            def read(*args, **kwargs):
                proposal = real(*args, **kwargs)
                request = dict(service.initial_request(proposal), expected_revision='an-earlier-reading')
                extra = dict(saved_review=dict(request=request, saved_by=dict(name='System')))
                extra['current_import'] = dict(source_document_id=str(uuid4()), account_id=str(uuid4()),
                                               transaction_count=0, details={}, issues=[]) if imported else None
                return {**proposal, **extra}
            return read

        def prepare(imported, switch=True):
            batch = self.create(); self.advance(batch)
            with self.f.SessionLocal() as db, patch.object(service, 'read_statement_import', side_effect=reading(imported)), \
                    patch.object(service, 'IMPORTED_STALE_REVIEW_FOLLOWS_READING', switch):
                owner = db.get(Batch, batch)
                service.prepare_reviews(db, owner, owner.files[0])
        for imported, switch in ((False, True), (True, False)):
            with self.assertRaisesRegex(PdfMappingError, 'saved corrections from an earlier reading'):
                prepare(imported, switch)
        prepare(imported=True)

    def test_a_copied_item_with_a_fresh_id_is_prepared_again_in_place(self):
        """20 Dec, the two Fraud scenario 2 copies: their items had fresh ids, so preparing a file again looked for
        uuid5(batch, "<file>:<key>"), missed, and added a second item for the statement (uq_financial_batch_period)."""
        batch = self.create(); self.advance(batch)
        with self.f.SessionLocal() as db:
            item = db.scalars(select(Item).where(Item.batch_id == batch)).one()
            fresh = uuid4()
            db.execute(update(Item).where(Item.id == item.id).values(id=fresh, status='attention'))
            db.commit()
        with self.f.SessionLocal() as db:
            owner = db.get(Batch, batch)
            service.prepare_reviews(db, owner, owner.files[0])
        with self.f.SessionLocal() as db:
            items = db.scalars(select(Item).where(Item.batch_id == batch)).all()
            self.assertEqual([i.id for i in items], [fresh])
            self.assertEqual(items[0].status, 'ready')

    def test_a_page_kept_unread_after_an_ocr_timeout_holds_the_statement(self):
        from postgres.models.evidence import EvidenceDocumentText
        self.assertEqual(service.assess(self.f.preview())[0], 'ready')
        with self.f.SessionLocal() as db:
            text = db.get(EvidenceDocumentText, self.f.file.id)
            end = text.source_locations[-1]['end_char']
            text.source_locations = [*deepcopy(text.source_locations), dict(kind='page', page_number=2,
                start_char=end, end_char=end, text_origin='unread', ocr_status='timeout')]
            db.commit()
        proposal = self.f.preview()
        status, summary = service.assess(proposal)
        self.assertEqual(status, 'attention')
        self.assertFalse(summary['can_import'])
        self.assertTrue(any(p['message'].startswith('Page 2 of this PDF could not be read in time')
                            for p in summary['problems']), summary['problems'])

    def test_bulk_worker_imports_undated_interest_with_its_period_and_no_printed_date(self):
        self.f.card_balance_request()
        import hashlib
        from postgres.models.evidence import EvidenceDocumentText
        text = self.f.db.get(EvidenceDocumentText, self.f.file.id)
        text.content = text.content.replace('Currency: EUR', 'Currency: USD')
        text.content_sha256 = hashlib.sha256(text.content.encode()).hexdigest()
        self.f.db.commit()
        batch = self.create()
        self.advance(batch)
        before = self.status(batch)
        self.assertEqual(before['counts']['ready'], 1, before)
        with self.f.SessionLocal() as db:
            service.queue_import(db, case_id=self.f.case.id, batch_id=batch,
                                 expected_revision=before['ready_revision'], actor=self.f.actor)
        self.advance(batch)
        self.assertEqual(self.status(batch)['counts']['imported'], 1)
        with self.f.SessionLocal() as db:
            rows = list(db.scalars(select(FinancialTransaction)))
            self.assertEqual(len(rows), 3)
            charge = next(r for r in rows if r.description == 'Interest Charge on Purchases')
            self.assertIsNone(charge.transaction_date)
            self.assertEqual(charge.provenance['date_basis'], 'statement_end_ordering_only')

    def test_confirmation_only_queues_the_ready_snapshot_and_cases_are_isolated(self):
        f=self.f;batch=self.create();self.advance(batch)
        before=self.status(batch)
        with f.SessionLocal() as db:
            original=db.scalar(select(Item).where(Item.batch_id==batch))
            flagged=Item(id=uuid4(),batch_id=batch,file_id=f.file.id,statement_key='other-period',status='attention',summary={**original.summary,'period_start':'2024-01-01','period_end':'2024-12-31','can_import':False,'problems':[{'message':'Check an amount.','row_id':'1:0:1'}]})
            db.add(flagged);db.commit()
            # An unrelated attention item does not alter the approved ready list.
            service.queue_import(db,case_id=f.case.id,batch_id=batch,expected_revision=before['ready_revision'],actor=f.actor)
            self.assertEqual(flagged.status,'attention')
        with f.SessionLocal() as db:
            receipt = service.queue_import(db,case_id=f.case.id,batch_id=batch,expected_revision=before['ready_revision'],actor=f.actor)
            self.assertEqual(receipt['operation']['pending'], 1)
            with self.assertRaisesRegex(PdfMappingError,'ready statements changed'):
                service.queue_import(db,case_id=f.case.id,batch_id=batch,expected_revision=before['ready_revision'],actor=f.actor,request_id=uuid4())
            with self.assertRaisesRegex(PdfMappingError,'not found'):
                service.batch_status(db,case_id=uuid4(),batch_id=batch)
        self.advance(batch)
        self.assertEqual(self.status(batch)['counts']['attention'],1)
        self.assertEqual(self.status(batch)['counts']['imported'],1)
        self.assertEqual(self.status(batch,only_problems=True)['total'],1)

    def test_saved_corrections_are_used_by_background_import(self):
        f=self.f;batch=self.create();self.advance(batch)
        item=self.status(batch)['items'][0]
        raw=service.initial_request(f.preview())
        payment=next(r for r in raw['rows'] if not r['excluded'])
        payment['description']='Corrected fixture payment'
        payment['reason']='Compared with the synthetic statement.'
        with f.SessionLocal() as db:
            result=service.save_review(db,case_id=f.case.id,batch_id=batch,item_id=UUID(item['id']),request=StatementImportRequest.model_validate(raw),expected_review_revision=service._digest({}))
            self.assertEqual(result['status'],'ready')
            with self.assertRaisesRegex(PdfMappingError,'Another user saved'):
                service.save_review(db,case_id=f.case.id,batch_id=batch,item_id=UUID(item['id']),request=StatementImportRequest.model_validate(raw),expected_review_revision=service._digest({}))
        ready=self.status(batch)
        with f.SessionLocal() as db:
            service.queue_import(db,case_id=f.case.id,batch_id=batch,expected_revision=ready['ready_revision'],actor=f.actor)
        self.advance(batch)
        self.assertEqual(self.status(batch)['counts']['imported'],1)
        with f.SessionLocal() as db:
            rows=list(db.scalars(select(FinancialTransaction)))
            self.assertIn('Corrected fixture payment',[r.description for r in rows])

    def test_individual_saved_progress_is_retained_when_added_to_a_batch(self):
        from services.financial.statement_progress import save_progress
        f=self.f
        raw=service.initial_request(f.preview())
        payment=next(row for row in raw['rows'] if not row['excluded'])
        payment.update(date='', reason='Date correction is not finished')
        with f.SessionLocal() as db:
            save_progress(db,case_id=f.case.id,evidence_file_id=f.file.id,
                request=StatementReviewDraft.model_validate(raw),expected_review_revision='initial',actor=f.actor)
        batch=self.create(); self.advance(batch)
        self.assertEqual(self.status(batch)['counts']['attention'],1)
        with f.SessionLocal() as db:
            item=db.scalar(select(Item).where(Item.batch_id==batch))
            self.assertEqual(next(row for row in item.review_request['rows'] if row['id']==payment['id'])['date'],'')

    def test_incomplete_progress_is_saved_but_cannot_enter_transactions(self):
        f=self.f; batch=self.create(); self.advance(batch)
        item=self.status(batch)['items'][0]
        raw=service.initial_request(f.preview())
        payment=next(r for r in raw['rows'] if not r['excluded'])
        payment['amount_minor']=''
        raw['holder']=''
        with f.SessionLocal() as db:
            result=service.save_review(db, case_id=f.case.id, batch_id=batch, item_id=UUID(item['id']),
                request=StatementReviewDraft.model_validate(raw), expected_review_revision=service._digest({}))
            self.assertEqual(result['status'], 'attention')
            saved=db.get(Item, UUID(item['id']))
            self.assertEqual(saved.review_request['holder'], '')
            # Every batch save is also a shared save (a48958e0), so the token
            # binds the batch request to the shared review revision.
            shared=review_progress(db.get(EvidenceFile, saved.file_id), saved.statement_key)
            self.assertEqual(result['review_revision'], batch_review_revision(saved.review_request, shared))
            self.assertFalse(saved.summary['can_import'])
            with self.assertRaisesRegex(PdfMappingError, 'no new statement records'):
                service.queue_import(db, case_id=f.case.id, batch_id=batch,
                    expected_revision=service.ready_revision([saved]), actor=f.actor)
            self.assertEqual(list(db.scalars(select(FinancialTransaction))), [])
            self.assertEqual(next(r for r in saved.review_request['rows'] if r['id']==payment['id'])['amount_minor'], '')

    def test_next_problem_crosses_list_pages_and_never_crosses_cases(self):
        f=self.f; batch=self.create(); self.advance(batch)
        original=self.status(batch)['items'][0]
        target=None
        with f.SessionLocal() as db:
            for n in range(130):
                identity=uuid4()
                if n == 128: target=identity
                db.add(Item(id=identity, batch_id=batch, file_id=f.file.id, statement_key=f'synthetic-{n}',
                    status='attention' if n == 128 else 'ready',
                    summary={**original, 'filename':f'Z synthetic {n:03d}', 'account':f'TEST{n+1000}', 'problems':[dict(row_id='3:0:4', message='Check date')] if n == 128 else []}))
            db.commit()
            result=service.next_problem(db, case_id=f.case.id, batch_id=batch, item_id=UUID(original['id']))
            self.assertEqual(result['item_id'], str(target))
            self.assertEqual(result['row_id'], '3:0:4')
            self.assertEqual(service.next_problem(db, case_id=f.case.id, batch_id=batch, item_id=target)['item_id'], None)
            with self.assertRaises(PdfMappingError):
                service.next_problem(db, case_id=uuid4(), batch_id=batch, item_id=target)

    def test_start_is_idempotent_and_worker_recovers_after_recorded_import(self):
        f=self.f;request=uuid4();batch=self.create(request_id=request)
        self.assertEqual(self.create(request_id=request),batch)
        self.advance(batch)
        ready=self.status(batch)
        with f.SessionLocal() as db:
            service.queue_import(db,case_id=f.case.id,batch_id=batch,expected_revision=ready['ready_revision'],actor=f.actor)
        self.advance(batch)
        # Simulate a process exit after the writer commits, before the batch receipt.
        with f.SessionLocal() as db:
            item=db.scalar(select(Item).where(Item.batch_id==batch));item.status='pending_import'
            db.get(Batch,batch).status='preparing';db.commit()
        self.advance(batch)
        self.assertEqual(self.status(batch)['counts']['imported'],1)
        with f.SessionLocal() as db:
            self.assertEqual(len(list(db.scalars(select(FinancialTransaction)))),12)

    def test_sliced_worker_review_commits_between_statements_with_the_same_items(self):
        # The worker's file review gives the case back between statements (an
        # import of the same case must not wait minutes behind a large PDF). The
        # items it writes are those of the single-transaction review.
        from unittest.mock import patch
        from sqlalchemy import event
        f=self.f;batch=self.create();base=f.preview()
        choices=[dict(id='a'*64),dict(id='b'*64),dict(id='c'*64)]
        def reading(*args,**kwargs):
            result=deepcopy(base);result['statement_choices']=choices
            result['statement_id']=kwargs.get('statement_id')
            if result['statement_id']=='b'*64:
                next(row for row in result['rows'] if not row['excluded'])['issues']=['Check the date.']
            return result
        def items():
            with f.SessionLocal() as db:
                return {str(i.id):(i.statement_key,i.status,deepcopy(i.summary),deepcopy(i.review_request))
                        for i in db.scalars(select(Item).where(Item.batch_id==batch))}
        outcomes={}
        for lock_slice in (None,0):
            commits=[]
            with f.SessionLocal() as db, patch.object(service,'read_statement_import',side_effect=reading):
                event.listen(db,'after_commit',lambda session:commits.append(1))
                owner=db.get(Batch,batch)
                service.prepare_reviews(db,owner,owner.files[0],lock_slice=lock_slice)
            outcomes[lock_slice]=(len(commits),items())
        self.assertEqual(outcomes[None][0],1)
        self.assertGreaterEqual(outcomes[0][0],len(choices)+1)
        self.assertEqual(outcomes[0][1],outcomes[None][1])
        self.assertEqual(sorted(v[1] for v in outcomes[0][1].values()),['attention','ready','ready'])

    def _three_period_reading(self, on_read=None):
        base=self.f.preview();choices=[dict(id='a'*64),dict(id='b'*64),dict(id='c'*64)]
        def reading(*args,**kwargs):
            result=deepcopy(base);result['statement_choices']=choices
            result['statement_id']=kwargs.get('statement_id')
            if on_read and result['statement_id']:
                on_read(result['statement_id'])
            return result
        return reading

    def test_a_fund_statement_set_aside_on_its_first_reading_gets_its_trades_and_holdings(self):
        # 17 Dec: the security rows were read only when a person put a fund statement back or a later pass set it
        # aside, so one recognised at once never reached Trades & holdings.
        from unittest.mock import patch
        from services.financial import brokerage_ledger
        base = self.f.preview()
        for fund in (True, False):
            def reading(*args, **kwargs):
                result = deepcopy(base)
                if fund:
                    result['rows'] = [dict(row, excluded=True) for row in result['rows']]
                    result['not_payment_statement'] = dict(kind='fund_holdings', status='set_aside')
                return result
            batch = self.create()
            with self.f.SessionLocal() as db, patch.object(service, 'read_statement_import', side_effect=reading), \
                    patch.object(brokerage_ledger, 'after_fund_statement_assessed') as sync:
                owner = db.get(Batch, batch)
                service.prepare_reviews(db, owner, owner.files[0])
                file_id = UUID(owner.files[0]['file_id'])
            self.assertEqual([call.args[1] for call in sync.call_args_list], [file_id] if fund else [])

    def _item_keys(self,batch):
        with self.f.SessionLocal() as db:
            return sorted(i.statement_key[:1] for i in db.scalars(select(Item).where(Item.batch_id==batch)))

    def test_a_review_told_to_stop_saves_the_periods_so_far_and_the_next_review_completes_it(self):
        # 1 Nov: a pause was only seen between files, and one 217-statement file kept two batches
        # 'pausing' for over an hour, deferring every release.
        from unittest.mock import patch
        f=self.f;batch=self.create()
        with patch.object(service,'read_statement_import',side_effect=self._three_period_reading()), \
                patch.object(service,'REVIEW_STOP_CHECK_SECONDS',0):
            with f.SessionLocal() as db:
                owner=db.get(Batch,batch)
                with self.assertRaises(service.ReviewStopped):
                    service.prepare_reviews(db,owner,owner.files[0],lock_slice=0,stop=lambda:True)
            self.assertEqual(self._item_keys(batch),['a'])
            with f.SessionLocal() as db:
                owner=db.get(Batch,batch)
                service.prepare_reviews(db,owner,owner.files[0],lock_slice=0)
        self.assertEqual(self._item_keys(batch),['a','b','c'])

    def test_a_stop_check_that_fails_never_fails_the_file(self):
        def broken():
            raise RuntimeError('QueuePool limit reached')
        self.assertFalse(service._stop_check(broken)())
        self.assertTrue(service._stop_check(lambda: True)())

    def test_a_batch_paused_mid_file_ends_its_turn_and_resumes_the_file_later(self):
        from unittest.mock import patch
        f=self.f;batch=self.create()
        def pause_after_first(statement_id):
            if statement_id=='a'*64:
                with f.SessionLocal() as db:
                    service.control_batch(db,case_id=f.case.id,batch_id=batch,action='pause')
        with patch.object(service,'read_statement_import',side_effect=self._three_period_reading(pause_after_first)), \
                patch.object(service,'REVIEW_STOP_CHECK_SECONDS',0):
            self.advance(batch)
            paused=self.status(batch)
            self.assertEqual(paused['status'],'paused')
            self.assertNotEqual(paused['files'][0]['status'],'checked')
            self.assertEqual(self._item_keys(batch),['a'])
        with patch.object(service,'read_statement_import',side_effect=self._three_period_reading()):
            with f.SessionLocal() as db:
                service.control_batch(db,case_id=f.case.id,batch_id=batch,action='resume')
            self.advance(batch)
        self.assertEqual(self.status(batch)['files'][0]['status'],'checked')
        self.assertEqual(self._item_keys(batch),['a','b','c'])

    def test_sliced_review_keeps_only_reading_cache_entries_across_a_release(self):
        case=str(self.f.case.id);source=(case,str(self.f.file.id),'sha')
        cache={('printed_header',str(self.f.file.id),'sha'):1,('geometry_pages',*source):2,source:3,
               ('catalog',source):4,('currencies',source):5,('checks',source,'USD'):6,
               ('previous-reviews',str(self.f.file.id)):7,('layout_memory',case):8,
               ('assignment-base',str(self.f.file.id),'USD',None):9,('bulk_listed_reading',str(self.f.file.id),'x'):10,uuid4():11}
        kept={key for key in cache if service._reading_entry(key,self.f.case.id)}
        self.assertEqual(sorted(cache[key] for key in kept),[1,2,3,4,5,6])

    def test_each_recognised_period_is_checked_separately_and_unknown_currency_stays_out(self):
        from unittest.mock import patch
        f=self.f;batch=self.create();base=f.preview()
        choices=[dict(id='a'*64),dict(id='b'*64)]
        calls=[]
        def reading(*args,**kwargs):
            calls.append(kwargs)
            result=deepcopy(base);result['statement_choices']=choices
            result['statement_id']=kwargs.get('statement_id')
            if result['statement_id']=='b'*64:
                next(row for row in result['rows'] if not row['excluded'])['issues']=['Check the date.']
            return result
        with f.SessionLocal() as db, patch.object(service,'read_statement_import',side_effect=reading):
            owner=db.get(Batch,batch)
            service.prepare_reviews(db,owner,owner.files[0])
        status=self.status(batch)
        self.assertEqual(status['counts']['ready'],1)
        self.assertEqual(status['counts']['attention'],1)
        self.assertEqual({i['statement_id'] for i in status['items']},{'a'*64,'b'*64})
        self.assertIs(calls[0]['_cache'],calls[1]['_cache'])
        unknown=deepcopy(base);unknown['currency']=''
        self.assertEqual(service.assess(unknown)[0],'attention')

    def test_newly_ready_statement_requires_a_new_confirmation(self):
        f=self.f;batch=self.create();self.advance(batch);before=self.status(batch)
        with f.SessionLocal() as db:
            original=db.scalar(select(Item).where(Item.batch_id==batch))
            db.add(Item(id=uuid4(),batch_id=batch,file_id=f.file.id,statement_key='late-period',status='ready',summary=deepcopy(original.summary)))
            db.commit()
            with self.assertRaisesRegex(PdfMappingError,'ready statements changed'):
                service.queue_import(db,case_id=f.case.id,batch_id=batch,expected_revision=before['ready_revision'],actor=f.actor)
            self.assertFalse(list(db.scalars(select(Item).where(Item.status=='pending_import'))))
