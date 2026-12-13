"""pd-trans: fixing translations before they go to counsel.

- A line corrected in place keeps the machine's English, is marked "Corrected by <name>", and can be undone.
- A word rule lists every line it would change first, then changes each, marked "Rule"; only the English in use is
  searched; undoing the rule puts each line back, except one a person changed since (counted, left).
- The model's own doubts mark a line "Machine, unsure of <word>", count on the Translations page and list its words.
- "Only when someone asks" stops the automatic pass queueing translations; a person's request still runs.
- Translating the rest of a conversation says how many and how long first, and queues nothing until asked.
- English "only" is one person's choice for a conversation; the original is never changed.

Invented text only. Needs the PostgreSQL phone template.
"""
from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from tests.test_phone_translate import ES, ES_EN, FakeChild, _request, world, models  # noqa: F401 (fixtures)
from tests.test_phone_translation_view import _user


def _translated(w, monkeypatch):
    from services.phone import translate
    FakeChild(monkeypatch)
    _request(w, w["evs"][0]["event_uid"])
    translate.run_pending(w["engine"])
    with w["engine"].connect() as c:
        return translate.latest_for(c, w["case"], "message", [w["evs"][0]["event_uid"]])[str(w["evs"][0]["event_uid"])]


def _shown(w):
    from services.phone import translate
    with w["engine"].connect() as c:
        return translate.latest_for(c, w["case"], "message", [w["evs"][0]["event_uid"]])[str(w["evs"][0]["event_uid"])]


def test_a_line_corrected_in_place_keeps_the_machine_english_is_marked_with_the_person_and_can_be_undone(
        world, monkeypatch):
    from services.phone import translation_fix as TF
    w = world
    t = _translated(w, monkeypatch)
    machine = " ".join(ES_EN)
    assert t["mark"] == {"kind": "machine", "words": "Machine", "was": None, "doubts": []}
    user = _user(w)
    with Session(w["engine"]) as db:
        TF.correct_line(db, case_id=w["case"], translation_id=t["id"], value="See you tomorrow. Bring the parcel.",
                        user=user)
        db.commit()
    t = _shown(w)
    assert t["effective_text"] == "See you tomorrow. Bring the parcel." and t["text"] == machine
    assert t["mark"]["kind"] == "person" and t["mark"]["words"] == "Corrected by %s" % user.name
    assert t["mark"]["was"] == machine
    with w["engine"].connect() as c:
        log = c.execute(text("SELECT kind, before_text, after_text, user_name FROM phone_translation_edits WHERE "
                             "translation_id = :t"), {"t": t["id"]}).fetchall()
    assert [tuple(r) for r in log] == [("person", None, "See you tomorrow. Bring the parcel.", user.name)]
    with Session(w["engine"]) as db:
        got = TF.undo_line(db, case_id=w["case"], translation_id=t["id"], user=user)
        db.commit()
    assert got["english"] == machine
    t = _shown(w)
    assert t["corrected_text"] is None and t["effective_text"] == machine and t["mark"]["kind"] == "machine"
    with Session(w["engine"]) as db, pytest.raises(TF.FixError):
        TF.undo_line(db, case_id=w["case"], translation_id=t["id"], user=user)


