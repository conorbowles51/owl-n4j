"""pd-chat (3 Dec 2026): the conversation list's tabs, each row's last message, a chat's calls with the same person,
and a chat's files listed with the message that carried each one."""
from __future__ import annotations

from sqlalchemy import text

from services.phone import streams as S
from services.phone import thread_files as TF
from tests.phone_pg import needs_template, make_case
from tests.phone_streams_fixture import at, phone
from tests.test_phone_streams import ANA, BEN, CAL, OWNER, F, _all_rows, db, msg  # noqa: F401  (db is a fixture)

pytestmark = needs_template


def call(instant, other, thread):
    return dict(kind="call", instant=instant, direction="incoming", app="Phone", call_duration_s=240,
                call_status="Established", thread=thread,
                parties=[(other, "caller", False, None, None), (OWNER, "callee", True, None, None)])


def test_tabs_split_every_thread_once_and_rows_carry_the_last_message(db):
    """UXP-06: chats, groups and calls are separate tabs whose counts add up to the list; a row shows its last
    message as written (the old list showed a name alone, so two threads with the same person looked the same)."""
    case = make_case(db)
    phone(db, case, events=[
        msg(at(2024, 1, 5, 1), ANA, [OWNER], body="are you still at the office", thread="ana"),
        msg(at(2024, 1, 5, 2), OWNER, [ANA], body="leaving now. did you get it?", thread="ana"),
        msg(at(2024, 1, 6), BEN, [OWNER, CAL], body="who is in", thread="grp"),
        call(at(2024, 1, 5, 3), ANA, "ana-calls"),
        call(at(2024, 1, 7), BEN, "ben-calls"),
    ], threads={"grp": {"chat_type": "Group", "members": [OWNER, BEN, CAL]},
                "ana-calls": {"kind": "call_log", "chat_type": None, "app": "Phone", "members": [OWNER, ANA]},
                "ben-calls": {"kind": "call_log", "chat_type": None, "app": "Phone", "members": [OWNER, BEN]}})
    tl = S.thread_list(db, F(case))
    by = {t["thread_key"].rsplit(":", 1)[-1]: t for t in tl["items"]}
    assert {k: t["tab"] for k, t in by.items()} == {"ana": "chats", "grp": "groups", "ana-calls": "calls",
                                                     "ben-calls": "calls"}
    tabs = {k: tl["counts"]["tab_" + k] for k in ("chats", "groups", "calls")}
    assert tabs == {"chats": 1, "groups": 1, "calls": 2}
    # one number per count, as the screen's schema reads them, and the three add up to the list
    assert all(isinstance(v, int) for v in tl["counts"].values())
    assert sum(tabs.values()) == tl["counts"]["threads"]
    assert by["ana"]["last_text"] == "leaving now. did you get it?" and by["ana"]["last_kind"] == "message"
    assert by["ana-calls"]["last_text"] is None and by["ana-calls"]["last_kind"] == "call"
    # the chat with Ana names her call log, so its calls show as slim lines in the chat; Ben's calls are not hers
    assert by["ana"]["call_threads"] == [by["ana-calls"]["thread_key"]]
    assert by["grp"]["call_threads"] == [] and by["ana-calls"]["call_threads"] == []
    both = S.index_comm_events(db, F(case, threads=[by["ana"]["thread_key"], *by["ana"]["call_threads"]]))
    assert both["counts"]["events"] == 3
    # the filter names the chat alone and asks for its calls, so the list stays the same whether or not the thread
    # list has arrived
    with_calls = S.index_comm_events(db, F(case, threads=[by["ana"]["thread_key"]], with_calls=True))
    assert with_calls["counts"]["events"] == 3
    assert S.index_comm_events(db, F(case, threads=[by["grp"]["thread_key"]], with_calls=True))["counts"]["events"] == 1


def test_a_chat_with_more_than_two_people_or_a_broadcast_is_a_group_even_without_a_chat_type(db):
    case = make_case(db)
    phone(db, case, events=[msg(at(2024, 2, 1), BEN, [OWNER, CAL], thread="g"),
                            msg(at(2024, 2, 2), OWNER, [ANA], thread="b")],
          threads={"g": {"chat_type": None, "members": [OWNER, BEN, CAL]},
                   "b": {"chat_type": "Broadcast", "members": [OWNER, ANA]}})
    assert {t["tab"] for t in S.thread_list(db, F(case))["items"]} == {"groups"}


