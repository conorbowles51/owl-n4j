"""lx-phoneopen: a phone's name until a person names it, its overview (whose phone, device and extraction, counts
by kind), and an owner set by name. Synthetic phones and header values only."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from services.phone import readings

OWNER, ANA = "phone:+12025550100", "phone:+12025550143"


# ---- the computed name (no database) ---------------------------------------------------------------------------

def test_a_phone_is_named_by_its_model_and_extraction_month_not_by_a_number():
    items = {"DeviceInfoSelectedDeviceName": ["iPhone 5s (A1533)"],
             "DeviceInfoExtractionStartDateTime": ["6/11/2019 10:02(UTC-4)"]}
    # the date in the container's name is year-month-day, so it is read first and cannot be misread
    assert readings.computed_label(items, "Apple_iPhone 5s (A1533)_2019-06-11_Report.zip") == \
        "iPhone 5s (A1533) · June 2019 extraction"
    # header only: 6/11 could be June 11 or 6 November, so only the year is said
    assert readings.computed_label(items) == "iPhone 5s (A1533) · 2019 extraction"
    assert readings.computed_label({"DeviceInfoSelectedDeviceName": ["SM-G900V Galaxy S5"],
                                    "DeviceInfoExtractionStartDateTime": ["4/17/2018 12:53(UTC-4)"]},
                                   "Samsung CDMA_SM-G900V Galaxy S5.zip") == "SM-G900V Galaxy S5 · April 2018 extraction"
    assert readings.computed_label({}) is None


def test_a_backup_or_profile_code_reads_as_words():
    assert readings.device_words({"DeviceInfoSelectedDeviceName": ["IPHONE_BACKUP"]}) == "iPhone backup"
    assert readings.device_words({"DeviceInfoSelectedDeviceName": ["IPHONE_BACKUP"],
                                  "DeviceInfoDetectedPhoneModel": ["iPhone 7"]}) == "iPhone 7"
    assert readings.device_words({"DeviceInfoSelectedDeviceName": ["APPLE_IOS_FULL_FILE_SYSTEM"]}) == \
        "Apple ios full file system"


def test_the_owner_prefix_leaves_the_vector_text_whatever_the_phone_is_called():
    from services.embed_all import phone as phone_area
    line = ("2019-06-11 10:02 | iPhone 5s (A1533) · June 2019 extraction | WhatsApp | "
            "Owner of iPhone 5s (A1533) · June 2019 extraction: Ana (+1 202-555-0143) -> Ben (+1 202-555-0188) | hi")
    assert phone_area.compact(line) == "Ana (+1 202-555-0143) -> Ben (+1 202-555-0188): hi"


# ---- through the routes (scratch PostgreSQL) -------------------------------------------------------------------

from tests.phone_pg import fresh_engine, make_case, needs_template  # noqa: E402
from tests.phone_streams_fixture import at, phone  # noqa: E402

HEADER = {"DeviceInfoSelectedManufacturer": "Apple", "DeviceInfoSelectedDeviceName": "iPhone 5s (A1533)",
          "DeviceInfoOSType": "iOS", "DeviceInfoOSVersion": "10.3.3", "UFED_PA_Version": "7.17.1.1",
          "DeviceInfoUnitVersion": "7.18.0.199", "ExtractionType": "Advanced Logical",
          "DeviceInfoExtractionStartDateTime": "6/11/2019 10:02(UTC-4)", "DeviceInfoOwnerName": "Synthetic phone",
          "DeviceInfoAppleID": "synthetic.owner@example.com", "IMEI": "013984008188922"}


def msg(instant, sender, recips, body="hello"):
    parties = [(sender, "sender", sender == OWNER, None, None)] + [(r, "recipient", r == OWNER, None, None)
                                                                    for r in recips]
    return dict(kind="message", instant=instant, body=body, parties=parties, app="WhatsApp",
                direction="outgoing" if sender == OWNER else "incoming", thread="t")


@pytest.fixture
def api():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.orm import sessionmaker

    from postgres.models.enums import GlobalRole
    from postgres.models.user import User
    from postgres.session import get_db
    from routers.phones import router
    from routers.users import get_current_db_user
    from services.phone import identities

    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, label="Apple_iPhone 5s (A1533)_2019-06-11_Report.zip", metadata=HEADER,
                           events=[msg(at(2019, 3, 14, 19, 7), ANA, [OWNER]), msg(at(2019, 3, 15, 3, 30), OWNER, [ANA])])
            owner = c.execute(text("SELECT owner_user_id FROM cases WHERE id = :c"), {"c": case}).scalar()
            email = c.execute(text("SELECT email FROM users WHERE id = :u"), {"u": owner}).scalar()
        Session = sessionmaker(bind=engine)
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
            id=owner, email=email, name="synthetic", global_role=GlobalRole.user)
        saved = identities._hooks["owner_decision"]
        identities.register_owner_decision(readings.owner_decision)  # main.py installs it at start-up
        try:
            with TestClient(app, raise_server_exceptions=True) as client:
                yield {"client": client, "case": str(case), "ext": str(ext), "engine": engine}
        finally:
            identities._hooks["owner_decision"] = saved


@needs_template
def test_the_phone_list_and_overview_name_the_device_not_phone_1(api):
    c, case, ext = api["client"], api["case"], api["ext"]
    phones = c.get("/api/phones", params={"case_id": case}).json()["phones"]
    assert phones[0]["label"] == "iPhone 5s (A1533) · June 2019 extraction"
    r = c.get(f"/api/phones/{ext}/overview", params={"case_id": case})
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["name"]["label"] == "iPhone 5s (A1533) · June 2019 extraction" and not o["name"]["set_by_person"]
    d = o["device"]
    assert d["make"] == "Apple" and d["model"] == "iPhone 5s (A1533)" and d["os"] == "iOS 10.3.3"
    assert d["extraction_types"] == ["Advanced Logical"] and d["extraction_month"] == "June 2019"
    assert d["tool"] == ["Cellebrite Physical Analyzer 7.17.1.1", "Cellebrite UFED 7.18.0.199"]
    assert d["received_as"] == "Apple_iPhone 5s (A1533)_2019-06-11_Report.zip"
    cl = o["clues"]
    assert {"what": "Apple ID", "value": "synthetic.owner@example.com",
            "where": "Device information in the report"} in cl["accounts"]
    assert {"what": "Device name in its settings", "value": "Synthetic phone"} in cl["device_names"]
    counts = {x["key"]: x for x in o["counts"]}
    assert counts["messages"]["count"] == 2 and counts["app:WhatsApp"]["count"] == 2
    assert counts["app:WhatsApp"]["link"].endswith("?kinds=message&apps=WhatsApp")
    assert counts["call"]["count"] == 0 and "contacts" in counts and "image" in counts
    assert o["owner"]["set_by_person"] is None
    assert o["times_without_zone"] == 0


@needs_template
def test_an_owner_set_by_name_shows_as_set_by_a_person_and_keeps_the_chosen_number(api):
    c, case, ext = api["client"], api["case"], api["ext"]
    url = f"/api/phones/{ext}/owner"
    assert c.post(url, json={"case_id": case, "reason": "synthetic"}).status_code == 422  # neither number nor name
    assert c.post(url, json={"case_id": case, "owner_name": "Ana", "reason": " "}).status_code == 422
    r = c.post(url, json={"case_id": case, "identity_key": ANA, "reason": "synthetic: the number first"})
    assert r.status_code == 200, r.text
    r = c.post(url, json={"case_id": case, "owner_name": "  Ana   Synthetic ", "reason": "synthetic: the folder label"})
    assert r.status_code == 200, r.text
    with api["engine"].connect() as conn:
        rows = conn.execute(text("SELECT before, after FROM adjudications WHERE subject_id::text = :e AND decision = "
                                 "'set_phone_owner' ORDER BY subject_sequence"), {"e": ext}).fetchall()
    assert rows[-1].after == {"owner_name": "Ana Synthetic"} and rows[-1].before["owner_name"] is None
    p = c.get(f"/api/phones/{ext}/profile", params={"case_id": case}).json()
    # the name-only decision did not undo the number a person chose
    assert p["owner"]["keys"] == [ANA]
    person = c.get(f"/api/phones/{ext}/overview", params={"case_id": case}).json()["owner"]["set_by_person"]
    assert person["name"] == "Ana Synthetic" and person["reason"] == "synthetic: the folder label"
    listed = c.get("/api/phones", params={"case_id": case}).json()["phones"][0]["owner"]
    assert listed["name"] == "Ana Synthetic" and listed["name_basis"] == "set_by_person"
    assert listed["owner_basis"] == "manual"


@needs_template
def test_naming_a_phone_takes_one_step_and_records_that_no_reason_was_given(api):
    c, case, ext = api["client"], api["case"], api["ext"]
    r = c.post(f"/api/phones/{ext}/label", json={"case_id": case, "label": "Zeno's iPhone"})
    assert r.status_code == 200, r.text
    with api["engine"].connect() as conn:
        reason = conn.execute(text("SELECT reason FROM adjudications WHERE subject_id::text = :e AND decision = "
                                   "'set_phone_label'"), {"e": ext}).scalar()
    assert reason == "No reason given."
    o = c.get(f"/api/phones/{ext}/overview", params={"case_id": case}).json()
    assert o["name"]["label"] == "Zeno's iPhone" and o["name"]["set_by_person"]


@needs_template
def test_a_renamed_phone_keeps_its_report_name_on_the_list_the_page_and_the_record(api):
    """The call notes of 13 Dec: a name a person chooses comes first; the report's own name stays for reference."""
    c, case, ext = api["client"], api["case"], api["ext"]
    before = c.get(f"/api/phones/{ext}/overview", params={"case_id": case}).json()["name"]
    assert not before["set_by_person"] and before.get("report_label") is None
    assert c.get("/api/phones", params={"case_id": case}).json()["phones"][0]["report_label"] is None
    assert c.post(f"/api/phones/{ext}/label", json={"case_id": case, "label": "Work phone"}).status_code == 200
    o = c.get(f"/api/phones/{ext}/overview", params={"case_id": case}).json()["name"]
    assert o["label"] == "Work phone" and o["report_label"] == before["label"]
    listed = c.get("/api/phones", params={"case_id": case}).json()["phones"][0]
    assert listed["label"] == "Work phone" and listed["report_label"] == before["label"]
    with api["engine"].connect() as conn:
        assert readings.phone_labels(conn, case) == {ext: "Work phone"}
        assert readings.phone_labels(conn, case, people=False) == {ext: before["label"]}
        assert readings.report_labels(conn, case) == {ext: before["label"]}


