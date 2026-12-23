"""The case search service (lx-casesearch B): question understanding, reranking with a score and reason per hit,
duplicates removed, grades with weaker results counted and pageable, whole units, one result shape.

Every test here fails on the code before the service (no ``services.case_search``): D12 (no relevance scoring),
D13 (results were 60- to 400-character snippets), D19 (no shared result shape), D1 (no shared search)."""
from __future__ import annotations

import json
import re
from datetime import date

import pytest

from services.case_search import rerank as R
from services.case_search import service as S
from services.case_search import shape, units
from services.case_search import understand as U


# ---- understanding --------------------------------------------------------------------------------------------------

def test_dates_become_day_windows():
    spans = U.date_spans("What happened on 12 April 2024 and on April 15, 2024?")
    assert [(a, b) for a, b, _ in spans] == [(date(2024, 4, 12), date(2024, 4, 12)), (date(2024, 4, 15), date(2024, 4, 15))]


def test_a_span_of_days_and_a_between_take_the_questions_year():
    assert [(a, b) for a, b, _ in U.date_spans("the night of 12-13 April 2024")] == [(date(2024, 4, 12), date(2024, 4, 13))]
    assert [(a, b) for a, b, _ in U.date_spans("between 23 May and 7 June 2024")] == [(date(2024, 5, 23), date(2024, 6, 7))]


def test_a_month_is_a_window_of_the_whole_month():
    assert [(a, b) for a, b, _ in U.date_spans("payments in May 2024")] == [(date(2024, 5, 1), date(2024, 5, 31))]


def test_a_day_with_no_year_is_not_guessed():
    w = U.windows(None, "c", "where was he on 12 April?")
    assert w["windows"] == []
    assert any("no year" in n for n in w["notes"])


def test_windows_run_local_midnight_to_local_midnight():
    class Conn:
        def execute(self, *a, **k):
            class R:
                def scalar(self):
                    return "America/New_York"
            return R()
    w = U.windows(Conn(), "c", "on 12 April 2024")
    assert w["zone"] == "America/New_York"
    assert w["windows"][0]["from"] == "2024-04-12T04:00:00+00:00"
    assert w["windows"][0]["to"] == "2024-04-13T04:00:00+00:00"


def test_names_are_found_without_question_words():
    assert U.names("Did Harold Vint call Mateo on Friday?") == ["Harold Vint", "Harold", "Vint", "Mateo"]


# ---- reranking ------------------------------------------------------------------------------------------------------

def _cands(n, area="ledger"):
    return [{"area": area, "key": str(i), "text": "row %d" % i, "cite": "txn://%d" % i, "fused": 1.0 / (i + 1),
             "kind": "ledger", "kind_label": "statement row"} for i in range(n)]


def test_every_candidate_gets_a_score_and_a_reason():
    def model(prompt):
        items = [l for l in prompt.splitlines() if l.startswith("[") and "] (" in l]
        return json.dumps({"scores": [{"i": k + 1, "score": 10 - k, "reason": "why %d" % k} for k in range(len(items))]})
    c = _cands(3)
    r = R.rerank("who paid", c, terms=["paid"], model_call=model)
    assert r["reranked"] and r["scored"] == 3 and r["not_scored"] == 0
    assert [x["score"] for x in c] == [10, 9, 8]
    assert all(x["reason"] for x in c)


def test_a_model_failure_keeps_every_candidate_unscored_and_says_so():
    def model(prompt):
        raise RuntimeError("402 Insufficient Balance")
    c = _cands(4)
    r = R.rerank("q", c, terms=[], model_call=model)
    assert not r["reranked"] and r["not_scored"] == 4
    assert "did not answer" in r["note"]
    assert len(c) == 4 and all(x["score"] is None for x in c)


def test_candidates_beyond_the_scored_ones_are_counted_not_dropped():
    def model(prompt):
        items = [l for l in prompt.splitlines() if l.startswith("[") and "] (" in l]
        return json.dumps({"scores": [{"i": k + 1, "score": 5, "reason": "r"} for k in range(len(items))]})
    c = _cands(R.MAX_CANDIDATES + 7)
    r = R.rerank("q", c, terms=[], model_call=model)
    assert r["scored"] == R.MAX_CANDIDATES and r["not_scored"] == 7
    assert "7 of" in r["note"]


# ---- duplicates, order, grades --------------------------------------------------------------------------------------

def test_the_same_message_on_two_phones_is_kept_once_with_the_other_place():
    a = {"area": "phone_text", "key": "1", "cite": "rec://a", "text": "Meet at the yard [rec://a]", "sources": ["words"]}
    b = {"area": "phone_text", "key": "2", "cite": "rec://b", "text": "Meet at the yard [rec://b]", "sources": ["meaning"]}
    out, removed = S.dedupe([a, b])
    assert removed == 1 and out == [a]
    assert a["also_at"] == ["rec://b"] and a["sources"] == ["meaning", "words"]


def test_hits_that_share_a_page_link_are_different_records_and_all_kept():
    # graph connections all cite the case's graph page and bank accounts its financial page (demo case, gate 17 Nov:
    # 43 connections in origin's first 50 were one after duplicates were removed); a page link is not a record
    r1 = {"area": "relationships", "key": "rel:1", "cite": "/cases/c/graph",
          "text": "Penn's Used Tools LLC received payment CARD SALE M RUIZ 05/22/2024", "sources": ["meaning"]}
    r2 = {"area": "relationships", "key": "rel:2", "cite": "/cases/c/graph",
          "text": "Penn's Used Tools LLC sent payment CARD SALE C RUIZ 05/08/2024", "sources": ["meaning"]}
    a1 = {"area": "accounts", "key": "acct:1", "cite": "/cases/c/financial", "text": "bank 0042118830",
          "sources": ["words"]}
    again = dict(r1, sources=["words"])
    out, removed = S.dedupe([r1, r2, a1, again])
    assert out == [r1, r2, a1] and removed == 1
    assert r1["sources"] == ["meaning", "words"] and "also_at" not in r1


def test_word_hits_with_the_same_count_take_turns_by_area():
    # one word of the question in 30 graph connections filled a block of the word list ahead of every other area's
    # one-word hit (gate 17 Nov, "tools seized in the search of the garage"); within one count, areas take turns
    from services.case_search import net
    rel = [{"area": "relationships", "key": "r%d" % i, "words": 1} for i in range(3)]
    led = {"area": "ledger", "key": "l", "words": 1}
    page = {"area": "statement_pages", "key": "p", "words": 2}
    out = net._merge_words(rel + [led, page])
    assert [h["key"] for h in out] == ["p", "r0", "l", "r1", "r2"]


