"""pd-media: where a phone file came from, and when and where it was taken, from the file's own data.

The path classes are measured on live phones (3 Dec 2026) and the paths below copy their shapes; the files, names and
places are invented. The database tests need the PostgreSQL template (LOUPE_TEST_PHONE_PG_TEMPLATE_URL)."""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from services.phone import media_traits as mt


@pytest.mark.parametrize("path,source", [
    ("/private/var/mobile/Media/DCIM/100APPLE/IMG_0471.HEIC", "camera"),
    ("/root/media/0/DCIM/Camera/20240105_215200.jpg", "camera"),
    ("/root/media/0/DCIM/.thumbnails/1704509520.jpg", "other"),
    ("/root/media/0/Pictures/Screenshots/Screenshot_20240105-215200.png", "screenshot"),
    ("/root/media/0/DCIM/Screenshots/Screenshot_20240105.jpg", "screenshot"),
    ("/private/var/mobile/Media/DCIM/100APPLE/Screen Recording 2024-01-05.mov", "screenshot"),
    ("/root/media/0/Download/menu.jpg", "web"),
    ("/private/var/mobile/Library/Mobile Documents/com~apple~CloudDocs/Downloads/flyer.png", "web"),
    ("/root/data/com.android.chrome/cache/Cache_Data/f_00a1b2", "web"),
    ("/Applications/AccountAuthenticationDialog.app/Default-568h@2x.png", "system"),
    ("/private/var/containers/Bundle/Application/05282955/Podcasts.app/icon.png", "system"),
    ("/System/Library/Audio/UISounds/alarm.caf", "system"),
    ("/root/app/com.example.game-7rnd==/base.apk/res/drawable/a.png", "system"),
    ("/root/media/0/WhatsApp/Media/WhatsApp Voice Notes/202401/PTT-20240105-WA0001.opus", "other"),
    ("", "other"),
    (None, "other"),
])
def test_a_path_on_the_phone_says_where_the_file_came_from(path, source):
    assert mt.source_of(path) == source


def test_a_gps_position_reads_degrees_minutes_seconds_with_its_hemisphere():
    lat, lon = mt.position_of({"ExifEnumGPSLatitude": "38, 56, 59.81", "ExifEnumGPSLatitudeRef": "N",
                               "ExifEnumGPSLongitude": "76, 58, 17.83", "ExifEnumGPSLongitudeRef": "W"})
    assert round(lat, 5) == 38.94995 and round(lon, 5) == -76.97162


def test_a_gps_position_reads_the_decimal_pair_and_refuses_no_place():
    assert mt.position_of({"MetaDataLatitudeAndLongitude": "38.849144 / -77.228356"}) == (38.849144, -77.228356)
    assert mt.position_of({"MetaDataLatitudeAndLongitude": "0 / 0"}) is None
    assert mt.position_of({"ExifEnumGPSLatitude": "95, 0, 0", "ExifEnumGPSLongitude": "10, 0, 0"}) is None
    assert mt.position_of({}) is None


def test_the_capture_time_stays_as_the_picture_wrote_it_and_reads_plainly():
    assert mt.taken_of({"ExifEnumDateTimeOriginal": "2024:01:05 21:52:07", "EXIFCaptureTime": "x"}) == "2024:01:05 21:52:07"
    assert mt.taken_of({"ExifEnumDateTimeOriginal": "0000:00:00 00:00:00"}) is None
    assert mt.taken_words("2024:01:05 21:52:07") == "Fri 5 Jan 2024, 9:52 PM"
    assert mt.taken_words("1/5/2024 9:52:07 PM") == "1/5/2024 9:52:07 PM"  # any other form is shown as written


# ---- database ------------------------------------------------------------------------------------------------------

def _body(path, created=None, meta=None):
    access = [["accessInfo", None, None, [["timestamp", {"name": "CreationTime"}, created, None]]]] if created else []
    items = [["item", {"name": k, "systemtype": "System.String"}, v, None] for k, v in (meta or {}).items()]
    return json.dumps(["file", {"path": path, "deleted": "Intact"}, None,
                       access + [["metadata", {"section": "MetaData"}, None, items]]])


