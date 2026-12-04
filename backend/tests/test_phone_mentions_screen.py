"""The "What people said" screen (pd-mentions): topics and what the check found, each count the length of the list it
opens; what Loupe read, in a sentence; the record it matched, with its source; a person's "Not the same" kept beside
Loupe's match; and a link to a message landing on its mention. Invented people and records."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from services.mentions import kinds as K, service as S

UTC = timezone.utc
CASE = "00000000-0000-0000-0000-0000000000c1"
PHONE = "00000000-0000-0000-0000-0000000000e1"
NOW = datetime(2025, 3, 5, 12, 0, tzinfo=UTC)

FITS = {"source": "financial", "source_label": "Financial", "verdict": "fits", "verdict_label": "Fits",
        "text": "CASH WITHDRAWAL, $1,100.00, on Wed 5 Mar.", "note": "", "strong": True, "refs_total": 1,
        "refs": [{"ref": "financial_transaction:t1", "label": "Withdrawal · Wed 5 Mar"}]}
AGAINST = {"source": "places", "source_label": "Places", "verdict": "contradicts", "verdict_label": "Contradicts",
           "text": "Ada Quill's phone is elsewhere at all 4 positions.", "note": "", "strong": False, "refs_total": 4,
           "refs": [{"ref": "phone_record:p1", "label": "Ada Quill · Wed 5 Mar, 21:00"}]}
CONTEXT = {"source": "documents", "source_label": "Documents", "verdict": "context", "verdict_label": "Context",
           "text": "1 document names it.", "note": "", "strong": False, "refs_total": 1,
           "refs": [{"ref": "evidence_file:f1", "label": "statement.pdf"}]}


def row(kind="money", outcome="fits_strongly", checks=(FITS,), checked=True, state="read", uid=None, minute=0, **reading):
    uid = uid or str(uuid.uuid4())
    at = NOW.replace(minute=minute)
    return SimpleNamespace(
        id=uuid.uuid4(), case_id=uuid.UUID(CASE), extraction_id=uuid.UUID(PHONE), record_uid=uid, record_kind="message",
        at=at, copy_key=f"k{uid}", kind=kind, start=0, end=5, phrase="1,100",
        context={"body": "1,100 like you said", "body_from": 0, "speaker": "ada", "addressee": ["ben"]},
        reading={"kind": kind, "who": ["ada"], "when": {"start": at.isoformat(), "end": at.isoformat(), "zone": "UTC",
                                                         "label": "Wed 5 Mar 2025 12:00 to 14:00", "words": "today"},
                 **reading},
        reader="rules", state=state, corrected=None, corrected_fields=[], decided_by=None, decided_by_name=None,
        decided_at=None, decided_reason=None, outcome=outcome if checked else None,
        result={"checks": list(checks), "basis": "b", "why": "w"}, checked_at=NOW if checked else None)


def test_every_kind_has_one_topic_and_the_topics_cover_them():
    assert set(K.TOPIC_OF) == set(K.KINDS)
    assert set(K.TOPIC_OF.values()) == set(K.TOPICS)


def test_what_the_check_found_in_four_answers():
    assert S.check_of(row(outcome="fits_weakly")) == "supported"
    assert S.check_of(row(outcome="contradicts_weakly", checks=(AGAINST,))) == "contradicted"
    assert S.check_of(row(outcome="cant_tell", checks=())) == "nothing"
    assert S.check_of(row(checked=False)) == "not_checked"


def test_the_found_record_is_the_check_that_decided_with_its_source_and_first_record():
    f = S.found_of(row(outcome="fits_strongly", checks=(CONTEXT, FITS)))
    assert f["source_label"] == "Financial" and f["ref"] == "financial_transaction:t1"
    assert f["text"].startswith("CASH WITHDRAWAL")
    g = S.found_of(row(kind="home_away", outcome="contradicts", checks=(CONTEXT, AGAINST)))
    assert g["source_label"] == "Places" and g["ref"] == "phone_record:p1"
    assert S.found_of(row(outcome="cant_tell", checks=(CONTEXT,))) is None


def test_what_loupe_read_is_a_sentence_about_the_thing_not_about_how_loupe_works():
    people = {"ada": "Ada Quill", "ben": "Ben Rook"}
    money = S.read_text(S.effective(row(amounts_minor=[110000])), people)
    assert money.startswith("A payment of $1,100, by Ada Quill, Wed 5 Mar 2025")
    meet = S.read_text({"kind": "meeting", "who": ["ada"], "with": ["ben"], "when": {"label": "Wed 5 Mar", "words": None}},
                       people)
    assert meet == "Ada Quill: a meeting with Ben Rook, Wed 5 Mar (no time named, so the hours around the message)."
    for kind in K.KINDS:
        words = S.read_text({"kind": kind}, people)
        assert "rule" not in words.lower() and "model" not in words.lower() and words.endswith(".")


def test_not_the_same_counts_as_nothing_found_and_keeps_loupes_match(monkeypatch):
    r = row(outcome="fits_strongly", checks=(FITS,))
    monkeypatch.setattr(S, "get", lambda db, c, m: r)
    monkeypatch.setattr(S, "CaseData", lambda db, c: None)
    monkeypatch.setattr(S, "_check_row", lambda data, x: None)
    monkeypatch.setattr(S, "detail", lambda db, c, m: {"id": str(r.id)})
    db = SimpleNamespace(commit=lambda: None)
    S.correct(db, CASE, r.id, values=None, action="not_same", reason=None, user=SimpleNamespace(full_name="Ada Lead"))
    assert S.check_of(r) == "nothing"
    assert r.outcome == "fits_strongly"  # Loupe's own outcome stays stored
    m = S.match_of(r)
    assert m["decision"] == "not_same" and m["by"] == "Ada Lead" and m["ref"] == "financial_transaction:t1"
    assert S.found_of(r)["ref"] == "financial_transaction:t1"  # still shown, beside the decision
    assert r.state == "read"  # the reading itself is not confirmed by this
    S.correct(db, CASE, r.id, values=None, action="restore", reason=None, user=None)
    assert S.match_of(r) is None and S.check_of(r) == "supported"


def test_confirming_records_the_matched_record_and_who(monkeypatch):
    r = row(outcome="fits_strongly", checks=(FITS,))
    monkeypatch.setattr(S, "get", lambda db, c, m: r)
    monkeypatch.setattr(S, "CaseData", lambda db, c: None)
    monkeypatch.setattr(S, "_check_row", lambda data, x: None)
    monkeypatch.setattr(S, "detail", lambda db, c, m: {})
    S.correct(SimpleNamespace(commit=lambda: None), CASE, r.id, values=None, action="confirm", reason=None,
              user=SimpleNamespace(full_name="Ada Lead"))
    assert r.state == "confirmed" and S.match_of(r)["decision"] == "confirmed"
    assert S.match_of(r)["ref_label"] == "Withdrawal · Wed 5 Mar"


def _listing(monkeypatch, rows, **kw):
    monkeypatch.setattr(S, "CaseData", lambda db, c: SimpleNamespace(people=lambda: [{"key": "ada", "label": "Ada Quill"}]))
    monkeypatch.setattr(S, "phone_labels", lambda db, c: {PHONE: "PH1"})
    monkeypatch.setattr(S, "_phones", lambda db, c: [PHONE])
    monkeypatch.setattr(S, "_rows", lambda db, c, phones=None: rows)
    monkeypatch.setattr(S, "latest_runs", lambda db, c: {})
    monkeypatch.setattr(S.MS, "count", lambda db, c, p: 10)
    monkeypatch.setattr(S.MS, "parts", lambda db, c, p: {"messages": 10, "emails": 0, "notes": 0, "calendar": 0, "messages_unread": 0, "texts": 10})
    monkeypatch.setattr(S, "english_for", lambda db, c, uids: {rows[0].record_uid: {"text": "Tomorrow at 8", "corrected_by": None, "machine": True}})
    return S.listing(None, CASE, **kw)


def _mixed():
    return [row("money", "fits_strongly", minute=1), row("money", "cant_tell", checks=(), minute=2),
            row("travel", "contradicts", checks=(AGAINST,), minute=3), row("meeting", "cant_tell", checks=(), minute=4),
            row("plan", None, checked=False, minute=5), row("deleted", "cant_tell", checks=(), minute=6)]


def test_each_count_is_the_length_of_the_list_it_opens(monkeypatch):
    rows = _mixed()
    every = _listing(monkeypatch, rows)
    topics = {t["topic"]: t["n"] for t in every["topics"]}
    checks = {c["check"]: c["n"] for c in every["checks"]}
    assert topics == {"money": 2, "places": 1, "meetings": 2, "home_away": 0, "sent": 1}
    assert checks == {"supported": 1, "contradicted": 1, "nothing": 3, "not_checked": 1}
    assert sum(topics.values()) == sum(checks.values()) == every["all"] == every["total"] == 6
    for t, n in topics.items():
        assert _listing(monkeypatch, rows, topic=t)["total"] == n
    for c, n in checks.items():
        assert _listing(monkeypatch, rows, check=c)["total"] == n
    money = _listing(monkeypatch, rows, topic="money")
    assert {c["check"]: c["n"] for c in money["checks"]} == {"supported": 1, "contradicted": 0, "nothing": 1, "not_checked": 0}
    assert _listing(monkeypatch, rows, topic="money", check="nothing")["total"] == 1


def test_a_row_carries_what_was_read_what_was_found_and_its_english(monkeypatch):
    rows = _mixed()
    got = _listing(monkeypatch, rows, topic="money", check="supported")
    m = got["mentions"][0]
    assert m["topic_label"] == "Money" and m["check_label"] == "Supported"
    assert m["read_text"].startswith("Money, with no amount named, by Ada Quill")
    assert m["found"]["ref"] == "financial_transaction:t1" and m["found"]["source_label"] == "Financial"
    assert m["english"]["text"] == "Tomorrow at 8" and m["look_day"] == "2025-03-05"
    assert m["read_by"] == K.READ_BY


def test_a_link_to_a_message_puts_its_mention_first_even_when_filtered_out(monkeypatch):
    rows = _mixed()
    target = rows[3]  # a meeting
    got = _listing(monkeypatch, rows, topic="money", record=target.record_uid)
    assert got["focus"] == str(target.id) and got["mentions"][0]["id"] == str(target.id)
    got = _listing(monkeypatch, rows, focus=str(rows[0].id))
    assert got["focus"] == str(rows[0].id)
    assert [m["id"] for m in got["mentions"]].count(str(rows[0].id)) == 1


def test_the_reading_time_on_this_server_uses_the_measured_rate():
    e = S.rules_estimate(1093)
    assert e["usd"] == 0 and 9 <= e["seconds"] <= 11 and "Measured" in e["basis"]


def test_a_mention_nothing_tests_names_what_the_case_lacks():
    r = row(kind="money", outcome="cant_tell", checks=())
    r.result = {"checks": [], "basis": "nothing in the case tests it yet", "why": "Nothing in the case could be read for it.",
                "would_test": ["the statement for the account the money moved through"]}
    v = S._view(r, [r], {PHONE: "PH1"}, {"ada": "Ada Quill"})
    assert v["why"] == ("Nothing in the case can test it yet. It needs the statement for the account the money moved "
                        "through.")
    assert S.C.untested_words([]) == "Nothing in the case could be read for it."
