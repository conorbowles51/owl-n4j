"""Stages 4 and 5 against stand-in model servers: what is stored, what resumes, what is refused, how the queue is ordered."""
import io
import json
import math
import os
import sqlite3
import subprocess
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from loupe_triage import db  # noqa: E402

from loupe_models import config as settings  # noqa: E402
from loupe_models import bench, compare, engine, media, prompts, rank, read  # noqa: E402

MODELS = Path(__file__).resolve().parents[1] / "models"
BRIEF = {"brief_id": "b1", "timezone": "Europe/Dublin", "window": ["2025-06-14T17:00:00Z", "2025-06-15T05:00:00Z"], "terms": []}
TEXT = "He was at a party in another town on Saturday night. The shop was broken into at midnight."


class Servers:
    """Ollama and whisper.cpp, answering by simple rules. ``calls`` counts what was asked."""

    def __init__(self, digests):
        self.calls, self.digests, self.bad_json, self.bad_quote, self.second_look = [], digests, 0, False, None
        self.echo, self.options = {}, []      # kind -> the values it repeats from its instruction; the options of every call
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, data):
                body = json.dumps(data).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.reply({"models": [{"name": n, "digest": d, "size": 100, "size_vram": 100} for n, d in outer.digests.items()]})

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                if self.path == "/inference":
                    outer.calls.append("speech")
                    return self.reply({"duration": 3.0, "detected_language": "english",
                                       "segments": [{"start": 1.0, "end": 2.5, "text": " The code is 4417.", "no_speech_prob": 0.01}]})
                body = json.loads(raw)
                if self.path == "/api/embed":
                    outer.calls.append("embed")
                    return self.reply({"embeddings": [[t.lower().count("party") + 0.1, t.lower().count("code") + 0.1] + [0.0] * 1022 for t in body["input"]]})
                user, schema = body["messages"][-1]["content"], body.get("format")
                kind = "page" if schema is None else "reason" if "reason" in schema["properties"] else "judge" if "link" in schema["properties"] else \
                    "image" if "description" in schema["properties"] else "summary"
                outer.calls.append(kind)
                if kind in ("judge", "reason"):
                    file = user.split("\nFILE", 1)[1]
                    link, quote = ("supports the brief", "at the party") if "party" in file else ("incriminates the accused", "I will take what I am owed") \
                        if "owed" in file else ("suggests a different culprit", "The code is 4417") if "4417" in file else ("unrelated", "")
                    link = outer.second_look if outer.second_look and kind == "reason" else link
                    answer = {"link": link} if kind == "judge" else {"file_says": "A.", "brief_says": "B.", "link": link, "quote": quote if not outer.bad_quote else "not in there", "reason": "Because."}
                elif kind == "image":
                    answer = {"description": "A receipt on a table.", "visible_text": "00:22 Diesel", "shown_time": "00:22"}
                elif kind == "summary":
                    answer = {"summary": "A note.", "people": ["Nobody Here"], "places": [], "times": []}
                else:
                    return self.reply({"message": {"content": "PAGE WORDS"}, "done_reason": "stop"})
                outer.options.append((kind, body["options"]))
                answer |= outer.echo.get(kind, {})
                text = json.dumps(answer)
                if outer.bad_json:
                    outer.bad_json -= 1
                    text = text[:20]
                odds = {"unrelated": 0.9, "supports the brief": 0.06} if answer.get("link") == "unrelated" else {answer.get("link"): 0.8, "unrelated": 0.1}
                logprobs = [{"token": '{"link":"', "top_logprobs": []},
                            {"token": "x", "top_logprobs": [{"token": (k or "x")[:4], "logprob": math.log(v)} for k, v in odds.items()]}]
                self.reply({"message": {"content": text}, "done_reason": "stop", "logprobs": logprobs if kind in ("judge", "reason") else None})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    conf = settings.load(MODELS / "models.cpu.yaml")
    conf.limits["summarise"] = "all"
    servers = Servers({r["model"]: r["digest"] for r in conf.roles.values()})
    for name in ("TEXT", "VISION", "SPEECH"):
        monkeypatch.setenv(f"LOUPE_{name}_URL", servers.url)
    con = db.connect(tmp_path / "run.db")
    db.put(con, "brief", {"brief_id": "b1", "text": TEXT, "structured": BRIEF, "created": "x"})
    db.put_run(con, "brief_id", "b1")
    jpeg = io.BytesIO()
    Image.new("RGB", (300, 200), "red").save(jpeg, "JPEG")
    rows = [("doc1", "document", "We were all at the  party\nuntil late.", "2025-06-14T21:00:00Z"),
            ("doc2", "mail", "One night I will take what I am owed.", "2025-05-02T21:00:00Z"),
            ("doc3", "document", "Electricity bill. " * 3, "2023-01-01T00:00:00Z"),
            ("pic1", "image", None, "2025-06-14T21:00:00Z")]
    for rid, route, text, when in rows:
        sha = (rid * 16)[:64]
        db.put(con, "record", {"record_id": rid, "kind": "file", "sha256": sha, "path": f"Users/x/{rid}", "name": rid, "route": route,
                               "true_type": "text/plain" if text else "image/jpeg", "internal_at": when, "disposition": "queued",
                               "priority": 10})
        if text:
            db.put(con, "extract", {"sha256": sha, "kind": "text", "text": text, "language": "en"})
        file = tmp_path / "store" / sha[:2] / sha
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(jpeg.getvalue() if not text else text.encode())
    con.commit()
    yield types.SimpleNamespace(run=tmp_path, config=conf, servers=servers, con=con)
    servers.server.shutdown()


