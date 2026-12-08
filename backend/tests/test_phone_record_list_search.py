"""The search box on a record type's list (lx-contactsearch): ``type_lists.page(q=...)`` and the route's ``q``.

A contact is found by any text a person can see on it or on a record nested in it (name, numbers, e-mails, accounts,
notes), with case, accents and punctuation ignored, a phone number however it is written, the exact total, keyset
windows, the phone scope and the other filters kept, and a corrected value matched by its correction only. Synthetic
data only."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from services.phone import sweep, type_lists
from tests.phone_pg import fld, fresh_engine, make_case, make_extraction, model, needs_template, refs

pytestmark = needs_template


def contacts():
    s = lambda v: ("String", v)  # noqa: E731
    out = [
        (0, None, 0, model("Contact", [fld("Name", s("José Núñez")), fld("Notes", s("met at the docks")),
                                       fld("Account", s("jnunez_work")), refs("Entries", 1, 2, 3)])),
        (1, 0, 0, model("PhoneNumber", [fld("Value", s("+1 (201) 555-0102"))])),
        (2, 0, 0, model("EmailAddress", [fld("Value", s("Jose.N@Example.com"))])),
        (3, 0, 0, model("UserID", [fld("Value", s("jn77"))])),
        (4, None, 4, model("Contact", [fld("Name", s("Ana Ruiz")), refs("Entries", 5), refs("AdditionalInfo", 6)],
                           deleted_state="Deleted")),
        (5, 4, 4, model("PhoneNumber", [fld("Value", s("2015550199"))])),
        (6, 4, 4, model("KeyValueModel", [fld("Key", s("Alias")), fld("Value", s("hiddenword"))])),
        (7, None, 7, model("Contact", [fld("Name", s("Bo Lin")), refs("Entries", 8)])),
        (8, 7, 7, model("PhoneNumber", [fld("Value", s("201 555 0102"))])),
        # a contact shared in a message: nested, found by its own number one level down
        (9, None, 9, model("InstantMessage", [fld("Body", s("here is the number")), refs("SharedContacts", 10)])),
        (10, 9, 9, model("Contact", [fld("Name", s("Dana Shared")), refs("Entries", 11)])),
        (11, 10, 9, model("PhoneNumber", [fld("Value", s("+12015550177"))])),
    ]
    for i in range(5):  # five more for the windows
        out.append((12 + i, None, 12 + i, model("Contact", [fld("Name", s("Zed Walker %d" % i))])))
    return out


@pytest.fixture
def world():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            other = make_case(c)
            ext = make_extraction(c, case, contacts())
            second = make_extraction(c, case, [
                (0, None, 0, model("Contact", [fld("Name", ("String", "Jose Second Phone")), refs("Entries", 1)])),
                (1, 0, 0, model("PhoneNumber", [fld("Value", ("String", "(201)5550102"))]))], label="C78")
            far = make_extraction(c, other, contacts(), label="C9")
        for e in (ext, second, far):
            sweep.interpret_one(engine, e)
        yield {"engine": engine, "case": str(case), "ext": str(ext), "second": str(second), "far": str(far)}


def listed(w, q, phones=None, mt="Contact", **kw):
    with w["engine"].connect() as c:
        return type_lists.page(c, w["case"], mt, extraction_ids=[w["ext"]] if phones is None else phones, q=q, **kw)


def names(page):
    return sorted(i["cells"]["Name"]["text"] for i in page["items"])


def test_every_way_of_writing_a_number_finds_the_same_contacts(world):
    want = ["Bo Lin", "José Núñez"]
    for typed in ("2015550102", "(201) 555-0102", "+1 201 555 0102", "201-555-0102", "+12015550102", "201.555.0102"):
        p = listed(world, typed)
        assert names(p) == want, typed
        assert p["total"] == 2 and p["unsearched_total"] == 9 and p["q"] == typed


def test_case_and_accents_are_ignored_both_ways(world):
    assert names(listed(world, "jose")) == ["José Núñez"]
    assert names(listed(world, "JOSÉ NÚÑEZ")) == ["José Núñez"]
    assert names(listed(world, "nunez")) == ["José Núñez"]


def test_every_visible_field_of_a_contact_and_its_nested_records_is_searched(world):
    for typed in ("docks", "jnunez_work", "jose.n@example", "jn77"):
        assert names(listed(world, typed)) == ["José Núñez"], typed
    assert names(listed(world, "dana")) == ["Dana Shared"]
    assert names(listed(world, "2015550177", placement="nested")) == ["Dana Shared"]  # one level below a nested contact


def test_a_hidden_value_and_its_label_are_not_searched(world):
    assert listed(world, "hiddenword")["total"] == 0
    assert listed(world, "alias")["total"] == 0


def test_no_match_is_an_exact_zero_with_the_list_size_beside_it(world):
    p = listed(world, "nobody here")
    assert p["total"] == 0 and p["items"] == [] and p["unsearched_total"] == 9 and p["next"] is None


def test_blank_or_punctuation_only_is_no_search(world):
    for typed in (None, "", "   ", "()-"):
        p = listed(world, typed)
        assert p["total"] == p["unsearched_total"] == 9 and p["q"] is None


def test_scope_one_phone_chosen_phones_and_every_phone(world):
    assert names(listed(world, "jose")) == ["José Núñez"]
    assert names(listed(world, "jose", phones=[world["second"]])) == ["Jose Second Phone"]
    both = listed(world, "2015550102", phones=[world["ext"], world["second"]])
    assert names(both) == ["Bo Lin", "Jose Second Phone", "José Núñez"]
    every = listed(world, "2015550102", phones=[])
    assert every["total"] == 3 and every["unsearched_total"] == 10  # the other case's phone is never read


def test_other_filters_still_apply(world):
    assert names(listed(world, "2015550199")) == ["Ana Ruiz"]
    assert listed(world, "2015550199", deleted="hide")["total"] == 0
    assert names(listed(world, "201555", deleted="only")) == ["Ana Ruiz"]
    assert listed(world, "dana", placement="top")["total"] == 0
    top = listed(world, "zed", placement="top")
    assert top["total"] == 5 and top["unsearched_total"] == 8


def test_windows_past_the_first_hold_the_right_rows_once(world):
    for sort in type_lists.SORTS:
        for direction in ("asc", "desc"):
            seen, cursor = [], None
            while True:
                p = listed(world, "walker", sort=sort, direction=direction, limit=2, cursor=cursor)
                assert p["total"] == 5
                seen += [i["cells"]["Name"]["text"] for i in p["items"]]
                cursor = p["next"]
                if not cursor:
                    break
            assert sorted(seen) == ["Zed Walker %d" % i for i in range(5)], (sort, direction)


def test_a_window_cannot_continue_another_search(world):
    p = listed(world, "walker", limit=2)
    with pytest.raises(type_lists.StaleWindow):
        listed(world, "zed", limit=2, cursor=p["next"])
    with pytest.raises(type_lists.StaleWindow):
        listed(world, None, limit=2, cursor=p["next"])


def _correct(w, name, corrected):
    with w["engine"].connect() as c:
        uid = next(i["record_uid"] for i in type_lists.page(c, w["case"], "Contact", extraction_ids=[w["ext"]])["items"]
                   if i["cells"]["Name"]["text"] == name)
    with w["engine"].begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))  # the reading side is under test here
        c.execute(text(
            "INSERT INTO phone_value_corrections (id, case_id, extraction_id, record_uid, field_path, value_index, "
            "value_type, machine_text, corrected_text, decision_id) VALUES (:i, :c, :e, :u, 'Name', 0, 'String', "
            ":m, :v, :d)"), {"i": uuid.uuid4(), "c": w["case"], "e": w["ext"], "u": uid, "m": name, "v": corrected,
                             "d": uuid.uuid4()})


def test_a_corrected_value_is_searched_by_its_correction_only(world):
    _correct(world, "Bo Lin", "Bohdan Lindqvist")
    assert names(listed(world, "lindqvist")) == ["Bohdan Lindqvist"]
    assert listed(world, "bo lin")["total"] == 0  # the machine reading stays visible but is not searched
    assert names(listed(world, "2015550102")) == ["Bohdan Lindqvist", "José Núñez"]  # its other fields still are


def test_a_correction_is_searched_after_the_phone_is_read_again(world):
    _correct(world, "Bo Lin", "Bohdan Lindqvist")
    with world["engine"].begin() as c:  # a stale reading: the next pass reads the phone again, correction included
        c.execute(text("UPDATE phone_interpretation_state SET interpreter_version = NULL WHERE extraction_id = :e"),
                  {"e": world["ext"]})
    assert sweep.interpret_one(world["engine"], world["ext"]).get("status") not in ("current", "busy", "held", "skipped")
    with world["engine"].connect() as c:
        assert c.execute(text("SELECT count(*) FROM phone_texts WHERE extraction_id = :e AND effective_value = "
                              "'Bohdan Lindqvist'"), {"e": world["ext"]}).scalar() == 1
    assert names(listed(world, "lindqvist")) == ["Bohdan Lindqvist"]
    assert listed(world, "bo lin")["total"] == 0


def test_the_python_and_sql_matches_agree(world):
    terms = type_lists.search_terms("+1 201 555 0102")
    assert type_lists.text_matches("1 201 555 0102", terms) and type_lists.text_matches("12015550102", terms)
    assert not type_lists.text_matches("call 201 or 555 0102", terms)
    assert type_lists.text_matches("hiddenword", type_lists.search_terms("hiddenword"), is_sensitive=True)
    assert not type_lists.text_matches("a hiddenword", type_lists.search_terms("hiddenword"), is_sensitive=True)


def test_only_the_lists_measured_fast_take_a_search(world):
    assert type_lists.SEARCHABLE_TYPES == {"Contact"}
    with pytest.raises(type_lists.NotSearchable):
        listed(world, "number", mt="InstantMessage")
    assert listed(world, "  ", mt="InstantMessage")["total"] == 1  # a blank search is no search


def test_the_route_takes_the_search(world):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from postgres.models.enums import GlobalRole
    from postgres.models.user import User
    from postgres.session import get_db
    from routers.phones import router
    from routers.users import get_current_db_user

    Session = sessionmaker(bind=world["engine"])
    with world["engine"].connect() as c:
        owner = c.execute(text("SELECT owner_user_id FROM cases WHERE id = :c"), {"c": world["case"]}).scalar()
        email = c.execute(text("SELECT email FROM users WHERE id = :u"), {"u": owner}).scalar()
    app = FastAPI()
    app.include_router(router)

    def db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = db
    app.dependency_overrides[get_current_db_user] = lambda: User(
        id=owner, email=email, name="Owner", password_hash="x", global_role=GlobalRole.user, is_active=True)
    api = TestClient(app)
    base = {"case_id": world["case"], "phones": world["ext"]}
    r = api.get("/api/phones/record-lists/Contact", params={**base, "q": "(201) 555-0102"})
    assert r.status_code == 200 and r.json()["total"] == 2 and r.json()["unsearched_total"] == 9
    r = api.get("/api/phones/record-lists/Contact", params={**base, "q": "walker", "limit": 2})
    nxt = api.get("/api/phones/record-lists/Contact", params={**base, "q": "walker", "limit": 2, "cursor": r.json()["next"]})
    assert nxt.status_code == 200 and nxt.json()["total"] == 5
    assert {i["record_uid"] for i in r.json()["items"]}.isdisjoint(i["record_uid"] for i in nxt.json()["items"])
    assert api.get("/api/phones/record-lists/Contact", params={**base, "q": "x" * 201}).status_code == 422
    refused = api.get("/api/phones/record-lists/InstantMessage", params={**base, "q": "number"})
    assert refused.status_code == 422 and "Contacts can" in refused.json()["detail"]