CAMERA, SHOT, ICON, WEB, CHAT, GONE = ("00000000-0000-4000-8000-00000000b%03d" % i for i in range(1, 7))
FILES = (  # uid, ordinal, category, device path, created, metadata, outcome, deleted
    (CAMERA, 9100, "Image", "/private/var/mobile/Media/DCIM/100APPLE/IMG_0001.JPG", "2023-12-30T09:00:00.000-05:00",
     {"ExifEnumDateTimeOriginal": "2023:12:30 08:59:58", "ExifEnumGPSLatitude": "38, 56, 59.81",
      "ExifEnumGPSLatitudeRef": "N", "ExifEnumGPSLongitude": "76, 58, 17.83", "ExifEnumGPSLongitudeRef": "W"},
     "match", None),
    (SHOT, 9101, "Image", "/private/var/mobile/Media/DCIM/100APPLE/Screenshot 2024-02-01.PNG",
     "2024-02-01T10:00:00.000+00:00", {}, "match", "Deleted"),
    (ICON, 9102, "Image", "/Applications/Synthetic.app/icon@2x.png", "2017-08-05T01:27:40.000-04:00", {}, "match", None),
    (WEB, 9103, "Video", "/root/media/0/Download/clip.mp4", "2024-03-01T12:00:00.000+00:00", {}, "match", None),
    (CHAT, 9104, "Image", "/private/var/mobile/Library/SMS/Attachments/aa/synthetic-a.jpg", None, {}, "match", None),
    (GONE, 9105, "Audio", "/root/media/0/WhatsApp/Media/WhatsApp Voice Notes/PTT-1.opus", None, {}, "missing", None),
)


@pytest.fixture
def phone(hooks):
    from services.phone import identities, readings, registry, sweep
    from tests.phone_pg import fresh_engine, make_case, fld, model
    from tests.test_phone_identities import _call, _phone
    from tests.test_phone_mappings import CALL, write
    write(str(hooks), CALL)
    identities.install()
    readings.install()
    recs, stamps = _call(0, [("+12025550100", "Synthetic Owner", True), ("+12025550143", "Synthetic Nell", False)])
    recs.append((3, 0, 0, model("Attachment", [fld("Filename", ("String", "synthetic-a.jpg"))])))
    mt.forget()
    with fresh_engine() as engine:
        with engine.begin() as c:
            registry.apply_seed(c)
            case = make_case(c)
            ext = _phone(c, case, [(recs, stamps)], metadata={"MSISDN": "+12025550100"})
        assert sweep.interpret_one(engine, ext)["status"] == "done"
        with engine.begin() as c:
            for uid, ordinal, cat, path, created, meta, outcome, deleted in FILES:
                local = "files\\%s\\%s" % (cat, path.rsplit("/", 1)[-1])
                c.execute(text(
                    "INSERT INTO phone_files (extraction_id, document_index, ordinal, file_uid, local_path, outcome, tags, "
                    "body) VALUES (:e, 0, :o, :f, :p, :out, :t, CAST(:b AS jsonb))"),
                    {"e": ext, "o": ordinal, "f": uid, "p": local, "out": outcome, "t": cat,
                     "b": _body(path, created, meta)})
                if deleted:
                    c.execute(text("UPDATE phone_files SET body = jsonb_set(body, '{1,deleted}', to_jsonb(CAST(:d AS text))) "
                                   "WHERE file_uid = :f"), {"d": deleted, "f": uid})
            c.execute(text(
                "INSERT INTO phone_file_references (extraction_id, document_index, record_ordinal, body_path, mechanism, "
                "reference_text, file_document_index, file_ordinal, resolution, ambiguous) VALUES (:e, 0, 3, 'f', "
                "'extracted_path_value', 'synthetic-a.jpg', 0, 9104, 'container_entry', false)"), {"e": ext})
        yield engine, case, ext
    mt.forget()


from tests.phone_pg import needs_template  # noqa: E402
from tests.test_phone_mappings import hooks  # noqa: E402,F401 (fixture)


@needs_template
def test_each_file_says_where_it_came_from_and_a_carried_file_is_from_chats(phone):
    from services.phone import media
    engine, case, ext = phone
    with engine.connect() as c:
        items = {it["file_uid"]: it for it in media.window(c, case, {"phones": [ext]})["items"]}
        rows = c.execute(text("SELECT count(*) FROM phone_file_traits WHERE extraction_id = :e"), {"e": ext}).scalar()
    assert rows == len(FILES)
    assert {u: items[u]["source"] for u in (CAMERA, SHOT, ICON, WEB, CHAT, GONE)} == {
        CAMERA: "camera", SHOT: "screenshot", ICON: "system", WEB: "web", CHAT: "chats", GONE: "other"}
    # each tile names where its own file came from, in the words for one file (the filter uses the group words)
    assert items[CAMERA]["source_words"] == "Taken with this phone's camera"
    assert items[SHOT]["source_words"] == "A screenshot" and items[CHAT]["source_words"] == "Sent or received in a chat"
    assert items[CAMERA]["when"]["basis"] == "file_time" and items[CHAT]["when"]["basis"] == "message_time"