@needs_template
def test_two_devices_of_one_model_and_month_are_told_apart_by_imei():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            a, _ = phone(c, case, label="Apple iOS iTunes (Backup)_2019-06-13_Report.zip",
                         metadata={"DeviceInfoSelectedDeviceName": "IPHONE_BACKUP", "IMEI": "356707085094241"})
            b, _ = phone(c, case, label="Apple iOS iTunes (Backup) _2_2019-06-13_Report.zip",
                         metadata={"DeviceInfoSelectedDeviceName": "IPHONE_BACKUP", "IMEI": "355418070051573"})
            labels = readings.phone_labels(c, case)
    assert labels[str(a)] == "iPhone backup · June 2019 extraction · IMEI ending 4241"
    assert labels[str(b)] == "iPhone backup · June 2019 extraction · IMEI ending 1573"


@needs_template
def test_texts_kept_with_no_app_count_as_text_messages_not_as_no_app():
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, events=[msg(at(2019, 3, 14), ANA, [OWNER])])
            # one of the phone's messages is an SMS the phone kept with no app
            c.execute(text("UPDATE phone_comm_events SET app = NULL, model_type = 'SMS' WHERE extraction_id = :e"),
                      {"e": ext})
        from services.phone import overview
        with engine.connect() as c:
            counts = {x["key"]: x for x in overview.build(c, case, ext)["counts"]}
    assert counts["messages"]["count"] == 1 and counts["sms"]["count"] == 1 and counts["sms"]["part"]
    assert "app:" not in counts