def test_an_excerpt_is_cut_where_the_question_words_are_a_plural_matching_its_singular():
    # "refund checks paid by the practice": a statement page holds "CHECK 2202" and none of the words as written, so
    # its excerpt was the page's header and the check row was in no excerpt (gate 17 Nov)
    page = "BANK STATEMENT\nAccount Name: CORWEN STREET DENTAL PC\n" + "PATIENT CARD SETTLEMENT 9827.00\n" * 12 + \
        "2024-02-07\nCHECK 2202\n2980.00\n" + "PATIENT CARD SETTLEMENT 9827.00\n" * 12
    out = R.excerpt(page, ["practice", "checks", "refund", "paid"], 120)
    assert "CHECK 2202" in out and len(out) <= 122


def test_an_excerpt_is_cut_where_most_of_the_question_words_are():
    body = "tow " + "x" * 300 + " tow paid Vint on 12 April " + "y" * 300
    out = R.excerpt(body, ["tow", "paid", "vint"], 80)
    assert "tow paid Vint" in out


def test_a_long_whole_unit_is_cut_where_the_question_words_are():
    body = "BANK STATEMENT header\n" + "PATIENT CARD SETTLEMENT 9827.00\n" * 200 + "CHECK 2202 2980.00\n" + \
        "PATIENT CARD SETTLEMENT 9827.00\n" * 200
    text_, left = units._cut(body, ["practice", "checks"], "statement_pages")
    assert "CHECK 2202" in text_ and left > 0


def test_a_word_in_the_title_line_does_not_place_the_cut():
    body = "practice-2024-02.pdf, page 1, as read from the statement:\nBANK STATEMENT\n" + \
        "PATIENT CARD SETTLEMENT 9827.00\n" * 12 + "CHECK 2202 2980.00\n" + "PATIENT CARD SETTLEMENT 9827.00\n" * 12
    out = R.excerpt(body, ["practice", "checks", "refund", "paid"], 120, title="practice-2024-02.pdf page 1")
    assert "CHECK 2202" in out
    # with no title given, the first line is read as any other
    assert R.best_start("practice x\n" + "y" * 300 + " checks", ["practice", "checks"], 50) == 0


def test_grades_follow_the_stated_rule():
    assert [S.grade(s) for s in (10, 7, 6.5, 4, 3.9, 0, None)] == [
        "strong", "strong", "moderate", "moderate", "weak", "weak", "ungraded"]


def test_order_puts_scored_first_and_kinds_take_turns_within_a_score():
    c = [dict(area="ledger", key="l1", score=8, fused=0.9), dict(area="ledger", key="l2", score=8, fused=0.8),
         dict(area="phone_text", key="p1", score=8, fused=0.1), dict(area="documents", key="d1", score=None, fused=1),
         dict(area="casework", key="w1", score=2, fused=0.5)]
    assert [x["key"] for x in S.order(c)] == ["l1", "p1", "l2", "w1", "d1"]


# ---- the service: totals, paging, weaker results never dropped, shape ----------------------------------------------

@pytest.fixture
def fake_gather(monkeypatch):
    def install(cands, notes=()):
        monkeypatch.setattr(S, "understand", lambda conn, case, q: {
            "terms": ["vint"], "names": [], "expansions": [], "windows": [], "zone": "UTC", "notes": [],
            "phrasings": []})
        monkeypatch.setattr(S.net, "gather", lambda *a, **k: {
            "candidates": [dict(c) for c in cands], "searched": ["ledger (meaning and words)"], "not_searched": [],
            "notes": list(notes), "meaning_search": True, "documents_by_words": None, "clock": {}})
        monkeypatch.setattr(S.units, "build", lambda conn, case, h, terms: dict(h, unit="record", chars_not_shown=0))
    return install


def _scoring(scores):
    def model(prompt):
        items = [l for l in prompt.splitlines() if l.startswith("[") and "] (" in l]
        return json.dumps({"scores": [{"i": k + 1, "score": scores[k], "reason": "r%d" % k} for k in range(len(items))]})
    return model


def test_weaker_results_are_counted_and_pageable(fake_gather):
    fake_gather(_cands(5))
    model = _scoring([9, 2, 5, 1, 8])
    p1 = S.search(None, "case", "who paid vint", limit=2, phrase=False, model_call=model, use_cache=False)
    assert p1["total"] == 5 and p1["shown"] == 2 and p1["next_offset"] == 2
    assert p1["grades"] == {"strong": 2, "moderate": 1, "weak": 2, "ungraded": 0}
    assert [h["score"] for h in p1["hits"]] == [9, 8]
    assert all(h["reason"] and h["grade"] == "strong" for h in p1["hits"])
    p3 = S.search(None, "case", "who paid vint", offset=4, limit=2, phrase=False, model_call=model, use_cache=False)
    assert p3["shown"] == 1 and p3["next_offset"] is None and p3["hits"][0]["grade"] == "weak"
    assert shape.check(p1) == [] and shape.check(p3) == []


def test_min_grade_says_how_many_are_below_it(fake_gather):
    fake_gather(_cands(4))
    r = S.search(None, "case", "q", min_grade="strong", phrase=False, model_call=_scoring([9, 2, 3, 1]),
                 use_cache=False)
    assert r["total"] == 1 and r["below_grade"] == 3
    assert any("3 weaker results" in n for n in r["notes"])


def test_an_empty_search_says_why(fake_gather):
    fake_gather([])
    r = S.search(None, "case", "brightwater", phrase=False, model_call=_scoring([]), use_cache=False)
    assert r["total"] == 0 and r["why_empty"] and "not proof of absence" in r["why_empty"]
    assert shape.check(r) == []


def test_no_model_still_answers_in_search_order_and_says_so(fake_gather, monkeypatch):
    fake_gather(_cands(3))
    monkeypatch.setattr(S.R, "default_model_call", lambda: None)
    r = S.search(None, "case", "q", use_cache=False)
    assert r["total"] == 3 and not r["reranked"]
    assert all(h["grade"] == "ungraded" for h in r["hits"])
    assert any("No ranking model" in n for n in r["notes"])


def test_paging_reads_the_cached_order_without_asking_the_model_again(fake_gather):
    fake_gather(_cands(4))
    calls = []

    def model(prompt):
        calls.append(1)
        return _scoring([1, 2, 3, 4])(prompt)
    S._cache.clear()
    S.search(None, "case-x", "same question", limit=2, phrase=False, model_call=model)
    first = len(calls)  # the ranking (the words a phone message would hold are off: ask.MESSAGE_WORDS)
    S.search(None, "case-x", "same question", offset=2, limit=2, phrase=False, model_call=model)
    assert first == 1 and len(calls) == first


