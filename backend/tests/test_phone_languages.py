"""lx-mediaauto: every phone text's language identified by itself, and every text not in English translated by
itself, beside the original; a person's correction of a translation keeps both visible and only the corrected text is
searched and embedded.

The rule is measured on live messages (30 Nov 2026); the cases below are invented text shaped like what was seen:
informal Spanish identified as another language when read alone, English lines the phone writes inside a Spanish
conversation, mail written as a web page, bare links, styled letters, Ethiopic script. The detection child is
replaced by a table; the translation child by the stand-in of ``test_phone_translate``. Needs the PostgreSQL phone
template for the database tests.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text

from tests.test_phone_translate import ES, EN, PT, UNSURE, FakeChild, models, world  # noqa: F401 (fixtures)

SPANISH_CHAT = ["es", "Spanish", 0.92]


def test_a_short_informal_message_takes_the_language_of_its_conversation():
    from services.phone import languages as L
    # alone, "Si grasias madresita" was read as Swahili on live data
    vals = [["sw", "Swahili", 0.18], ["es", "Spanish", 0.15], ["en", "English", 0.02]]
    d = L.decide(vals, letters=18, thread=SPANISH_CHAT)
    assert (d["outcome"], d["language"], d["decided_over"]) == ("other", "es", "conversation")
    # the same text with no conversation is not named a language it was only guessed to be
    assert L.decide(vals, letters=18)["outcome"] == "unsure"


def test_an_english_line_the_phone_wrote_stays_english_inside_a_spanish_conversation():
    from services.phone import languages as L
    vals = [["en", "English", 0.41], ["es", "Spanish", 0.06]]  # "Incoming Call"
    assert L.decide(vals, letters=12, thread=SPANISH_CHAT)["outcome"] != "other"


def test_a_transcript_takes_the_language_heard_in_its_recording():
    from services.phone import languages as L
    # a Spanish voice note on live data: its transcript alone was Spanish at 0.41, so "unsure"; the speech model heard
    # Spanish in the recording
    vals = [["es", "Spanish", 0.41], ["pt", "Portuguese", 0.2], ["en", "English", 0.03]]
    assert L.decide(vals, letters=47)["outcome"] == "unsure"
    d = L.decide(vals, letters=47, heard="es")
    assert (d["outcome"], d["language"], d["decided_over"]) == ("other", "es", "recording")
    # what the recording is heard as never outweighs a transcript that reads as English
    assert L.decide([["en", "English", 0.39], ["es", "Spanish", 0.2]], letters=51, heard="es")["outcome"] == "english"
    assert L.decide([["en", "English", 0.2], ["nl", "Dutch", 0.25]], letters=40, heard="en")["outcome"] == "english"


def test_markup_links_digits_and_styled_letters_are_not_what_the_language_is_read_from():
    from services.phone import languages as L
    page = L.clean('<html><head><style>p{margin:0}</style></head><body><table><tr><td>Hola</td></tr></table></body>')
    assert page["html"] and "margin" not in page["text"]
    assert L.decide([["yo", "Yoruba", 1.0]], page["letters"], html=True)["outcome"] == "web_page"
    link = L.clean("http://g-ugc.example.com/nemo-ugc/40054a05668c7267_b.mp4")
    assert link["letters"] == 0 and L.decide([], link["letters"])["outcome"] == "too_short"
    styled = L.clean("𝙀𝙎𝘾𝙍Í𝘽𝙀𝙈𝙀 𝙀𝙉 𝙈𝙄 𝙏𝙀𝙇𝙀𝙂𝙍𝘼𝙈")
    assert styled["text"] == "ESCRÍBEME EN MI TELEGRAM"
    assert L.clean("__�__�__�__ D")["damaged"]


def test_text_in_ethiopic_script_is_amharic_by_its_script_and_says_so():
    from services.phone import languages as L
    c = L.clean("ማንኛውንም የስዕል ስራዎች በፈለጉት መጠን")
    d = L.decide([], c["letters"], c["script"])
    assert (d["outcome"], d["language"], d["decided_over"]) == ("other", "am", "script")
    assert "Tigrinya" in L.SCRIPTS["am"][2]


def _detect_by_table(monkeypatch, table):
    from services.phone import languages as L
    seen = []

    def child(items, threads):
        seen.append((items, threads))
        return {"detector_version": "2.1.1", "items": [table.get(t, []) for t in items],
                "threads": {k: SPANISH_CHAT for k in threads}}
    monkeypatch.setattr(L, "run_child", child)
    return seen


def test_every_text_not_in_english_is_identified_queued_and_translated_by_itself(world, monkeypatch):
    from services.embed_all import sources
    from services.phone import languages as L
    from services.phone import translate
    from services.search import search as S
    w = world
    _detect_by_table(monkeypatch, {
        L.clean(ES)["text"]: [["es", "Spanish", 0.93]], L.clean(EN)["text"]: [["en", "English", 0.97]],
        L.clean(PT)["text"]: [["pt", "Portuguese", 0.88]]})
    assert L.identify_case_step(w["engine"], str(w["case"])) == 4  # the call has no text
    with w["engine"].connect() as c:
        rows = {str(r.source_key): r for r in c.execute(text(
            "SELECT * FROM phone_text_languages WHERE case_id = :c"), {"c": w["case"]})}
        queued = c.execute(text("SELECT source_key, automatic, language_given, decided_over, state FROM "
                                "phone_translations WHERE case_id = :c"), {"c": w["case"]}).fetchall()
    es, en, unsure, pt = (str(w["evs"][i]["event_uid"]) for i in range(4))
    assert rows[es].outcome == "other" and rows[es].language == "es" and rows[en].outcome == "english"
    assert rows[unsure].outcome == "too_short" and rows[pt].language == "pt"
    # only Spanish has a model in this test's model folder: one automatic translation, of the Spanish message
    assert [(str(q.source_key), q.automatic, q.language_given, q.state) for q in queued] == [
        (str(es), True, "es", "queued")]
    assert L.identify_case_step(w["engine"], str(w["case"])) == 0  # identified once
    fake = FakeChild(monkeypatch)
    translate.run_pending(w["engine"])
    assert fake.calls[0]["input"]["items"][0]["language"] == "es"
    with w["engine"].connect() as c:
        [t] = translate.latest_for(c, w["case"], "message", [es]).values()
        summary = L.summary(c, w["case"])
        hits = {g["group"]: g for g in S.search(c, w["case"], "blue package")["groups"]}
        items = list(sources.translations(c, w["case"]))
    assert t["outcome"] == "translated" and t["automatic"] and t["origin"]["state"] == "machine"
    assert t["origin"]["words"].startswith("Read by Loupe · not confirmed")
    assert hits["machine_text"]["total"] == 1
    assert [i.text for i in items] == ["Machine translation of a message from Spanish: " + t["text"]]
    pt_line = [x for x in summary["languages"] if x["language"] == "pt"][0]
    assert pt_line["words"] == "1 text in Portuguese: no translation model on this server"
    assert [x for x in summary["languages"] if x["language"] == "es"][0]["translated"] == 1


def test_a_corrected_translation_keeps_the_machine_one_and_only_the_correction_is_searched(world, monkeypatch):
    from services.embed_all import sources
    from services.phone import translate
    from services.search import search as S
    from sqlalchemy.orm import Session
    w = world
    FakeChild(monkeypatch)
    es = w["evs"][0]["event_uid"]
    with w["engine"].begin() as c:
        translate.request(c, w["case"], "message", es, user_id=w["user"])
    translate.run_pending(w["engine"])
    with w["engine"].connect() as c:
        [t] = translate.latest_for(c, w["case"], "message", [es]).values()

    class Person:
        id, name, email = w["user"], "Synthetic Reviewer", "reviewer@example.invalid"
    with Session(w["engine"]) as db:
        translate.correct(db, case_id=w["case"], translation_id=t["id"], text="Bring the green parcel.",
                          reason="the colour is green in the original", user=Person())
        db.commit()
    with w["engine"].connect() as c:
        [t2] = translate.latest_for(c, w["case"], "message", [es]).values()
        old = {g["group"]: g for g in S.search(c, w["case"], "blue package")["groups"]}
        new = {g["group"]: g for g in S.search(c, w["case"], "green parcel")["groups"]}
        items = list(sources.translations(c, w["case"]))
        ledger = c.execute(text("SELECT subject_type, decision FROM adjudications WHERE case_id = :c"),
                           {"c": w["case"]}).fetchall()
    assert t2["text"] == t["text"] and t2["corrected_text"] == "Bring the green parcel."  # both kept
    assert t2["origin"]["state"] == "corrected" and not t2["machine_generated"]
    assert old["machine_text"]["total"] == 0 and new["machine_text"]["total"] == 1
    assert items[0].text.endswith("Bring the green parcel.") and not items[0].as_read
    assert [(r.subject_type, r.decision) for r in ledger] == [("phone_translation", "correct_machine_text")]
    with Session(w["engine"]) as db, pytest.raises(translate.TranslationReviewError, match="reason"):
        translate.correct(db, case_id=w["case"], translation_id=t["id"], text="x", reason=" ", user=Person())


def test_a_person_can_name_a_language_the_identifier_does_not_know(world, monkeypatch, models):
    """Haitian Creole is not among the identifier's languages, so it is never queued by itself; a person who reads it
    as Haitian Creole names the language and the Haitian Creole model translates it, saying who named it."""
    import json
    from services.phone import translate
    from services.phone import translate_models as M
    d = models / M.PAIRS["ht"]["folder"]
    d.mkdir()
    for f in M.FILES:
        (d / f).write_bytes(b"synthetic " + f.encode())
    assert [x["language"] for x in translate.chosen_languages()] == ["ht", "es"]  # by name: Haitian Creole, Spanish
    w = world
    fake = FakeChild(monkeypatch)
    plain = fake.answer

    def answer(req):  # as the child: a language given is used, whatever the identifier reads
        got = plain(req)
        for item, a in zip(req["items"], got["answers"]):
            if item.get("language") in req["models"]:
                a.update(language=item["language"], pieces=["[ht] " + p for p in item["pieces"]],
                         transformers_version="5.3.0", torch_version="2.11.0")
        return got
    fake.answer = answer
    unsure = w["evs"][2]["event_uid"]
    with w["engine"].begin() as c, pytest.raises(translate.TranslateError, match="no translation model"):
        translate.request(c, w["case"], "message", unsure, user_id=w["user"], language="yo")
    with w["engine"].begin() as c:
        translate.request(c, w["case"], "message", unsure, user_id=w["user"], language="ht")
    translate.run_pending(w["engine"])
    assert fake.calls[-1]["input"]["items"][0]["language"] == "ht"
    with w["engine"].connect() as c:
        [t] = translate.latest_for(c, w["case"], "message", [unsure]).values()
    assert t["outcome"] == "translated" and t["text"].startswith("[ht] "), json.dumps(t, default=str)
    assert t["language_words"] == "Translated from Haitian Creole, the language named by the person who asked."
    with w["engine"].begin() as c:  # the same language again gives the same translation; nothing new is queued
        assert translate.request(c, w["case"], "message", unsure, user_id=w["user"], language="ht")["id"] == t["id"]
