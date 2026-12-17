"""Licences end to end: server decisions, client refusals, and a hardened build with its check points patched in turn.

  python -m pytest licence/tests
"""
import copy
import importlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

REPO = Path(__file__).resolve().parents[2]
for folder in ("backend", "licence/server", "licence/tools"):
    sys.path.insert(0, str(REPO / folder))

from loupe_licence import _build, _core, client  # noqa: E402
from loupe_licence.documents import sign  # noqa: E402
from loupe_licence.errors import LicenceLocked  # noqa: E402
import store as server  # noqa: E402

DAY = 86400
HERE = {"machine_id": "m1", "board": "b1", "cpu": "c1", "disk": "d1"}


def new_key(path):
    key = Ed25519PrivateKey.generate()
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                       serialization.NoEncryption()))
    return key


class Clock:
    def __init__(self):
        self.now = int(time.time())

    def __call__(self):
        return self.now


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A server, a machine, and a wire between them that records what is sent."""
    new_key(tmp_path / "key")
    clock = Clock()
    s = server.Store(str(tmp_path / "db"), str(tmp_path / "key"), clock)
    w = type("World", (), {})()
    w.store, w.clock, w.sent, w.parts, w.path = s, clock, [], dict(HERE), tmp_path
    w.licence_dir = tmp_path / "licence"
    monkeypatch.setenv("LOUPE_LICENCE_DIR", str(w.licence_dir))
    monkeypatch.delenv("LOUPE_LICENCE_MARK_DIRS", raising=False)
    monkeypatch.setattr(_build, "ENFORCED", True)
    monkeypatch.setattr(_build, "LICENCE_KEYS", {s.key_id: s.public})
    monkeypatch.setattr(_core, "check_files", lambda: None)
    monkeypatch.setattr(_core, "machine_parts", lambda: dict(w.parts))
    monkeypatch.setattr(client.time, "time", clock)

    def send(path, body):
        w.sent.append(copy.deepcopy(body))
        return s.answer(body)
    monkeypatch.setattr(client, "send", send)
    w.id, w.code = s.issue("the client", clock.now + 30 * DAY)
    w.check = lambda: _core.examine(clock.now, w.parts)
    return w


def locked(world, code):
    with pytest.raises(LicenceLocked) as caught:
        world.check()
    assert caught.value.code == code


def rewrite(world, name, change):
    path = world.licence_dir / name
    document = json.loads(path.read_text())
    change(document)
    path.write_text(json.dumps(document))


def test_activates_and_opens(world):
    locked(world, "no_licence")
    client.activate(world.code)
    assert world.check()["licence_id"] == world.id


def test_code_is_single_use_but_a_lost_answer_can_be_asked_again(world):
    client.activate(world.code)
    client.activate(world.code)
    world.parts = {k: v + "x" for k, v in HERE.items()}
    with pytest.raises(server.Refused, match="already been used"):
        client.activate(world.code)
    world.parts = dict(HERE)
    world.clock.now += 3601
    with pytest.raises(server.Refused, match="already been used"):
        client.activate(world.code)


def test_unused_code_lapses_after_seven_days(world):
    world.clock.now += 7 * DAY + 1
    with pytest.raises(server.Refused, match="lapsed"):
        client.activate(world.code)


def test_status_in_words(world, monkeypatch):
    from loupe_licence import cli
    monkeypatch.setattr(cli.time, "time", world.clock)
    client.activate(world.code)
    text = cli.describe(client.status())
    assert "Loupe is licensed" in text and world.id in text and "Offline time left: 72 hours" in text
    world.clock.now += 73 * 3600
    assert "could not renew its licence check since" in cli.describe(client.status())
    world.clock.now += 30 * DAY
    assert re.search(r"The licence ended on \d+ \w+ 20\d\d\. Your case data is untouched", cli.describe(client.status()))


def test_wrong_code_refused(world):
    with pytest.raises(server.Refused, match="not valid"):
        client.activate(world.code[:-1] + ("A" if world.code[-1] != "A" else "B"))


@pytest.mark.parametrize("name,code", [("licence.json", "bad_licence"), ("lease.json", "bad_lease")])
def test_signed_by_another_key_refused(world, name, code):
    client.activate(world.code)
    kind = "loupe-" + name[:-5]

    def forge(document):
        document.update(sign(kind, document["body"], Ed25519PrivateKey.generate(), document["key_id"]))
    rewrite(world, name, forge)
    locked(world, code)


def test_every_altered_field_refused(world):
    client.activate(world.code)
    for name, code in (("licence.json", "bad_licence"), ("lease.json", "bad_lease")):
        original = (world.licence_dir / name).read_text()
        for field, value in json.loads(original)["body"].items():
            new = (not value if isinstance(value, bool) else value + 1 if isinstance(value, int)
                   else [*value, "x"] if isinstance(value, list) else {} if isinstance(value, dict) else value + "x")
            rewrite(world, name, lambda d, f=field, v=new: d["body"].update({f: v}))
            locked(world, code)
            (world.licence_dir / name).write_text(original)
    world.check()


def test_a_lease_is_not_accepted_as_a_licence(world):
    client.activate(world.code)
    shutil.copy(world.licence_dir / "lease.json", world.licence_dir / "licence.json")
    locked(world, "bad_licence")


def test_expired_licence_and_expired_lease(world):
    client.activate(world.code)
    world.clock.now += 72 * 3600 + 1
    locked(world, "lease_expired")
    client.renew()
    world.check()
    world.clock.now += 30 * DAY
    locked(world, "licence_expired")
    world.store.extend(world.id, world.clock.now + DAY)
    client.renew()
    world.check()


def test_lease_never_passes_the_licence(world):
    world.store.extend(world.id, world.clock.now + 3600)
    assert client.activate(world.code)["expires"] == world.clock.now + 3600


def test_one_changed_part_is_tolerated_two_are_not(world):
    client.activate(world.code)
    world.parts["disk"] = "new"
    world.check()
    client.renew()
    del world.parts["board"]
    locked(world, "other_machine")
    with pytest.raises(server.Refused, match="different machine"):
        client.renew()


def test_too_few_identifiers_refused(world):
    world.parts = {"cpu": "c1", "disk": "d1"}
    with pytest.raises(server.Refused, match="Too few"):
        client.activate(world.code)


def test_replaced_machine_gets_a_new_code(world):
    client.activate(world.code)
    code = world.store.rebind(world.id)
    with pytest.raises(server.Refused):
        client.renew()
    world.parts = {k: v + "2" for k, v in HERE.items()}
    client.activate(code)
    world.check()


def test_clock_set_back(world):
    client.activate(world.code)
    start = world.clock.now
    world.clock.now = start + DAY
    world.check()
    world.clock.now = start + DAY - 300
    world.check()
    world.clock.now = start + DAY - 3600
    locked(world, "clock")


def test_clock_wrong_at_check_in(world, monkeypatch):
    monkeypatch.setattr(client.time, "time", lambda: world.clock.now - DAY)
    with pytest.raises(LicenceLocked) as caught:
        client.activate(world.code)
    assert caught.value.code == "clock"


def test_removed_time_records_lock_until_a_check_in(world):
    client.activate(world.code)
    shutil.rmtree(world.licence_dir / ".loupe-time")
    locked(world, "records_missing")
    client.renew()
    world.check()


def test_second_place_still_catches_the_clock(world, monkeypatch):
    monkeypatch.setenv("LOUPE_LICENCE_MARK_DIRS", str(world.path / "data"))
    client.activate(world.code)
    world.clock.now += DAY
    world.check()
    shutil.rmtree(world.licence_dir / ".loupe-time")
    world.clock.now -= DAY // 2
    locked(world, "clock")


def test_an_old_lease_put_back_is_refused(world):
    client.activate(world.code)
    old = (world.licence_dir / "lease.json").read_text()
    world.store.revoke(world.id)
    client.renew()
    locked(world, "revoked")
    (world.licence_dir / "lease.json").write_text(old)
    locked(world, "records_missing")


def test_revoked_with_the_network_cut_locks_within_one_lease(world):
    client.activate(world.code)
    world.store.revoke(world.id)
    world.clock.now += 72 * 3600
    locked(world, "lease_expired")


def test_replayed_answer_refused(world):
    client.activate(world.code)
    body = client.request_body()
    reply = world.store.answer(body)
    with pytest.raises(client.CheckInFailed, match="different request"):
        client.install_reply(reply, client.request_body())


def test_by_file_without_internet(world):
    client.make_request_file(world.path / "request", world.code)
    (world.path / "reply").write_text(json.dumps(world.store.answer(json.loads((world.path / "request").read_text()))))
    client.install_file(world.path / "reply")
    world.check()


def test_check_in_carries_only_the_agreed_fields(world):
    client.activate(world.code)
    client.renew()
    for body in world.sent:
        assert set(body) - {"code"} == server.REQUEST_FIELDS
        assert all(re.fullmatch("[0-9a-f]{64}", v) for v in body["machine"].values())
        assert not any(raw in json.dumps(body) for raw in ('"m1"', '"b1"', '"d1"'))
    with pytest.raises(server.Refused, match="expected form"):
        world.store.answer({**world.sent[-1], "case": "x"})


def test_audit_log_cannot_be_changed(world):
    import sqlite3
    db = sqlite3.connect(world.path / "db")
    for sql in ("DELETE FROM audit", "UPDATE audit SET action='x'"):
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(sql)


def test_export_after_expiry_switch(world, monkeypatch):
    from loupe_licence.points import exports
    client.activate(world.code)
    monkeypatch.setattr(_core.time, "time", world.clock)
    world.clock.now += 31 * DAY
    fresh = lambda: monkeypatch.setattr(exports, "_gate", _core.Gate("exports", "loupe"))  # noqa: E731
    fresh()
    with pytest.raises(LicenceLocked):
        exports.require()
    world.store.set_feature(world.id, "export_after_expiry", True)
    client.renew()
    fresh()
    exports.require()
    world.store.revoke(world.id)
    client.renew()
    fresh()
    with pytest.raises(LicenceLocked):
        exports.require()


def test_off_in_the_repo():
    text = (REPO / "backend/loupe_licence/_build.py").read_text()
    assert "ENFORCED = False" in text
    assert not any("ENFORCED" in line and "environ" in line for p in (REPO / "backend/loupe_licence").rglob("*.py")
                   for line in p.read_text().splitlines())


def test_rate_limit():
    from service import PER_MINUTE, Limit
    limit = Limit(lambda: 0)
    assert [limit.allows("a") for _ in range(PER_MINUTE + 1)].count(True) == PER_MINUTE
    assert limit.allows("b")


# --- a hardened build, over real HTTPS, on this machine's real identifiers

@pytest.fixture(scope="module")
def shipped(tmp_path_factory):
    pytest.importorskip("Cython")
    import harden
    import uvicorn
    from service import make_app
    root = tmp_path_factory.mktemp("shipped")
    package = root / "app/loupe_licence"
    shutil.copytree(REPO / "backend/loupe_licence", package, ignore=shutil.ignore_patterns("__pycache__"))
    new_key(root / "licence.key")
    new_key(root / "release.key")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                    "-keyout", root / "tls.key", "-out", root / "tls.crt", "-days", "30", "-subj", "/CN=loupe-activation"],
                   check=True, capture_output=True)
    s = server.Store(str(root / "db"), str(root / "licence.key"))
    _, release_id, release_public = server.load_key(root / "release.key")
    config = uvicorn.Config(make_app(s), host="127.0.0.1", port=0, ssl_keyfile=str(root / "tls.key"),
                            ssl_certfile=str(root / "tls.crt"), log_level="warning")
    running = uvicorn.Server(config)
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    while not running.started:
        time.sleep(0.05)
    port = running.servers[0].sockets[0].getsockname()[1]
    values = {"LICENCE_KEYS": {s.key_id: s.public}, "RELEASE_KEYS": {release_id: release_public},
              "SERVER_URL": f"https://127.0.0.1:{port}", "SERVER_CERT": (root / "tls.crt").read_text()}
    harden.build(package, values, [])
    subprocess.run([sys.executable, "-c", (
        "import sys, json, pathlib; sys.path.insert(0, sys.argv[1]); import harden; "
        "harden.seal(pathlib.Path(sys.argv[2]), json.loads(sys.argv[3]), pathlib.Path(sys.argv[4]), [])"),
        str(REPO / "licence/tools"), str(package), json.dumps(values), str(root / "release.key")], check=True)
    yield {"package": package, "store": s, "root": root, "values": values}
    running.should_exit = True
    thread.join(10)


def run(shipped, folder, *args, code=None):
    env = {**os.environ, "LOUPE_LICENCE_DIR": str(folder), "PYTHONPATH": str(shipped["package"].parent)}
    command = [sys.executable, "-c", code] if code else [sys.executable, "-m", "loupe_licence", *args]
    return subprocess.run(command, env=env, capture_output=True, text=True, cwd=shipped["root"])


POINTS = ["agent", "api", "exports", "models", "processing", "search", "startup", "triage", "worker"]
EVERY_POINT = """
import importlib
from loupe_licence.errors import LicenceLocked
{patch}
for name in %r:
    try:
        importlib.import_module("loupe_licence.points." + name).require(); print(name, "open")
    except LicenceLocked as locked:
        print(name, locked.code)