# ---- whole units ----------------------------------------------------------------------------------------------------

def test_a_long_unit_is_cut_around_the_match_and_the_cut_is_said():
    body = "x" * 9000 + " the tow invoice " + "y" * 9000
    text_, left = units._cut(body, ["tow invoice"], "documents")
    assert "tow invoice" in text_ and left == len(body) - units.UNIT_CHARS
    assert "characters of this record are not shown" in text_ and "get_document_text" in text_


def test_a_unit_is_not_a_sliver():
    body = "line %d of the thread\n" * 100 % tuple(range(100))
    hit = units.build(None, "c", {"area": "phone_text", "key": "k", "text": body}, ["thread"])
    assert hit["text"] == body and hit["unit"] == "message window" and hit["chars_not_shown"] == 0


# ---- the shape checker itself ---------------------------------------------------------------------------------------

def test_shape_check_catches_a_zero_with_no_reason_and_a_missing_key():
    assert shape.check({"total": 0, "shown": 0, "next_offset": None, "searched": ["x"], "not_searched": [],
                        "why_empty": None}) == ["an empty result must say why"]
    assert shape.check({"total": 3}) and "missing" in shape.check({"total": 3})[0]


def test_conform_fills_the_shape_from_a_tools_own_keys():
    d = shape.conform({"total_matching": 0, "returned": 0, "items": [], "limitation": "Nothing matched."},
                      searched="phone messages by words")
    assert shape.check(d) == [] and d["why_empty"] == "Nothing matched."


# ---- the Search page's route ----------------------------------------------------------------------------------------

def test_the_search_page_result_keeps_the_dialogs_fields_beside_the_grades():
    from routers.search import search_page_result
    res = {"question": "q", "total": 30, "shown": 1, "offset": 0, "next_offset": 1, "searched": ["ledger"],
           "not_searched": [], "why_empty": None, "notes": [], "meaning_search": True, "grades": {"strong": 1},
           "hits": [{"n": 1, "area": "ledger", "cite": "txn://t1", "text": "Payment on 15 Apr 2024:\n USD 185.00",
                     "grade": "strong", "score": 9.0, "reason": "the tow payment", "matched": ["meaning", "words"],
                     "read_by_a_model": False}]}
    out = search_page_result(res)
    h = out["hits"][0]
    assert out["query"] == "q" and out["areas_searched"] == ["ledger"] and out["total"] == 30
    assert h["matched"] == "both" and h["snippet"] == "Payment on 15 Apr 2024: USD 185.00" and h["key"] == "txn://t1"
    assert h["grade"] == "strong" and h["reason"] == "the tow payment" and h["as_read"] is False


def test_hits_past_the_page_budget_are_listed_as_excerpts_never_left_out(fake_gather, monkeypatch):
    long = [dict(c, text="row %d " % i + "x" * 900 + " vint " + "y" * 900) for i, c in enumerate(_cands(6))]
    fake_gather(long)
    monkeypatch.setattr(S.units, "build", lambda conn, case, h, terms: dict(h, unit="record", chars_not_shown=0))
    r = S.search(None, "case", "q", limit=6, phrase=False, model_call=_scoring([9, 8, 7, 6, 5, 4]), use_cache=False,
                 page_chars=4000)
    assert r["shown"] == 6 and r["next_offset"] is None
    assert [h["unit"] for h in r["hits"]] == ["record", "record", "excerpt", "excerpt", "excerpt", "excerpt"]
    assert all("vint" in h["text"] and len(h["text"]) <= S.EXCERPT_CHARS + 2 for h in r["hits"][2:])
    assert any("Pass offset=2 to read them whole" in n for n in r["notes"])


def test_phone_messages_take_turns_with_the_other_areas_and_never_all_rank_below_them(monkeypatch):
    """Fails on the code before: the dated areas' list (phone messages, documents) was joined after the other areas'
    list, so with no model ranking a phone question's best message sat below every statement row (gate 17 Nov: phone
    MRR 0.64 -> 0.50, a message found before lost)."""
    from services.case_search import net
    from services.embed_all import search as ES

    def meaning(case_id, vec, items, chunks, areas, **kw):
        out = []
        for a in areas:
            for i in range(1, 9):
                out.append({"area": a, "key": "%s%d" % (a, i), "text": "t", "distance": 0.1 * i + (0.3 if a == "phone_text" else 0),
                            "area_rank": i})
        return out
    monkeypatch.setattr(ES, "meaning_hits", meaning)
    monkeypatch.setattr(ES, "word_hits", lambda *a, **k: [])
    got = net.gather(object(), "c", "q", {"phrasings": [], "expansions": []}, ("phones", "ledger"),
                     areas=["phone_text", "ledger"], embed_query=lambda q: [0.0], collections=(object(), object()))
    keys = [c["key"] for c in got["candidates"]]
    assert keys.index("phone_text1") < 2 and keys.index("phone_text2") < 4


def test_the_meaning_searches_of_one_question_run_side_by_side_and_keep_their_order(monkeypatch):
    """Fails on the code before: the question, its dated areas and each phrasing were searched by meaning one after
    another (live, 17 Nov, load 41: 5 calls, 17.5 s of a 70 s search; cold after a release, 145 s)."""
    import time as _t
    from services.case_search import net
    from services.embed_all import search as ES

    def meaning(case_id, vec, items, chunks, areas, **kw):
        _t.sleep(0.4)
        return [{"area": a, "key": "%s-%s" % (a, vec[0]), "text": "t", "distance": 0.1, "area_rank": 1} for a in areas]
    monkeypatch.setattr(ES, "meaning_hits", meaning)
    monkeypatch.setattr(ES, "word_hits", lambda *a, **k: [])
    vecs = {"q": [1.0], "p1": [2.0], "p2": [3.0], "p3": [4.0]}
    t0 = _t.time()
    got = net.gather(object(), "c", "q", {"phrasings": ["p1", "p2", "p3"], "expansions": []}, ("phones", "ledger"),
                     areas=["phone_text", "ledger"], embed_query=lambda q: vecs[q], collections=(object(), object()))
    took = _t.time() - t0
    assert took < 1.2, took
    keys = [c["key"] for c in got["candidates"]]
    # the order of the code before, which searched one call at a time
    assert keys == ["ledger-1.0", "phone_text-2.0", "phone_text-3.0", "phone_text-4.0", "phone_text-1.0", "ledger-2.0",
                    "ledger-3.0", "ledger-4.0"]


