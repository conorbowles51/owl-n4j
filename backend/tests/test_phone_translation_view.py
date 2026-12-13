"""lx-transview: English beside a conversation by choice, corrected in bulk, and exported beside the original.

- Showing English is off unless a person turns it on, for the case or one conversation; a conversation's own switch
  outranks the case, and clearing it follows the case again.
- A line edited in place is saved with no typed reason; the machine translation stays as made.
- Find and replace lists every change first, then saves each as a correction; search finds the corrected words.
- A stretch marked reviewed confirms each translation shown, and leaves out (and counts) the rest.
- The PDF prints the original and the English side by side, the corrected English in use, with who corrected it, and
  the machine translation as made.

Invented text only. Needs the PostgreSQL phone template.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.test_phone_translate import ES, ES_EN, FakeChild, _request, world, models  # noqa: F401 (fixtures)

def _user(w):
    with w["engine"].connect() as c:
        r = c.execute(text("SELECT id, name, email FROM users WHERE id = :u"), {"u": w["user"]}).first()
    return SimpleNamespace(id=r.id, name=r.name or "Synthetic Person", email=r.email)


def _translated(w, monkeypatch):
    from services.phone import translate
    FakeChild(monkeypatch)
    for ev in w["evs"][:4]:
        _request(w, ev["event_uid"])
    translate.run_pending(w["engine"])


def test_english_is_off_until_turned_on_and_a_persons_own_switch_outranks_the_case_for_them_only(world):
    from services.phone import translation_view as TV
    w = world
    with w["engine"].begin() as c:
        other = c.execute(text("INSERT INTO users (id, email, name, password_hash, global_role, is_active, created_at, "
                               "updated_at) VALUES (gen_random_uuid(), 'synthetic-viewer@x.test', 'Synthetic Viewer', "
                               "'x', 'user', true, now(), now()) RETURNING id")).scalar()
        assert TV.view(c, w["case"], w["thread"], w["user"])["shown"] is False
        TV.set_case(c, w["case"], True, w["user"])
        v = TV.view(c, w["case"], w["thread"], w["user"])
        assert (v["shown"], v["basis"]) == (True, "case")
        TV.set_own(c, w["case"], w["thread"], False, w["user"])
        v = TV.view(c, w["case"], w["thread"], w["user"])
        assert (v["shown"], v["basis"], v["case"]["shown"]) == (False, "conversation", True)
        assert TV.view(c, w["case"], w["thread"], other)["shown"] is True  # another person still follows the case
        TV.set_own(c, w["case"], w["thread"], True, other)
        TV.set_case(c, w["case"], False, w["user"])  # the case row is one row, updated, never a second one
        assert c.execute(text("SELECT count(*) FROM phone_translation_views WHERE case_id = :c AND user_id IS NULL"),
                         {"c": w["case"]}).scalar() == 1
        TV.set_own(c, w["case"], w["thread"], None, w["user"])
        assert TV.view(c, w["case"], w["thread"], w["user"])["basis"] == "case"
        assert TV.view(c, w["case"], w["thread"], other)["shown"] is True
        assert TV.view(c, w["other"], w["thread"], other)["shown"] is False


def test_each_person_chooses_english_for_every_conversation_and_nobody_else_changes(world):
    """cf-trans C: a person's own choice for every conversation outranks the case default for them only; their
    single-conversation choices are cleared by it; the case default carries a mode; clearing follows the case."""
    from services.phone import translation_view as TV
    w = world
    with w["engine"].begin() as c:
        other = c.execute(text("INSERT INTO users (id, email, name, password_hash, global_role, is_active, created_at, "
                               "updated_at) VALUES (gen_random_uuid(), 'synthetic-reader@x.test', 'Synthetic Reader', "
                               "'x', 'user', true, now(), now()) RETURNING id")).scalar()
        TV.set_case(c, w["case"], None, w["user"], mode="only")
        assert TV.case_setting(c, w["case"])["mode"] == "only"
        assert TV.view(c, w["case"], w["thread"], other)["mode"] == "only"
        TV.set_own(c, w["case"], w["thread"], None, other, mode="off")
        assert TV.set_mine(c, w["case"], "beside", other) == 1  # the one-conversation choice is cleared
        v = TV.view(c, w["case"], w["thread"], other)
        assert (v["mode"], v["basis"], v["mine"]["mode"]) == ("beside", "mine", "beside")
        assert TV.view(c, w["case"], "another chat", other)["mode"] == "beside"
        assert TV.view(c, w["case"], "", other)["basis"] == "mine"
        # the person who set the default still sees it; the case row is untouched by anyone's own choice
        mine = TV.view(c, w["case"], w["thread"], w["user"])
        assert (mine["mode"], mine["basis"]) == ("only", "case")
        assert TV.case_setting(c, w["case"])["mode"] == "only"
        TV.set_own(c, w["case"], w["thread"], None, other, mode="only")  # a single chat still outranks "every"
        assert TV.view(c, w["case"], w["thread"], other)["basis"] == "conversation"
        assert TV.set_mine(c, w["case"], None, other) == 1
        v = TV.view(c, w["case"], w["thread"], other)
        assert (v["mode"], v["basis"], v["mine"]) == ("only", "case", None)
        with pytest.raises(TV.ViewError):
            TV.set_mine(c, w["case"], "sideways", other)


def test_find_and_replace_lists_every_change_then_saves_each_as_a_correction_kept_beside_the_machine(world,
                                                                                                     monkeypatch):
    from services.phone import translate
    from services.phone import translation_view as TV
    from services.search import search as S
    w = world
    _translated(w, monkeypatch)
    user = _user(w)
    with Session(w["engine"]) as db:
        preview = TV.replace(db, case_id=w["case"], thread_key=w["thread"], find="blue package",
                             replacement="green parcel", match_case=False, user=user, apply=False)
        assert (preview["messages"], preview["hits"]) == (1, 1)
        [item] = preview["items"]
        assert item["before"] == " ".join(ES_EN) and item["after"] == ES_EN[0] + " Bring the green parcel."
        db.rollback()
        got = TV.replace(db, case_id=w["case"], thread_key=w["thread"], find="BLUE PACKAGE",
                         replacement="green parcel", match_case=False, user=user, apply=True)
        db.commit()
        assert got["saved"] == 1
    ev = w["evs"][0]["event_uid"]
    with w["engine"].connect() as c:
        t = translate.latest_for(c, w["case"], "message", [ev])[str(ev)]
        assert t["text"] == " ".join(ES_EN)  # the machine translation, as made
        assert t["effective_text"] == ES_EN[0] + " Bring the green parcel."
        assert t["origin"]["state"] == "corrected" and "Replaced" in t["origin"]["words"]
        kind = c.execute(text("SELECT reason_kind FROM adjudications WHERE id = CAST(:d AS uuid)"),
                         {"d": c.execute(text("SELECT correction_decision_id FROM phone_translations WHERE id = "
                                              "CAST(:i AS uuid)"), {"i": t["id"]}).scalar()}).scalar()
        assert str(kind).endswith("standard")
        hits = {g["group"]: g for g in S.search(c, w["case"], "green parcel")["groups"]}
        assert hits["machine_text"]["total"] == 1
        old = {g["group"]: g for g in S.search(c, w["case"], "blue package")["groups"]}
        assert old.get("machine_text", {"total": 0})["total"] == 0  # only the corrected text is searched


def test_find_matches_whole_words_by_default_so_aces_leaves_places_alone():
    """lx-walkfix 2 Dec: on Phone reference 1, 28 of 117 English lines holding 'aces' had it inside another word, so
    fixing 'aces' (Spanish 'haces') would also have turned 'places' into 'pldo'."""
    from services.phone import translation_view as TV
    line = "You aces it? Places, faces. ACES!"
    assert TV._pattern("aces", False).sub("do", line) == "You do it? Places, faces. do!"
    assert TV._pattern("aces", True).sub("do", line) == "You do it? Places, faces. ACES!"
    assert TV._pattern("you aces", False).sub("you do", line) == "you do it? Places, faces. ACES!"
    assert TV._pattern("aces", False, whole_words=False).sub("do", line) == "You do it? Pldo, fdo. do!"
    # an end that is punctuation matches as typed; accented letters count as letters
    assert TV._pattern("aces!", False).sub("do!", "ACES! places!") == "do! places!"
    assert TV._pattern("maña", False).sub("x", "mañana maña") == "mañana x"


def test_find_and_replace_leaves_part_of_a_longer_word_unless_asked(world, monkeypatch):
    from services.phone import translation_view as TV
    w = world
    _translated(w, monkeypatch)
    user = _user(w)
    with Session(w["engine"]) as db:
        whole = TV.replace(db, case_id=w["case"], thread_key=w["thread"], find="age", replacement="X",
                           match_case=False, user=user, apply=False)
        assert (whole["messages"], whole["hits"]) == (0, 0)  # only inside "package"
        part = TV.replace(db, case_id=w["case"], thread_key=w["thread"], find="age", replacement="X",
                          match_case=False, user=user, apply=False, whole_words=False)
        assert (part["messages"], part["hits"]) == (1, 1)
        assert part["items"][0]["after"].endswith("Bring the blue packX.")


def test_a_find_with_no_words_is_refused(world):
    from services.phone import translation_view as TV
    with Session(world["engine"]) as db, pytest.raises(TV.ViewError):
        TV.replace(db, case_id=world["case"], thread_key=world["thread"], find="  ", replacement="x",
                   match_case=False, user=_user(world), apply=False)


def test_a_stretch_marked_reviewed_confirms_each_shown_translation_and_counts_the_rest(world, monkeypatch):
    from services.phone import translation_view as TV
    w = world
    _translated(w, monkeypatch)
    with w["engine"].connect() as c:
        rows = TV.thread_translations(c, w["case"], w["thread"])
    ids = [m["translation"]["id"] for m in rows if m["translation"]]
    with Session(w["engine"]) as db:
        got = TV.confirm_many(db, case_id=w["case"], translation_ids=ids + [ids[0]], user=_user(w))
        db.commit()
    # only the Spanish was translated (no Portuguese model here); the other results are not translations
    assert got["asked"] == len(ids) == 4 and got["marked"] == 1 and got["left_out"]["not_current"] == 3
    with w["engine"].connect() as c:
        rows = TV.thread_translations(c, w["case"], w["thread"])
    states = [m["translation"]["origin"]["state"] for m in rows if m["translation"]
              and m["translation"]["outcome"] == "translated"]
    assert states == ["confirmed"]


def test_the_pdf_prints_the_corrected_english_beside_the_original_with_who_and_the_machine_text(world, monkeypatch):
    pytest.importorskip("weasyprint")
    from services.phone import translate
    from tests.test_phone_exports import _export
    w = world
    _translated(w, monkeypatch)
    ev = w["evs"][0]["event_uid"]
    with w["engine"].connect() as c:
        t = translate.latest_for(c, w["case"], "message", [ev])[str(ev)]
    with Session(w["engine"]) as db:
        translate.correct(db, case_id=w["case"], translation_id=t["id"], text="Synthetic corrected English.",
                          reason="Synthetic reason", user=_user(w))
        db.commit()
    state, _, txt = _export(w)
    words = " ".join(txt.split())
    assert "Synthetic corrected English." in words
    assert "Corrected by " in words and "Synthetic reason" in words
    assert "Machine translation from Spanish, as made: " + " ".join(ES_EN) in words
    assert ("1 English translation is printed beside its original: 1 corrected by a person. Each says who made it. "
            "A corrected line is marked \u270e and listed at the end with who corrected it, when, and the machine "
            "translation as it was made.") in words
    assert words.index(ES.split()[0]) < words.index("Synthetic corrected English.")
    # the line carries the pencil and its number; the list at the end keeps who, why and the machine's English
    assert "\u270e Corrected by %s; correction 1 at the end." % _user(w).name in words
    assert words.index("Corrections to the English") < words.index("Machine translation from Spanish, as made:")


def test_each_export_language_prints_what_it_says_with_the_same_counts(world, monkeypatch):
    """cf-trans D: the original only, the English only, both side by side, or both in two sections. Every one
    covers the same rows and states the same counts; a correction prints as the corrected English with its pencil,
    and the original only says the English it leaves out."""
    pytest.importorskip("weasyprint")
    from services.phone import translate
    from services.phone.exports import jobs
    from tests.test_phone_exports import _export
    w = world
    _translated(w, monkeypatch)
    ev = w["evs"][0]["event_uid"]
    with w["engine"].connect() as c:
        t = translate.latest_for(c, w["case"], "message", [ev])[str(ev)]
    with Session(w["engine"]) as db:
        translate.correct(db, case_id=w["case"], translation_id=t["id"], text="Synthetic corrected English.",
                          reason="Synthetic reason", user=_user(w))
        db.commit()
    got = {}
    for lang in ("original", "english", "both", "sections"):
        state, _, txt = _export(w, language=lang)
        got[lang] = (state["counts"], " ".join(txt.split()))
    totals = {lang: (c["total"], c["messages"], c["machine_translations"]) for lang, (c, _) in got.items()}
    assert len(set(totals.values())) == 1, totals
    assert {lang: c["language"] for lang, (c, _) in got.items()} == {l: l for l in got}
    first = ES.split()[0]
    orig = got["original"][1]
    assert first in orig and "Synthetic corrected English." not in orig and "\u270e" not in orig
    assert "English translations kept in Loupe for these messages are not printed" in orig or \
        "English translation kept in Loupe for these messages is not printed" in orig
    eng = got["english"][1]
    assert "Synthetic corrected English." in eng and "printed in place of" in eng
    assert ES not in eng  # the corrected message prints its English in place of the original
    assert "Corrections to the English" in eng
    both = got["both"][1]
    assert both.index(first) < both.index("Synthetic corrected English.") and "ORIGINAL" in both.upper()
    sec = got["sections"][1]
    assert sec.count("Synthetic corrected English.") >= 1
    assert sec.index("Original") < sec.index("English translation", sec.index("Original"))
    # the original section comes first: the Spanish of the corrected message before its English
    assert sec.index(first, sec.index("Original")) < sec.index("Synthetic corrected English.")
    with w["engine"].begin() as c, pytest.raises(jobs.ExportError):
        jobs.create(c, case_id=w["case"], user_id=w["user"], fmt="pdf", source="stream",
                    filter_body={"zone": {"mode": "case"}}, options={"language": "klingon"})


def test_the_pdf_page_style_formats_so_an_export_is_drawn_at_all():
    """Every percent sign in the page style is escaped: one bare "18%" failed every phone PDF export."""
    from services.phone.exports import pdf
    css = pdf.CSS % {"page": "letter", "chain": pdf.FAMILY_CHAIN}
    assert "margin-left: 18%;" in css and "width: 100%;" in css


def test_the_export_thread_starts_with_the_worker_not_after_its_first_pass(monkeypatch):
    """An export asked for after a restart waited for the first pass to end (over 45 minutes on 2 Dec)."""
    import threading

    from services.phone import sweep
    from services.phone.exports import jobs
    order, stop = [], threading.Event()
    monkeypatch.setitem(sweep._hooks, "at_start", [])
    monkeypatch.setitem(sweep._hooks, "after_pass", [])
    monkeypatch.setattr(jobs, "start_worker", lambda engine: order.append("exports"))
    jobs.install()
    monkeypatch.setattr(sweep, "seed_registry", lambda engine: order.append("seed"))
    monkeypatch.setattr(sweep, "purge_leftovers", lambda engine: None)

    def one_pass(engine):
        order.append("pass")
        stop.set()
        return []
    monkeypatch.setattr(sweep, "run_pass", one_pass)
    sweep.sweep_forever(stop, lambda: object())
    assert order[:3] == ["exports", "seed", "pass"]