def quiet(*_):
    pass


def test_both_profiles_name_every_role_and_pin_a_full_digest():
    for name in ("cpu", "rocm"):
        conf = settings.load(MODELS / f"models.{name}.yaml")
        assert conf.profile == name
        for role in settings.ROLES:
            assert len(conf.role(role)["digest"]) == 64, (name, role)


def test_a_reading_carries_its_model_digest_prompt_version_and_settings_and_is_never_made_twice(setup):
    first = read.read_all(setup.run, setup.config, say=quiet)
    assert (first["made"], first["failed"]) == (4, 0)
    rows = setup.con.execute("SELECT * FROM reading").fetchall()
    for r in rows:
        options = json.loads(r["settings"])["options"]
        assert r["model"] and len(r["model_digest"]) == 64 and r["prompt_version"] and r["stage_version"]
        assert options["temperature"] == 0 and options["seed"] == 7
    asked = len(setup.servers.calls)
    again = read.read_all(setup.run, setup.config, say=quiet)
    assert (again["made"], again["kept"]) == (0, 4) and len(setup.servers.calls) == asked


def test_a_changed_setting_is_a_new_reading_and_the_old_one_stays(setup):
    read.read_all(setup.run, setup.config, say=quiet, routes=["image"])
    setup.config.role("image")["side"] = 640
    read.read_all(setup.run, setup.config, say=quiet, routes=["image"])
    assert setup.con.execute("SELECT count(*) FROM reading WHERE kind = 'description'").fetchone()[0] == 2


def test_names_a_summary_states_but_the_file_does_not_are_left_out(setup):
    read.read_all(setup.run, setup.config, say=quiet, routes=["document"])
    for r in setup.con.execute("SELECT data FROM reading WHERE kind = 'summary'"):
        assert json.loads(r["data"])["people"] == []


def test_a_model_that_is_not_the_pinned_one_is_refused(setup):
    setup.servers.digests[setup.config.role("judge")["model"]] = "0" * 64
    with pytest.raises(SystemExit, match="pin"):
        settings.require_pinned(setup.config, ["judge"])


def test_a_failed_file_is_kept_with_its_reason_and_tried_again(setup):
    setup.servers.bad_json = 2          # the first answer and its second try
    done = read.read_all(setup.run, setup.config, say=quiet, routes=["image"])
    assert done["failed"] == 1
    assert "not valid JSON" in setup.con.execute("SELECT error FROM reading").fetchone()[0]
    done = read.read_all(setup.run, setup.config, say=quiet, routes=["image"])
    assert (done["made"], done["failed"]) == (1, 0)
    assert setup.con.execute("SELECT count(*), max(error) FROM reading").fetchone()[:] == (1, None)


def test_a_server_that_is_down_stops_the_run_instead_of_failing_every_file(setup, monkeypatch):
    from loupe_models import client
    monkeypatch.setattr(client, "RETRIES", 1)
    for name in ("TEXT", "VISION", "SPEECH"):
        monkeypatch.setenv(f"LOUPE_{name}_URL", "http://127.0.0.1:9")
    with pytest.raises(client.ServerDown):
        read.read_all(setup.run, setup.config, say=quiet)
    assert setup.con.execute("SELECT count(*) FROM reading").fetchone()[0] == 0