def test_a_meaning_search_the_store_does_not_answer_in_time_gives_the_words_and_says_so(monkeypatch):
    """Fails on the code before: the search waited for the vector store however long it took (rebuilt Ruiz case,
    23 Dec: 364 s for one query, then "pool timed out"; the Search panel never answered)."""
    import threading
    import time as _t
    from services.case_search import net
    from services.embed_all import search as ES
    release = threading.Event()

    def meaning(case_id, vec, items, chunks, areas, **kw):
        if vec[0] == 1.0:  # the question's own meaning search hangs in the store
            release.wait(10)
        return [{"area": a, "key": "m-%s-%s" % (a, vec[0]), "text": "t", "distance": 0.1, "area_rank": 1}
                for a in areas]
    monkeypatch.setattr(ES, "meaning_hits", meaning)
    monkeypatch.setattr(ES, "word_hits", lambda conn, case_id, terms, areas, **k: [
        {"area": "ledger", "key": "w1", "text": "night guard paid", "words": 2}] if "ledger" in areas else [])
    monkeypatch.setattr(net, "MEANING_WAIT_S", 0.5)
    t0 = _t.time()
    try:
        got = net.gather(object(), "c", "q", {"phrasings": ["p1"], "expansions": []}, ("ledger",),
                         areas=["ledger"], embed_query=lambda q: {"q": [1.0], "p1": [2.0]}[q],
                         collections=(object(), object()))
    finally:
        release.set()
    assert _t.time() - t0 < 3
    assert net.MEANING_LATE in got["notes"] and got["meaning_search"] is False
    assert {c["key"] for c in got["candidates"]} == {"w1", "m-ledger-2.0"}  # the words, and the phrasing that answered
    assert "ledger (words only)" in got["searched"]


def test_a_search_whose_meaning_ran_late_is_not_kept_for_paging(monkeypatch):
    """Fails on the code before: the words-only answer was kept 10 minutes, so asking again read it again."""
    from services.case_search import net
    calls = []

    def gather(*a, **k):
        calls.append(1)
        return {"candidates": _cands(2), "searched": [], "not_searched": [], "meaning_search": len(calls) > 1,
                "notes": [net.MEANING_LATE] if len(calls) == 1 else [], "clock": {}}
    monkeypatch.setattr(net, "gather", gather)
    monkeypatch.setattr(S, "_cache", {})
    monkeypatch.setattr(S, "understand", lambda conn, case, q: {
        "terms": ["q"], "names": [], "expansions": [], "windows": [], "zone": "UTC", "notes": [], "phrasings": []})
    monkeypatch.setattr(S.units, "build", lambda conn, case, h, terms: dict(h, unit="record", chars_not_shown=0))
    first = S.search(None, "c-late", "q", rank=False, phrase=False)
    again = S.search(None, "c-late", "q", rank=False, phrase=False)
    assert net.MEANING_LATE in first["notes"] and net.MEANING_LATE not in again["notes"] and len(calls) == 2
    S.search(None, "c-late", "q", rank=False, phrase=False)
    assert len(calls) == 2  # a whole answer is kept as before


def test_graph_entities_take_their_turn_in_the_shared_lists_not_lists_of_their_own(monkeypatch):
    """Fails on the code before: graph entities by name and by meaning were two more lists, so each one's first hit
    scored beside the best of every other area together (gate 17 Nov: 30 of a question's first 60 places)."""
    from services.case_search import net
    from services.embed_all import search as ES
    import importlib
    G = importlib.import_module("services.neo4j.graph_service")
    from services import vector_db_service as V

    def meaning(case_id, vec, items, chunks, areas, **kw):
        return [{"area": a, "key": "%s%d" % (a, i), "text": "t", "distance": 0.1 * i, "area_rank": i}
                for a in areas for i in range(1, 6)]

    class Vec:
        def search_entities(self, *a, **k):
            return [{"id": "e%d" % i, "text": "e", "distance": 0.1 * i, "metadata": {}} for i in range(1, 6)]

    monkeypatch.setattr(ES, "meaning_hits", meaning)
    monkeypatch.setattr(ES, "word_hits", lambda *a, **k: [])
    monkeypatch.setattr(G.graph_service, "search_nodes",
                        lambda p, **k: [{"key": "n%d" % i, "name": "N%d" % i} for i in range(1, 6)])
    monkeypatch.setattr(V, "get_vector_db_service", lambda: Vec())
    got = net.gather(object(), "c", "q", {"phrasings": [], "expansions": [], "names": ["Ann"], "terms": []},
                     ("ledger", "casework", "graph"), embed_query=lambda q: [0.0], collections=(object(), object()))
    keys = [c["key"] for c in got["candidates"]]
    # the nearest entity takes its turn after each other area's best, as a ledger row or a note does
    assert keys.index("e1") > keys.index("casework1"), keys[:14]


def test_graph_names_are_looked_up_for_names_and_identifiers_not_ordinary_words(monkeypatch):
    """Fails on the code before: every question word was looked up as a graph name, so "patients" brought every
    entity holding the word (18 of a question's first 64 places on the second demo case, 17 Nov)."""
    import importlib
    from services.case_search import net
    G = importlib.import_module("services.neo4j.graph_service")
    from services import vector_db_service as V
    asked = []
    monkeypatch.setattr(G.graph_service, "search_nodes", lambda p, **k: asked.append(p) or [])

    class Vec:
        def search_entities(self, *a, **k):
            return []
    monkeypatch.setattr(V, "get_vector_db_service", lambda: Vec())
    net._graph("c", "q", ["Ann Ross"], ["patients", "refund", "2204"], embed_query=lambda q: [0.0])
    assert asked == ["Ann Ross", "2204"]


def test_graph_connections_and_entities_are_searched_as_the_graph(monkeypatch):
    """Fails on the code before: the graph's embedded connections ("relationships") were never searched, and asking
    for "entities" (the embedded-records search's name for them) searched no graph at all."""
    import importlib
    from services.case_search import net
    from services.embed_all import search as ES
    G = importlib.import_module("services.neo4j.graph_service")
    from services import vector_db_service as V
    seen = {"areas": set(), "graph": 0}
    monkeypatch.setattr(ES, "meaning_hits", lambda c, v, i, ch, areas, **k: seen["areas"].update(areas) or [])
    monkeypatch.setattr(ES, "word_hits", lambda c, k, t, areas, **kw: seen["areas"].update(areas) or [])
    monkeypatch.setattr(G.graph_service, "search_nodes", lambda p, **k: [])

    class Vec:
        def search_entities(self, *a, **k):
            seen["graph"] += 1
            return []
    monkeypatch.setattr(V, "get_vector_db_service", lambda: Vec())
    kw = dict(embed_query=lambda q: [0.0], collections=(object(), object()))
    u = {"phrasings": [], "expansions": [], "names": [], "terms": []}
    net.gather(object(), "c", "q", u, net.KINDS, **kw)
    assert "relationships" in seen["areas"] and seen["graph"] == 1
    seen["areas"].clear()
    net.gather(object(), "c", "q", u, ("graph",), areas=["entities"], **kw)
    assert seen["graph"] == 2 and "relationships" not in seen["areas"]