def test_a_word_rule_shows_its_changes_first_then_changes_each_line_and_undoes_except_a_line_changed_since(
        world, monkeypatch):
    from services.phone import translation_fix as TF
    from services.search import search as S
    w = world
    t = _translated(w, monkeypatch)
    user = _user(w)
    with w["engine"].connect() as c:
        p = TF.rule_preview(c, case_id=w["case"], source_word="paquete", machine_english="package",
                            english="parcel")
        assert (p["lines"], p["left"]) == (1, 0)
        assert p["items"][0]["after"] == ES_EN[0] + " Bring the blue parcel."
        # a word the original does not use changes nothing
        assert TF.rule_preview(c, case_id=w["case"], source_word="taller", machine_english="package",
                               english="parcel")["lines"] == 0
        # the original uses the word but the English lacks the machine's word: listed to check by hand
        assert TF.rule_preview(c, case_id=w["case"], source_word="paquete", machine_english="box",
                               english="parcel")["left"] == 1
    with Session(w["engine"]) as db:
        made = TF.make_rule(db, case_id=w["case"], source_word="paquete", machine_english="package",
                            english="parcel", user=user)
        db.commit()
    assert made["changed"] == 1
    t = _shown(w)
    assert t["effective_text"].endswith("Bring the blue parcel.") and t["text"].endswith("blue package.")
    assert t["mark"]["kind"] == "rule" and t["mark"]["words"] == "Rule: “paquete” as “parcel”"
    assert t["mark"]["was"] == " ".join(ES_EN)
    with w["engine"].connect() as c:
        words = TF.words_to_check(c, w["case"])
        assert [r["es"] for r in words["rules"]] == ["paquete"] and words["rules"][0]["lines"] == 1
        assert TF.counts(c, w["case"])["changed_by_rule"] == 1
        # only the English in use is searched
        hits = c.execute(text("SELECT count(*) FROM phone_translations WHERE case_id = :c AND "
                              "coalesce(corrected_text_folded, text_folded) LIKE '%parcel%'"), {"c": w["case"]}).scalar()
        assert hits == 1
    del S
    # undo the rule: the line goes back to the machine's English
    with Session(w["engine"]) as db:
        got = TF.undo_rule(db, case_id=w["case"], rule_id=made["rule_id"], user=user)
        db.commit()
    assert (got["undone"], got["kept"]) == (1, 0)
    assert _shown(w)["corrected_text"] is None
    # a second rule, then a person's change on that line: undoing the rule leaves the person's English
    with Session(w["engine"]) as db:
        again = TF.make_rule(db, case_id=w["case"], source_word="paquete", machine_english="package",
                             english="parcel", user=user)
        db.commit()
        TF.correct_line(db, case_id=w["case"], translation_id=t["id"], value="A person's own English.", user=user)
        db.commit()
        got = TF.undo_rule(db, case_id=w["case"], rule_id=again["rule_id"], user=user)
        db.commit()
    assert (got["undone"], got["kept"]) == (0, 1)
    t = _shown(w)
    assert t["effective_text"] == "A person's own English." and t["mark"]["kind"] == "person"
    with Session(w["engine"]) as db, pytest.raises(TF.FixError):
        TF.undo_rule(db, case_id=w["case"], rule_id=again["rule_id"], user=user)


def test_the_models_doubts_mark_a_line_unsure_with_its_word_and_fill_the_translations_page(world, monkeypatch):
    from services.phone import translation_doubts as D
    from services.phone import translation_fix as TF
    w = world
    t = _translated(w, monkeypatch)
    seen = []

    def child(model_dir, items, timeout=D.TIMEOUT):
        seen.append(items)
        return {i["id"]: {"min": 0.08, "words": [{"en": "package", "es": "paquete", "p": 0.08},
                                                {"en": "square", "es": "plaza", "p": 0.31}]} for i in items}
    monkeypatch.setattr(D, "run_child", child)
    assert D.run_pending(w["engine"]) == [t["id"]]
    assert seen[0][0]["pairs"] == [[s, e] for s, e in zip(ES.replace(". ", ".\n").split("\n"), ES_EN)]
    assert D.run_pending(w["engine"]) == []  # scored once
    t = _shown(w)
    assert t["mark"]["kind"] == "unsure" and t["mark"]["words"] == "Machine, unsure of “paquete”"
    assert [d["es"] for d in t["mark"]["doubts"]] == ["paquete"]  # 0.31 is over the line threshold
    with w["engine"].connect() as c:
        n = TF.counts(c, w["case"])
        assert (n["translated"], n["unsure"], n["not_scored_yet"]) == (1, 1, 0)
        lines = TF.unsure_lines(c, w["case"])
        assert lines["total"] == 1 and lines["items"][0]["word"] == "paquete"
        assert lines["items"][0]["original"] == ES and "chat with" in lines["items"][0]["where"]
        # a word in one line only is not a word to check across lines
        assert TF.words_to_check(c, w["case"])["open"] == []
    # "It is right": no longer unsure, marked checked
    with Session(w["engine"]) as db:
        TF.confirm_line(db, case_id=w["case"], translation_id=t["id"], user=_user(w))
        db.commit()
    t = _shown(w)
    assert t["mark"]["kind"] == "checked"
    with w["engine"].connect() as c:
        assert TF.counts(c, w["case"])["unsure"] == 0


def test_only_when_someone_asks_stops_the_automatic_queue_and_a_persons_request_still_runs(world, monkeypatch):
    from services.phone import languages
    from services.phone import translation_fix as TF
    w = world
    d = {"outcome": "other", "language": "es", "html": False, "chars": 40, "source_type": "message",
         "source_key": w["evs"][0]["event_uid"], "sha256": "x", "extraction_id": w["ext"], "decided_over": "message"}
    monkeypatch.setattr(languages, "auto_translatable", lambda _d: True)
    with w["engine"].begin() as c:
        assert TF.setting(c, w["case"])["mode"] == "every"
        TF.set_mode(c, w["case"], "asked", _user(w))
        assert languages._queue_translations(c, w["case"], [d]) == 0
        s = TF.setting(c, w["case"])
        assert s["mode"] == "asked" and s["set_by"] == _user(w).name and s["estimate"]["cost_usd"] == 0.0
        TF.set_mode(c, w["case"], "every", _user(w))
        assert languages._queue_translations(c, w["case"], [d]) == 1
        with pytest.raises(TF.FixError):
            TF.set_mode(c, w["case"], "sometimes", _user(w))