def test_the_queue_is_ranked_in_three_groups_and_every_file_has_a_place(setup):
    read.read_all(setup.run, setup.config, say=quiet)
    out = rank.rank(setup.run, setup.config, say=quiet)
    rows = {r["record_id"]: dict(r) for r in setup.con.execute("SELECT * FROM ranking")}
    assert out["ranked"] == 4 and sorted(r["position"] for r in rows.values()) == [1, 2, 3, 4]
    assert (rows["doc1"]["grp"], rows["doc2"]["grp"], rows["doc3"]["grp"]) == ("fits", "against", "none")
    assert rows["doc1"]["position"] == 1 and rows["doc2"]["position"] == 2
    assert rows["doc1"]["quote"] == "at the  party"           # as the file has it, not as the model typed it
    assert rows["doc3"]["quote"] is None and rows["doc3"]["reason"] == "The model found no link to the events."
    assert json.loads(rows["doc3"]["data"])["sure"] == 0.0625 and json.loads(rows["doc1"]["data"])["sure"] == 0.8889
    assert setup.servers.calls.count("judge") == 4 and setup.servers.calls.count("reason") == 2
    line = rank.coverage(setup.run)
    assert line.startswith("4 files: 4 for the models. 4 read by a model; 4 compared with the brief: 1 fit it, 1 go against it")


def test_the_second_look_counts_as_much_as_the_first(setup):
    setup.servers.second_look = "unrelated"
    out = rank.rank(setup.run, setup.config, say=quiet)
    row = setup.con.execute("SELECT grp, data FROM ranking WHERE record_id = 'doc1'").fetchone()
    assert row["grp"] == "none" and json.loads(row["data"])["sure"] == round((0.8889 + 0.0625) / 2, 4)
    assert out["groups"]["none"] == 4 and out["explained"] == 2


def test_ranking_twice_gives_the_same_queue_without_asking_again(setup):
    read.read_all(setup.run, setup.config, say=quiet)
    cols = "record_id, position, grp, score, reason, quote"
    rank.rank(setup.run, setup.config, say=quiet)
    first = [tuple(r) for r in setup.con.execute(f"SELECT {cols} FROM ranking ORDER BY position")]
    asked = len(setup.servers.calls)
    rank.rank(setup.run, setup.config, say=quiet)
    assert [tuple(r) for r in setup.con.execute(f"SELECT {cols} FROM ranking ORDER BY position")] == first
    assert len(setup.servers.calls) == asked


def test_a_file_the_judge_did_not_reach_says_so_and_keeps_its_place(setup):
    setup.config.limits["judge_files"] = 1
    out = rank.rank(setup.run, setup.config, say=quiet)
    assert out["ranked"] == 4 and out["not_judged"] == 3
    reasons = [r[0] for r in setup.con.execute("SELECT reason FROM ranking WHERE error IS NOT NULL")]
    assert any("Beyond the 1 files" in r for r in reasons) and any("No model could read" in r for r in reasons)


def test_a_long_file_is_read_in_parts_nearest_the_brief_and_the_count_is_stated(setup):
    setup.config.limits.update(chunk_chars=400, chunk_overlap=20, judge_chunks=2)
    setup.con.execute("UPDATE extract SET text = ? WHERE sha256 LIKE 'doc3%'", ("filler words here. " * 150 + "the party was late " + "more filler. " * 150,))
    setup.con.commit()
    rank.rank(setup.run, setup.config, say=quiet)
    row = setup.con.execute("SELECT * FROM ranking WHERE record_id = 'doc3'").fetchone()
    data = json.loads(row["data"])
    assert row["grp"] == "fits" and data["parts_read"] == 2 < data["parts"]
    assert "in part" in rank.coverage(setup.run)


def test_quotes_are_matched_on_words_not_spacing_or_case():
    assert rank.find_quote("the CODE is 4417", "ok, The code\nis “4417” now") == "The code\nis “4417"
    assert rank.find_quote("the code is 4418", "The code is 4417") is None
    assert rank.find_quote("...", "anything") is None


def test_cut_keeps_every_character():
    text = " ".join(f"word{i}" for i in range(900))
    parts = rank.cut(text, 500, 50)
    covered = set()
    for offset, part in parts:
        assert text[offset:offset + len(part)] == part and len(part) <= 500
        covered |= set(range(offset, offset + len(part)))
    assert len(covered) == len(text)


