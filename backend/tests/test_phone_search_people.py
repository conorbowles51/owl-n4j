"""Search every phone and Between two people (pd-search, designs Search.dc.html and Between.dc.html).

- A message found through its English is a message, counted once, its English and the match carried with it
  (UXP-04: it was filed under "Text read from photos and audio"); a stale or unfinished translation finds nothing.
- Each message hit says who wrote to whom, and carries its words when the match is elsewhere (UXP-03).
- A name finds the person with how each phone saves them, even when every phone saves them the same way.
- Between: the picker's "most in touch" count is the count the conversation opens with; each phone's missing contacts
  open as their own list.
- A time at the edge of the calendar no longer fails the whole search.

Invented data only: 555 numbers and made-up names and text.
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from services.phone import between as BW
from services.phone import fold as F
from services.phone import person_across as PA
from services.search import phone_search as P
from services.search import search as S
from tests.phone_pg import fresh_engine, make_case, needs_template
from tests.phone_streams_fixture import at, phone

pytestmark = needs_template
OWNER1, OWNER2, RAFA, TONO = ("phone:+12025550100", "phone:+12025550101", "phone:+12025550166",
                              "phone:+12025550155")


def msg(instant, sender, recips, body, owner, thread="t", **kw):
    parties = [(sender, "sender", sender == owner, None, None)] + [(r, "recipient", r == owner, None, None)
                                                                   for r in recips]
    return dict(kind="message", instant=instant, body=body, parties=parties, thread=thread,
                direction="outgoing" if sender == owner else "incoming", **kw)


def translate(c, case, ext, ev, english, *, source=None, finished=None, state="done", corrected=None):
    """A translation row as services.phone.translate writes it: ``source`` the text it translated (default the
    message's text, so it is current)."""
    src = ev["body"] if source is None else source
    c.execute(text(
        "INSERT INTO phone_translations (id, case_id, extraction_id, source_type, source_key, state, outcome, "
        "source_sha256, text, text_folded, corrected_text, corrected_text_folded, corrected_at, corrected_by_name, "
        "model, model_version, detected_language_name, finished_at) VALUES (:i, :c, :e, 'message', :k, :s, :o, :sha, "
        ":t, :tf, :ct, :ctf, :ca, :cb, 'opus-mt', '1', 'Spanish', :f)"),
        {"i": uuid.uuid4(), "c": case, "e": ext, "k": ev["event_uid"], "s": state,
         "o": "translated" if state == "done" else None, "sha": hashlib.sha256(src.encode("utf-8")).hexdigest(),
         "t": english, "tf": F.fold(english), "ct": corrected, "ctf": F.fold(corrected) if corrected else None,
         "ca": datetime(2026, 12, 1, tzinfo=timezone.utc) if corrected else None,
         "cb": "A. Person" if corrected else None,
         "f": finished or datetime(2026, 11, 30, tzinfo=timezone.utc)})


@pytest.fixture
def world():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            p1, ev1 = phone(c, case, label="C1", owner=OWNER1, contacts={RAFA: "Rafa Q", TONO: "Toño"}, events=[
                msg(at(2024, 1, 13, 23), RAFA, [OWNER1], "¿Nell ya sabe?", OWNER1),                     # 0
                msg(at(2024, 1, 14, 9), OWNER1, [RAFA], "la medicina llega el viernes", OWNER1),       # 1
                msg(at(2024, 1, 15, 9), RAFA, [OWNER1], "the medicine is here", OWNER1),               # 2
                msg(at(2024, 1, 16, 9), RAFA, [OWNER1], "ya está", OWNER1),                            # 3
                msg(at(2024, 1, 17, 9), TONO, [OWNER1], "nos vemos", OWNER1),                          # 4
            ])
            p2, ev2 = phone(c, case, label="C2", owner=OWNER2, contacts={RAFA: "Rafa Q", OWNER1: "Boss"}, events=[
                msg(at(2024, 1, 14, 9), OWNER1, [OWNER2], "half now, half on Friday", OWNER2),
                msg(at(2024, 1, 15, 9), OWNER2, [OWNER1], "ok", OWNER2),
            ])
            # the English of 1 holds "medicine" (and 2 holds it in its own words: counted once, not twice)
            translate(c, case, p1, ev1[1], "the medicine arrives on Friday")
            translate(c, case, p1, ev1[2], "the medicine is here")
            # a translation of an older text of 3 finds nothing; an unfinished one neither
            translate(c, case, p1, ev1[3], "the medicine is ready", source="something else")
            translate(c, case, p1, ev1[4], "see you, medicine", state="queued")
            # a person's correction of 0 is what is searched; the machine's English stays shown beside it
            translate(c, case, p1, ev1[0], "Does Nell already know?", corrected="Does Nell know yet? medicine")
        yield {"engine": engine, "case": case, "p": [str(p1), str(p2)], "ev1": ev1, "ev2": ev2}


def _search(w, q, **kw):
    with w["engine"].connect() as c:
        return P.phone_search(c, w["case"], q, **kw)


def _kinds(out):
    return {k["kind"]: k for k in out["kinds"]}


def test_a_message_found_through_its_english_is_a_message_counted_once(world):
    out = _search(world, "medicine")
    k = _kinds(out)
    p1, p2 = world["p"]
    # 1 by its English, 2 by its own words and its English (once), 0 by the person's corrected English;
    # 3 (English of an older text) and 4 (not finished) are not found
    assert k["messages"]["by_phone"] == {p1: 3, p2: 0}
    assert k["machine_text"]["total"] == 0  # never filed as text read from photos and audio
    hits = {h["event_uid"]: h for h in {g["kind"]: g for g in out["groups"]}["messages"]["items"]}
    assert set(hits) == {world["ev1"][i]["event_uid"] for i in (0, 1, 2)}
    by_en = hits[world["ev1"][1]["event_uid"]]
    assert by_en["matched_in"] == "english"
    assert by_en["body"] == "la medicina llega el viernes"  # the words people wrote, shown above their English
    assert by_en["english"]["text"] == "the medicine arrives on Friday" and by_en["english"]["machine"] is True
    assert by_en["english"]["snippet"]["match"] == "medicine"
    own = hits[world["ev1"][2]["event_uid"]]
    assert own["matched_in"] == "words" and own["body"] is None
    corrected = hits[world["ev1"][0]["event_uid"]]
    assert corrected["english"]["machine"] is False and corrected["english"]["machine_text"] == "Does Nell already know?"
    with world["engine"].connect() as c:
        page = P.kind_page(c, world["case"], "medicine", "messages", limit=1)
        assert page["total"] == 3
        assert P.kind_page(c, world["case"], "medicine", "machine_text")["total"] == 0


def test_the_case_search_still_lists_message_translations_in_their_own_group(world):
    """Only Search every phone files them as messages; the case search keeps its machine-text group."""
    with world["engine"].connect() as c:
        total, _ = S._machine(c, world["case"], "medicine", False, None, 0, 0, S._context(c, world["case"]))
    assert total == 3


def test_a_message_hit_says_who_wrote_to_whom(world):
    out = _search(world, "medicina")
    hit = {g["kind"]: g for g in out["groups"]}["messages"]["items"][0]
    assert hit["sender"]["is_owner"] is True
    assert [r["identity_key"] for r in hit["receivers"]] == [RAFA]
    assert hit["receivers"][0]["name"] == "Rafa Q"
    assert hit["english"]["text"] == "the medicine arrives on Friday"  # a Spanish hit shows its English


def test_a_name_finds_the_person_with_how_each_phone_saves_them(world):
    with world["engine"].connect() as c:
        out = P.people_step(c, world["case"], "Rafa")
    assert out["people_total"] == 1 and out["saved_differently"] == []  # saved the same way on both phones
    person = out["people"][0]
    assert person["identity_keys"] == [RAFA] and person["name"] == "Rafa Q"
    # in the case's phone order (capture time, then id: both phones here share one instant)
    assert sorted((n["phone"], n["names"]) for n in person["names"]) == [("C1", ["Rafa Q"]), ("C2", ["Rafa Q"])]
    assert person["saved_differently"] is False
    with world["engine"].connect() as c:
        boss = P.people_step(c, world["case"], "Boss")["people"][0]
    assert [o["phone"] for o in boss["own_phones"]] == ["C1"]  # the owner of C1, saved as "Boss" on C2


def test_most_in_touch_counts_are_the_counts_the_conversation_opens_with(world):
    with world["engine"].connect() as c:
        ch = BW.choices(c, world["case"], [OWNER1])
        assert sorted(o["keys"] for o in ch["owners"]) == [[OWNER1], [OWNER2]]  # phones share one instant here
        often = ch["often"]
        assert [o["keys"] for o in often][:1] == [[RAFA]]  # 4 messages with Rafa, 2 with C2's owner, 1 with Toño
        for o in often:
            pa = PA.person_across(c, world["case"], [OWNER1], with_keys=o["keys"])
            assert (o["messages"], o["calls"], o["n"]) == (pa["summary"]["messages"], pa["summary"]["calls"],
                                                           pa["contacts_total"])
        assert ch["first"]["keys"] == [OWNER1]
        none = BW.choices(c, world["case"])
        assert none["often"] == [] and none["first"] is None and none["owners"]  # opened alone: never blank


def test_the_contacts_missing_from_one_phone_open_as_their_own_list(world):
    p1, p2 = world["p"]
    with world["engine"].connect() as c:
        pa = PA.person_across(c, world["case"], [OWNER1], with_keys=[OWNER2])
        miss = pa["differs"][0]
        assert miss["code"] == "missing"
        for e, n in miss["by_phone"].items():
            listed = PA.person_across(c, world["case"], [OWNER1], with_keys=[OWNER2], only=PA.MISSING_FROM + e)
            assert listed["records_total"] == n
            assert miss["explained_by_phone"][e] <= n
        assert miss["by_phone"] == {p1: 2}  # C2 holds both; C1 holds neither
        with pytest.raises(ValueError):
            PA.person_across(c, world["case"], [OWNER1], only=PA.MISSING_FROM + str(uuid.uuid4()))


def test_a_time_at_the_edge_of_the_calendar_does_not_fail_the_search():
    assert S.day_of(datetime(1, 1, 1, tzinfo=timezone.utc), "America/New_York") is None
    assert S.day_of(datetime(9999, 12, 31, 23, tzinfo=timezone.utc), "Asia/Tokyo") is None
    assert S.day_of(datetime(2024, 3, 12, 10, tzinfo=timezone.utc), "America/New_York")["date"] == "2024-03-12"
