"""Everything in a case can be added to a theory, singly or as a group, and each addition explains itself
(lx-theorybuild A, B, C, D, G, H, I). SQLite, on the ledger fixture, so ledger rows and their corrections are real.

The graph is not here: ``graph_keys_in_case`` answers from a fixed set per case, keyed on case and key together.
"""
from __future__ import annotations

import uuid
from unittest import mock

from postgres.base import Base
from postgres.models.case_deadline import CaseDeadline
from postgres.models.case_profile import CaseProfile
from postgres.models.case_selection import CaseSelection
from postgres.models.collection_membership import CollectionMembership
from postgres.models.theory_narrative import TheoryNarrative
from postgres.models.work import CaseTask
from postgres.models.workspace_entry import (
    WorkspaceEntry,
    WorkspaceEntryEvent,
    WorkspaceEntryLink,
    WorkspaceEntryRevision,
    WorkspaceLegacyMapping,
)
from services import case_selections, theory_additions as T
from services.workspace_entry_service import (
    WorkspaceEntryValidationError,
    add_entry_link,
    create_entry,
    get_entry,
    update_entry,
)
from tests.test_financial_duplicates import DuplicateTestCase

from postgres.models.relation_run import RelationRun

EXTRA = [RelationRun.__table__, CaseProfile.__table__, CaseDeadline.__table__, CaseTask.__table__, WorkspaceEntry.__table__,
         WorkspaceEntryRevision.__table__, WorkspaceEntryLink.__table__, WorkspaceEntryEvent.__table__,
         WorkspaceLegacyMapping.__table__, CaseSelection.__table__, CollectionMembership.__table__,
         TheoryNarrative.__table__]


def stub(narrative, citations, model="stub-model-1"):
    calls = []

    def run(prompt):
        calls.append(prompt)
        return {"narrative": narrative, "citations": citations}, {"provider": "test", "model_id": model}
    run.calls = calls
    return run


