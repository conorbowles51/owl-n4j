"""Duplicate marks stay within a case (lx-realcase, 23 Dec: 167 of 2,165 live marks pointed into another case, and a
copied case kept the mark with no target)."""
from __future__ import annotations

import unittest
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from postgres.base import Base
from postgres.models.activity_event import ActivityEvent
from postgres.models.evidence import EvidenceFile, EvidenceFolder
from services.evidence_db_storage import EvidenceDBStorage as S

T0 = datetime(2026, 12, 1, 9, 0)


class Scope(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
        Base.metadata.create_all(self.engine, tables=[EvidenceFolder.__table__, EvidenceFile.__table__,
                                                      ActivityEvent.__table__])
        self.db = sessionmaker(bind=self.engine, future=True)()
        self.a, self.b = uuid4(), uuid4()

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def row(self, case, sha, minutes, dup_of=None, dup=None):
        f = EvidenceFile(id=uuid4(), case_id=case, original_filename=f"{sha[:1]}.pdf", stored_path="/x", size=1,
                         sha256=sha, status="processed", is_duplicate=dup if dup is not None else dup_of is not None,
                         duplicate_of_id=dup_of, created_at=T0 + timedelta(minutes=minutes))
        self.db.add(f)
        self.db.flush()
        return f

    def fd(self, sha):
        return {"original_filename": "n.pdf", "stored_path": "/y", "sha256": sha, "size": 1}

    def test_a_file_held_only_by_another_case_is_not_a_duplicate(self):
        self.row(self.b, "1" * 64, 0)
        (new,) = S.add_files(self.db, self.a, [self.fd("1" * 64)])
        self.assertEqual((new.is_duplicate, new.duplicate_of_id), (False, None))

    def test_a_file_already_in_the_case_is_a_duplicate_of_it(self):
        self.row(self.b, "1" * 64, 0)
        mine = self.row(self.a, "1" * 64, 1)
        (new,) = S.add_files(self.db, self.a, [self.fd("1" * 64)])
        self.assertEqual((new.is_duplicate, new.duplicate_of_id), (True, mine.id))

    def test_the_batched_registration_looks_in_the_case_only(self):
        self.row(self.b, "2" * 64, 0)
        first, second = S.add_files_each(self.db, self.a, [(None, self.fd("2" * 64)), (None, self.fd("2" * 64))])
        self.assertEqual((first.is_duplicate, first.duplicate_of_id), (False, None))
        self.assertEqual((second.is_duplicate, second.duplicate_of_id), (True, first.id))

    def test_old_marks_are_pointed_into_the_case_or_cleared_and_a_dry_run_writes_nothing(self):
        other = self.row(self.b, "3" * 64, 0)
        only_here = self.row(self.a, "3" * 64, 1, dup_of=other.id)          # first copy in its case
        in_case = self.row(self.a, "4" * 64, 2)
        crossed = self.row(self.a, "4" * 64, 3, dup_of=self.row(self.b, "4" * 64, 0).id)
        orphan = self.row(self.a, "5" * 64, 4, dup=True)                    # target dropped by a case copy
        good = self.row(self.a, "4" * 64, 5, dup_of=in_case.id)
        want = {str(self.a): {"pointed_at_case_file": 1, "no_longer_duplicate": 2}}
        self.assertEqual(S.rescope_duplicate_marks(self.db), want)
        self.assertTrue(only_here.is_duplicate and crossed.duplicate_of_id != in_case.id)
        self.assertEqual(S.rescope_duplicate_marks(self.db, self.a, apply=True), want)
        self.assertEqual((only_here.is_duplicate, only_here.duplicate_of_id), (False, None))
        self.assertEqual((crossed.is_duplicate, crossed.duplicate_of_id), (True, in_case.id))
        self.assertEqual((orphan.is_duplicate, orphan.duplicate_of_id), (False, None))
        self.assertEqual((good.is_duplicate, good.duplicate_of_id), (True, in_case.id))
        self.assertEqual(S.rescope_duplicate_marks(self.db), {})


if __name__ == "__main__":
    unittest.main()
