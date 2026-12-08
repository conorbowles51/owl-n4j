"""02-U10 (U-backend for 07 J-7): suggestions and identity decisions (02 sections 8.7, 8.8). Synthetic phones only."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from postgres.models.enums import AdjudicationDecision, AdjudicationSubject
from postgres.models.financial import _ADJUDICATION_DECISIONS, _ADJUDICATION_SUBJECTS
from services import manual_changes
from services.financial.decisions import Actor
from services.phone import identities, identity_decisions as idd, readings, registry, sweep
from tests.phone_pg import fresh_engine, make_case, needs_template
from tests.test_phone_identities import _call, _contact, _phone
from tests.test_phone_mappings import CALL, hooks, write  # noqa: F401 (fixture)

A, B, C = "phone:+12025550143", "phone:+12025550144", "phone:+12025550145"


@pytest.fixture
def people(hooks, tmp_path, monkeypatch):
    write(str(hooks), CALL)
    identities.install()
    readings.install()
    monkeypatch.setattr(manual_changes, "INBOX", tmp_path / "inbox.jsonl")
    return hooks


def _card(top, name, *numbers):
    from tests.phone_pg import fld, model, refs
    card = model("Contact", [fld("Name", ("String", name)), refs("Entries", *[top + 1 + i for i in range(len(numbers))])])
    recs = [(top, None, top, card)]
    for i, n in enumerate(numbers):
        recs.append((top + 1 + i, top, top, model("PhoneNumber", [fld("Value", ("String", n))])))
    return recs, []


def _setup(engine, parts_a, parts_b=None):
    with engine.begin() as c:
        registry.apply_seed(c)
        case = make_case(c)
        exts = [_phone(c, case, parts_a)]
        if parts_b:
            exts.append(_phone(c, case, parts_b))
        uid, email = c.execute(text("SELECT u.id, u.email FROM users u JOIN cases k ON k.owner_user_id = u.id WHERE "
                                    "k.id = :c"), {"c": case}).one()
    for e in exts:
        assert sweep.interpret_one(engine, e)["status"] == "done"
    return case, exts, Actor(name="Synthetic Reviewer", email=email, user_id=uid), uid


def _user(db, uid):
    from postgres.models.user import User
    return db.get(User, uid)


@needs_template
def test_names_alone_are_a_faint_suggestion_and_a_shared_card_is_moderate(people):
    with fresh_engine() as engine:
        # the same saved name for two different numbers on two phones: listed, faint, saying it is the name only
        # (Neil 2026-11-04: no cutoff hides a match; the old rule listed nothing)
        case, _, _, _ = _setup(engine, [_contact(0, "Same Name", "+12025550143")],
                               [_contact(0, "Same Name", "+12025550144")])
        with engine.begin() as c:
            idd.compute_suggestions(c, case)
            s = idd.suggestions(c, case)
        assert len(s) == 1 and [i["identity_key"] for i in s[0]["identities"]] == [A, B]
        assert [r["reason"] for r in s[0]["reasons"]] == ["name_only"] and s[0]["score"] == 0.1
        assert s[0]["level"] == "faint"
        assert "the same name only: nothing else links them" in s[0]["strength_reasons"]["match"]
        assert s[0]["strength_reasons"]["substantiation"] == ["no source beyond a saved name"]
    with fresh_engine() as engine:
        case, _, _, _ = _setup(engine, [_card(0, "Synthetic Two", "+12025550143", "+12025550144")])
        with engine.begin() as c:
            idd.compute_suggestions(c, case)
            s = idd.suggestions(c, case)
        assert len(s) == 1 and [i["identity_key"] for i in s[0]["identities"]] == [A, B]
        assert [r["reason"] for r in s[0]["reasons"]] == ["same_card"] and s[0]["score"] == 0.6
        assert s[0]["level"] == "moderate"


@needs_template
def test_name_support_needs_a_name_seen_away_from_the_shared_card(people):
    with fresh_engine() as engine:
        # the shared card's own name on both numbers is not support; the same name on two other cards is
        case, _, _, _ = _setup(engine, [_card(0, "Synthetic Two", "+12025550143", "+12025550144"),
                                        _contact(10, "Synthetic Pat", "+12025550143"),
                                        _contact(12, "Synthetic Pat", "+12025550144")])
        with engine.begin() as c:
            idd.compute_suggestions(c, case)
            s = idd.suggestions(c, case)
        assert [r["reason"] for r in s[0]["reasons"]] == ["same_card", "name_support"] and s[0]["score"] == 0.64


@needs_template
def test_link_then_unlink_restores_and_both_decisions_are_in_order(people):
    with fresh_engine() as engine:
        case, _, actor, uid = _setup(engine, [_card(0, "Synthetic Two", "+12025550143", "+12025550144")])
        with Session(engine) as db:
            rev = idd.links_revision(db.connection(), [db.connection().execute(text(
                "SELECT id FROM phone_identities WHERE identity_key = :k AND case_id = :c"), {"k": A, "c": case}).scalar()])
            out = idd.decide(db, case_id=case, decision="link_phone_identity", identity_keys=[A], actor=actor,
                             user=_user(db, uid), new_person_name="Synthetic Person",
                             reasons_shown=[{"reason": "same_card"}], expected_revision=rev)
            db.commit()
        with Session(engine) as db:
            with pytest.raises(idd.IdentityDecisionError, match="reason in your own words"):
                idd.decide(db, case_id=case, decision="unlink_phone_identity", identity_keys=[A], actor=actor,
                           user=_user(db, uid))
            db.rollback()
            idd.decide(db, case_id=case, decision="unlink_phone_identity", identity_keys=[A], actor=actor,
                       user=_user(db, uid), reason="linked to the wrong person")
            db.commit()
        with engine.connect() as c:
            hist = c.execute(text(
                "SELECT a.decision, a.reason_kind, a.actor_name, a.subject_sequence, a.reason FROM adjudications a JOIN "
                "phone_identities i ON i.id = a.subject_id WHERE i.identity_key = :k AND i.case_id = :c ORDER BY "
                "a.subject_sequence"), {"k": A, "c": case}).fetchall()
            assert [(h[0], h[1], h[2], h[3]) for h in hist] == [
                ("link_phone_identity", "standard", "Synthetic Reviewer", 1),
                ("unlink_phone_identity", "typed", "Synthetic Reviewer", 2)]
            assert hist[0][4] == "Linked on the review screen after seeing: listed together on one contact card"
            assert idd.standard_link_reason([{"reason": "same_card"}], "dossier") == (
                "Linked on Phone identities in Dossiers after seeing: listed together on one contact card")
            assert idd.standard_link_reason([], "number_switching") == "Linked on Number switching"
            assert c.execute(text("SELECT count(*) FROM phone_identity_links WHERE case_id = :c"), {"c": case}).scalar() == 0
            assert c.execute(text("SELECT count(*) FROM case_profiles WHERE id = :d"), {"d": out["dossier_id"]}).scalar() == 1
            feed = c.execute(text("SELECT kind FROM manual_changes WHERE case_id = :c"), {"c": case}).fetchall()
            assert feed == [("phone_identity",), ("phone_identity",)]  # one feed line per action


@needs_template
def test_a_number_change_links_both_sides_with_its_reason_and_leaves_an_existing_link(people):
    """05 16c.4: the row's action is one decision per side, under the person, with the standard reason; a side
    already on that person writes nothing."""
    with fresh_engine() as engine:
        case, _, actor, uid = _setup(engine, [_card(0, "Synthetic Two", "+12025550143", "+12025550144")])
        with Session(engine) as db:
            ids = [r[0] for r in db.connection().execute(text(
                "SELECT id FROM phone_identities WHERE identity_key = ANY(:k) AND case_id = :c"), {"k": [A, B], "c": case})]
            rev = idd.links_revision(db.connection(), ids)
            out = idd.decide(db, case_id=case, decision="link_phone_identity", identity_keys=[A, B], actor=actor,
                             user=_user(db, uid), new_person_name="Synthetic Person",
                             reasons_shown=[{"reason": "number_change"}], expected_revision=rev)
            db.commit()
            assert len(out["decisions"]) == 2
            again = idd.decide(db, case_id=case, decision="link_phone_identity", identity_keys=[A, B], actor=actor,
                               user=_user(db, uid), dossier_id=out["dossier_id"], reasons_shown=[{"reason": "number_change"}])
            db.commit()
            assert again["decisions"] == []
        with engine.connect() as c:
            words = {r[0] for r in c.execute(text(
                "SELECT a.reason FROM adjudications a JOIN phone_identities i ON i.id = a.subject_id WHERE i.case_id = :c"),
                {"c": case})}
            assert words == {"Linked on the review screen after seeing: a possible number change, one stopping as the "
                             "other starts"}


@needs_template
def test_a_rejected_pair_is_not_suggested_again(people):
    with fresh_engine() as engine:
        # A is on one card with B and on another with C: two suggestions; rejecting A-B leaves A-C open
        case, _, actor, uid = _setup(engine, [_card(0, "Synthetic Two", "+12025550143", "+12025550144"),
                                              _card(10, "Synthetic Other", "+12025550143", "+12025550145")])
        with engine.begin() as c:
            idd.compute_suggestions(c, case)
            assert len(idd.suggestions(c, case)) == 2
        with Session(engine) as db:
            idd.decide(db, case_id=case, decision="reject_phone_identity_link", identity_keys=[A], actor=actor,
                       user=_user(db, uid), target_identity_key=B)
            db.commit()
        with engine.begin() as c:
            idd.compute_suggestions(c, case)
            assert [[i["identity_key"] for i in s["identities"]] for s in idd.suggestions(c, case)] == [[A, C]]
            assert sorted(r[0] for r in c.execute(text(
                "SELECT state FROM phone_identity_suggestions WHERE case_id = :c"), {"c": case})) == ["open", "rejected"]
            assert idd.decided_count(c, case) == 1  # "1 of 2 decided" (07 J-7)
            assert c.execute(text("SELECT count(*) FROM manual_changes WHERE case_id = :c AND kind = 'phone_identity'"),
                             {"c": case}).scalar() == 1  # one feed line for the rejection


@needs_template
def test_split_writes_one_decision_per_identity_in_one_transaction_and_a_stale_revision_is_refused(people):
    with fresh_engine() as engine:
        case, _, actor, uid = _setup(engine, [_card(0, "Synthetic Three", "+12025550143", "+12025550144",
                                                    "+12025550145")])
        with Session(engine) as db:
            out = idd.decide(db, case_id=case, decision="link_phone_identity", identity_keys=[A, B, C], actor=actor,
                             user=_user(db, uid), new_person_name="Synthetic Person")
            db.commit()
        assert len(out["decisions"]) == 3
        with Session(engine) as db:
            stale = idd.links_revision(db.connection(), [])
            with pytest.raises(idd.StaleRevision, match="Someone else changed this person"):
                idd.decide(db, case_id=case, decision="split", identity_keys=[A, B], actor=actor, user=_user(db, uid),
                           reason="two people share this card", expected_revision=stale)
            db.rollback()
        with Session(engine) as db:
            ids = [r[0] for r in db.connection().execute(text(
                "SELECT id FROM phone_identities WHERE case_id = :c AND identity_key = ANY(:k) ORDER BY id"),
                {"c": case, "k": [A, B]})]
            out = idd.decide(db, case_id=case, decision="split", identity_keys=[A, B], actor=actor, user=_user(db, uid),
                             reason="two people share this card", expected_revision=idd.links_revision(db.connection(), ids))
            db.commit()
        with engine.connect() as c:
            rows = c.execute(text("SELECT decision, reason, xmin::text FROM adjudications WHERE id = ANY(CAST(:d AS uuid[]))"),
                             {"d": out["decisions"]}).fetchall()
            assert len(rows) == 2 and {r[0] for r in rows} == {"unlink_phone_identity"}
            assert len({r[2] for r in rows}) == 1  # written by one transaction
            assert {r[1] for r in rows} == {"two people share this card"}
            left = c.execute(text("SELECT i.identity_key FROM phone_identity_links l JOIN phone_identities i ON i.id = "
                                  "l.identity_id WHERE l.case_id = :c"), {"c": case}).fetchall()
            assert left == [(C,)]
            # one feed line per action: the link of three, then the split of two
            assert c.execute(text("SELECT count(*) FROM manual_changes WHERE case_id = :c AND kind = 'phone_identity'"),
                             {"c": case}).scalar() == 2


def test_every_phone_decision_and_subject_is_in_the_constraint():
    for d in AdjudicationDecision:
        assert "'%s'" % d.value in _ADJUDICATION_DECISIONS, d
        assert len(d.value) <= 48
    for s in AdjudicationSubject:
        assert "'%s'" % s.value in _ADJUDICATION_SUBJECTS, s
        assert len(s.value) <= 24


@needs_template
def test_the_decisions_migration_round_trips():
    backend = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with fresh_engine() as engine:
        url = engine.url.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)
        env = dict(os.environ, DATABASE_URL=url)
        alembic = [sys.executable, "-m", "alembic"]
        for step in (["downgrade", "20261102_phone_identities"], ["upgrade", "head"]):
            r = subprocess.run(alembic + step, cwd=backend, env=env, capture_output=True, text=True, timeout=300)
            assert r.returncode == 0, r.stderr[-2000:]
        with engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'adjudications' "
                                  "AND column_name = 'reason_kind'")).scalar() == 1


def test_strength_rule_lists_every_score_on_the_one_scale():
    """A 0.45 suggestion is weak, not dropped; the levels are the app's one scale (services.match_strength)."""
    from services.match_strength import LEVELS
    from services.phone_analysis.money_pairings import LEVELS as PHONE_LEVELS
    assert LEVELS == PHONE_LEVELS == ("strong", "moderate", "weak", "faint")
    r = lambda k, w, phones=(): {"reason": k, "weight": w, "records": [], "record_count": 1, "phones": list(phones)}
    assert idd.strength(0.45, [r("owner_accounts", 0.45)])[0] == "weak"
    assert idd.strength(0.6, [r("same_card", 0.6, ["P1"])])[0] == "moderate"
    assert idd.strength(0.8, [r("same_card", 0.8, ["P1", "P2"])])[0] == "strong"
    assert idd.strength(0.9, [r("dossier_contact", 0.9)])[0] == "moderate"  # one source only
    assert idd.strength(0.1, [r("name_only", 0.1)])[0] == "faint"
    # nothing in the module drops a suggestion on its score
    import inspect
    assert "< THRESHOLD" not in inspect.getsource(idd)