@needs_template
def test_the_grid_orders_by_message_time_else_the_files_own_time(phone):
    """Before pd-media every file no message carried sorted last in report order, so a camera roll had no months."""
    from services.phone import media
    engine, case, ext = phone
    with engine.connect() as c:
        order = [it["file_uid"] for it in media.window(c, case, {"phones": [ext]})["items"]]
    assert order.index(ICON) < order.index(CAMERA) < order.index(SHOT) < order.index(WEB)
    assert order[-1] == GONE  # no time of any kind: last


@needs_template
def test_the_source_and_deleted_filters_and_every_kind_count_open_lists_of_that_length(phone):
    from services.phone import facts, media
    engine, case, ext = phone
    with engine.connect() as c:
        kinds = {k["key"]: k for k in facts.counts(c, case, ext)["media"]["kinds"]}
        assert [kinds[k]["count"] for k in ("all", "pictures", "video", "audio")] == [6, 4, 1, 1]
        for k in kinds.values():
            assert sum(s["count"] for s in k["sources"]) == k["count"]  # every file in exactly one source
            for entry in [k, k["deleted"]] + k["sources"] + [s["deleted"] for s in k["sources"]]:
                f = dict(entry["list"]["filter"])
                assert media.index(c, case, f)["total"] == entry["count"], entry["link"]
        pics = {s["key"]: s for s in kinds["pictures"]["sources"]}
        assert pics["camera"]["count"] == 1 and pics["chats"]["count"] == 1 and pics["system"]["count"] == 1
        assert kinds["pictures"]["deleted"]["count"] == 1 and pics["screenshot"]["deleted"]["count"] == 1
        assert "source=camera" in pics["camera"]["link"] and "category=Image" in pics["camera"]["link"]
        shots = media.window(c, case, {"phones": [ext], "sources": ["screenshot"], "deleted": True})["items"]
    assert [it["file_uid"] for it in shots] == [SHOT]


@needs_template
def test_the_chosen_file_gives_its_capture_time_and_position_from_its_own_data(phone):
    from services.phone import media
    engine, case, ext = phone
    with engine.connect() as c:
        cam = media.detail(c, case, CAMERA)
        chat = media.detail(c, case, CHAT)
    assert cam["source"] == "camera" and cam["source_words"] == "Taken with this phone's camera"
    assert cam["taken"]["text"] == "2023:12:30 08:59:58" and cam["taken"]["words"] == "Sat 30 Dec 2023, 8:59 AM"
    assert round(cam["position"]["latitude"], 4) == 38.9499 and round(cam["position"]["longitude"], 4) == -76.9716
    assert cam["device_path"].endswith("IMG_0001.JPG") and cam["made_at"].startswith("2023-12-30T14:00:00")
    assert chat["source"] == "chats" and chat["source_words"] == "Sent or received in a chat"
    assert chat["messages"][0]["from"] or chat["messages"][0]["to"]


@needs_template
def test_words_search_finds_the_corrected_reading_not_the_machine_one(phone):
    import uuid
    from services.phone import media
    engine, case, ext = phone
    with engine.begin() as c:
        c.execute(text(
            "INSERT INTO phone_derived_texts (id, case_id, extraction_id, file_uid, kind, state, text, corrected_text, "
            "segments, attempts, created_at, asked_by_person, solo) VALUES (:i, :c, :e, :f, 'ocr', 'done', "
            "'CASH ONIY', 'CASH ONLY 50%', '[]', 1, now(), true, true)"),
            {"i": str(uuid.uuid4()), "c": str(case), "e": ext, "f": CAMERA})
    with engine.connect() as c:
        def found(words):
            return [it["file_uid"] for it in media.window(c, case, {"phones": [ext], "words": words})["items"]]
        assert found("cash only") == [CAMERA]
        assert found("ONIY") == []
        assert found("50%") == [CAMERA] and found("5_%") == []  # LIKE wildcards are matched as written


@needs_template
def test_month_headings_count_by_the_files_place_in_time_and_add_up(phone):
    from services.phone import media
    engine, case, ext = phone
    with engine.connect() as c:
        idx = media.index(c, case, {"phones": [ext], "months": True})
    months = {m["month"]: m["count"] for m in idx["months"]}
    assert sum(months.values()) + idx["no_when"] == idx["total"] == len(FILES)
    assert idx["no_when"] == 1  # the missing voice note: no message and no file time
    assert months["2023-12"] == 1 and months["2017-08"] == 1
    assert idx["months"][0]["label"] == "August 2017"