def test_frames_over_the_limit_are_thinned_across_the_whole_video(monkeypatch):
    monkeypatch.setattr(media, "_run", lambda *a, **k: types.SimpleNamespace(stderr=b"pts_time:33.4 x pts_time:71.0", stdout=b""))
    times, total = media.frame_times(Path("x"), 100, 0.3, 10, 4)
    assert total == 12 and len(times) == 4 and times[0] == 0 and times[-1] >= 90000


def test_prompts_ask_for_the_same_weight_on_both_sides():
    assert "contradicts it matters as much" in prompts.GLANCE
    assert set(prompts.LINKS.values()) == {"fits", "against", "outside", "none"}


def test_a_quote_that_is_not_in_the_file_is_not_shown(setup):
    setup.servers.bad_quote = True
    rank.rank(setup.run, setup.config, say=quiet)
    assert setup.con.execute("SELECT count(*) FROM ranking WHERE quote IS NOT NULL").fetchone()[0] == 0


def test_a_file_past_the_limit_on_reasons_keeps_its_group_and_says_so(setup):
    setup.config.limits["reason_files"] = 1
    out = rank.rank(setup.run, setup.config, say=quiet)
    assert out["explained"] == 1
    row = setup.con.execute("SELECT grp, reason FROM ranking WHERE record_id = 'doc2'").fetchone()
    assert tuple(row) == ("against", "Seems to point to the accused. No reason was written for it.")


def test_threads_change_the_speed_and_not_the_reading(setup):
    read.read_all(setup.run, setup.config, say=quiet, routes=["image"])
    setup.config.threads = 3
    assert read.read_all(setup.run, setup.config, say=quiet, routes=["image"])["kept"] == 1


def test_speech_whisper_made_up_is_kept_and_marked_but_reaches_no_other_model():
    gibberish = {"text": "pin " * 40, "avg_logprob": -0.2}
    assert read.unclear(gibberish) and read.unclear({"text": "hello", "avg_logprob": -1.4})
    assert not read.unclear({"text": "It is half time in the match, I will ring you tomorrow about lunch.", "avg_logprob": -0.1})
    segments = [{"start_ms": 0, "text": "pin pin", "unclear": True}, {"start_ms": 61000, "text": "Back at ten.", "unclear": False}]
    assert read.said({"segments": json.dumps(segments)}) == "[01:01] Back at ten."


def test_an_icon_is_listed_with_its_reason_and_no_model_is_asked(setup):
    setup.con.execute("UPDATE record SET width = 32, height = 32 WHERE record_id = 'pic1'")
    setup.con.commit()
    done = read.read_all(setup.run, setup.config, say=quiet, routes=["image"])
    assert done["small"] == 1 and setup.servers.calls == []
    rank.rank(setup.run, setup.config, say=quiet)
    assert "too small to describe" in setup.con.execute("SELECT reason FROM ranking WHERE record_id = 'pic1'").fetchone()[0]


def document(sha, kind, layers, state="read"):
    return {"format": "loupe-extracted-document", "version": 1, "source": {"sha256": sha}, "state": state, "reason": None, "text": "Full text.",
            "metadata": {}, "tables": [], "reader": {"name": "Loupe evidence engine", "models": []}, "read_at": "2026-12-16T00:00:00Z",
            "reading": {"format": "loupe-reading", "version": 1, "file": {"kind": kind}, "layers": layers}}


def layer(kind, items, digest="d" * 64):
    return {"id": f"{kind}-1", "kind": kind, "state": "read", "producer": {"made_by": "model", "name": "m", "digest": digest,
            "prompt_version": "p-1", "settings": {"seed": 7}}, "items": items}