class TheoryAdditionTests(DuplicateTestCase):
    def setUp(self):
        super().setUp()
        Base.metadata.create_all(self.engine, tables=EXTRA)
        self.graph = {str(self.case.id): {"person:ann", "person:bob", "company:acme", "event:meeting-1"},
                      str(self.other_case.id): {"person:zed"}}
        patcher = mock.patch.object(case_selections, "graph_keys_in_case",
                                    side_effect=lambda case_id, keys: {k for k in keys if k in self.graph.get(case_id, set())})
        patcher.start()
        self.addCleanup(patcher.stop)
        document = self.make_document()
        period = self.make_period(document)
        self.evidence_id = document.evidence_file_id
        self.rows = [self.add_row(period, document, amount=amount) for amount in (120_00, 75_50, 9_99)]
        other_document = self.make_document(run=self.other_run, case=self.other_case)
        other_period = self.make_period(other_document, account=self.other_account, run=self.other_run)
        self.other_row = self.add_row(other_period, other_document, amount=5_00, account=self.other_account,
                                      run=self.other_run)
        self.theory = create_entry(self.db, case_id=self.case.id, current_user=self.user, entry_type="theory",
                                   title="Acme pays Ann", body="Acme routes money to Ann through small payments")

    # -- helpers -------------------------------------------------------------------------------------------------

    def add(self, **kw):
        return T.add(self.db, case_id=self.case.id, entry_id=self.theory["id"], user=self.user, **kw)

    def reading(self):
        return T.reading(self.db, case_id=self.case.id, entry_id=self.theory["id"])

    def loupe(self, link_id):
        return T.loupe(self.db, case_id=self.case.id, entry_id=self.theory["id"], link_id=link_id)

    def group(self, group_type, members, how, words, surface):
        return self.add(surface=surface, group={"group_type": group_type, "members": members, "how": how,
                                                "words": words})

    # -- A / B: every surface, singly and as a group ------------------------------------------------------------

    def test_graph_single_and_selection_keep_why_members_and_how(self):
        single = self.add(surface="graph", why="the hub of the payments",
                          items=[{"target_type": "graph_entity", "target_id": "person:ann", "target_label": "Ann"}])
        grp = self.group("graph_selection",
                         [{"type": "graph_entity", "id": "person:ann", "label": "Ann"},
                          {"type": "graph_entity", "id": "company:acme", "label": "Acme"},
                          {"type": "graph_entity", "id": "person:zed", "label": "Zed (other case)"}],
                         {"selection": "lasso", "filter": {"types": ["Person", "Company"]}},
                         "Ann, Acme and who they paid", "graph")
        self.assertEqual(grp["group"]["member_count"], 2)
        self.assertEqual(grp["group"]["left_out"], 1)  # the other case's entity is not kept, and it says so
        additions = {a["link_id"]: a for a in self.reading()["additions"]}
        one = additions[single["added_link_ids"][0]]
        self.assertEqual((one["kind"], one["surface"], one["why"], one["added_by"]),
                         ("single", "graph", "the hub of the payments", "Investigator"))
        two = additions[grp["added_link_ids"][0]]
        self.assertEqual((two["kind"], two["surface"], two["member_count"], two["left_out"]), ("group", "graph", 2, 1))
        self.assertEqual(two["how"], {"selection": "lasso", "filter": {"types": ["Person", "Company"]}})
        self.assertTrue(two["label"].startswith("2 items from the graph, chosen: Ann, Acme"))
        # re-opened through its Loupe: exactly its members and its why
        lens = self.loupe(grp["added_link_ids"][0])
        self.assertEqual([m["ref"] for m in lens["members"]], ["graph_entity:person:ann", "graph_entity:company:acme"])
        self.assertEqual(lens["addition"]["why"], "Ann, Acme and who they paid")

    def test_a_long_why_is_added_and_kept_whole(self):
        why = " ".join(["the payments line up with the nights"] * 24)  # about 900 of the 1,000 characters allowed
        made = self.add(surface="graph", why=why,
                        items=[{"target_type": "graph_entity", "target_id": "person:ann", "target_label": "Ann"}])
        one = {a["link_id"]: a for a in self.reading()["additions"]}[made["added_link_ids"][0]]
        self.assertEqual(one["why"], why)

    def test_a_graph_entity_of_another_case_is_refused(self):
        with self.assertRaises(WorkspaceEntryValidationError):
            self.add(surface="graph", items=[{"target_type": "graph_entity", "target_id": "person:zed"}])

    def test_significant_item_and_whole_layer_snapshot(self):
        self.add(surface="significant", items=[{"target_type": "graph_entity", "target_id": "person:bob"}])
        snap = self.group("significant_set", [{"type": "graph_entity", "id": k} for k in ("person:ann", "person:bob")],
                          {"snapshot": True, "layer": "significant"}, "the whole Significant layer", "significant")
        self.assertIn("from the Significant layer", snap["group"]["label"])

    def test_timeline_range_holds_events_and_ledger_rows(self):
        grp = self.group("timeline_range",
                         [{"type": "graph_entity", "id": "event:meeting-1"},
                          {"type": "financial_transaction", "id": str(self.rows[0].id)},
                          {"type": "financial_transaction", "id": str(self.other_row.id)}],
                         {"range": {"start": "2026-01-01", "end": "2026-01-31"}}, "January 2026", "timeline")
        self.assertEqual((grp["group"]["member_count"], grp["group"]["left_out"]), (2, 1))
        lens = self.loupe(grp["added_link_ids"][0])
        self.assertEqual(lens["group"]["how"], {"range": {"start": "2026-01-01", "end": "2026-01-31"}})
        self.assertEqual(lens["members"][1]["date"], "2026-01-15")

    def test_evidence_file_and_folder_selection(self):
        self.add(surface="evidence", items=[{"target_type": "evidence", "target_id": str(self.evidence_id)}])
        grp = self.group("evidence_selection", [{"type": "evidence", "id": str(self.evidence_id)}],
                         {"folder": "Bank statements"}, "the bank statements folder", "evidence")
        self.assertEqual(grp["group"]["member_count"], 1)

    def test_financial_single_and_selection_scoped_to_the_case(self):
        self.add(surface="financial", items=[{"target_type": "financial_transaction", "target_id": str(self.rows[0].id)}])
        grp = self.group("financial_selection",
                         [{"type": "financial_transaction", "id": str(r.id)} for r in self.rows],
                         {"filter": {"amount_below": 10000}}, "payments under 100", "financial")
        self.assertEqual(grp["group"]["member_count"], 3)
        with self.assertRaises(T.AdditionError):
            self.group("financial_selection", [{"type": "financial_transaction", "id": str(self.other_row.id)}],
                       {}, "another case's row", "financial")

    def test_an_interview_of_this_case_and_never_another_cases(self):
        from postgres.models.dossier import DossierInterview
        Base.metadata.create_all(self.engine, tables=[DossierInterview.__table__])
        ours = CaseProfile(id=uuid.uuid4(), case_id=self.case.id, display_name="Ann Smith", profile_type="person")
        theirs = CaseProfile(id=uuid.uuid4(), case_id=self.other_case.id, display_name="Zed", profile_type="person")
        self.db.add_all([ours, theirs])
        self.db.flush()
        mine = DossierInterview(id=uuid.uuid4(), dossier_id=ours.id, case_id=self.case.id, date_value="2026-02-03")
        other = DossierInterview(id=uuid.uuid4(), dossier_id=theirs.id, case_id=self.other_case.id, date_value="2026-02-04")
        self.db.add_all([mine, other])
        self.db.commit()
        self.add(surface="interview", why="her account of the transfers",
                 items=[{"target_type": "interview", "target_id": str(mine.id)}])
        row = self.reading()["additions"][0]
        self.assertEqual(row["label"], "Interview with Ann Smith, 2026-02-03")
        self.assertEqual(row["surface"], "interview")
        with self.assertRaises(WorkspaceEntryValidationError):
            self.add(surface="interview", items=[{"target_type": "interview", "target_id": str(other.id)}])

    def test_map_area(self):
        grp = self.group("map_selection", [{"type": "graph_entity", "id": "company:acme"}],
                         {"area": {"west": -1, "south": 51, "east": 0, "north": 52}}, "around the office", "map")
        self.assertIn("from the map", grp["group"]["label"])

    def test_a_group_of_another_case_cannot_be_linked(self):
        other = case_selections.freeze(self.db, case_id=self.other_case.id, group_type="graph_selection",
                                       members=[{"type": "graph_entity", "id": "person:zed"}], how={}, words="zed")
        with self.assertRaises(WorkspaceEntryValidationError):
            add_entry_link(self.db, case_id=self.case.id, entry_id=uuid.UUID(self.theory["id"]),
                           current_user=self.user, expected_version=self.theory["version"],
                           link={"target_type": "graph_selection", "target_id": other["id"]})

    def test_corrected_row_and_deleted_file_show_their_state_never_drop(self):
        grp = self.group("financial_selection", [{"type": "financial_transaction", "id": str(self.rows[1].id)}],
                         {}, "the 75.50 payment", "financial")
        self.rows[1].superseded_by_id = self.rows[2].id
        self.db.commit()
        lens = self.loupe(grp["added_link_ids"][0])
        self.assertEqual(lens["members"][0]["state"], "corrected")
        self.assertEqual(lens["members"][0]["corrected_by"], str(self.rows[2].id))
        files = self.group("evidence_selection", [{"type": "evidence", "id": str(self.evidence_id)}], {}, "f", "evidence")
        from postgres.models.evidence import EvidenceFile
        from datetime import datetime, timezone
        self.db.get(EvidenceFile, self.evidence_id).deleted_at = datetime.now(timezone.utc)
        self.db.commit()
        lens = self.loupe(files["added_link_ids"][0])
        self.assertEqual(len(lens["members"]), 1)
        self.assertEqual(lens["members"][0]["state"], "deleted")
        self.assertIn("deleted, in Deleted items", lens["members"][0]["text"])

    def test_the_why_cannot_be_forged_and_survives_an_entry_save(self):
        added = self.add(surface="graph", why="person's own reason",
                         items=[{"target_type": "graph_entity", "target_id": "person:ann"}])
        entry = get_entry(self.db, case_id=self.case.id, entry_id=uuid.UUID(self.theory["id"]))
        links = [{"target_type": l["target_type"], "target_id": l["target_id"],
                  "metadata": {"addition": {"origin": "agent", "why": "forged"}}} for l in entry["links"]]
        links.append({"target_type": "graph_entity", "target_id": "person:bob",
                      "metadata": {"addition": {"origin": "agent", "model": "forged"}}})
        update_entry(self.db, case_id=self.case.id, entry_id=uuid.UUID(self.theory["id"]), current_user=self.user,
                     expected_version=entry["version"], links=links)
        additions = {a["target_id"]: a for a in self.reading()["additions"]}
        self.assertEqual(additions["person:ann"]["why"], "person's own reason")
        self.assertEqual(additions["person:ann"]["origin"], "person")
        self.assertEqual(additions["person:ann"]["link_id"], added["added_link_ids"][0])
        self.assertIsNone(additions["person:bob"]["model"])
        self.assertEqual(additions["person:bob"]["origin"], "person")

    def test_an_addition_made_by_an_agent_proposal_is_labelled_as_the_models(self):
        added = self.add(surface="graph", items=[{"target_type": "graph_entity", "target_id": "person:bob"}])
        T.mark_agent_addition(self.db, added["added_link_ids"], model="gpt-test", why="Bob received the third payment",
                              proposal_id=str(uuid.uuid4()), accepted_by=self.user)
        self.db.commit()
        row = self.reading()["additions"][0]
        self.assertEqual((row["origin"], row["model"], row["accepted_by"]), ("agent", "gpt-test", "Investigator"))

    # -- G / I: narratives ---------------------------------------------------------------------------------------

    def test_inferred_narrative_is_a_model_reading_with_citations_to_members_until_confirmed(self):
        grp = self.group("financial_selection", [{"type": "financial_transaction", "id": str(r.id)} for r in self.rows],
                         {"filter": {"account": "current"}}, "three January payments", "financial")
        link_id = grp["added_link_ids"][0]
        gen = stub("Three payments left the account on 15 January [m1][m2], the smallest 9.99 [m3] [m9].",
                   ["m1", "m2"])
        made = T.infer_narrative(self.db, case_id=self.case.id, entry_id=self.theory["id"], link_id=link_id,
                                 user=self.user, generator=gen)
        self.assertEqual(made["origin"], "agent")
        self.assertEqual(made["model"], "stub-model-1")
        self.assertIsNone(made["written_by"])  # never saved under the person's name
        self.assertEqual(made["asked_by"], "Investigator")
        self.assertEqual(made["words"], "Model reading · stub-model-1 · not confirmed")
        self.assertEqual([c["ref"] for c in made["citations"]],
                         [f"financial_transaction:{r.id}" for r in self.rows])
        self.assertEqual(made["basis"]["invalid_citations"], 1)  # m9 names nothing it was given
        self.assertIn("120.00", gen.calls[0])  # it read the ledger rows themselves
        lens = self.loupe(link_id)
        members = {m["ref"] for m in lens["members"]}
        self.assertTrue({c["ref"] for c in made["citations"]} <= members)
        done = T.confirm_narrative(self.db, case_id=self.case.id, entry_id=self.theory["id"], narrative_id=made["id"],
                                   user=self.user)
        self.assertEqual(done["words"], "Model reading · stub-model-1 · confirmed by Investigator")
        self.assertEqual(done["origin"], "agent")

    def test_a_reading_that_cites_nothing_given_is_not_saved(self):
        added = self.add(surface="graph", items=[{"target_type": "graph_entity", "target_id": "person:ann"}])
        with self.assertRaises(T.AdditionError):
            T.infer_narrative(self.db, case_id=self.case.id, entry_id=self.theory["id"],
                              link_id=added["added_link_ids"][0], user=self.user, generator=stub("Ann is key.", ["m7"]))
        self.assertEqual(self.db.query(TheoryNarrative).count(), 0)

    def test_editing_keeps_the_original_visible(self):
        added = self.add(surface="graph", items=[{"target_type": "graph_entity", "target_id": "person:ann"}])
        link_id = added["added_link_ids"][0]
        first = T.infer_narrative(self.db, case_id=self.case.id, entry_id=self.theory["id"], link_id=link_id,
                                  user=self.user, generator=stub("Ann is in the graph [m1].", []))
        mine = T.write_narrative(self.db, case_id=self.case.id, entry_id=self.theory["id"], link_id=link_id,
                                 text="Ann is the account holder named on every statement.", user=self.user)
        self.assertEqual(mine["replaces_id"], first["id"])
        self.assertEqual(mine["words"], "Written by Investigator")
        lens = self.loupe(link_id)
        self.assertEqual([h["id"] for h in lens["history"]], [mine["id"], first["id"]])
        self.assertEqual(lens["addition"]["narrative"]["id"], mine["id"])
        with self.assertRaises(T.AdditionError):  # the replaced reading can no longer be confirmed as current
            T.confirm_narrative(self.db, case_id=self.case.id, entry_id=self.theory["id"], narrative_id=first["id"],
                                user=self.user)

    def test_a_narrative_given_with_the_addition_is_the_persons(self):
        added = self.add(surface="evidence", why="the statement itself", narrative="Shows the January balance.",
                         items=[{"target_type": "evidence", "target_id": str(self.evidence_id)}])
        row = self.reading()["additions"][0]
        self.assertEqual(row["link_id"], added["added_link_ids"][0])
        self.assertEqual(row["narrative"]["origin"], "person")
        self.assertEqual(row["narrative"]["text"], "Shows the January balance.")

    # -- H: the theory as a whole -------------------------------------------------------------------------------

    def test_how_it_fits_together_cites_the_additions(self):
        a = self.add(surface="graph", items=[{"target_type": "graph_entity", "target_id": "person:ann"}])
        b = self.group("financial_selection", [{"type": "financial_transaction", "id": str(self.rows[0].id)}], {},
                       "the large payment", "financial")
        fit = T.infer_narrative(self.db, case_id=self.case.id, entry_id=self.theory["id"], link_id=None,
                                user=self.user, generator=stub("Ann [a1] received the large payment [a2].", []))
        self.assertEqual([c["ref"] for c in fit["citations"]],
                         [f"link:{a['added_link_ids'][0]}", f"link:{b['added_link_ids'][0]}"])
        whole = self.reading()
        self.assertEqual(whole["fit"]["id"], fit["id"])
        self.assertEqual([x["link_id"] for x in whole["additions"]], a["added_link_ids"] + b["added_link_ids"])

    def test_an_item_with_no_name_reads_no_name_on_record_never_its_raw_id_or_type(self):
        """lx-theorycase 15 Nov: Verification theory 'Live check theory 2026-11-08T20:17' showed a timeline member's
        raw id as its name, and narrative refs fell back to the raw link type."""
        bare = self.add(surface="graph", items=[{"target_type": "graph_entity", "target_id": "person:ann"}])
        same = self.add(surface="graph", items=[{"target_type": "graph_entity", "target_id": "person:bob",
                                                 "target_label": "person:bob"}])
        grp = self.group("timeline_range", [{"type": "graph_entity", "id": "event:meeting-1"}], {}, "Jan", "timeline")
        for added, raw in ((bare, "person:ann"), (same, "person:bob"), (grp, "event:meeting-1")):
            member = self.loupe(added["added_link_ids"][0])["members"][0]
            self.assertEqual(member["label"], "no name on record")
            self.assertNotIn(raw, member["text"])
        additions = {a["link_id"]: a for a in self.reading()["additions"]}
        self.assertEqual(additions[bare["added_link_ids"][0]]["label"], "no name on record")
        # a dated graph event saved with no name takes its name from the graph (live: fffbf98e, a transfer)
        event = self.add(surface="timeline", items=[{"target_type": "graph_entity", "target_id": "event:meeting-1",
                                                     "target_label": "event:meeting-1"}])
        with mock.patch.object(case_selections, "graph_event_dates",
                               return_value={"event:meeting-1": {"date": "14/06/2022", "name": "Meeting"}}):
            named = {a["link_id"]: a for a in self.reading()["additions"]}[event["added_link_ids"][0]]
            lens = self.loupe(event["added_link_ids"][0])
        self.assertEqual((named["label"], lens["addition"]["label"], lens["members"][0]["label"]),
                         ("Meeting", "Meeting", "Meeting"))
        run = stub("Ann [a1] met Bob [a2].", [])
        fit = T.infer_narrative(self.db, case_id=self.case.id, entry_id=self.theory["id"], link_id=None,
                                user=self.user, generator=run)
        self.assertNotIn("graph_entity", run.calls[0])
        self.assertIn("no name on record", run.calls[0])
        self.assertNotIn("graph_entity", " ".join(c.get("label") or "" for c in fit["citations"]))

    def test_new_theory_from_a_selection(self):
        made = T.new_theory(self.db, case_id=self.case.id, user=self.user, title="Bob is a mule", surface="graph",
                            group={"group_type": "graph_selection", "members": [{"type": "graph_entity", "id": "person:bob"}],
                                   "how": {"filter": {"name": "bob"}}, "words": "Bob"})
        whole = T.reading(self.db, case_id=self.case.id, entry_id=made["entry_id"])
        self.assertEqual(whole["entry"]["entry_type"], "theory")
        self.assertEqual(len(whole["additions"]), 1)

    def test_the_theory_as_its_own_timeline_is_the_union_of_its_additions(self):
        self.add(surface="financial", items=[{"target_type": "financial_transaction", "target_id": str(self.rows[0].id)}])
        self.group("timeline_range", [{"type": "financial_transaction", "id": str(r.id)} for r in self.rows[:2]]
                   + [{"type": "graph_entity", "id": "event:meeting-1"}], {"range": {"start": "2026-01-01"}}, "Jan", "timeline")
        whole = T.union(self.db, case_id=self.case.id, entry_id=self.theory["id"])
        self.assertEqual(whole["member_count"], 3)
        self.assertEqual(whole["dated"], 2)
        self.assertEqual(whole["graph_keys"], ["event:meeting-1"])
        first = next(m for m in whole["members"] if m["id"] == str(self.rows[0].id))
        self.assertEqual(len(first["additions"]), 2)

    def test_a_ledger_row_is_named_by_itself_and_a_graph_event_keeps_its_timeline_date(self):
        grp = self.group("timeline_range", [{"type": "financial_transaction", "id": str(self.rows[0].id)},
                                            {"type": "graph_entity", "id": "event:meeting-1"}],
                         {"range": {"start": "2026-01-01"}}, "Jan", "timeline")
        with mock.patch.object(case_selections, "graph_event_dates",
                               return_value={"event:meeting-1": {"date": "14/06/2022", "name": "Meeting"}}) as dates:
            lens = self.loupe(grp["added_link_ids"][0])
            whole = T.union(self.db, case_id=self.case.id, entry_id=self.theory["id"])
        self.assertEqual(dates.call_args[0][0], str(self.case.id))  # asked of this case's graph only
        row, event = lens["members"]
        self.assertTrue(row["label"].startswith("2026-01-15 · 120.00"), row["label"])
        self.assertNotEqual(row["label"], str(self.rows[0].id))
        self.assertEqual((event["date"], event["date_shown"], event["label"]), ("2022-06-14", "14/06/2022", "Meeting"))
        self.assertEqual(whole["dated"], 2)

    def test_day_first_dates_sort_as_days(self):
        self.assertEqual(case_selections.iso_day("14/06/2022"), "2022-06-14")
        self.assertEqual(case_selections.iso_day("2022-06-14T10:00"), "2022-06-14")
        self.assertIsNone(case_selections.iso_day("June 2022"))

    def test_the_agent_proposes_an_addition_and_a_person_accepts_it_labelled_as_the_models(self):
        from postgres.models.workspace_ai import WorkspaceAIOutput
        from services.agent import workspace_proposals as W
        from services.agent.proposals import agent_origin
        tables = [WorkspaceAIOutput.__table__]
        try:
            from postgres.models.case_context import CaseContext, CaseMandateVersion
            tables[:0] = [CaseMandateVersion.__table__, CaseContext.__table__]
        except ImportError:
            pass
        Base.metadata.create_all(self.engine, tables=tables + [t for t in Base.metadata.sorted_tables
                                                               if t.name in ("agent_proposal_source_opens",)])
        origin = agent_origin(for_name=self.user.name, for_user_id=self.user.id, model="gpt-test")
        proposal = W.propose_link(self.db, case_id=self.case.id, entry_id=self.theory["id"], target_type="evidence",
                                  target_id=str(self.evidence_id), relationship="supports",
                                  why="the statement shows the January payments", citations=[f"txn://{self.rows[0].id}"], origin=origin)
        self.assertEqual(self.reading()["additions"], [])  # nothing is added before a person accepts
        W.accept(self.db, case_id=self.case.id, output_id=proposal["id"], reviewer=self.user)
        row = self.reading()["additions"][0]
        self.assertEqual((row["origin"], row["model"], row["accepted_by"], row["why"]),
                         ("agent", "gpt-test", "Investigator", "the statement shows the January payments"))