def test_documents_by_their_words_join_the_shared_word_list(monkeypatch):
    """Fails on the code before: documents found by their words were a list of their own, so the first of them
    scored beside the best word hit of every other area (gate 17 Nov: two document records origin showed in its
    first 50 fell past 50)."""
    from services.case_search import net
    from services.embed_all import search as ES
    monkeypatch.setattr(ES, "meaning_hits", lambda *a, **k: [])
    monkeypatch.setattr(ES, "word_hits", lambda c, k, t, areas, **kw: [
        {"area": a, "key": "%s%d" % (a, i), "text": "refund", "words": 2} for i in range(1, 4) for a in areas])
    monkeypatch.setattr(net, "_documents_by_words", lambda conn, c, q: ([
        {"area": "documents", "key": "d%d" % i, "text": "refund", "sources": ["document words"]} for i in range(1, 4)],
        {}))
    got = net.gather(object(), "c", "refund patients", {"phrasings": [], "expansions": []}, ("ledger", "documents"),
                     embed_query=lambda q: [0.0], collections=(object(), object()))
    keys = [c["key"] for c in got["candidates"]]
    assert keys.index("d1") > keys.index("ledger1") and keys.index("d1") > keys.index("statement_pages1"), keys


def test_name_ties_share_one_list_and_far_entities_are_left_out(monkeypatch):
    """Fails on the code before: each name tie was a list of its own, so a row found by three ties of one account
    scored three credits (demo case, 17 Nov: 40 of a question's first 50 places were one account's ledger rows), and
    the graph's nearest 20 entities came in however far their meaning was."""
    import importlib
    from services.case_search import net
    from services.embed_all import search as ES
    G = importlib.import_module("services.neo4j.graph_service")
    from services import vector_db_service as V
    monkeypatch.setattr(ES, "meaning_hits", lambda c, v, i, ch, areas, **k: [
        {"area": "casework", "key": "note%d" % n, "text": "t", "distance": 0.1 * n, "area_rank": n} for n in range(1, 4)])

    def words(c, k, terms, areas, **kw):
        if terms and terms[0].startswith("004"):
            return [{"area": "ledger", "key": "row%d" % n, "text": "t", "words": 1} for n in range(1, 4)]
        return []
    monkeypatch.setattr(ES, "word_hits", words)
    monkeypatch.setattr(G.graph_service, "search_nodes", lambda p, **k: [])

    class Vec:
        def search_entities(self, *a, **k):
            return [{"id": "near", "text": "e", "distance": 0.9, "metadata": {}},
                    {"id": "far", "text": "e", "distance": 1.9, "metadata": {}}]
    monkeypatch.setattr(V, "get_vector_db_service", lambda: Vec())
    u = {"phrasings": [], "expansions": [{"term": "0042118830"}, {"term": "0042118847"}, {"term": "0042118851"}],
         "names": [], "terms": []}
    got = net.gather(object(), "c", "q", u, ("ledger", "casework", "graph"), embed_query=lambda q: [0.0],
                     collections=(object(), object()))
    keys = [c["key"] for c in got["candidates"]]
    assert keys.index("note1") < keys.index("row1") and "far" not in keys and "near" in keys, keys


def test_one_file_uploaded_twice_shows_each_page_once_with_the_other_copy_listed():
    """Fails on the code before: the same statement uploaded twice (one content hash, two files) showed each page
    twice, once a place each (second demo case, 17 Nov: four statements, eight places)."""
    a, b, c = ("%08d-0000-0000-0000-000000000000" % n for n in (1, 2, 3))
    cands = [{"area": "statement_pages", "key": "a1", "cite": "doc://%s/1" % a, "text": "statement page one"},
             {"area": "documents", "key": "b1", "cite": "doc://%s/1" % b, "text": "page one as a passage"},
             {"area": "documents", "key": "c1", "cite": "doc://%s/1" % c, "text": "another file"},
             {"area": "documents", "key": "b2", "cite": "doc://%s/2" % b, "text": "page two"}]
    out, removed = S.dedupe(cands, {a: "h1", b: "h1", c: "h2"})
    assert [h["key"] for h in out] == ["a1", "c1", "b2"] and removed == 1
    assert out[0]["also_at"] == ["doc://%s/1" % b]


# ---- a named person's own phone (followups, 20 Nov) -----------------------------------------------------------------

def _own_phone_meaning(seen):
    def meaning(case_id, vec, items, chunks, areas, phone=None, **kw):
        seen.append((tuple(vec), phone))
        if phone == "ph6":
            return [{"area": "phone_text", "key": "pay", "text": "You received $500.00 from Travis K.", "distance": 0.2,
                     "area_rank": 1}]
        out = []
        for a in areas:
            for i in range(1, 31):
                out.append({"area": a, "key": "%s%d" % (a, i), "text": "Lena Marsh %d" % i, "distance": 0.01 * i,
                            "area_rank": i})
        # the payment message is found by the whole-case search too, far down
        out.append({"area": "phone_text", "key": "pay", "text": "You received $500.00 from Travis K.", "distance": 0.9,
                    "area_rank": 40})
        return out
    return meaning


