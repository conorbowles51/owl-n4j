"""Guidance settings (lx-guide): a person's choice follows them; the case default applies until they choose."""
from __future__ import annotations

import uuid

import pytest

from services import guidance


def test_guidance_is_on_with_no_choice_and_no_case_default():
    out = guidance.resolve([], None)
    assert out == {"guidance": "on", "source": "default", "case_default": None, "tips_off": [], "tours": {},
                   "history_collapsed": False, "seen": [], "auto_day": None, "assigned": {}}


def test_a_case_default_of_off_applies_until_the_person_chooses():
    assert guidance.resolve([], "off")["guidance"] == "off"
    assert guidance.resolve([], "off")["source"] == "case"
    own = guidance.resolve(["guide:on"], "off")
    assert (own["guidance"], own["source"]) == ("on", "user")
    assert guidance.resolve(["guide:off"], None)["guidance"] == "off"


def test_tours_and_hidden_tips_are_read_from_marks():
    out = guidance.resolve(["guide:tip_off:after-upload", "guide:tour:graph:skipped", "guide:tour:graph:step:2",
                            "guide:tour:map:done", "guide:tour:map:step:x"], None)
    assert out["tips_off"] == ["after-upload"]
    assert out["tours"] == {"graph": {"state": "skipped", "step": 2}, "map": {"state": "done"}}


def test_shared_tips_seen_and_the_last_auto_tour_day_are_read_from_marks():
    """lx-guidequiet B, C: a shared tip shows once; at most one tour opens by itself a day."""
    out = guidance.resolve(["guide:seen:history", "guide:auto_day:2026-12-01", "guide:auto_day:2026-11-30",
                            "guide:auto_day:bad"], None)
    assert out["seen"] == ["history"]
    assert out["auto_day"] == "2026-12-01"


@pytest.mark.parametrize("day", ["", "1 Dec", "2026-12-1", "2026-12-01x"])
def test_a_day_that_is_not_a_date_is_refused(day):
    with pytest.raises(guidance.GuidanceError):
        guidance.set_auto_day(None, uuid.uuid4(), day)


@pytest.mark.parametrize("bad", ["", "Graph", "a:b", "x" * 41, "../x"])
def test_names_outside_the_pattern_are_refused(bad):
    with pytest.raises(guidance.GuidanceError):
        guidance._name(bad)


# Database round trips (a scratch PostgreSQL at the alembic head; skipped without one).
from tests.phone_pg import fresh_engine, make_case, needs_template  # noqa: E402
from sqlalchemy import text  # noqa: E402


def _person(c, email):
    uid = uuid.uuid4()
    c.execute(text("INSERT INTO users (id, email, name, password_hash, global_role, is_active) VALUES "
                   "(:i, :e, 'Synthetic', 'x', 'guest', true)"), {"i": uid, "e": email})
    return uid


@needs_template
def test_turning_guidance_off_is_kept_for_that_person_only_and_phone_marks_are_unchanged():
    from services.phone import job_list
    with fresh_engine() as engine:
        with engine.begin() as c:
            me, them = _person(c, "a@synthetic.invalid"), _person(c, "b@synthetic.invalid")
            job_list.set_mark(c, me, "first_phone_card_seen")
            guidance.set_guidance(c, me, "off")
        with engine.begin() as c:  # a new session: the choice is still there
            assert guidance.read(c, me)["guidance"] == "off"
            assert guidance.read(c, them)["guidance"] == "on"
            assert list(job_list.marks(c, me)) == ["first_phone_card_seen"]
            assert guidance.set_guidance(c, me, "on")["guidance"] == "on"
            assert guidance.read(c, me)["source"] == "user"