def test_translating_the_rest_says_how_many_and_how_long_first_and_queues_nothing(world, monkeypatch):
    from services.phone import translation_fix as TF
    w = world
    with w["engine"].begin() as c:
        before = c.execute(text("SELECT count(*) FROM phone_translations")).scalar()
        r = TF.rest_of_thread(c, w["case"], w["thread"])
        assert c.execute(text("SELECT count(*) FROM phone_translations")).scalar() == before
    assert r["to_translate"] >= 1 and r["chars"] >= len(ES) and r["cost_usd"] == 0.0
    assert r["seconds"] == TF.estimate_seconds(r["to_translate"], r["chars"]) and r["duration_words"].startswith("about")


def test_estimates_and_their_words_follow_the_measured_rate():
    from services.phone import translation_fix as TF
    assert TF.estimate_seconds(0, 0) == 0
    assert TF.estimate_seconds(26, 1000) == round(2 * TF.START_SECONDS + TF.SECONDS_PER_1000_CHARS)
    assert TF.duration_words(12) == "about 10 seconds" and TF.duration_words(90) == "about 2 minutes"
    assert TF.duration_words(5400) == "about 1.5 hours"


def test_english_only_is_a_persons_own_choice_for_a_conversation(world):
    from services.phone import translation_view as TV
    w = world
    with w["engine"].begin() as c:
        assert TV.view(c, w["case"], w["thread"], w["user"])["mode"] == "off"
        TV.set_own(c, w["case"], w["thread"], None, w["user"], mode="only")
        v = TV.view(c, w["case"], w["thread"], w["user"])
        assert (v["mode"], v["shown"]) == ("only", True)
        TV.set_own(c, w["case"], w["thread"], None, w["user"], mode="beside")
        assert TV.view(c, w["case"], w["thread"], w["user"])["mode"] == "beside"
        TV.set_own(c, w["case"], w["thread"], None, w["user"], mode="off")
        assert TV.view(c, w["case"], w["thread"], w["user"])["shown"] is False
        with pytest.raises(TV.ViewError):
            TV.set_own(c, w["case"], w["thread"], None, w["user"], mode="sideways")


def test_doubt_words_keep_the_most_doubtful_first_once_each_and_skip_words_over_the_line():
    from services.phone import translation_doubts as D
    u = D.UNSURE_BELOW
    t = {"doubts": [{"en": "a", "es": "taller", "p": u * 0.75}, {"en": "b", "es": "Taller", "p": u / 4},
                    {"en": "c", "es": "lana", "p": u / 2}, {"en": "d", "es": "casa", "p": u}],
         "doubt_min": u / 4}
    assert [w["es"] for w in D.doubt_words(t)] == ["Taller", "lana"]
    assert D.unsure(t) and not D.unsure({"doubt_min": None}) and not D.unsure({"doubt_min": D.UNSURE_BELOW})
    assert D.pairs_of([{"source": "Hola", "text": "Hello"}, {"source": " ", "text": "x"}, "bad"]) == [["Hola", "Hello"]]


def test_the_export_for_counsel_labels_every_english_line_says_where_each_message_sits_and_warns(world,
                                                                                                monkeypatch):
    pytest.importorskip("weasyprint")
    from services.phone import translation_doubts as D
    from services.phone import translation_fix as TF
    from tests.test_phone_exports import _export
    w = world
    t = _translated(w, monkeypatch)
    monkeypatch.setattr(D, "run_child", lambda model_dir, items, timeout=D.TIMEOUT: {
        i["id"]: {"min": 0.05, "words": [{"en": "package", "es": "paquete", "p": 0.05}]} for i in items})
    D.run_pending(w["engine"])
    state, _, txt = _export(w, {"zone": {"mode": "case"}, "threads": [w["thread"]]}, counsel=True)
    words = " ".join(txt.split())
    # the machine's doubt, on the line and on the cover
    assert "Machine, unsure of “paquete”. Machine translation from Spanish, not checked by a person." in words
    assert ("Warning: 1 English line is the machine's and not checked by a person; the machine was unsure of 1 of "
            "them, marked “Machine, unsure”.") in words
    # where the message sits in the report
    assert "Report " in words and ", record " in words
    # a word rule is labelled as one, with who set it and the machine's English as made
    with Session(w["engine"]) as db:
        TF.make_rule(db, case_id=w["case"], source_word="paquete", machine_english="package", english="parcel",
                     user=_user(w))
        db.commit()
    _, _, txt = _export(w, {"zone": {"mode": "case"}, "threads": [w["thread"]]}, counsel=True)
    words = " ".join(txt.split())
    assert "\u270e Changed by a word rule set by %s; correction 1 at the end." % _user(w).name in words
    assert "with a word rule (Rule: “paquete” as “parcel”)" in words
    assert "Machine translation from Spanish, as made: " + " ".join(ES_EN) in words
    assert "Bring the blue parcel." in words
    assert "Warning:" not in words
    del t