def _file(db, ext, parent, n, path, resolution, *, with_file):
    ordinal = db.execute(text("SELECT ordinal FROM phone_record_summaries WHERE record_uid = :r"),
                         {"r": parent}).scalar()
    if with_file:
        db.execute(text(
            "INSERT INTO phone_files (extraction_id, document_index, ordinal, file_uid, local_path, body) VALUES "
            "(:e, 0, :fo, CAST(:u AS uuid), :p, '[]')"),
            {"e": ext, "fo": 50 + n, "u": "00000000-0000-0000-0000-0000000000f%d" % n, "p": path})
    db.execute(text(
        "INSERT INTO phone_file_references (extraction_id, document_index, record_ordinal, body_path, mechanism, "
        "reference_text, resolution, file_document_index, file_ordinal) VALUES (:e, 0, :o, :bp, 'jumptarget', :rt, "
        ":res, :fd, :fo)"),
        {"e": ext, "o": ordinal, "bp": "%d.0" % n, "rt": path, "res": resolution,
         "fd": 0 if with_file else None, "fo": 50 + n if with_file else None})


def test_a_missing_reference_named_like_a_shown_file_is_not_called_missing(db):
    """UXP-01: the reference phone showed "cannot be shown here" beside 6 of 6 pictures while each was shown: the
    report named the same file by a second path the report's file list does not hold."""
    case = make_case(db)
    ext, evs = phone(db, case, events=[msg(at(2024, 1, 5), OWNER, [ANA], body="this one?", thread="ana")])
    parent = evs[0]["record_uid"]
    _file(db, ext, parent, 1, "files\\Image\\IMG_4471.jpg", "tagged_file", with_file=True)
    _file(db, ext, parent, 2, "Media/WhatsApp Images/Sent/IMG_4471.jpg", "container_entry", with_file=False)
    _, rows = _all_rows(db, F(case))
    got = [(a["filename"], a["file_uid"] is not None) for a in rows[0]["attachments"]]
    assert got == [("IMG_4471.jpg", True)]


def test_thread_files_lists_each_file_once_with_its_message_and_a_missing_one_once(db):
    case = make_case(db)
    ext, evs = phone(db, case, events=[
        msg(at(2024, 1, 5, 1), ANA, [OWNER], body="hi", thread="ana"),
        msg(at(2024, 1, 5, 2), OWNER, [ANA], body="this one?", thread="ana"),
        msg(at(2024, 2, 9), ANA, [OWNER], body=None, thread="ana"),
        msg(at(2024, 2, 10), BEN, [OWNER], body="other chat", thread="ben"),
    ])
    _file(db, ext, evs[1]["record_uid"], 1, "files\\Image\\IMG_4471.jpg", "tagged_file", with_file=True)
    _file(db, ext, evs[1]["record_uid"], 2, "Media/Sent/IMG_4471.jpg", "container_entry", with_file=False)
    _file(db, ext, evs[2]["record_uid"], 3, "files\\Audio\\PTT-20240209.opus", "unresolved", with_file=False)
    _file(db, ext, evs[3]["record_uid"], 4, "files\\Image\\other.jpg", "tagged_file", with_file=True)
    out = TF.thread_files(db, F(case), evs[0]["thread_key"])
    got = [(i["event_uid"], i["filename"], i["file_uid"] is not None, i["verification"]) for i in out["items"]]
    assert got == [(evs[1]["event_uid"], "IMG_4471.jpg", True, None),
                   (evs[2]["event_uid"], "PTT-20240209.opus", False, "missing")]
    assert out["complete"] and out["items"][0]["from"]["is_owner"] and out["items"][0]["time"]["row"]


def test_a_message_record_names_its_thread_and_event_so_show_it_in_the_chat_lands_inside_the_chat(db):
    case = make_case(db)
    ext, evs = phone(db, case, events=[msg(at(2024, 1, 5), OWNER, [ANA], body="this one?", thread="ana"),
                                       msg(at(2024, 1, 6), BEN, [OWNER], body="loose")])
    got = TF.place(db, case, evs[0]["record_uid"])
    assert got == {"thread_key": evs[0]["thread_key"], "event_uid": evs[0]["event_uid"], "extraction_id": str(ext)}
    loose = TF.place(db, case, evs[1]["record_uid"])
    assert loose["thread_key"] == S.NO_THREAD_PREFIX + str(ext) and loose["event_uid"] == evs[1]["event_uid"]
    assert TF.place(db, case, "00000000-0000-0000-0000-00000000dead") is None
