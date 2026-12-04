"""Set up the phones (pd-trust D): the count of decisions for investigators, owners with Loupe's suggestion marked
as one and the number a one-click confirm sets, the case zone's state, and the system owner's section holding only
real problems (a partly read report), never the readings waiting for a check. Synthetic data only."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from services.phone import setup_page
from tests.phone_pg import fresh_engine, make_case, needs_template
from tests.phone_streams_fixture import at, phone

pytestmark = needs_template
OWNER = "phone:+12025550100"


def msg(instant, who):
    return dict(kind="message", instant=instant, body="hello", direction="incoming", thread=None, app="WhatsApp",
                parties=[(who, "sender", False, None, None), (OWNER, "recipient", True, None, None)])


def _same_counts(c, ext):
    """The report's own count matches what was kept: read in full and the same."""
    c.execute(text("UPDATE phone_extraction_documents SET source_counts = CAST(:s AS jsonb) WHERE extraction_id = :e"),
              {"e": ext, "s": json.dumps({"paths": {
                  "project/decodedData/modelType[InstantMessage]/model[InstantMessage]": {"elements": 1}}})})


@pytest.fixture(autouse=True)
def _no_disk_memo(monkeypatch):
    monkeypatch.setenv("PHONE_FACTS_MEMO_DIR", "")


def test_the_page_counts_decisions_and_lists_only_real_problems_for_the_system_owner():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            whole, _ = phone(c, case, events=[msg(at(2023, 5, 1), "phone:+12025550201")])
            _same_counts(c, whole)
            cut, _ = phone(c, case, label="C4", events=[msg(at(2023, 5, 2), "phone:+12025550202")],
                           capture_state="captured_incomplete")
            c.execute(text("UPDATE phone_extractions SET flags = CAST(:f AS jsonb) WHERE id = :e"), {"e": cut, "f": json.dumps(
                {"incomplete_source": {"line": 632, "open_path": "project/decodedData/modelType[Password]/model[Password]"}})})
        with engine.begin() as c:
            d = setup_page.page(c, str(case))
    # two phones whose owner nobody confirmed, and a case zone nobody chose
    assert len(d["owners"]) == 2 and all(o["state"] in ("suggested", "unknown") for o in d["owners"])
    sugg = [o for o in d["owners"] if o["state"] == "suggested"]
    assert sugg and all(o["identity_key"] == OWNER and o["suggested"] for o in sugg)
    assert d["zone"]["state"] != "chosen"
    assert d["count"] == 2 + 1 + len(d["same"])
    assert d["count_words"].startswith("%d decisions for investigators." % d["count"])
    # the partly read report is the system owner's one problem; the whole one is not listed
    assert [(p["kind"], p["extraction_id"]) for p in d["problems"]] == [("partly_read", str(cut))]
    assert d["problems"][0]["link"].endswith("/phones/%s/complete" % cut)
    assert d["count_words"].endswith("1 thing for your system owner.")
    assert str(whole) not in [p["extraction_id"] for p in d["problems"]]


def test_a_chosen_zone_is_not_a_decision():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, events=[msg(at(2023, 5, 1), "phone:+12025550201")])
            _same_counts(c, ext)
            c.execute(text("INSERT INTO case_display_settings (case_id, time_zone, updated_by, updated_at) SELECT :c, "
                           "'America/New_York', owner_user_id, now() FROM cases WHERE id = :c"), {"c": case})
        with engine.begin() as c:
            before = setup_page.page(c, str(case))
    assert before["zone"]["state"] == "chosen"
    assert before["count"] == 1 + len(before["same"])
    assert before["count_words"].endswith("Nothing for your system owner.")


def test_same_person_words_never_recapitalise_an_identifier():
    s = {"id": "s1", "identities": [{"identity_key": "email:travis.kell@example.net", "value_display": "travis.kell@example.net"}],
         "reasons": [{"reason": "dossier_contact"}], "level": "moderate", "dossier_id": "d1", "expected_revision": "r"}
    row = setup_page._same_entry(s, {"email:travis.kell@example.net": [("PH2", "Travis Kell"), ("PH4", "T")]},
                                 {"d1": "Travis Kell"})
    assert row["who"] == "Travis Kell and “T”"
    assert "travis.kell@example.net" in row["why"] and "Travis.kell" not in row["why"]
    assert "“T” on PH4" in row["why"]


def test_owner_clues_name_other_phones_by_tag_and_take_at_most_two_from_one_source():
    raw = [{"kind": "saved_elsewhere", "what": "Saved on Phone H1 · 2024 extraction as", "value": "Avery", "source":
            "Other phones in this case", "phone": "e8"},
           {"kind": "saved_elsewhere", "what": "Saved on C3 as", "value": "Orrin", "source": "Other phones in this case",
            "phone": "e3"},
           {"kind": "saved_elsewhere", "what": "Saved on C2 as", "value": "O", "source": "Other phones in this case",
            "phone": "e2"},
           {"kind": "account", "what": "Account", "value": "@orrin", "source": "Messages it sent"}]
    out = setup_page._clues(raw, {"e8": {"tag": "PH8"}, "e3": {"tag": "PH3"}, "e2": {"tag": "PH2"}})
    assert [(c["what"], c["value"]) for c in out] == [("Its number is saved on PH8 as", "Avery"),
                                                       ("Its number is saved on PH3 as", "Orrin"),
                                                       ("Account", "@orrin")]