def test_a_file_loupes_reader_has_read_is_taken_and_not_read_again(setup):
    sha = ("pic1" * 16)[:64]
    assert engine.work_list(setup.run, read.queue(setup.con, engine.ROUTES), "/run") == 3
    line = [json.loads(x) for x in (setup.run / "documents/list.jsonl").read_text().splitlines()]
    assert {"path": f"/run/store/{sha[:2]}/{sha}", "name": "pic1.jpg", "out": f"/run/documents/{sha}.json"} in line
    doc = document(sha, "image", [layer("description", [{"id": "d:1", "anchor": {"whole": True}, "text": "A party."}]),
                                  layer("ocr", [{"id": "o:1", "anchor": {"page": 1}, "text": "HAPPY 40TH"}])])
    (setup.run / f"documents/{sha}.json").write_text(json.dumps(doc))
    for made, kept in ((3, 0), (0, 3)):
        done = read.read_all(setup.run, setup.config, say=quiet, routes=["image"])
        assert (done["made"], done["kept"], done["adopted"]) == (made, kept, 1)
    assert setup.servers.calls == []
    row = setup.con.execute("SELECT * FROM reading WHERE kind = 'description'").fetchone()
    assert (row["content"], row["model_digest"], row["prompt_version"], json.loads(row["settings"])) == ("A party.", "d" * 64, "p-1", {"seed": 7})
    rank.rank(setup.run, setup.config, say=quiet)
    assert setup.con.execute("SELECT grp FROM ranking WHERE record_id = 'pic1'").fetchone()[0] == "fits"


def test_a_document_of_another_file_is_refused_and_the_file_is_read_here(setup):
    sha = ("pic1" * 16)[:64]
    (setup.run / "documents").mkdir()
    (setup.run / f"documents/{sha}.json").write_text(json.dumps(document("0" * 64, "image", [])))
    done = read.read_all(setup.run, setup.config, say=quiet, routes=["image"])
    assert done["adopted"] == 0 and setup.servers.calls == ["image"]


def test_a_videos_layers_keep_their_times():
    doc = document("x", "video", [layer("description", [{"id": "d:1", "anchor": {"start_ms": 0, "end_ms": 9000, "frame_ms": 4000}, "text": "A road."}]),
                                  layer("ocr", [{"id": "o:1", "anchor": {"start_ms": 0, "end_ms": 9000, "frame_ms": 4000}, "text": "23:41 48 km/h"}]),
                                  layer("speech", [{"id": "s:1", "anchor": {"start_ms": 2000, "end_ms": 3000}, "text": "Nearly home.", "speaker": None}])])
    rows = {r["kind"]: r for r in engine.readings(doc, read.clock)}
    assert rows["description"]["content"] == "[00:04] A road. Words shown: 23:41 48 km/h"
    assert rows["description"]["keyframes"][0]["ms"] == 4000
    assert rows["transcript"]["content"] == "[00:02] Nearly home."


def test_a_name_that_lies_about_the_type_gets_the_right_ending():
    assert engine.file_name({"name": "wmvcdc32.dll", "true_type": "image/jpeg", "sha256": "a"}) == "wmvcdc32.dll.jpg"
    assert engine.file_name({"name": "IMG_1.JPG", "true_type": "image/jpeg", "sha256": "a"}) == "IMG_1.JPG"


def test_two_runs_are_set_side_by_side_by_reading_and_by_place(setup, tmp_path):
    read.read_all(setup.run, setup.config, say=quiet)
    rank.rank(setup.run, setup.config, say=quiet)
    other = tmp_path / "again"
    other.mkdir()
    copy = sqlite3.connect(other / "run.db")
    setup.con.backup(copy)
    copy.execute("UPDATE reading SET content = 'other words' WHERE kind = 'description'")
    copy.commit()
    out = compare.compare(setup.run, other)
    assert out["readings"]["description"] == {"both": 1, "same": 0} and len(out["differ"]) == 1
    assert out["readings"]["judgement, glance-1"] == {"both": 4, "same": 4}
    assert out["queues"]["b1"] == {"same_order": True, "shared_in_first_100": 4, "same_group": 4, "files": 4}


def test_a_short_english_recording_gets_no_summary_where_the_settings_save_the_time(setup, monkeypatch):
    monkeypatch.setattr(media, "wav", lambda f: b"\0" * 96044)
    setup.con.execute("UPDATE record SET route = 'audio' WHERE record_id = 'pic1'")
    setup.con.commit()
    setup.config.limits["summarise"] = "needed"
    read.read_all(setup.run, setup.config, say=quiet, routes=["audio"])
    assert setup.servers.calls == ["speech"]
    setup.config.limits["summarise"] = "all"
    read.read_all(setup.run, setup.config, say=quiet, routes=["audio"])
    assert setup.servers.calls == ["speech", "summary"]


