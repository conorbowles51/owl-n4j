"""Leads are one type in one store (lx-leads A): a Corroborate result saved as a lead keeps its origin, its engine
level, its people, period, kinds and records; a person's state changes are appended; corrections keep Loupe's words;
confirming adds a finding to the theory under the person's name with the reader named as its author; the finder's
lead is brought up to date on a re-run without losing what a person did to it; the list filters to a selection."""
from __future__ import annotations

import uuid
from unittest import mock

from postgres.base import Base
from postgres.models.case_deadline import CaseDeadline
from postgres.models.case_profile import CaseProfile
from postgres.models.case_selection import CaseSelection
from postgres.models.collection_membership import CollectionMembership
from postgres.models.corroborate import CorroborateFact, CorroborateWatch, LeadFinderRun
from postgres.models.relation_run import RelationRun
from postgres.models.theory_narrative import TheoryNarrative
from postgres.models.work import CaseTask
from postgres.models.workspace_entry import (
    WorkspaceEntry, WorkspaceEntryEvent, WorkspaceEntryLink, WorkspaceEntryRevision, WorkspaceLegacyMapping,
)
from services import case_selections
from services.corroborate import facts
from services.leads import store as L
from services.workspace_entry_service import create_entry, get_entry, origin_label
from tests.test_financial_duplicates import DuplicateTestCase

EXTRA = [RelationRun.__table__, CaseProfile.__table__, CaseDeadline.__table__, CaseTask.__table__,
         WorkspaceEntry.__table__, WorkspaceEntryRevision.__table__, WorkspaceEntryLink.__table__,
         WorkspaceEntryEvent.__table__, WorkspaceLegacyMapping.__table__, CaseSelection.__table__,
         CollectionMembership.__table__, TheoryNarrative.__table__, CorroborateFact.__table__,
         CorroborateWatch.__table__, LeadFinderRun.__table__]


def result(level="strong", people=("person:a", "person:b"), refs=("phone_record:r1",), days=("2024-03-16",)):
    inc = [{"id": f"i{n}", "label": d, "start": f"{d}T02:00:00+00:00", "end": f"{d}T06:00:00+00:00",
            "money_until": f"{d}T06:00:00+00:00"} for n, d in enumerate(days)]
    return {
        "question": {"kind": "every_time", "text": "Does this happen every time?", "chips": {"when": ["x"]}},
        "level": {"key": level, "name": {"strong": "Strong link", "coincidence": "Coincidence likely"}.get(level, level),
                  "sentence": f"{level} sentence", "rule": "r", "separating_kinds": ["contact", "sequence"]},
        "comparison": {"incident": inc, "ordinary": []},
        "people": [{"key": k, "label": k.split(":")[1].upper()} for k in people],
        "grid": [{"label": "A and B in contact", "link_kind": "contact", "separates": True, "weight": "full",
                  "incident": {"present": 5, "of": 5}, "ordinary": {"present": 0, "of": 11},
                  "records": {"i0": list(refs)}},
                 {"label": "same phrase", "link_kind": "shared_content", "separates": False, "weight": "low",
                  "why_low": "used all over the case", "incident": {"present": 2, "of": 5},
                  "ordinary": {"present": 1, "of": 11}, "records": {}}],
        "checks": [{"kind": "busy_place", "outcome": "weighed_low", "words": "A busy store at midday."}],
        "searched": {"records_read": {"message": 20}},
    }