def test_every_sms_record_counts_on_the_text_line_and_a_copy_is_explained():
    """lx-walkfix E: 12 SMS of a real iPhone name the source iPhoneRecentsLog, so the overview said 1,121 SMS against
    Cellebrite's 1,133 and showed "iPhoneRecentsLog" as an app. A message the report records twice is counted twice,
    as Cellebrite does, and the line says lists show it once."""
    with fresh_engine() as engine:
        with engine.begin() as c:
            case = make_case(c)
            ext, _ = phone(c, case, events=[msg(at(2019, 3, 14), ANA, [OWNER]), msg(at(2019, 3, 15), ANA, [OWNER]),
                                            msg(at(2019, 3, 16), ANA, [OWNER]), msg(at(2019, 3, 17), ANA, [OWNER])])
            uids = [r[0] for r in c.execute(text(
                "SELECT event_uid FROM phone_comm_events WHERE extraction_id = :e ORDER BY sort_instant"), {"e": ext})]
            c.execute(text("UPDATE phone_comm_events SET app = 'iPhoneRecentsLog', model_type = 'SMS' WHERE event_uid = :u"),
                      {"u": uids[0]})
            c.execute(text("UPDATE phone_comm_events SET app = NULL, model_type = 'SMS' WHERE event_uid = :u"), {"u": uids[1]})
            c.execute(text("UPDATE phone_comm_events SET app = 'IdentityServices' WHERE event_uid = :u"), {"u": uids[2]})
            c.execute(text("UPDATE phone_comm_events SET dup_group_uid = 'g1' WHERE event_uid = ANY(:u)"),
                      {"u": [uids[1], uids[3]]})
        from services.phone import overview
        with engine.connect() as c:
            counts = {x["key"]: x for x in overview.build(c, case, ext)["counts"]}
    assert counts["messages"]["count"] == 4 and counts["sms"]["count"] == 2
    assert "app:iPhoneRecentsLog" not in counts
    assert counts["app:IdentityServices"]["words"] == "Apple iMessage and FaceTime contact records (IdentityServices)"
    assert counts["messages"]["note"] == ("1 of them is a copy of another message the report records twice; lists "
                                          "show it once.")