def test_a_message_on_a_named_persons_own_phone_ranks_among_the_first_for_a_question_about_her(monkeypatch):
    """Fails on the code before: a message on Lena Marsh's own phone that does not name her ("You received $500.00
    from Travis K.") ranked below 20 for "What payments did Lena Marsh receive?" (demo case, 17 Nov): her phone was
    searched only as one of all, where every message carries her name as its owner."""
    from services.case_search import net
    from services.embed_all import search as ES
    seen: list = []
    monkeypatch.setattr(ES, "meaning_hits", _own_phone_meaning(seen))
    monkeypatch.setattr(ES, "word_hits", lambda *a, **k: [])
    asked: list = []
    q = "What payments did Lena Marsh receive?"
    understood = {"phrasings": [], "expansions": [], "own_phones": [
        {"name": "Lena Marsh", "extraction_id": "ph6", "label": "Phone 6", "basis": "its own records name its owner"}]}
    got = net.gather(object(), "c", q, understood, ("phones", "documents"), areas=["phone_text", "documents"],
                     embed_query=lambda s: asked.append(s) or [float(len(s))], collections=(object(), object()))
    keys = [c["key"] for c in got["candidates"]]
    assert keys.index("pay") < 5
    # her phone was searched for the rest of the question, her name taken out
    assert "What payments did receive?" in asked
    assert any(p == "ph6" for _, p in seen)
    assert any("Lena Marsh's own phone" in s and "Phone 6" in s for s in got["searched"])
    # one more list: everything the whole-case search found is still a candidate
    assert {"phone_text%d" % i for i in range(1, 31)} <= set(keys)


def test_a_phone_filter_set_by_the_caller_is_not_widened_by_the_owners_phone(monkeypatch):
    from services.case_search import net
    from services.embed_all import search as ES
    seen: list = []
    monkeypatch.setattr(ES, "meaning_hits", _own_phone_meaning(seen))
    monkeypatch.setattr(ES, "word_hits", lambda *a, **k: [])
    understood = {"phrasings": [], "expansions": [], "own_phones": [
        {"name": "Lena Marsh", "extraction_id": "ph6", "label": "Phone 6", "basis": "b"}]}
    net.gather(object(), "c", "What did Lena Marsh get?", understood, ("phones",), areas=["phone_text"], phone="ph1",
               embed_query=lambda s: [1.0], collections=(object(), object()))
    assert {p for _, p in seen} == {"ph1"}


def test_without_name_drops_the_persons_name_and_its_possessive():
    from services.case_search import net
    assert net.without_name("What payments did Lena Marsh receive?", "Lena Marsh") == "What payments did receive?"
    assert net.without_name("Who texted Lena's phone?", "Lena Marsh") == "Who texted phone?"
    assert net.without_name("Lena Marsh", "Lena Marsh") == "Lena Marsh"


def test_own_phones_names_the_phone_whose_records_name_its_owner(monkeypatch):
    """A phone is the named person's own when its records name its owner so (no decision recorded), or when its
    owner number is saved under her name; another person's phone is not."""
    from services.phone import identities
    from services.phone import readings

    class Conn:
        def begin_nested(self):
            class N:
                def __enter__(s): return s
                def __exit__(s, *a): return False
            return N()

        def execute(self, sql, params=None):
            q = str(sql)
            if "FROM pv_extraction" in q:
                return [("ph1",), ("ph6",), ("ph7",)]
            if "pv_identity_name" in q:
                class R:
                    def __init__(s, name, display): s.name, s.display_name = name, display
                return [R("Lena", None)] if params["k"] == ["phone:+7"] else []
            raise AssertionError(q)

    owners = {
        "ph1": {"owner_identity_keys": ["phone:+1"], "decided": None,
                "candidates": [{"candidate_kind": "name", "name": "Mateo Ruiz", "occurrences": 228}]},
        "ph6": {"owner_identity_keys": ["phone:+6"], "decided": None,
                "candidates": [{"candidate_kind": "name", "name": "synthetic user 1", "occurrences": 1},
                               {"candidate_kind": "name", "name": "Lena Marsh", "occurrences": 128}]},
        # a person decided this phone's owner: its records' owner name no longer counts
        "ph7": {"owner_identity_keys": ["phone:+9"], "decided": {"identity_keys": ["phone:+9"]},
                "candidates": [{"candidate_kind": "name", "name": "Lena Marsh", "occurrences": 50}]},
    }
    monkeypatch.setattr(identities, "owner", lambda conn, e: owners[e])
    monkeypatch.setattr(readings, "phone_labels", lambda conn, c: {"ph1": "PH1", "ph6": "PH6", "ph7": "PH7"})
    got = U.own_phones(Conn(), "c", "What payments did Lena Marsh receive?")
    assert [(o["extraction_id"], o["label"], o["name"]) for o in got] == [("ph6", "PH6", "Lena Marsh")]
    assert "Lena Marsh" in got[0]["basis"]
    assert U.own_phones(Conn(), "c", "What did Harold Vint say?") == []


# ---- a reason never quotes a superseded page reading ----------------------------------------------------------------

# The live demo-case record (m112307561328350): the ledger says 9,800.00, the page was misread as 800.00.
_FENWICK = ("Cash Deposit BR 014 Fenwick on 2024-03-18 (Transaction). ## Transaction Details\nA cash deposit of 9,800.00 "
            "USD (the ledger amount; the AI reading was 800.00 USD) was made on 2024-03-18 at branch 014 Fenwick "
            "[kell-2024-03.pdf, p.1](doc://e941f20d-3001-40f4-a7db-deb6c6ad4d51/1).")
_FENWICK_ROW = ("Travis Kell made a cash deposit at branch 014 Fenwick. Date: 2024-03-18. Amount: 9800.0 (the ledger "
                "amount; read from the page as 800.0). Read from: 2024-03-18 CASH DEPOSIT BR 014 FENWICK 800.00")


def test_a_reason_quoting_the_page_misreading_shows_the_ledger_amount():
    def model(prompt):
        return json.dumps({"scores": [{"i": 1, "score": 9, "reason": "Cash deposit of 800.00 at branch 014 Fenwick, 2024-03-18"},
                                      {"i": 2, "score": 9, "reason": "Deposit of 800 at Fenwick branch"}]})
    c = [{"area": "graph", "key": "e", "text": _FENWICK, "kind": "graph"},
         {"area": "relationships", "key": "r", "text": _FENWICK_ROW, "kind": "graph"}]
    R.rerank("cash deposits at a branch", c, terms=["cash"], model_call=model)
    assert c[0]["reason"] == "Cash deposit of 9,800.00 at branch 014 Fenwick, 2024-03-18"
    assert c[1]["reason"] == "Deposit of 9800 at Fenwick branch"


def test_a_reason_keeps_figures_that_are_not_superseded_readings():
    assert R.ledger_reason("Deposit of 9,800.00 on 2024-03-18 at branch 014", _FENWICK) == \
        "Deposit of 9,800.00 on 2024-03-18 at branch 014"
    assert R.ledger_reason("Paid 800.00 for rent", "Rent 800.00 paid") == "Paid 800.00 for rent"


