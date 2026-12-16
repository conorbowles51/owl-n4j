"""Activation and the licence check-in: the only part of Loupe that contacts the activation server.

A check-in carries the fields of ``request_body`` and nothing else; none of them comes from a case.
"""
import glob
import http.client
import json
import os
import secrets
import ssl
import time
from urllib.parse import urlsplit

from . import _build as B
from . import _core as core
from .errors import LicenceLocked

PENDING = "pending.json"
TIMEOUT = 30
RENEW_SECONDS = 6 * 3600


class CheckInFailed(RuntimeError):
    """The server could not be reached or refused; the message is shown to the person."""


def version() -> str:
    return os.environ.get("LOUPE_VERSION", "")[:40]


def request_body(code: str | None = None) -> dict:
    """The whole check-in. The activation code starts with the licence id."""
    parts = core.machine_parts()
    if code:
        licence_id, days = code.strip().upper().split("-")[0], 0
    else:
        licence = _installed()
        licence_id, days = licence["licence_id"], max(0, int(time.time() - licence["issued"]) // 86400)
    body = {"licence_id": licence_id, "machine": core.hash_parts(parts, licence_id),
            "nonce": secrets.token_hex(16), "version": version(), "days": days}
    if code:
        body["code"] = code.strip().upper()
    return body


def _installed() -> dict:
    document = core.load("licence.json")
    if document is None:
        raise LicenceLocked("no_licence")
    try:
        return core.open_document("loupe-licence", document, B.LICENCE_KEYS)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise LicenceLocked("bad_licence") from None


def _write(name: str, value: dict) -> None:
    folder = core.licence_dir()
    os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path + ".new", "w", encoding="utf-8") as f:
        json.dump(value, f)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(path + ".new", 0o600)
    os.replace(path + ".new", path)


def install_reply(reply: dict, request: dict) -> dict:
    """Check the server's answer to ``request`` and put it in force. Returns the lease."""
    try:
        licence = core.open_document("loupe-licence", reply["licence"], B.LICENCE_KEYS)
        lease = core.open_document("loupe-lease", reply["lease"], B.LICENCE_KEYS)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise CheckInFailed("The answer was not signed by the activation server.") from None
    if lease["nonce"] != request["nonce"]:
        raise CheckInFailed("The answer belongs to a different request.")
    if not licence["licence_id"] == lease["licence_id"] == request["licence_id"]:
        raise CheckInFailed("The answer belongs to a different licence.")
    now = int(time.time())
    if now < lease["server_time"] - core.CLOCK_TOLERANCE:
        raise LicenceLocked("clock")
    # The time record goes first: a lease without one locks. Old records go last, so an old lease put back is refused.
    signature = reply["lease"]["signature"]
    if not core.write_marks(signature, now):
        raise LicenceLocked("records_unwritable")
    _write("licence.json", reply["licence"])
    _write("lease.json", reply["lease"])
    for folder in core.mark_dirs():
        keep = core._mark_path(folder, signature)
        for path in glob.glob(os.path.join(glob.escape(folder), "*")):
            if not path.startswith(keep):
                try:
                    os.unlink(path)
                except OSError:
                    pass
    return lease


def send(path: str, body: dict) -> dict:
    """One HTTPS request; the server must present exactly the certificate built into this image."""
    url = urlsplit(os.environ.get("LOUPE_ACTIVATION_URL") or B.SERVER_URL)
    if url.scheme != "https" or not url.hostname or not B.SERVER_CERT:
        raise CheckInFailed("No activation server is set for this install.")
    context = ssl.create_default_context(cadata=B.SERVER_CERT)
    context.check_hostname = False  # the address may change; the certificate may not
    connection = http.client.HTTPSConnection(url.hostname, url.port or 443, timeout=TIMEOUT, context=context)
    try:
        connection.connect()
        if connection.sock.getpeercert(binary_form=True) != ssl.PEM_cert_to_DER_cert(B.SERVER_CERT):
            raise CheckInFailed("The activation server did not present the expected certificate.")
        connection.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
        response = connection.getresponse()
        answer = json.loads(response.read(200_000) or b"{}")
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise CheckInFailed(f"The activation server could not be reached ({type(exc).__name__}).") from exc
    finally:
        connection.close()
    if response.status != 200:
        raise CheckInFailed(str(answer.get("error") or f"The activation server answered {response.status}."))
    return answer


def activate(code: str) -> dict:
    body = request_body(code)
    return install_reply(send("/v1/activate", body), body)


def renew() -> dict:
    body = request_body()
    return install_reply(send("/v1/renew", body), body)


def make_request_file(path: str, code: str | None = None) -> None:
    """For a machine with no internet: the request, carried to us as a file."""
    body = request_body(code)
    _write(PENDING, body)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(body, f, indent=1)


def install_file(path: str) -> dict:
    pending = core.load(PENDING)
    if not pending:
        raise CheckInFailed("This machine has no open request. Make a request file first.")
    with open(path, encoding="utf-8") as f:
        lease = install_reply(json.load(f), pending)
    os.unlink(os.path.join(core.licence_dir(), PENDING))
    return lease


def status() -> dict:
    """What the locked screen and the status command show."""
    if not B.ENFORCED:
        return {"enforced": False, "locked": False}
    answer = {"enforced": True, "locked": False, "code": None, "message": None}
    try:
        core.check_files()
        core.examine(int(time.time()), core.machine_parts())
    except LicenceLocked as locked:
        answer.update(locked=True, code=locked.code, message=locked.message)
    try:
        licence = _installed()
        answer.update(licence_id=licence["licence_id"], expires=licence["expires"])
        lease = core.open_document("loupe-lease", core.load("lease.json"), B.LICENCE_KEYS)
        answer.update(last_renewal=lease["server_time"], next_renewal=lease["server_time"] + RENEW_SECONDS,
                      lease_expires=lease["expires"])
    except (LicenceLocked, ValueError, KeyError, TypeError, AttributeError):
        pass
    return answer