def test_the_overview_reads_by_uuid_so_its_counts_use_the_indexes():
    """``extraction_id::text = :e`` cannot use an index: on a 3,000-record phone the counts took 2.4-9 s warm on the
    live box, against 2-12 ms per query with ``extraction_id = CAST(:e AS uuid)`` (same rows)."""
    import inspect
    from services.phone import overview
    assert "::text = :e" not in inspect.getsource(overview)


@needs_template
def test_counts_are_kept_for_a_phone_read_in_full_until_it_is_read_again(api):
    from services.phone import overview
    c, case, ext, engine = api["client"], api["case"], api["ext"], api["engine"]
    overview._COUNTS.clear()
    first = c.get(f"/api/phones/{ext}/overview", params={"case_id": case}).json()["counts"]
    assert len(overview._COUNTS) == 1
    key = next(iter(overview._COUNTS))
    overview._COUNTS[key] = [{"key": "kept", "words": "Kept", "count": 7, "link": "/kept"}]
    again = c.get(f"/api/phones/{ext}/overview", params={"case_id": case}).json()["counts"]
    assert [x["key"] for x in again] == ["kept"]  # the second opening is answered from what was kept
    with engine.begin() as conn:  # the phone is read again: its interpretation state moves
        conn.execute(text("UPDATE phone_interpretation_state SET updated_at = now() + interval '1 second' "
                          "WHERE extraction_id = CAST(:e AS uuid)"), {"e": ext})
    fresh = c.get(f"/api/phones/{ext}/overview", params={"case_id": case}).json()["counts"]
    assert fresh == first
    overview._COUNTS.clear()


@needs_template
def test_the_screen_reads_the_overview_at_once_and_its_counts_apart(api):
    c, case, ext = api["client"], api["case"], api["ext"]
    head = c.get(f"/api/phones/{ext}/overview", params={"case_id": case, "counts": "false"})
    assert head.status_code == 200, head.text
    assert head.json()["counts"] is None and head.json()["name"]["label"]
    r = c.get(f"/api/phones/{ext}/overview/counts", params={"case_id": case})
    assert r.status_code == 200, r.text
    whole = c.get(f"/api/phones/{ext}/overview", params={"case_id": case}).json()["counts"]
    assert r.json()["counts"] == whole and any(x["key"] == "messages" for x in whole)
    other = c.get(f"/api/phones/{uuid.uuid4()}/overview/counts", params={"case_id": case})
    assert other.status_code == 404