def test_a_reason_is_checked_against_the_whole_record_shown(fake_gather, monkeypatch):
    # live 23 Nov: the ranked text of the demo entity held only the page reading; the record shown holds both figures
    fake_gather([{"area": "graph", "key": "e", "text": "Cash Deposit BR 014 Fenwick on 2024-03-18. 800.00 USD",
                  "cite": "entity://e", "kind": "graph", "fused": 1.0}])
    monkeypatch.setattr(S.units, "build", lambda conn, case, h, terms: dict(h, text=_FENWICK, unit="record",
                                                                          chars_not_shown=0))

    def model(prompt):
        return json.dumps({"scores": [{"i": 1, "score": 9, "reason": "Cash deposit of 800.00 at branch 014 Fenwick"}]})
    r = S.search(None, "case", "cash deposits at a branch", phrase=False, model_call=model, use_cache=False)
    assert r["hits"][0]["reason"] == "Cash deposit of 9,800.00 at branch 014 Fenwick"


def test_phone_messages_are_found_by_words_a_message_answering_the_question_would_hold(monkeypatch):
    """With the word list switched on (``ask.MESSAGE_WORDS``): the model suggests words a message answering the
    question would hold, from the question alone; it never sees phone text."""
    from services.embed_all import search as ES
    from services.phone import ask as A
    monkeypatch.setattr(A, "MESSAGE_WORDS", True)
    asked = []

    def word_hits(conn, case_id, terms, areas, **kw):
        folded = [t["term"] if isinstance(t, dict) else t for t in terms]
        asked.append((folded, list(areas)))
        if "let me go" in folded and areas == ["phone_text"]:
            return [{"area": "phone_text", "key": "w1", "title": "Phone 3", "cite": "", "text": "they let me go today",
                     "words": 1, "person": "", "as_read": False}]
        return []
    monkeypatch.setattr(ES, "word_hits", word_hits)
    monkeypatch.setattr(ES, "meaning_hits", lambda *a, **k: [])
    monkeypatch.setattr(S, "understand", lambda conn, case, q: {
        "terms": ["lose", "job"], "names": [], "expansions": [], "windows": [], "zone": "UTC", "notes": [],
        "own_phones": [], "phrasings": []})
    monkeypatch.setattr(S, "file_hashes", lambda conn, cands: {})
    monkeypatch.setattr(S.units, "build", lambda conn, case, h, terms: dict(h, unit="record", chars_not_shown=0))
    prompts = []

    def model(prompt):
        prompts.append(prompt)
        if "words or short phrases a message answering it would contain" in prompt:
            return json.dumps({"words": ["let me go", "fired"]})
        return json.dumps({"scores": []})
    res = S.search(None, "c", "Did anyone lose their job?", kinds=("phones",), phrase=False, model_call=model,
                   embed_query=lambda q: [0.0], collections=(object(), object()), use_cache=False)
    assert [h["text"] for h in res["hits"]] == ["they let me go today"]
    assert res["understood"]["message_words"] == ["let me go", "fired"]
    assert any("suggested by the model from the question alone: let me go, fired" in s for s in res["searched"])
    words_prompt = next(p for p in prompts if "would contain" in p)
    assert "they let me go today" not in words_prompt and "Did anyone lose their job?" in words_prompt


def test_exact_words_or_no_ranking_model_ask_for_no_message_words(monkeypatch):
    from services.embed_all import search as ES
    monkeypatch.setattr(ES, "word_hits", lambda *a, **k: [])
    monkeypatch.setattr(ES, "meaning_hits", lambda *a, **k: [])
    monkeypatch.setattr(S, "understand", lambda conn, case, q: {
        "terms": ["job"], "names": [], "expansions": [], "windows": [], "zone": "UTC", "notes": [], "own_phones": [],
        "phrasings": []})
    monkeypatch.setattr(S, "file_hashes", lambda conn, cands: {})
    prompts = []
    S.search(None, "c", "job", kinds=("phones",), phrase=False, rank=False, model_call=lambda p: prompts.append(p) or "{}",
             embed_query=lambda q: [0.0], collections=(object(), object()), use_cache=False)
    S.search(None, "c", "job", kinds=("phones",), phrase=False, exact=True,
             model_call=lambda p: prompts.append(p) or json.dumps({"scores": []}),
             embed_query=lambda q: [0.0], collections=(object(), object()), use_cache=False)
    assert not any("would contain" in p for p in prompts)


def test_every_candidate_scored_without_the_message_words_is_still_scored_with_them(monkeypatch):
    """Fails on the code before: the message-word list's hits joined the 60 candidates the model scores and pushed as
    many others out of them, unscored and listed after every scored one (a loss for a question that had them)."""
    from services.embed_all import search as ES
    from services.phone import ask as A
    monkeypatch.setattr(A, "MESSAGE_WORDS", True)
    others = [{"area": "ledger", "key": "l%d" % i, "title": "", "cite": "", "text": "row %d" % i, "words": 1, "person": "",
               "as_read": False} for i in range(R.MAX_CANDIDATES)]
    msgs = [{"area": "phone_text", "key": "m%d" % i, "title": "", "cite": "", "text": "they let me go %d" % i, "words": 1,
             "person": "", "as_read": False} for i in range(5)]

    def word_hits(conn, case_id, terms, areas, **kw):
        folded = [t["term"] if isinstance(t, dict) else t for t in terms]
        if areas == ["phone_text"]:
            return [dict(m) for m in msgs] if "let me go" in folded else []
        return [dict(h) for h in others] if "ledger" in areas else []
    monkeypatch.setattr(ES, "word_hits", word_hits)
    monkeypatch.setattr(ES, "meaning_hits", lambda *a, **k: [])
    monkeypatch.setattr(S, "understand", lambda conn, case, q: {
        "terms": ["job"], "names": [], "expansions": [], "windows": [], "zone": "UTC", "notes": [], "own_phones": [],
        "phrasings": []})
    monkeypatch.setattr(S, "file_hashes", lambda conn, cands: {})

    def model(prompt):
        if "would contain" in prompt:
            return json.dumps({"words": ["let me go"]})
        n = len([l for l in prompt.splitlines() if l.startswith("[") and "] (" in l])
        return json.dumps({"scores": [{"i": k + 1, "score": 5, "reason": "r"} for k in range(n)]})
    r = S.ranked(None, "c", "Did anyone lose their job?", kinds=("phones", "ledger"), phrase=False, model_call=model,
                 embed_query=lambda q: [0.0], collections=(object(), object()), use_cache=False)
    scored = {c["key"] for c in r["candidates"] if c.get("score") is not None}
    assert {h["key"] for h in others} <= scored and {m["key"] for m in msgs} <= scored
    assert r["ranking"]["not_scored"] == 0