@needs_template
def test_suggestions_are_stored_when_a_phone_is_read_and_when_a_dossier_contact_changes(people):
    """lx-demo F26 (10 Nov 2026): a dossier opened before Phone review was told 0 suggested identities, because
    suggestions were computed only when Phone review was opened."""
    from unittest.mock import patch
    from postgres.models.user import User
    from services import dossier_service
    with fresh_engine() as engine:
        case, _, _, owner = _setup(engine, [_contact(0, "Same Name", "+12025550143")],
                                   [_contact(0, "Same Name", "+12025550144")])
        with engine.connect() as c:  # no review route has run: the reading itself stored the suggestion
            s = idd.suggestions(c, case)
        assert len(s) == 1 and [r["reason"] for r in s[0]["reasons"]] == ["name_only"]
        with Session(engine) as db, \
                patch.object(dossier_service, "check_case_access", return_value=(None, None)), \
                patch.object(dossier_service, "get_case_if_allowed", return_value=None), \
                patch.object(dossier_service, "_case_member_ids", return_value=set()):
            user = db.get(User, owner)
            dossier = dossier_service.create_dossier(db, case_id=case, user=user, data={"display_name": "Synthetic"})
            dossier_service.update_dossier(db, dossier_id=__import__("uuid").UUID(dossier["id"]), user=user,
                                           data={"contacts": [{"kind": "phone", "value": "+12025550143"}]})
        with engine.connect() as c:
            s = idd.suggestions(c, case)
        assert [(r["reason"], x["dossier_id"] == dossier["id"]) for x in s for r in x["reasons"]
                if r["reason"] == "dossier_contact"] == [("dossier_contact", True)]