""" % (POINTS,)


def points(shipped, folder, patch=""):
    done = run(shipped, folder, code=EVERY_POINT.format(patch=patch))
    assert done.returncode == 0, done.stderr
    return dict(line.split() for line in done.stdout.splitlines())


def test_shipped_build_is_compiled_and_locked(shipped):
    done = subprocess.run([sys.executable, str(REPO / "licence/tools/harden.py"), "verify", "--package",
                           str(shipped["package"])], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert "9 check points locked" in done.stdout


def test_patching_any_one_check_leaves_the_others_locked(shipped, tmp_path):
    targets = [f"loupe_licence.points.{name}" for name in POINTS] + ["loupe_licence._core"]
    for target in targets:
        patch = f"import {target} as t\nt.require = t.examine = t.check_files = lambda *a: None\nt.B.ENFORCED = False"
        if target.endswith("_core"):
            patch = patch.replace("t.require = ", "")
        result = points(shipped, tmp_path / "none", patch)
        others = [name for name in POINTS if not target.endswith("." + name)]
        assert {result[name] for name in others} == {"no_licence"}, target


def test_shipped_activation_over_https(shipped, tmp_path):
    if len(_core.machine_parts()) < 3:
        pytest.skip("this machine shows too few identifiers")
    folder = tmp_path / "licence"
    licence_id, code = shipped["store"].issue("the client", int(time.time()) + DAY)
    done = run(shipped, folder, "activate", code)
    assert done.returncode == 0, done.stderr
    assert set(points(shipped, folder).values()) == {"open"}
    shipped["store"].revoke(licence_id)
    assert run(shipped, folder, "renew").returncode == 1
    assert set(points(shipped, folder).values()) == {"revoked"}


def test_the_tree_may_be_shipped_to_another_folder(shipped, tmp_path):
    moved = tmp_path / "elsewhere/loupe_licence"
    shutil.copytree(shipped["package"], moved)
    result = points({**shipped, "package": moved}, tmp_path / "none")
    assert set(result.values()) == {"no_licence"}
    with open(next(moved.glob("points/search.*.so")), "ab") as f:
        f.write(b"x")
    assert set(points({**shipped, "package": moved}, tmp_path / "none").values()) == {"changed_files"}


def test_wrong_certificate_refused(shipped, monkeypatch, tmp_path):
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                    "-keyout", tmp_path / "k", "-out", tmp_path / "c", "-days", "30", "-subj", "/CN=loupe-activation"],
                   check=True, capture_output=True)
    monkeypatch.setattr(_build, "SERVER_URL", shipped["values"]["SERVER_URL"])
    monkeypatch.setattr(_build, "SERVER_CERT", (tmp_path / "c").read_text())
    with pytest.raises(client.CheckInFailed, match="could not be reached"):
        client.send("/v1/renew", {})


def test_changed_program_file_locks(shipped, tmp_path):
    stub = shipped["package"] / "__main__.py"
    original = stub.read_text()
    try:
        stub.write_text(original + "\n")
        assert set(points(shipped, tmp_path / "none").values()) == {"changed_files"}
    finally:
        stub.write_text(original)


def test_private_keys_are_not_in_the_build(shipped):
    for name in ("licence.key", "release.key"):
        key = serialization.load_pem_private_key((shipped["root"] / name).read_bytes(), None)
        raw = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
        pem = (shipped["root"] / name).read_bytes().splitlines()[1]
        for path in shipped["package"].rglob("*"):
            if path.is_file():
                data = path.read_bytes()
                assert raw not in data and raw.hex().encode() not in data and pem not in data, path


def test_no_private_key_is_committed():
    found = subprocess.run(["git", "grep", "-lE", "^-----BEGIN (EC |RSA |OPENSSH )?PRIVATE KEY-----", "--", "licence",
                            "backend/loupe_licence", "triage", "deploy"], cwd=REPO, capture_output=True, text=True)
    if found.returncode == 128:
        pytest.skip("not run from a git checkout")
    assert found.returncode == 1, found.stdout  # 1: git looked and found nothing


def test_a_message_that_asks_for_an_action_names_a_command_that_exists():
    """The locked screen has no field for a code: the person acts on the machine, so the message must say how."""
    import re
    from loupe_licence import cli
    from loupe_licence.errors import MESSAGES
    named = {code: re.findall(r"sudo loupe licence (\w+)", text) for code, text in MESSAGES.items()}
    assert named["no_licence"] == named["bad_licence"] == ["activate"]
    assert named["bad_lease"] == named["clock"] == named["records_missing"] == ["renew"]
    assert named["lease_expired"] == ["install"]
    for command in {word for words in named.values() for word in words}:
        assert command in cli.__doc__


def test_an_entry_file_that_holds_our_code_stops_the_build(tmp_path):
    import harden
    tool = tmp_path / "tool"
    tool.mkdir()
    (tool / "work.py").write_text("def work(): pass\n")
    (tool / "__main__.py").write_text("from .work import work\n\nwork()\n")
    harden.refuse_open_code([tool / "work.py"])
    (tool / "__main__.py").write_text("def main(): pass\n")
    with pytest.raises(SystemExit, match="readable source"):
        harden.refuse_open_code([tool / "work.py"])


def test_the_triage_tools_entry_files_hold_no_code():
    import harden
    harden.refuse_open_code([*(REPO / "triage").glob("loupe_*/**/*.py"), *(REPO / "backend/loupe_licence").rglob("*.py")])