class TheoryConversionCarriesItsRecordTests(TheoryAdditionTests):
    """Converting a theory to a finding carries its narratives, labelled as the theory's, and each addition's
    reason, author and cited values as they were (lx-theorycase F)."""

    # The fixture of TheoryAdditionTests, without running its tests a second time here.
    locals().update({name: None for name in dir(TheoryAdditionTests) if name.startswith("test_")})

    def test_converting_carries_each_narrative_labelled_as_the_theorys_and_each_additions_record(self):
        from services.workspace_entry_service import convert_theory_to_finding
        person = self.add(surface="graph", why="the hub", narrative="Ann receives every payment",
                          items=[{"target_type": "graph_entity", "target_id": "person:ann", "target_label": "Ann"}])
        payment = self.add(surface="financial", relationship="contradicts", why="it goes the other way",
                           items=[{"target_type": "financial_transaction", "target_id": str(self.rows[0].id)}])
        T.infer_narrative(self.db, case_id=self.case.id, entry_id=self.theory["id"],
                          link_id=payment["added_link_ids"][0], user=self.user,
                          generator=stub("The payment leaves Ann [m1].", ["m1"]))
        T.infer_narrative(self.db, case_id=self.case.id, entry_id=self.theory["id"], user=self.user,
                          generator=stub("Ann is paid, and one payment runs back [a1][a2].", ["a1", "a2"]))
        cited_before = get_entry(self.db, case_id=self.case.id, entry_id=uuid.UUID(self.theory["id"]))
        cited_before = {l["target_id"]: l["metadata"].get("cited") for l in cited_before["links"]}
        self.rows[0].amount_minor += 1
        self.db.commit()
        entry = get_entry(self.db, case_id=self.case.id, entry_id=uuid.UUID(self.theory["id"]))
        theory_rows = self.db.query(TheoryNarrative).filter_by(entry_id=uuid.UUID(self.theory["id"])).count()
        out = convert_theory_to_finding(self.db, case_id=self.case.id, theory_id=uuid.UUID(self.theory["id"]),
                                        current_user=self.user, expected_version=entry["version"], significance="high")
        finding_id = out["finding"]["id"]
        read = T.reading(self.db, case_id=self.case.id, entry_id=finding_id)
        by_target = {a["target_id"]: a for a in read["additions"]}
        ann = by_target["person:ann"]
        self.assertEqual((ann["why"], ann["added_by"], ann["surface"]), ("the hub", "Investigator", "graph"))
        self.assertEqual(ann["narrative"]["text"], "Ann receives every payment")
        self.assertEqual(ann["narrative"]["words"], "From the theory “Acme pays Ann” · Written by Investigator")
        pay = by_target[str(self.rows[0].id)]
        self.assertEqual((pay["relationship"], pay["why"]), ("contradicts", "it goes the other way"))
        self.assertEqual(pay["narrative"]["words"],
                         "From the theory “Acme pays Ann” · Model reading · stub-model-1 · not confirmed")
        self.assertEqual(pay["narrative"]["origin"], "agent")
        self.assertEqual(read["fit"]["words"], "From the theory “Acme pays Ann” · Model reading · stub-model-1 · not confirmed")
        finding_links = {l["id"] for l in out["finding"]["links"]}
        self.assertTrue(all(c["ref"][5:] in finding_links for c in read["fit"]["citations"]))
        # the values cited by the theory, not the payment as it is now
        copied = {l["target_id"]: l["metadata"].get("cited") for l in out["finding"]["links"]}
        self.assertEqual(copied[str(self.rows[0].id)], cited_before[str(self.rows[0].id)])
        # the theory keeps its own narratives
        self.assertEqual(self.db.query(TheoryNarrative).filter_by(entry_id=uuid.UUID(self.theory["id"])).count(),
                         theory_rows)
        self.assertEqual(person["added"], 1)

    def test_relation_query_group_holds_mixed_items_a_place_and_a_quote(self):
        """lx-overlaps D: a group of any mix from any screen is saved, each member checked against the case."""
        made = case_selections.freeze(
            self.db, case_id=self.case.id, group_type="relation_query", words="Look into how these relate",
            how={"surface": "payment", "extends": None},
            members=[{"type": "financial_transaction", "id": str(self.rows[0].id)},
                     {"type": "financial_transaction", "id": str(self.other_row.id)},
                     {"type": "graph_entity", "id": "person:ann"},
                     {"type": "evidence", "id": str(self.evidence_id), "quote": "  Acme Ltd agreed  "},
                     {"type": "place", "id": "51.5,-0.12,80"}, {"type": "place", "id": "not,a,place"}])
        self.assertEqual((made["member_count"], made["left_out"]), (4, 2))
        group = case_selections.describe(self.db, self.case.id, made["id"])
        quote = [m for m in group["members"] if m["type"] == "evidence"][0]
        self.assertEqual(quote["quote"], "Acme Ltd agreed")
        # the group goes into a theory like any other, as its own link type
        added = self.group("relation_query", [{"type": "graph_entity", "id": "person:ann"},
                                              {"type": "place", "id": "51.5,-0.12,80"}],
                           {"surface": "graph"}, "Ann and a place", "relation")
        self.assertEqual(added["group"]["member_count"], 2)

    def test_other_groups_do_not_take_a_place_or_a_quote(self):
        with self.assertRaises(case_selections.SelectionError):
            case_selections.freeze(self.db, case_id=self.case.id, group_type="graph_selection", words="x", how={},
                                   members=[{"type": "place", "id": "51.5,-0.12,80"}])

    def test_accepting_an_explanation_adds_the_look_as_supports_with_the_model_named_as_its_author(self):
        """lx-overlaps E: a model reading becomes part of a theory only when a person accepts it, and says so."""
        from services.relations import hypotheses as H
        group = case_selections.freeze(self.db, case_id=self.case.id, group_type="relation_query", words="Look into how these relate",
                                       how={}, members=[{"type": "financial_transaction", "id": str(self.rows[0].id)},
                                                        {"type": "graph_entity", "id": "person:ann"}])
        run = RelationRun(case_id=self.case.id, selection_id=uuid.UUID(group["id"]), status="done", result={"candidates": []},
                          hypotheses={"model": "stub-model-1", "items": [
                              {"id": 0, "kind": "routine", "statement": "Routine payments.", "accepted": None},
                              {"id": 1, "kind": "planned_meeting", "statement": "Arranged in advance.", "accepted": None}]})
        self.db.add(run)
        self.db.commit()
        out = H.accept(self.db, case_id=self.case.id, run_id=run.id, number=1, entry_id=self.theory["id"],
                       relationship="supports", user=self.user)
        link = self.db.get(WorkspaceEntryLink, uuid.UUID(out["added_link_ids"][0]))
        self.assertEqual((link.target_type, link.relationship_type), ("relation_query", "supports"))
        addition = link.link_metadata["addition"]
        self.assertEqual((addition["origin"], addition["model"], addition["accepted_by_name"]),
                         ("agent", "stub-model-1", self.user.name))
        self.db.refresh(run)
        self.assertEqual(run.hypotheses["items"][1]["accepted"]["relationship"], "supports")
        self.assertIsNone(run.hypotheses["items"][0]["accepted"])
        with self.assertRaises(H.HypothesisError):
            H.accept(self.db, case_id=self.case.id, run_id=run.id, number=0, entry_id=self.theory["id"],
                     relationship="proves", user=self.user)
        with self.assertRaises(LookupError):
            H.accept(self.db, case_id=self.other_case.id, run_id=run.id, number=0, entry_id=self.theory["id"],
                     relationship="supports", user=self.user)