def test_an_app_handle_names_its_app_whichever_record_keyed_it():
    # task walk 8 Dec (T06): Demo PH4's contact card keys a Telegram handle under the phone's contacts list, the
    # Telegram chat keys the same handle under Telegram; both must read as one app and one handle
    assert idd.app_handle("app:phone:telegram:@tk_nights") == ("telegram", "tk_nights", "card")
    assert idd.app_handle("app:telegram:id:@tk_nights") == ("telegram", "tk_nights", "account")
    assert idd.app_handle("app:telegram:username:TK_Nights") == ("telegram", "tk_nights", "account")
    assert idd.app_handle("app:phone:id:@tk_nights") is None  # no word names the app
    assert idd.app_handle("app:telegram:id:@t") is None  # too short to name one account
    # display names are not accounts (live 8 Dec: thousands of WhatsApp push/business name pairs on real cases)
    assert idd.app_handle("app:whatsapp:push-name:Mary") is None
    assert idd.app_handle("app:whatsapp:business-name:Mary") is None
    assert idd.app_handle("app:tiktok:unique-id:angel.garcia702") is None
    assert idd.app_handle("phone:+12025550143") is None


@needs_template
def test_one_handle_keyed_twice_in_one_app_is_a_moderate_suggestion(people):
    with fresh_engine() as engine:
        case, _, _, _ = _setup(engine, [_contact(0, "Synthetic Pat", "+12025550143")])
        with engine.begin() as c:
            for key, value in (("app:phone:telegram:@syn_nights", "@syn_nights"),
                               ("app:telegram:id:@syn_nights", "@syn_nights"),
                               ("app:signal:id:@syn_nights", "@syn_nights"),
                               ("app:whatsapp:push-name:syn_nights", "syn_nights"),
                               ("app:whatsapp:business-name:syn_nights", "syn_nights")):
                c.execute(text("INSERT INTO phone_identities (id, case_id, identity_key, kind, subkind, value_normalised, "
                               "value_display, sighting_count, phone_count) VALUES (gen_random_uuid(), :c, :k, "
                               "'app_user', 'id', :v, :v, 1, 1)"), {"c": case, "k": key, "v": value})
            idd.compute_suggestions(c, case)
            s = [x for x in idd.suggestions(c, case) if any("syn_nights" in i["identity_key"] for i in x["identities"])]
        # the two Telegram keys pair; the Signal account (another app) and the WhatsApp display names do not
        assert len(s) == 1
        assert [i["identity_key"] for i in s[0]["identities"]] == ["app:phone:telegram:@syn_nights",
                                                                   "app:telegram:id:@syn_nights"]
        assert [r["reason"] for r in s[0]["reasons"]] == ["same_handle"] and s[0]["score"] == 0.8
        assert s[0]["level"] == "moderate"
        assert "the same handle in the same app" in s[0]["strength_reasons"]["match"]