@needs_template
def test_clues_that_point_to_a_person_come_first_and_keychain_entries_fold():
    """lx-walkfix C: on a real iPhone the clues opened with 40 keychain entries (FlurryAPIKey, secretKey, tokens)
    and said "71 more accounts", while the Instagram and Snapchat accounts set up on the phone were not listed.
    Accounts set up on the phone with a user name come first; an entry seen only in saved-password records folds."""
    import uuid

    from services.phone import overview as O
    from tests.phone_streams_fixture import GEN, ensure_identity
    with fresh_engine() as engine, engine.begin() as c:
        case = make_case(c)
        ext, _ = phone(c, case, events=[msg(at(2019, 3, 14), ANA, [OWNER])])
        ns = uuid.UUID(str(ext))

        def record(ordinal, model_type):
            uid = uuid.uuid5(ns, "r%d" % ordinal)
            c.execute(text(
                "INSERT INTO phone_record_summaries (case_id, extraction_id, document_index, ordinal, record_uid, "
                "root_record_uid, locator, model_type, generation, is_top_level, title, has_time, has_point) VALUES "
                "(:c, :e, 0, :o, :u, :u, 'x', :m, :g, true, 'synthetic', false, false)"),
                {"c": case, "e": ext, "o": ordinal, "u": uid, "m": model_type, "g": GEN})
            return uid

        def field(uid, ordinal, name, value):
            c.execute(text(
                "INSERT INTO phone_texts (case_id, extraction_id, document_index, ordinal, record_uid, root_record_uid, "
                "locator, model_type, generation, text_uid, body_path, field_name, field_path, value_index, value, "
                "value_folded, effective_value) VALUES (:c, :e, 0, :o, :u, :u, 'x', 'UserAccount', :g, :t, '0', :f, :fp, "
                "0, :v, :vf, :ve)"), {"c": case, "e": ext, "o": ordinal, "u": uid, "g": GEN, "t": uuid.uuid5(uid, name),
                                        "f": name, "fp": name, "v": value, "vf": value, "ve": value})

        acct = record(900, "UserAccount")
        field(acct, 900, "Username", "synthetic_handle")
        field(acct, 900, "ServiceType", "Instagram")
        guid = record(901, "UserAccount")
        field(guid, 901, "Username", "vnd.sec.contact.phone")
        for n, (key, model_type, occ) in enumerate((("app:FlurryAPIKey", "Password", 12),
                                                    ("app:synthetic_user", "InstantMessage", 1))):
            rec = record(910 + n, model_type)
            iid = ensure_identity(c, case, key)
            c.execute(text(
                "INSERT INTO phone_owner_candidates (case_id, extraction_id, candidate_kind, identity_id, identity_key, "
                "occurrences, basis, basis_detail, generation) VALUES (:c, :e, 'account', :i, :k, :n, 'extracted', "
                "CAST(:d AS jsonb), :g)"), {"c": case, "e": ext, "i": iid, "k": key, "n": occ, "g": GEN,
                                            "d": '{"account_field": %d}' % occ})
            c.execute(text(
                "INSERT INTO phone_identity_sightings (sighting_uid, case_id, extraction_id, identity_id, identity_key, "
                "record_uid, root_record_uid, field_path, identifier_raw, context, generation) VALUES (:s, :c, :e, :i, "
                ":k, :r, :r, 'Account', :k, 'account_field', :g)"),
                {"s": uuid.uuid5(rec, "s"), "c": case, "e": ext, "i": iid, "k": key, "r": rec, "g": GEN})
        got = O.clues(c, case, ext, {"DeviceInfoAppleID": ["synthetic.owner@example.com"]}, None)
    values = [a["value"] for a in got["accounts"]]
    assert values[:2] == ["synthetic.owner@example.com", "synthetic_handle"]
    assert got["accounts"][1]["what"] == "Instagram account"
    assert "vnd.sec.contact.phone" not in values and "FlurryAPIKey" not in values
    assert got["app_entries"] == ["FlurryAPIKey"] and got["app_entries_total"] == 1
    assert got["accounts_total"] == len(values) == 3