class LeadStoreTests(DuplicateTestCase):
    def setUp(self):
        super().setUp()
        Base.metadata.create_all(self.engine, tables=EXTRA)
        p = mock.patch.object(facts, "material", lambda db, case_id: {"phone_records": 1})
        p.start()
        self.addCleanup(p.stop)
        g = mock.patch.object(case_selections, "graph_keys_in_case", side_effect=lambda c, keys: set())
        g.start()
        self.addCleanup(g.stop)
        row = CaseSelection(id=uuid.uuid4(), case_id=self.case.id, group_type="relation_query", words="test", how={},
                            members=[{"type": "phone_record", "id": "m1"}], member_count=1, left_out=0)
        self.db.add(row)
        self.db.commit()
        self.sel = str(row.id)
        self.theory = create_entry(self.db, case_id=self.case.id, current_user=self.user, entry_type="theory",
                                   title="Crew", body="A crew acted together")

    def save(self, **kw):
        args = dict(origin="found_by_loupe", selection_id=self.sel, result=result(), title="Relay",
                    summary="Okafor and Marsh are told by the same number", members=[{"type": "phone_record",
                                                                                      "id": "m1"}])
        args.update(kw)
        return L.save(self.db, self.case.id, **args)

    def test_a_lead_keeps_origin_level_people_period_kinds_records_and_reasons(self):
        lead = self.save()
        self.assertEqual(lead["origin"], "found_by_loupe")
        self.assertEqual(lead["origin_words"], "Found by Loupe")
        self.assertEqual(lead["level"]["key"], "strong")
        self.assertEqual(lead["state"], "new")
        self.assertEqual([p["key"] for p in lead["people"]], ["person:a", "person:b"])
        self.assertEqual(lead["period"], {"from": "2024-03-16", "to": "2024-03-16"})
        self.assertEqual(lead["kinds"], ["contact", "sequence"])
        self.assertEqual(lead["record_refs"], ["phone_record:m1", "phone_record:r1"])
        self.assertEqual(lead["raises"], ["A and B in contact: 5 of 5, against 0 of 11 ordinary"])
        self.assertIn("same phrase: weighed low (used all over the case)", lead["lowers"])
        self.assertIn("A busy store at midday.", lead["lowers"])
        self.assertEqual(lead["read"]["words"], "Read by Loupe's lead finder · not confirmed")

    def test_a_lead_without_a_rule_level_is_refused(self):
        r = result()
        r["level"] = {}
        with self.assertRaises(L.LeadError):
            self.save(result=r)

    def test_state_changes_are_appended_with_who_and_in_theory_only_by_confirming(self):
        lead = self.save()
        L.set_state(self.db, self.case.id, lead["id"], state="looking", user=self.user)
        after = L.set_state(self.db, self.case.id, lead["id"], state="not_relevant", user=self.user, why="a shop")
        self.assertEqual([h["to"] for h in after["state_history"]], ["new", "looking", "not_relevant"])
        self.assertEqual(after["state_history"][-1]["by_name"], self.user.name)
        self.assertEqual(after["state_history"][-1]["why"], "a shop")
        with self.assertRaises(L.LeadError):
            L.set_state(self.db, self.case.id, lead["id"], state="in_theory", user=self.user)

    def test_a_correction_keeps_loupes_words_visible(self):
        lead = self.save()
        after = L.correct(self.db, self.case.id, lead["id"], field="title", value="Relay through the prepaid phone",
                          user=self.user)
        self.assertEqual(after["title"], "Relay through the prepaid phone")
        self.assertEqual(after["read"]["title"], "Relay")
        self.assertEqual(after["corrections"][0]["original"], "Relay")
        self.assertEqual(after["corrections"][0]["by_name"], self.user.name)
        with self.assertRaises(L.LeadError):
            L.correct(self.db, self.case.id, lead["id"], field="level", value="strong", user=self.user)

    def test_confirming_adds_a_finding_to_the_theory_under_the_person_with_the_reader_as_author(self):
        lead = self.save()
        after = L.confirm(self.db, self.case.id, lead["id"], theory_id=self.theory["id"], user=self.user)
        self.assertEqual(after["state"], "in_theory")
        self.assertEqual(after["confirmed"]["by"], self.user.name)
        self.assertEqual(after["read"]["words"], f"Read by Loupe's lead finder · confirmed by {self.user.name}")
        row = self.db.get(WorkspaceEntry, uuid.UUID(after["finding_id"]))
        self.assertEqual(row.entry_type, "finding")
        self.assertEqual(origin_label(row), f"Drafted by Loupe's lead finder, accepted by {self.user.name}")
        theory = get_entry(self.db, case_id=self.case.id, entry_id=uuid.UUID(self.theory["id"]))
        self.assertIn(after["finding_id"], [str(link["target_id"]) for link in theory["links"]])
        with self.assertRaises(L.LeadError):
            L.confirm(self.db, self.case.id, lead["id"], theory_id=self.theory["id"], user=self.user)

    def test_a_long_question_is_confirmed_with_a_shortened_title_and_the_whole_question_in_the_finding(self):
        question = "Do Desmond Okafor, Lena Marsh, the user of Prepaid phone from the tow truck (+14435550131) " * 4
        lead = self.save(title=question.strip())
        after = L.confirm(self.db, self.case.id, lead["id"], theory_id=self.theory["id"], user=self.user)
        row = self.db.get(WorkspaceEntry, uuid.UUID(after["finding_id"]))
        self.assertLessEqual(len(row.title), 255)
        self.assertTrue(row.title.endswith("…"))
        self.assertTrue(question.strip().startswith(row.title[:-1]))
        self.assertTrue(row.body.startswith(question.strip()))

    def test_a_question_longer_than_a_lead_title_keeps_every_word_and_the_grade_is_not_repeated(self):
        question = " ".join(f"word{n}" for n in range(120))  # about 700 characters
        lead = self.save(title=question, summary="strong sentence")
        self.assertLessEqual(len(lead["title"]), 500)
        self.assertTrue(lead["title"].endswith("…"))
        self.assertNotIn("word119", lead["title"])
        after = L.confirm(self.db, self.case.id, lead["id"], theory_id=self.theory["id"], user=self.user)
        row = self.db.get(WorkspaceEntry, uuid.UUID(after["finding_id"]))
        self.assertTrue(row.body.startswith(question))
        self.assertEqual(row.body.count("strong sentence"), 1)

    def test_a_long_summary_is_kept_whole(self):
        summary = " ".join(f"word{n}" for n in range(900))  # about 7,000 characters
        lead = self.save(summary=summary)
        self.assertEqual(lead["summary"], summary)
        self.assertEqual(lead["read"]["summary"], summary)

    def test_a_correction_too_long_is_refused_with_its_length_never_cut(self):
        lead = self.save()
        long = " ".join(f"word{n}" for n in range(900))
        after = L.correct(self.db, self.case.id, lead["id"], field="summary", value=long, user=self.user)
        self.assertEqual(after["summary"], long)
        with self.assertRaises(L.LeadError) as e:
            L.correct(self.db, self.case.id, lead["id"], field="summary", value="x" * 20_001, user=self.user)
        self.assertIn("20,001", str(e.exception))

    def test_a_finder_rerun_updates_the_same_lead_and_keeps_state_and_corrections(self):
        lead = self.save(finder_key="relay:a:b")
        L.set_state(self.db, self.case.id, lead["id"], state="looking", user=self.user)
        L.correct(self.db, self.case.id, lead["id"], field="summary", value="mine", user=self.user)
        again = self.save(finder_key="relay:a:b", result=result(level="coincidence"))
        self.assertEqual(again["id"], lead["id"])
        self.assertEqual(again["state"], "looking")
        self.assertEqual(again["summary"], "mine")
        self.assertEqual(again["level"]["key"], "coincidence")
        self.assertEqual([h["to"]["key"] for h in again["history"]], ["strong", "coincidence"])
        self.assertEqual(self.db.query(CorroborateWatch).count(), 1)

    def test_the_list_is_strongest_first_and_filters_to_a_selections_records_people_or_period(self):
        self.save(title="weak", result=result(level="coincidence", people=("person:c",), refs=("phone_record:z",),
                                                days=("2024-05-18",)), members=[])
        self.save(title="strong")
        self.assertEqual([x["title"] for x in L.list_leads(self.db, self.case.id)], ["strong", "weak"])
        self.assertEqual([x["title"] for x in L.list_leads(self.db, self.case.id, records=["phone_record:z"])], ["weak"])
        self.assertEqual([x["title"] for x in L.list_leads(self.db, self.case.id, people=["person:a"])], ["strong"])
        self.assertEqual([x["title"] for x in L.list_leads(self.db, self.case.id, period=("2024-05-01", "2024-05-31"))],
                         ["weak"])
        self.assertEqual(L.list_leads(self.db, self.case.id, records=["phone_record:none"]), [])

    def test_the_count_leaves_out_set_aside_no_link_and_not_relevant(self):
        a = self.save(title="a")
        self.save(title="b", level=dict(L.SET_ASIDE, sentence="stock phrase"))
        self.save(title="c", result=result(level="no_link_found"))
        self.assertEqual(L.count(self.db, self.case.id)["count"], 1)
        L.set_state(self.db, self.case.id, a["id"], state="not_relevant", user=self.user)
        self.assertEqual(L.count(self.db, self.case.id)["count"], 0)

    def test_the_count_leaves_out_asked_questions_as_the_leads_tab_does(self):
        self.save(title="found")
        L.save_asked(self.db, self.case.id, selection_id=self.sel, run_id=uuid.uuid4(), result=result(), members=[],
                     user=self.user)
        self.assertEqual(L.count(self.db, self.case.id)["count"], 1)

    def test_an_asked_answer_saves_once_per_run_and_says_who_asked(self):
        run = uuid.uuid4()
        lead = L.save_asked(self.db, self.case.id, selection_id=self.sel, run_id=run, result=result(),
                            members=[], user=self.user)
        self.assertEqual(lead["origin"], "asked")
        self.assertIsNone(L.save_asked(self.db, self.case.id, selection_id=self.sel, run_id=run, result=result(),
                                       members=[], user=self.user))
        mine = L.list_leads(self.db, self.case.id, me=self.user.id)[0]
        self.assertEqual(mine["origin_words"], "Asked by you")
        self.assertEqual(L.list_leads(self.db, self.case.id, me=uuid.uuid4())[0]["origin_words"],
                         f"Asked by {self.user.name}")

    def test_a_lead_of_another_case_is_not_found(self):
        lead = self.save()
        with self.assertRaises(L.LeadError) as cm:
            L.get(self.db, self.other_case.id, lead["id"])
        self.assertEqual(cm.exception.status, 404)

    def test_keep_watching_an_asked_answer_watches_its_lead_and_the_watch_recheck_leaves_finder_leads(self):
        run = uuid.uuid4()
        lead = L.save_asked(self.db, self.case.id, selection_id=self.sel, run_id=run, result=result(),
                            members=[], user=self.user)
        self.assertFalse(lead["watching"])
        w = facts.watch(self.db, case_id=self.case.id, selection_id=self.sel, question={}, level={"key": "strong"},
                        user=self.user, run_id=run)
        self.assertEqual(w["id"], lead["id"])
        self.assertEqual(self.db.query(CorroborateWatch).count(), 1)
        self.assertTrue(L.get(self.db, self.case.id, lead["id"])["watching"])
        self.save(finder_key="relay:x")
        calls = []
        with mock.patch.object(case_selections, "describe", lambda *a, **k: {"members": []}), \
                mock.patch.object(facts, "material", lambda db, case_id: {"phone_records": 2}):
            facts.recheck(self.db, self.case.id, runner=lambda m, q: calls.append(q) or {"level": {"key": "strong"}})
        self.assertEqual(len(calls), 1)  # the kept watch only; the finder re-checks its own leads

    def test_looking_for_leads_starts_in_the_background_and_a_run_that_never_started_never_blocks_the_next(self):
        from datetime import datetime, timedelta, timezone
        from services.leads import finder as F
        started = []

        class FakeThread:
            def __init__(self, target, args, daemon, name):
                started.append((target, args))

            def start(self):
                pass
        import postgres.session as PS
        fac = mock.patch.object(PS, "_get_background_session_local", lambda: (lambda: self.db))
        fac.start()
        self.addCleanup(fac.stop)
        with mock.patch.object(F.threading, "Thread", FakeThread):
            got = F.start(self.db, self.case.id, user=self.user)
        self.assertEqual(got["status"], "queued")
        self.assertEqual(len(started), 1)
        self.assertTrue(callable(started[0][1][2]))  # a real session factory, read from postgres.session
        # a second press while it is queued is the same run
        with mock.patch.object(F.threading, "Thread", FakeThread):
            self.assertEqual(F.start(self.db, self.case.id, user=self.user)["id"], got["id"])
        self.assertEqual(len(started), 1)
        # left queued for 20 minutes (the server restarted): shown as stopped, and the next press starts a new run
        row = self.db.get(LeadFinderRun, uuid.UUID(got["id"]))
        row.started_at = datetime.now(timezone.utc) - timedelta(minutes=20)
        self.db.commit()
        shown = F.last_run(self.db, self.case.id)
        self.assertEqual((shown["status"], shown["error"]), ("failed", F.STALE_WORDS))
        with mock.patch.object(F.threading, "Thread", FakeThread):
            again = F.start(self.db, self.case.id, user=self.user)
        self.assertNotEqual(again["id"], got["id"])
        self.assertEqual(self.db.get(LeadFinderRun, uuid.UUID(got["id"])).status, "failed")

    def test_a_run_whose_beat_stopped_is_shown_stopped_and_a_long_run_that_still_beats_is_not(self):
        from datetime import datetime, timedelta, timezone
        from services.leads import finder as F
        now = datetime.now(timezone.utc)

        class FakeThread:
            def __init__(self, *a, **k):
                pass

            def start(self):
                pass
        import postgres.session as PS
        fac = mock.patch.object(PS, "_get_background_session_local", lambda: (lambda: self.db))
        fac.start()
        self.addCleanup(fac.stop)
        # a release restart 20 minutes into a run: its last beat is 20 minutes old (followups, 18 Nov: Phone reference 1)
        dead = LeadFinderRun(id=uuid.uuid4(), case_id=self.case.id, status="running", step="Weighing lead 34 of about 110",
                             trigger="button", counts={}, material={}, started_at=now - timedelta(minutes=30),
                             beat_at=now - timedelta(minutes=20))
        self.db.add(dead)
        self.db.commit()
        shown = F.last_run(self.db, self.case.id)
        self.assertEqual((shown["status"], shown["error"]), ("failed", F.STALE_WORDS))
        with mock.patch.object(F.threading, "Thread", FakeThread):
            again = F.start(self.db, self.case.id, user=self.user)
        self.assertNotEqual(again["id"], str(dead.id))
        self.assertEqual(self.db.get(LeadFinderRun, dead.id).status, "failed")
        # a run four hours in that still beats is running, and a press returns it rather than starting another
        live = self.db.get(LeadFinderRun, uuid.UUID(again["id"]))
        live.status, live.started_at, live.beat_at = "running", now - timedelta(hours=4), now - timedelta(minutes=1)
        self.db.get(LeadFinderRun, dead.id).started_at = now - timedelta(hours=5)  # runs follow one another
        self.db.commit()
        with mock.patch.object(F.threading, "Thread", FakeThread):
            self.assertEqual(F.start(self.db, self.case.id, user=self.user)["id"], again["id"])
        self.assertEqual(F.last_run(self.db, self.case.id)["status"], "running")

    def test_the_beat_stamps_a_running_run_until_it_stops(self):
        from datetime import datetime, timedelta, timezone
        from sqlalchemy.orm import Session
        from services.leads import finder as F
        old = datetime.now(timezone.utc) - timedelta(minutes=30)
        row = LeadFinderRun(id=uuid.uuid4(), case_id=self.case.id, status="running", step="s", trigger="button",
                            counts={}, material={}, started_at=old, beat_at=old)
        self.db.add(row)
        self.db.commit()
        stop = mock.Mock()
        stop.wait.side_effect = [False, True]  # one beat, then the run ends
        F._beat(str(row.id), lambda: Session(self.engine), stop, every=0)
        self.db.expire_all()
        beat = self.db.get(LeadFinderRun, row.id).beat_at
        beat = beat if beat.tzinfo else beat.replace(tzinfo=timezone.utc)
        self.assertGreater(beat, old + timedelta(minutes=29))
        self.assertFalse(F._stale(self.db.get(LeadFinderRun, row.id)))

    def _run_row(self, *, status="done", seconds=300.0, material=None, minutes_ago=60, error=None):
        from datetime import datetime, timedelta, timezone
        at = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
        row = LeadFinderRun(id=uuid.uuid4(), case_id=self.case.id, status=status, step="Done", trigger="button",
                            counts={"seconds": seconds}, material=material if material is not None else {"x": [1, None]},
                            started_at=at, beat_at=at, error=error)
        self.db.add(row)
        self.db.commit()
        return row

    def test_a_quick_case_looks_for_leads_by_itself_on_new_material_once_it_is_quiet(self):
        """Fails on the code before: no automatic run (a case looked for leads only when a person pressed)."""
        from datetime import datetime, timedelta, timezone
        from services.leads import finder as F
        now = datetime.now(timezone.utc)
        old = (now - timedelta(hours=2)).isoformat()
        new = {"phone_records": [2, (now - timedelta(minutes=30)).isoformat()]}
        self.assertIsNone(F.auto_due(self.db, self.case.id))  # never run: a person starts the first
        self._run_row(material={"phone_records": [1, old]})
        with mock.patch.object(facts, "material", return_value={"phone_records": [1, old]}):
            self.assertIsNone(F.auto_due(self.db, self.case.id))  # nothing new
        with mock.patch.object(facts, "material", return_value=new):
            self.assertEqual(F.auto_due(self.db, self.case.id), "New or changed phone records")
        arriving = {"phone_records": [3, (now - timedelta(minutes=2)).isoformat()]}
        with mock.patch.object(facts, "material", return_value=arriving):
            self.assertIsNone(F.auto_due(self.db, self.case.id))  # still arriving: wait until it is quiet

    def test_a_slow_case_a_failed_run_and_a_run_in_progress_wait_for_a_person(self):
        from datetime import datetime, timedelta, timezone
        from services.leads import finder as F
        new = {"phone_records": [2, (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()]}
        slow = self._run_row(seconds=1260.0, material={})  # over 20 minutes
        with mock.patch.object(facts, "material", return_value=new):
            self.assertIsNone(F.auto_due(self.db, self.case.id))
            slow.counts = {"seconds": 400.0}
            self.db.commit()
            self.assertIsNotNone(F.auto_due(self.db, self.case.id))
            failed = self._run_row(status="failed", error="ValueError: bad record", minutes_ago=30)
            self.assertIsNone(F.auto_due(self.db, self.case.id))  # failed on its own: a person looks first
            failed.error = F.STALE_WORDS  # stopped by a release: tried once more
            self.db.commit()
            self.assertEqual(F.auto_due(self.db, self.case.id), "Stopped by a restart.")
            self._run_row(status="failed", error=F.STALE_WORDS, minutes_ago=20)
            self.assertIsNone(F.auto_due(self.db, self.case.id))  # stopped twice: not again
            self._run_row(status="running", minutes_ago=1)
            self.assertIsNone(F.auto_due(self.db, self.case.id))

    def test_a_case_whose_run_takes_up_to_20_minutes_runs_by_itself(self):
        """Fails on the code before: the limit was 10 minutes, so Phone reference 1 (881 s, 21 Nov) waited for a person
        (Neil 22 Nov: up to 20 minutes runs by itself)."""
        from datetime import datetime, timedelta, timezone
        from services.leads import finder as F
        new = {"phone_records": [2, (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()]}
        ref1 = self._run_row(seconds=881.0, material={})
        with mock.patch.object(facts, "material", return_value=new):
            self.assertEqual(F.auto_due(self.db, self.case.id), "New or changed phone records")
            ref1.counts = {"seconds": 1199.0}
            self.db.commit()
            self.assertIsNotNone(F.auto_due(self.db, self.case.id))
            ref1.counts = {"seconds": 1200.0}
            self.db.commit()
            self.assertIsNone(F.auto_due(self.db, self.case.id))

    def test_the_automatic_pass_starts_the_run_as_loupe_and_waits_for_it(self):
        from datetime import datetime, timedelta, timezone
        from services.leads import finder as F
        new = {"phone_records": [2, (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()]}
        self._run_row(material={})
        started = []

        class FakeThread:
            def __init__(self, target, args, daemon, name):
                started.append(args)

            def start(self):
                row = self.db_row()
                row.status, row.counts = "done", {"seconds": 1.0}
                outer.db.commit()
        outer = self
        FakeThread.db_row = lambda _self: outer.db.scalars(
            __import__("sqlalchemy").select(LeadFinderRun).where(LeadFinderRun.status == "queued")).first()
        factory = lambda: self.db  # noqa: E731
        self.db.close = lambda: None
        with mock.patch.object(facts, "material", return_value=new), \
                mock.patch.object(F.threading, "Thread", FakeThread), mock.patch.object(F, "AUTO_WAIT_POLL", 0):
            self.assertEqual(F.auto_pass(factory), [str(self.case.id)])
            self.assertEqual(F.auto_pass(factory), [])  # its material is now the last run's
        runs = list(self.db.scalars(__import__("sqlalchemy").select(LeadFinderRun)
                                    .where(LeadFinderRun.trigger == F.AUTO_TRIGGER)))
        self.assertEqual(len(runs), 1)
        self.assertIsNone(runs[0].requested_by)  # Loupe's run, under no person's name
        self.assertEqual(len(started), 1)

    def test_the_automatic_runs_stay_off_when_switched_off(self):
        import asyncio
        from services.leads import finder as F
        with mock.patch.dict("os.environ", {"LOUPE_LEADS_AUTO": "off"}):
            self.assertIsNone(asyncio.run(asyncio.wait_for(F.run_auto_forever(), 5)))

    def test_a_run_whose_thread_cannot_start_fails_with_the_reason(self):
        from services.leads import finder as F

        def broken(*a, **k):
            raise RuntimeError("no threads left")
        import postgres.session as PS
        with mock.patch.object(PS, "_get_background_session_local", lambda: (lambda: self.db)), \
                mock.patch.object(F.threading, "Thread", broken):
            got = F.start(self.db, self.case.id, user=self.user)
        self.assertEqual(got["status"], "failed")
        self.assertIn("no threads left", got["error"])

    def test_a_lead_with_nothing_weighed_saves_with_its_people_days_and_the_level_given(self):
        from services.corroborate import levels
        missing = [{"missing": "A's bank rows for 4 May", "words": "A's May statement is not in the case."}]
        # the shape the finder gives a statement gap: who and when only, the dates without instance ids
        shape = {"people": [{"key": "person:a", "label": "A"}],
                 "comparison": {"incident": [{"start": "2024-05-04", "end": "2024-05-04"}]}}
        lead = self.save(result=shape, level=levels.records_missing(missing), finder_key="gap:a:2024-05",
                         title="May payments", summary=missing[0]["words"], lowers=[missing[0]["words"]], raises=[])
        self.assertEqual(lead["level"]["key"], "cant_tell")
        self.assertEqual([p["key"] for p in lead["people"]], ["person:a"])
        self.assertEqual(lead["period"], {"from": "2024-05-04", "to": "2024-05-04"})
        self.assertEqual(lead["record_refs"], ["phone_record:m1"])

    def test_leads_already_here_takes_a_whole_threads_records_in_the_body(self):
        from routers.leads import HereRequest, leads_here
        self.save(finder_key="relay:1")
        many = [f"phone_record:x{i}" for i in range(5000)] + ["phone_record:r1"]   # far past any address length
        got = leads_here(self.case.id, HereRequest(records=many), db=self.db, user=self.user)
        self.assertEqual([x["title"] for x in got["leads"]], ["Relay"])
        none = leads_here(self.case.id, HereRequest(records=["phone_record:nope"]), db=self.db, user=self.user)
        self.assertEqual(none["leads"], [])
        dated = leads_here(self.case.id, HereRequest.model_validate({"from": "2024-03-16"}), db=self.db, user=self.user)
        self.assertEqual(len(dated["leads"]), 1)