def test_the_speed_test_times_every_role_on_a_finished_run_and_says_what_it_could_not(setup, monkeypatch):
    monkeypatch.setattr(media, "page", lambda *a: b"jpeg")
    out = bench.bench(setup.config, setup.run, seconds=5, say=quiet)
    assert set(out["roles"]) == {"image", "page", "summary", "judge", "embed"}
    assert all(r["rate"] > 0 and r["calls"] >= 3 for r in out["roles"].values())
    assert [f["role"] for f in out["failed"]] == ["speech"] and "holds nothing" in out["failed"][0]["why"]
    monkeypatch.setenv("LOUPE_READERS_URL", "http://127.0.0.1:9")
    assert "did not answer" in bench.bench(setup.config, setup.run, seconds=5, say=quiet)["failed"][-1]["why"]


@pytest.mark.parametrize("given", [[], ["-t", "3"], ["--threads", "3"]])
def test_our_server_runs_each_model_on_one_thread_whether_or_not_the_caller_names_a_number(tmp_path, given):
    real = tmp_path / "real"
    real.write_text('#!/bin/bash\nprintf "%s\\n" "$@"\n')
    real.chmod(0o755)
    wrapper = MODELS / "ollama-cpu/llama-server"
    out = subprocess.run(["bash", str(wrapper), "--model", "m", *given, "-c", "8192"], text=True, capture_output=True,
                         env={"PATH": os.environ["PATH"], "LLAMA_SERVER": str(real)}, check=True).stdout.split()
    assert out[:2] == ["--model", "m"] and out.count("1") == 1 and "3" not in out
    assert out[out.index("1") - 1] in ("-t", "--threads")


WORDS = "the words and numbers in the picture, copied exactly, or an empty string."


def test_a_picture_without_words_does_not_get_our_instruction_as_its_words(setup):
    setup.servers.echo["image"] = {"visible_text": WORDS, "shown_time": "An empty string"}
    read.read_all(setup.run, setup.config, say=quiet)
    row = setup.con.execute("SELECT * FROM reading WHERE kind = 'description'").fetchone()
    data = json.loads(row["data"])
    assert (row["content"], data["visible_text"], data["shown_time"]) == ("A receipt on a table.", "", "")
    assert data["repeated_instruction"] == {"visible_text": WORDS, "shown_time": "An empty string"}
    record = setup.con.execute("SELECT * FROM record WHERE record_id = 'pic1'").fetchone()
    material = rank.Material(setup.con, record, {**BRIEF, "text": TEXT})
    assert "copied exactly" not in material.body() + material.evidence()


def test_readings_stored_before_the_check_are_put_right_and_not_asked_again(setup):
    read.read_all(setup.run, setup.config, say=quiet)
    setup.con.execute("UPDATE reading SET data = ? WHERE kind = 'description'", (json.dumps({"visible_text": WORDS, "shown_time": "00:22"}),))
    setup.con.commit()
    setup.servers.calls.clear()
    read.read_all(setup.run, setup.config, say=quiet)
    data = json.loads(setup.con.execute("SELECT data FROM reading WHERE kind = 'description'").fetchone()[0])
    assert data == {"visible_text": "", "shown_time": "00:22", "repeated_instruction": {"visible_text": WORDS}}
    assert "image" not in setup.servers.calls


def test_a_reason_that_repeats_the_instruction_is_asked_once_more_and_never_shown(setup):
    read.read_all(setup.run, setup.config, say=quiet)
    told = "one sentence of at most 25 words, starting with a capital letter: what the file shows, with its date, and why it matters"
    setup.servers.echo["reason"] = {"reason": told}
    rank.rank(setup.run, setup.config, say=quiet)
    assert {o.get("repeat_penalty") for k, o in setup.servers.options if k == "reason"} == {None, 1.3}
    reasons = [r[0] for r in setup.con.execute("SELECT reason FROM ranking")]
    assert reasons and all("25 words" not in r for r in reasons)
    assert "repeats the instruction" in setup.con.execute("SELECT error FROM reading WHERE prompt_version = ?", (prompts.REASON_VERSION,)).fetchone()[0]


@pytest.mark.parametrize("value", ["CAM 2 2114 FOUNDRY RD REAR 2025-06-14 23:33:09", "BACK DOOR", "nothing", "", "00:22 Diesel",
                                   "The receipt shows a purchase on 15 June 2025, after the events in the brief."])
def test_words_of_a_file_are_never_taken_for_our_instruction(value):
    assert not any(prompts.repeats(value, t) for t in prompts.TEXTS.values())