def test_copied_words_non_words_and_function_words_are_never_doubts():
    """Measured on real lines: with no filter the lowest words were links, @handles and names copied through."""
    from services.phone import translation_doubts as D
    ns = {}
    exec(D.SCORE_FN, ns)
    assert ns["_plain"]("“Taller,”") == "taller"
    assert not ns["_counts"]("@dianaupdate") and not ns["_counts"]("t.me/+rz") and not ns["_counts"]("300")
    assert ns["_counts"]("garage") and "the" in ns["SKIP_WORDS"] and "yes" in ns["SKIP_WORDS"]


def test_a_translation_made_now_stores_the_models_doubts_with_it(models):
    from services.phone import translate
    from services.phone import translation_doubts as D
    src = {"text": "Mañana en el taller", "sha256": "x", "segments": None}
    p = translate.prepare(src)
    got = {"language": "es", "language_name": "Spanish", "confidence": 0.9, "detector_version": "2",
           "pieces": ["Tomorrow at the workshop"], "transformers_version": "5", "torch_version": "2",
           "doubts": {"min": 0.08, "words": [{"en": "workshop", "es": "taller", "p": 0.08}]}}
    res = translate.result(src, p, got)
    assert res["doubt_min"] == 0.08 and res["doubts"][0]["es"] == "taller" and res["doubt_scorer"] == D.SCORER


def test_english_beside_a_sent_message_stays_inside_the_page():
    """The two columns fit the row: on a sent message the English ran over the side bar that marks it as sent."""
    pytest.importorskip("weasyprint")
    fitz = pytest.importorskip("fitz")
    from services.phone.exports import pdf
    long_en = "So, well, I'm getting a photo of how he's going to go to school, and then we will see about the rest."
    row = {"kind": "message", "direction": "outgoing", "time": {"full": "Wed, Jun 5, 2024, 12:48:56 PM EDT"},
           "phone": {"label": "P1"}, "app": "WhatsApp", "line": "Owner -> Ana", "record_uid": "r1",
           "body": "Así que bien me manda fotito de cómo va ir al cole y luego vemos lo demás",
           "translation": {"text": long_en, "detected_language_name": "Spanish", "model": "opus-mt-es-en",
                           "model_version": "c96e2c5", "origin": {"state": "machine"}}}
    doc, _ = pdf.build_html(title="T", case_name="C", generated="G", export_id="E", contains=[],
                            days=[("Wednesday, June 5, 2024", [row])], participants=[])
    d = fitz.open(stream=pdf.render(doc), filetype="pdf")
    page = d[0]
    words = page.get_text("words")
    assert any(w[4] == "school," for w in words)
    # the sent message's side bar is the rightmost line drawn; no word may run over it or past it
    bar = max(dr["rect"].x1 for dr in page.get_drawings())
    footer = page.rect.height - 18 / 25.4 * 72  # "Page 1 of 1" sits in the bottom margin
    over = [(w[4], round(w[2], 1)) for w in words if w[2] > bar - 1 and w[1] < footer]
    assert not over, "words over the side bar at %.1f pt: %s" % (bar, over)