@needs_template
def test_between_counts_the_undecided_joins_that_name_either_person(people):
    from services.phone import person_across as PA
    with fresh_engine() as engine:
        case, _, _, _ = _setup(engine, [_card(0, "Synthetic Two", "+12025550143", "+12025550144")])
        with engine.begin() as c:
            idd.compute_suggestions(c, case)
            # the shared card's suggestion (moderate) names A and B; nothing names C
            assert PA.pending_joins(c, case, [A]) == 1
            assert PA.pending_joins(c, case, [B, C]) == 1
            assert PA.pending_joins(c, case, [C]) == 0
            assert PA.pending_joins(c, case, []) == 0


def test_a_name_alone_is_not_suggested_between_identities_a_stronger_reason_already_joins():
    # task walk 8 Dec (Demo): @dee_o28 is keyed twice; one key shares a contact card with +1 410-555-0141, the dossier
    # lists that number, and the other key was still told "the same name only (nothing else links them)" with both
    rule = {"reason": "x", "weight": 0.6, "records": [], "record_count": 0, "phones": []}
    found = {(("card", "num"), None): [rule], (("account", "card"), None): [rule], (("num",), "d1"): [rule]}
    names = {k: {"dee"} for k in ("card", "account", "num", "other")}
    rows = idd.name_only_rows(dict.fromkeys(names), names, found, {}, set(), {"d1": "dee"})
    pairs = sorted(tuple(r["ids"]) + ((r["dossier"],) if r["dossier"] else ()) for r in rows)
    assert ("account", "num") not in pairs and ("account", "d1") not in pairs and ("card", "d1") not in pairs
    # an identity nothing else joins is still listed, faint, by its name
    assert ("account", "other") in pairs and ("other", "d1") in pairs