@needs_template
def test_a_tour_resumes_at_its_step_and_show_again_brings_it_back():
    with fresh_engine() as engine:
        with engine.begin() as c:
            me = _person(c, "a@synthetic.invalid")
            guidance.set_tour(c, me, "graph", step=1)
            out = guidance.set_tour(c, me, "graph", step=2, state="skipped")
            assert out["tours"]["graph"] == {"state": "skipped", "step": 2}
            assert guidance.set_tour(c, me, "graph", state="done")["tours"]["graph"]["state"] == "done"
            guidance.hide_tip(c, me, "after-merge")
            guidance.mark_seen(c, me, "history")
            c.execute(text("INSERT INTO phone_user_marks (user_id, mark) VALUES (:u, 'first_phone_card_seen')"),
                      {"u": str(me)})
            guidance.set_auto_day(c, me, "2026-11-30")
            out = guidance.set_auto_day(c, me, "2026-12-01")
            assert (out["seen"], out["auto_day"]) == (["history"], "2026-12-01")
            assert c.execute(text("SELECT count(*) FROM phone_user_marks WHERE user_id = :u AND mark LIKE "
                                  "'guide:auto_day:%'"), {"u": str(me)}).scalar() == 1
            out = guidance.show_tips_again(c, me)
            assert out["tours"] == {} and out["tips_off"] == [] and out["seen"] == [] and out["auto_day"] is None
            assert c.execute(text("SELECT count(*) FROM phone_user_marks WHERE user_id = :u AND mark = "
                                  "'first_phone_card_seen'"), {"u": str(me)}).scalar() == 0


@needs_template
def test_the_case_default_reaches_everyone_who_has_not_chosen():
    with fresh_engine() as engine:
        with engine.begin() as c:
            admin, member = _person(c, "a@synthetic.invalid"), _person(c, "b@synthetic.invalid")
            case = make_case(c)
            guidance.set_case_default(c, case, "off", admin)
            assert guidance.read(c, member, case)["guidance"] == "off"
            guidance.set_guidance(c, member, "on")
            assert guidance.read(c, member, case)["guidance"] == "on"
            guidance.set_case_default(c, case, None, admin)
            assert guidance.read(c, admin, case)["case_default"] is None


@needs_template
def test_start_here_counts_what_a_new_case_has():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            out = guidance.start_counts(c, case)
            assert out == {"unavailable": [], "files": 0, "unprocessed": 0, "phones": 0, "payments": 0, "theories": 0}


def test_a_guide_made_for_a_person_is_read_from_marks():
    out = guidance.resolve(["guide:assigned:field-test:main:c1", "guide:assigned:field-test:money:c2",
                            "guide:assigned:field-test"], None)
    assert out["assigned"] == {"field-test": {"main": "c1", "money": "c2"}}


@needs_template
def test_a_guide_is_assigned_only_to_a_member_and_only_on_synthetic_cases():
    from services import guidance_assign
    with fresh_engine() as engine:
        with engine.begin() as c:
            me, other = _person(c, "tester@synthetic.invalid"), _person(c, "b@synthetic.invalid")
            main, money, real = make_case(c), make_case(c), make_case(c)
            for case, title in ((main, "Field test (synthetic)"), (money, "Copy (Synthetic)"), (real, "A matter")):
                c.execute(text("UPDATE cases SET title = :t WHERE id = :c"), {"t": title, "c": str(case)})
                c.execute(text("DELETE FROM case_memberships WHERE case_id = :c"), {"c": str(case)})
            give = lambda cases: guidance_assign.assign(c, "TESTER@synthetic.invalid", "field-test", cases)  # noqa: E731
            with pytest.raises(guidance_assign.AssignRefused, match="not a member"):
                give({"main": str(main), "money": str(money)})
            for case in (main, money, real):
                c.execute(text("INSERT INTO case_memberships (case_id, user_id, membership_role, permissions, added_by_user_id) "
                               "VALUES (:c, :u, 'collaborator', '{}'::jsonb, :u)"), {"c": str(case), "u": str(me)})
            with pytest.raises(guidance_assign.AssignRefused, match="synthetic"):
                give({"main": str(main), "money": str(real)})
            assert guidance.read(c, me)["assigned"] == {}
            give({"main": str(main), "money": str(money)})
            assert guidance.read(c, me)["assigned"] == {"field-test": {"main": str(main), "money": str(money)}}
            assert guidance.read(c, other)["assigned"] == {}
            # "Show tips and tours again" brings the tour back and keeps the assignment
            guidance.set_tour(c, me, "field-test", step=3, state="skipped")
            out = guidance.show_tips_again(c, me)
            assert out["tours"] == {} and out["assigned"]["field-test"]["main"] == str(main)
            assert give({})["assigned"] == {}