def test_pieces_read_back_together_score_as_they_do_one_at_a_time():
    """Scoring reads many pieces back in one padded pass (2.7 times faster, measured); padding must change nothing:
    the same lowest probability, the same doubtful words and the same original words for each translation."""
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    import os
    from services.phone import translate_models as M
    from services.phone import translation_doubts as D
    tok_dir = None
    for root in (os.environ.get("LOUPE_TRANSLATION_MODEL_DIR"), os.path.expanduser("~conorbowles51/.cache/loupe-mt")):
        if root and os.path.exists(os.path.join(root, M.PAIRS["es"]["folder"], "source.spm")):
            tok_dir = os.path.join(root, M.PAIRS["es"]["folder"])
    if tok_dir is None:
        pytest.skip("needs the Spanish model's tokenizer files on this server")
    tok = transformers.MarianTokenizer.from_pretrained(tok_dir, local_files_only=True)
    torch.manual_seed(7)
    cfg = transformers.MarianConfig(vocab_size=tok.vocab_size, d_model=16, encoder_layers=1, decoder_layers=1,
                                    encoder_attention_heads=2, decoder_attention_heads=2, encoder_ffn_dim=32,
                                    decoder_ffn_dim=32, pad_token_id=tok.pad_token_id, eos_token_id=tok.eos_token_id,
                                    decoder_start_token_id=tok.pad_token_id, max_position_embeddings=128)
    model = transformers.MarianMTModel(cfg)
    model.config._attn_implementation = "eager"
    model.eval()
    g = {}
    exec(D.SCORE_FN, g)
    items = [{"id": "a", "pairs": [["Mañana en el taller", "Tomorrow at the workshop"],
                                   ["Ya llegó el paquete azul", "The blue package has arrived"]]},
             {"id": "b", "pairs": [["Dale", "Come on"]]},
             {"id": "c", "pairs": [["Pero la boy a extrañar mucho mañana en la tarde", "But the boy will miss you very "
                                    "much tomorrow afternoon"]]}]
    with torch.inference_mode():
        one = g["score_items"](tok, model, torch, items, 1.0, size=1)
        many = g["score_items"](tok, model, torch, items, 1.0, size=16)
    for k in one:
        assert one[k]["words"], k
        assert abs(one[k]["min"] - many[k]["min"]) < 1e-4, k
        assert [(w["en"], w["es"]) for w in one[k]["words"]] == [(w["en"], w["es"]) for w in many[k]["words"]], k
        assert all(abs(x["p"] - y["p"]) < 1e-4 for x, y in zip(one[k]["words"], many[k]["words"])), k
    assert g["score_pairs"](tok, model, torch, items[0]["pairs"], 1.0) == (many["a"]["min"], many["a"]["words"])


def test_web_names_and_near_copies_of_the_original_are_never_doubts():
    """Measured 4 Dec 2026 on Phone reference 1: the top word to check was a handle the model respelled
    ("isabelaramirez.tv" as "Isabellaramirez.tv", 7 lines). Left out when scoring (r3) and when reading lines scored
    before."""
    from services.phone import translation_doubts as D
    ns = {}
    exec(D.SCORE_FN, ns)
    src = "sigueme en isabelaramirez.tv y ayúdanos con la encuesta"
    originals = [ns["_plain"](o) for o in src.lower().split()]
    assert ns["_copied"]("isabellaramirez.tv", originals)  # a web name, and two letters off the original
    assert ns["_copied"]("shop.example", originals)  # any web name
    assert ns["_copied"](ns["_plain"]("ŠAyúdanos"), originals)  # one letter off, any case
    assert not ns["_copied"]("survey", originals) and not ns["_copied"]("follow", originals)
    assert "r3" in D.SCORER
    u = D.UNSURE_BELOW
    old = {"doubt_min": u / 10, "doubts": [{"en": "Isabellaramirez.tv", "es": "isabelaramirez.tv", "p": u / 10},
                                           {"en": "ŠAyúdanos", "es": "ayúdanos", "p": u / 5}]}
    assert D.doubt_words(old) == [] and not D.unsure(old) and D.effective_min(old["doubts"]) is None
    old["doubts"].append({"en": "magic", "es": "iglecia", "p": u / 2})
    assert [w["es"] for w in D.doubt_words(old)] == ["iglecia"] and D.unsure(old)
    assert D.effective_min(old["doubts"]) == u / 2


def test_a_line_whose_only_doubt_is_a_web_name_is_not_unsure_on_the_translations_page(world, monkeypatch):
    from services.phone import translation_doubts as D
    from services.phone import translation_fix as TF
    w = world
    _translated(w, monkeypatch)
    monkeypatch.setattr(D, "run_child", lambda model_dir, items, timeout=D.TIMEOUT: {i["id"]: {
        "min": 0.01, "words": [{"en": "Paquetes.com", "es": "paquetes.com", "p": 0.01},
                               {"en": "Plazza", "es": "plaza", "p": 0.02}]} for i in items})
    D.run_pending(w["engine"])
    assert _shown(w)["mark"]["kind"] == "machine"
    with w["engine"].connect() as c:
        assert TF.counts(c, w["case"])["unsure"] == 0
        assert TF.unsure_lines(c, w["case"])["total"] == 0
        assert TF.words_to_check(c, w["case"])["open"] == []
