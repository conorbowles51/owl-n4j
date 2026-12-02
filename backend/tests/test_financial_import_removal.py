import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import TestCase
from unittest.mock import AsyncMock
from uuid import UUID, uuid4
from sqlalchemy import select
from postgres.models.evidence import EvidenceFile, EvidenceDocumentText, EvidenceTableGeometry
from postgres.models.financial import FinancialTransaction, FinancialSourceDocument
from postgres.models.financial_import_batches import FinancialImportBatch as Batch
from services.financial import import_batches
from services.financial.import_removal import preview_removal, remove_imports
from services.financial.evidence_intake import prepare_existing_financial_file
from services.financial.file_visibility import financial_file_visibility
from services.financial.statement_import import read_statement_import, confirm_statement_import
from services.financial.transaction_query import list_transactions
from services.financial.review_recovery import saved_ancestor_reviews
from services.financial.pdf_candidates import PdfMappingError


class FinancialImportRemovalTests(TestCase):
    def setUp(self):
        from tests.test_financial_import_batches import BatchImportTests
        self.fixture = BatchImportTests()
        self.fixture.setUp()
        self.f = self.fixture.f
        from postgres.base import Base
        from postgres.models.workspace_entry import WorkspaceEntry, WorkspaceEntryLink
        Base.metadata.create_all(self.f.db.connection(), tables=[WorkspaceEntry.__table__, WorkspaceEntryLink.__table__])
        self.batch = self.fixture.create()
        self.fixture.advance(self.batch)
        self.receipt = self.f.confirm()

    def tearDown(self):
        self.fixture.tearDown()

    def preview(self, **selection):
        return preview_removal(self.f.db, case_id=self.f.case.id, **(selection or dict(batch_ids=[self.batch])))

    def remove(self, preview=None, **selection):
        return remove_imports(self.f.db, case_id=self.f.case.id, actor=self.f.actor,
            expected_revision=(preview or self.preview(**selection))['revision'],
            **(selection or dict(batch_ids=[self.batch])))

    def test_bulk_removal_excludes_payments_and_archives_related_batches_but_retains_source_history(self):
        # Unchanged new requests reuse the existing preparation. Seed a legacy
        # duplicate batch explicitly to retain coverage of older case history.
        self.assertEqual(self.fixture.create(), self.batch)
        from postgres.models.financial_import_batches import FinancialImportBatchItem as Item
        first = self.f.db.get(Batch, self.batch)
        second = uuid4()
        self.f.db.add(Batch(id=second, case_id=first.case_id, created_by=first.created_by,
            status=first.status, files=deepcopy(first.files), actor=deepcopy(first.actor)))
        self.f.db.flush()
        for item in self.f.db.scalars(select(Item).where(Item.batch_id == first.id)):
            self.f.db.add(Item(id=uuid4(), batch_id=second, file_id=item.file_id,
                statement_key=item.statement_key, status=item.status,
                summary=deepcopy(item.summary), review_request=deepcopy(item.review_request)))
        self.f.db.commit()
        proposal = self.preview(batch_ids=[self.batch, second])
        self.assertEqual((proposal['file_count'], proposal['batch_count'], proposal['transaction_count']), (1, 2, 12))
        original_bytes = self.f.path.read_bytes()
        self.remove(proposal, batch_ids=[self.batch, second])
        self.assertEqual(list_transactions(self.f.db, self.f.case.id), [])
        self.assertEqual(self.f.path.read_bytes(), original_bytes)
        self.assertIsNotNone(self.f.db.get(EvidenceFile, self.f.file.id))
        source = self.f.db.get(FinancialSourceDocument, UUID(self.receipt['source_document_id']))
        self.assertEqual(source.status, 'rejected')
        self.assertEqual(source.metadata_['financial_import_removal']['actor']['user_id'], str(self.f.actor.user_id))
        self.assertEqual(len(list(self.f.db.scalars(select(FinancialTransaction)))), 12)
        from services.financial.statement_file_status import statement_file_status
        self.assertEqual(statement_file_status(self.f.db, case_id=self.f.case.id)['files'], [])
        for batch_id in (self.batch, second):
            with self.assertRaisesRegex(PdfMappingError, 'removed'):
                import_batches.batch_for(self.f.db, self.f.case.id, batch_id, lock=True)
        with self.assertRaisesRegex(PdfMappingError, 'removed'):
            self.f.preview()

    def test_stale_preview_cross_case_and_running_worker_cannot_remove_anything(self):
        preview = self.preview()
        batch = self.f.db.get(Batch, self.batch)
        batch.worker_token = 'active'
        batch.lease_until = datetime.now(timezone.utc) + timedelta(minutes=5)
        self.f.db.commit()
        current = self.preview()
        self.assertFalse(current['can_remove'])
        with self.assertRaises(PdfMappingError):
            self.remove(preview)
        self.f.db.rollback()
        with self.assertRaisesRegex(PdfMappingError, 'running'):
            self.remove(current)
        self.f.db.rollback()
        with self.assertRaises(PdfMappingError):
            preview_removal(self.f.db, case_id=uuid4(), batch_ids=[self.batch])
        self.assertEqual(len(list_transactions(self.f.db, self.f.case.id)), 12)

    def test_fresh_processing_has_new_reading_no_old_draft_and_reimport_counts_once(self):
        # Preserve a bad saved review to prove it cannot be silently recovered.
        file = self.f.db.get(EvidenceFile, self.f.file.id)
        bad = self.f.request()
        bad['holder'] = 'Old incorrect holder'
        file.metadata_ = {**(file.metadata_ or {}), 'financial_review_progress': {'': {'request': bad}}}
        self.f.db.commit()
        result = self.remove(file_ids=[file.id])
        process = AsyncMock(return_value={'job_ids': [str(uuid4())]})
        args = dict(case_id=self.f.case.id, evidence_file_id=file.id,
            expected_revision=result['removal_id'], actor=self.f.actor, resolve_path=Path, process_files=process)
        fresh = asyncio.run(prepare_existing_financial_file(self.f.db, **args))
        process.assert_awaited_once()

        new_id = UUID(fresh['evidence_file_id'])
        self.assertNotEqual(new_id, file.id)
        new_file = self.f.db.get(EvidenceFile, new_id)
        self.assertEqual(Path(new_file.stored_path).read_bytes(), self.f.path.read_bytes())
        self.assertEqual(saved_ancestor_reviews(self.f.db, new_file), [])
        self.assertFalse(financial_file_visibility(new_file)['financial_removed'])
        self.assertIsNone(self.f.db.scalar(select(EvidenceDocumentText).where(EvidenceDocumentText.evidence_file_id == new_id)))
        # Simulate the extraction worker returning a new reading of the same PDF.
        old_text = self.f.db.scalar(select(EvidenceDocumentText).where(EvidenceDocumentText.evidence_file_id == file.id))
        new_job = uuid4()
        self.f.db.add(EvidenceDocumentText(evidence_file_id=new_id, content=old_text.content,
            content_sha256=old_text.content_sha256, character_count=old_text.character_count,
            engine_job_id=new_job, source_locations=deepcopy(old_text.source_locations)))
        for geometry in self.f.db.scalars(select(EvidenceTableGeometry).where(EvidenceTableGeometry.evidence_file_id == file.id)):
            self.f.db.add(EvidenceTableGeometry(evidence_file_id=new_id, page_number=geometry.page_number,
                engine_job_id=new_job, payload=deepcopy(geometry.payload)))
        new_file.status = 'processed'
        self.f.db.commit()
        proposal = read_statement_import(self.f.db, case_id=self.f.case.id, evidence_file_id=new_id)
        self.assertIsNone(proposal.get('current_import'))
        self.assertFalse(proposal.get('previous_saved_review'))
        self.assertFalse(proposal.get('saved_review'))
        request = import_batches.initial_request(proposal)
        receipt = confirm_statement_import(session_factory=self.f.SessionLocal, case_id=self.f.case.id,
            evidence_file_id=new_id, request=request, actor=self.f.actor, resolve_path=Path)
        self.assertNotEqual(receipt['source_document_id'], self.receipt['source_document_id'])
        self.f.db.expire_all()
        self.assertEqual(len(list_transactions(self.f.db, self.f.case.id)), 12)
        again = asyncio.run(prepare_existing_financial_file(self.f.db, **args))
        self.assertEqual(again['evidence_file_id'], str(new_id))
        process.assert_awaited_once()

    def test_removing_one_pdf_keeps_other_files_and_reviews_in_a_shared_batch(self):
        from postgres.models.financial_import_batches import FinancialImportBatchItem as Item
        other = self.f.evidence('b' * 64)
        other.original_filename = 'Keep this PDF.pdf'
        other.status = 'processed'
        other.metadata_ = {'case_note': 'Keep this file and its review'}
        batch = self.f.db.get(Batch, self.batch)
        batch.files = [*batch.files, dict(source_id=str(other.id), file_id=str(other.id),
            filename=other.original_filename, status='checked', expected_revision='initial')]
        item = Item(id=uuid4(), batch_id=batch.id, file_id=other.id, statement_key='keep',
            status='attention', summary={}, review_request={'holder': 'Keep my correction', 'rows': []})
        self.f.db.add(item)
        self.f.db.commit()
        preview = self.preview(file_ids=[self.f.file.id])
        self.assertEqual((preview['archived_batch_count'], preview['updated_batch_count']), (0, 1))
        self.remove(preview, file_ids=[self.f.file.id])
        self.assertEqual(batch.status, 'review')
        self.assertEqual([f['file_id'] for f in batch.files], [str(other.id)])
        self.assertEqual(item.status, 'attention')
        self.assertEqual(item.review_request['holder'], 'Keep my correction')
        self.assertEqual(other.metadata_, {'case_note': 'Keep this file and its review'})

    def test_concurrent_transaction_edit_requires_a_new_preview(self):
        preview = self.preview()
        row = self.f.db.scalar(select(FinancialTransaction))
        row.metadata_ = {**row.metadata_, 'investigation_labels': {'category': 'Reviewed'}}
        self.f.db.commit()
        with self.assertRaisesRegex(PdfMappingError, 'changed since the preview'):
            self.remove(preview)
        self.f.db.rollback()
        self.assertEqual(len(list_transactions(self.f.db, self.f.case.id)), 12)

    def test_http_preview_confirm_and_reopen_use_the_real_removal_writer(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from postgres.base import Base
        from postgres.models.case_membership import CaseMembership
        from postgres.models.enums import CaseMembershipRole
        from postgres.session import get_db
        from routers.financial_statement_import import router
        from routers.users import get_current_db_user

        Base.metadata.create_all(self.f.engine, tables=[CaseMembership.__table__])
        self.f.db.add(CaseMembership(case_id=self.f.case.id, user_id=self.f.user.id,
            membership_role=CaseMembershipRole.owner, added_by_user_id=self.f.user.id,
            permissions={'case': {'view': True, 'edit': True}}))
        self.f.db.commit()

        def database():
            with self.f.SessionLocal() as session:
                yield session

        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = database
        app.dependency_overrides[get_current_db_user] = lambda: self.f.user
        prefix = '/api/financial/statement-import'
        query = f'?case_id={self.f.case.id}'
        selection = {'batch_ids': [str(self.batch)], 'file_ids': [str(self.f.file.id)]}
        original = self.f.path.read_bytes()
        with TestClient(app) as client:
            preview = client.post(f'{prefix}/removals/preview{query}', json=selection)
            self.assertEqual(preview.status_code, 200, preview.text)
            self.assertEqual(preview.json()['transaction_count'], 12)
            stale = client.post(f'{prefix}/removals/confirm{query}',
                json={**selection, 'expected_revision': '0'*64})
            self.assertEqual(stale.status_code, 409, stale.text)
            self.assertIn('changed since the preview', stale.json()['detail'])
            self.assertEqual(len(list_transactions(self.f.db, self.f.case.id)), 12)
            removed = client.post(f'{prefix}/removals/confirm{query}',
                json={**selection, 'expected_revision': preview.json()['revision']})
            self.assertEqual(removed.status_code, 200, removed.text)
            self.assertTrue(removed.json()['removed'])
            self.assertEqual(removed.json()['transaction_count'], 12)
            self.f.db.expire_all()
            self.assertEqual(list_transactions(self.f.db, self.f.case.id), [])
            self.assertEqual(self.f.path.read_bytes(), original)
            files = client.get(f'{prefix}/files{query}')
            self.assertEqual(files.status_code, 200, files.text)
            self.assertEqual(files.json()['files'], [])
            batches = client.get(f'{prefix}/batches/list{query}')
            self.assertEqual(batches.status_code, 200, batches.text)
            self.assertEqual(batches.json()['batches'], [])


class EvidenceDeleteKeepsFinancialWholeTests(TestCase):
    """Deleting evidence that Financial still holds is refused with what it holds and how to release it.

    The payments of a removed PDF must not stay in the totals with no original
    to open, and a batch must not keep listing a PDF that no longer exists
    (that made Remove imports answer 404 for the whole batch)."""
    tearDown = FinancialImportRemovalTests.tearDown
    preview = FinancialImportRemovalTests.preview

    def setUp(self):
        FinancialImportRemovalTests.setUp(self)
        # Who may delete is tests/test_evidence_delete_rights.py; these tests are about Financial's holds.
        from unittest.mock import patch
        for name in ('file_refusal', 'folder_refusal'):
            patcher = patch(f'services.evidence_delete_rights.{name}', return_value=None)
            patcher.start()
            self.addCleanup(patcher.stop)
    remove = FinancialImportRemovalTests.remove

    def _delete_file(self, evidence_id):
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch
        from routers import evidence as router
        graph = MagicMock()
        graph.find_document_node.return_value = None
        # The immediate delete (DELETED_ITEMS_ENABLED off), whose graph clean-up is faked here.
        with patch('config.DELETED_ITEMS_ENABLED', False), \
                patch('services.case_service.check_case_access'), patch.object(router, 'neo4j_service', graph), \
                patch('services.vector_db_service.get_vector_db_service', return_value=None), \
                patch.object(router.evidence_engine_client, 'delete_file', new=AsyncMock()):
            return asyncio.run(router.delete_evidence_file(str(evidence_id), case_id=str(self.f.case.id),
                delete_exclusive_entities=False, current_user=SimpleNamespace(email='a@example.test'), db=self.f.db))

    def _payments(self):
        self.f.db.expire_all()
        return len(list_transactions(self.f.db, self.f.case.id))

    def test_deleting_an_imported_pdf_is_refused_until_its_imports_are_removed(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as refused:
            self._delete_file(self.f.file.id)
        self.assertEqual(refused.exception.status_code, 409)
        self.assertIn('12 payments from it count', refused.exception.detail)
        self.assertIn('Nothing was deleted', refused.exception.detail)
        self.f.db.rollback()
        self.assertIsNotNone(self.f.db.get(EvidenceFile, self.f.file.id))
        self.assertTrue(self.f.path.exists())
        self.assertEqual(self._payments(), 12)
        self.remove(file_ids=[self.f.file.id])
        self._delete_file(self.f.file.id)
        self.f.db.expire_all()
        self.assertIsNone(self.f.db.get(EvidenceFile, self.f.file.id))

    def test_deleting_the_original_of_a_separate_prepared_reading_is_refused(self):
        # The batch lists an original PDF whose payments were read from a
        # separate prepared reading: the original's own record holds nothing.
        from fastapi import HTTPException
        original = self.f.evidence('c' * 64)
        original.original_filename = 'Original statement.pdf'
        original.status = 'processed'
        batch = self.f.db.get(Batch, self.batch)
        batch.files = [{**entry, 'source_id': str(original.id)} for entry in batch.files]
        self.f.db.commit()
        with self.assertRaises(HTTPException) as refused:
            self._delete_file(original.id)
        self.assertEqual(refused.exception.status_code, 409)
        self.assertIn('Original statement.pdf is still in Financial: 12 payments', refused.exception.detail)
        self.assertIn('1 Financial import batch', refused.exception.detail)
        self.f.db.rollback()
        self.assertIsNotNone(self.f.db.get(EvidenceFile, original.id))
        self.assertEqual(self._payments(), 12)

    def test_deleting_a_folder_holding_an_imported_pdf_is_refused(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from fastapi import HTTPException
        from postgres.models.evidence import EvidenceFolder
        from routers import evidence_folders
        folder = EvidenceFolder(id=uuid4(), case_id=self.f.case.id, name='Statements')
        child = EvidenceFolder(id=uuid4(), case_id=self.f.case.id, name='2025', parent_id=folder.id)
        self.f.db.add_all([folder, child])
        self.f.db.flush()
        self.f.db.get(EvidenceFile, self.f.file.id).folder_id = child.id
        self.f.db.commit()
        with patch.object(evidence_folders, '_check_case_access'):
            with self.assertRaises(HTTPException) as refused:
                evidence_folders.delete_folder(str(folder.id), case_id=str(self.f.case.id),
                    current_user=SimpleNamespace(email='a@example.test'), db=self.f.db)
        self.assertEqual(refused.exception.status_code, 409)
        self.assertIn('still in Financial', refused.exception.detail)
        self.f.db.rollback()
        self.assertIsNotNone(self.f.db.get(EvidenceFolder, folder.id))
        self.assertEqual(self._payments(), 12)

    def test_a_batch_listing_pdfs_deleted_from_evidence_can_still_be_removed(self):
        batch = self.f.db.get(Batch, self.batch)
        ghost = dict(source_id=str(uuid4()), file_id=str(uuid4()), filename='Deleted earlier.pdf',
                     status='checked', expected_revision='initial')
        batch.files = [*batch.files, ghost]
        self.f.db.commit()
        preview = self.preview()
        self.assertEqual((preview['transaction_count'], preview['archived_batch_count']), (12, 1))
        self.remove(preview)
        self.f.db.expire_all()
        self.assertEqual(self.f.db.get(Batch, self.batch).status, 'removed')
        self.assertEqual(self._payments(), 0)
        # A file chosen by name must still exist.
        with self.assertRaisesRegex(PdfMappingError, 'unavailable'):
            self.preview(file_ids=[UUID(ghost['file_id'])])

    def test_a_pdf_only_listed_in_a_batch_or_a_non_pdf_is_not_held(self):
        from services.financial.import_removal import financial_hold
        listed = self.f.evidence('d' * 64)
        listed.original_filename = 'Never imported.pdf'
        listed.status = 'processed'
        batch = self.f.db.get(Batch, self.batch)
        batch.files = [*batch.files, dict(source_id=str(listed.id), file_id=str(listed.id),
            filename=listed.original_filename, status='checked', expected_revision='initial')]
        self.f.db.commit()
        self.assertIsNone(financial_hold(self.f.db, case_id=self.f.case.id, file_ids=[listed.id]))
        held = financial_hold(self.f.db, case_id=self.f.case.id, file_ids=[listed.id, self.f.file.id])
        self.assertEqual((held['file_ids'], held['payment_count'], held['batch_count']), ([str(self.f.file.id)], 12, 1))
        # A non-PDF source has no Remove imports path: it is not held.
        self.f.db.get(EvidenceFile, self.f.file.id).original_filename = 'statement.csv'
        self.f.db.flush()
        self.assertIsNone(financial_hold(self.f.db, case_id=self.f.case.id, file_ids=[self.f.file.id]))
        self.f.db.rollback()

    def test_deleting_a_statement_taken_from_a_phone_is_refused_while_its_imports_count(self):
        """The old phone screen's delete refused a phone report holding an imported PDF (the old route is removed with
        that screen, 06 section 7). A file taken from a phone is now its own evidence row (services.phone_files), so
        the same refusal must hold on the Evidence delete that replaces it."""
        from fastapi import HTTPException
        file = self.f.db.get(EvidenceFile, self.f.file.id)
        file.source_type, file.source_ref = 'phone_extraction', 'synthetic-phone-file'
        self.f.db.commit()
        with self.assertRaises(HTTPException) as refused:
            self._delete_file(self.f.file.id)
        self.assertEqual(refused.exception.status_code, 409)
        self.assertIn('Nothing was deleted', refused.exception.detail)
        self.f.db.rollback()
        self.assertIsNotNone(self.f.db.get(EvidenceFile, self.f.file.id))
        self.assertEqual(self._payments(), 12)