def test_a_ranked_search_keeps_the_nearest_phone_windows_past_the_cutoff_and_an_unranked_one_does_not(monkeypatch):
    """Fails on the code before (lx-aireader 30 Nov): the case search never asked the meaning search for the phone
    windows past its distance cutoff, so "Did anyone lose their job?" got no message by meaning on the demo case."""
    from services.embed_all import search as ES
    asked = []

    def meaning(case_id, vec, items, chunks, areas, phone_windows_past_cutoff=0, **kw):
        asked.append(phone_windows_past_cutoff)
        return []
    monkeypatch.setattr(ES, "meaning_hits", meaning)
    monkeypatch.setattr(ES, "word_hits", lambda *a, **k: [])
    monkeypatch.setattr(S, "understand", lambda conn, case, q: {
        "terms": ["job"], "names": [], "expansions": [], "windows": [], "zone": "UTC", "notes": [], "own_phones": [],
        "phrasings": []})
    monkeypatch.setattr(S, "file_hashes", lambda conn, cands: {})
    S.search(None, "c", "job", kinds=("phones",), phrase=False, model_call=lambda p: json.dumps({"words": []}),
             embed_query=lambda q: [0.0], collections=(object(), object()), use_cache=False)
    assert asked and set(asked) == {ES.PHONE_WINDOWS_PAST_CUTOFF}
    asked.clear()
    S.search(None, "c", "job", kinds=("phones",), phrase=False, rank=False, model_call=lambda p: "{}",
             embed_query=lambda q: [0.0], collections=(object(), object()), use_cache=False)
    assert asked and set(asked) == {0}



def test_phone_windows_past_the_cutoff_are_kept_only_when_no_list_found_a_phone_message(monkeypatch):
    """H1, Demo 2 (30 Nov): windows past the cutoff added beside the messages the search had found changed which
    statements Ask wrote ("check 2209 goes out" left out in 2 of 5 runs, 0 of 4 on the code before)."""
    from services.case_search import net
    from services.embed_all import search as ES

    def hit(key, dist, past=False):
        h = {"area": "phone_text", "key": key, "title": key, "cite": "rec://" + key, "text": key, "distance": dist,
             "person": "", "as_read": False, "area_rank": 1}
        if past:
            h["past_cutoff"] = True
        return h
    found = {"q": [hit("far", 1.5, True)], "other": [hit("near", 1.1)]}

    def meaning(case_id, vec, items, chunks, areas, **kw):
        return [dict(h) for h in found["other" if vec == [2.0] else "q"]]
    monkeypatch.setattr(ES, "meaning_hits", meaning)
    # an unrelated window holding the question's own words does not count as a message found (demo case, D4)
    monkeypatch.setattr(ES, "word_hits", lambda conn, case_id, terms, areas, **k: [
        {"area": "phone_text", "key": "worded", "title": "", "cite": "rec://worded", "text": "job", "words": 1,
         "person": "", "as_read": False}] if areas == ["phone_text"] else [])
    embed = {"lose job": [1.0], "fired": [2.0]}
    got = net.gather(object(), "c", "lose job", {"phrasings": ["fired"], "expansions": []}, ("phones",),
                     areas=["phone_text"], embed_query=lambda q: embed[q], collections=(object(), object()),
                     graded=True)
    assert "far" not in [c["key"] for c in got["candidates"]] and "near" in [c["key"] for c in got["candidates"]]
    alone = net.gather(object(), "c", "lose job", {"phrasings": [], "expansions": []}, ("phones",),
                       areas=["phone_text"], embed_query=lambda q: embed[q], collections=(object(), object()),
                       graded=True)
    assert "far" in [c["key"] for c in alone["candidates"]]


def test_the_model_word_list_is_off_and_asks_no_model(monkeypatch):
    """lx-aireader 30 Nov: with the meaning search reaching phone windows past its cutoff, the word list added no
    record on the 15 Ask questions and cost a third of each question; it is off and makes no model call."""
    from services.embed_all import search as ES
    from services.phone import ask as A
    assert A.MESSAGE_WORDS is False
    monkeypatch.setattr(ES, "word_hits", lambda *a, **k: [])
    monkeypatch.setattr(ES, "meaning_hits", lambda *a, **k: [])
    monkeypatch.setattr(S, "understand", lambda conn, case, q: {
        "terms": ["job"], "names": [], "expansions": [], "windows": [], "zone": "UTC", "notes": [], "own_phones": [],
        "phrasings": []})
    monkeypatch.setattr(S, "file_hashes", lambda conn, cands: {})
    prompts = []
    S.search(None, "c", "Did anyone lose their job?", kinds=("phones",), phrase=False,
             model_call=lambda p: prompts.append(p) or json.dumps({"scores": []}),
             embed_query=lambda q: [0.0], collections=(object(), object()), use_cache=False)
    assert not any("would contain" in p for p in prompts)


def test_the_ranker_sees_a_phone_window_found_by_meaning_whole_when_it_holds_no_question_word():
    """'Did anyone lose their job?' (demo case): the answering line 'they let me go today' holds no question word and
    sat past the 900-character cut, so the ranker graded its window 1 of 10. A window found by meaning with none of the
    question's words is shown whole; a window holding them, or found by words, keeps the cut around them."""
    lines = ["[20:%02d] Travis: meet at dock 3 with the van" % i for i in range(30)]
    lines[25] = "[20:25] Travis: they let me go today"
    window = "\n".join(lines)
    assert len(window) > R.CANDIDATE_CHARS
    worded = window.replace("[20:02] Travis: meet at dock 3 with the van", "[20:02] Travis: the job is at dock 3")
    prompts = []

    def model(prompt):
        prompts.append(prompt)
        return json.dumps({"scores": [{"i": k, "score": 5, "reason": "r"} for k in (1, 2, 3)]})
    c = [{"area": "phone_text", "key": "w:0", "text": window, "kind": "phone_text", "sources": ["meaning"]},
         {"area": "phone_text", "key": "w:1", "text": worded, "kind": "phone_text", "sources": ["meaning"]},
         {"area": "phone_text", "key": "w:2", "text": window, "kind": "phone_text", "sources": ["words"]}]
    R.rerank("Did anyone lose their job?", c, terms=["lose", "job"], model_call=model)
    shown = re.split(r"\[\d\] \(", prompts[0].split("\n\nAnswer with JSON")[0])[1:]
    assert window in shown[0] and "they let me go today" in shown[0]
    assert "the job is at dock 3" in shown[1] and len(shown[1]) < R.CANDIDATE_CHARS + 100
    assert len(shown[2]) < R.CANDIDATE_CHARS + 100
