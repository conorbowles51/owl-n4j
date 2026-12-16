"""The activation server's records and decisions. The HTTP service and the admin command both use this module."""
import base64
import hashlib
import json
import os
import re
import secrets
import sqlite3
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from loupe_licence._core import same_machine  # noqa: E402
from loupe_licence.documents import sign  # noqa: E402

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PARTS = {"machine_id", "board", "disk", "cpu", "gpu"}
REQUEST_FIELDS = {"licence_id", "machine", "nonce", "version", "days"}
CODE_SECONDS = 7 * 86400  # an unused code lapses
REPEAT_SECONDS = 3600  # a lost reply: the same machine may send its code again for an hour
SCHEMA = """
CREATE TABLE IF NOT EXISTS licences(id TEXT PRIMARY KEY, holder TEXT NOT NULL, issued INT NOT NULL,
  not_before INT NOT NULL, expires INT NOT NULL, features TEXT NOT NULL, lease_hours INT NOT NULL,
  revoked INT, code_hash TEXT NOT NULL, code_until INT NOT NULL);
CREATE TABLE IF NOT EXISTS machines(id INTEGER PRIMARY KEY, licence_id TEXT NOT NULL REFERENCES licences(id),
  parts TEXT NOT NULL, activated INT NOT NULL, retired INT);
CREATE UNIQUE INDEX IF NOT EXISTS one_machine ON machines(licence_id) WHERE retired IS NULL;
CREATE TABLE IF NOT EXISTS leases(id TEXT PRIMARY KEY, licence_id TEXT NOT NULL, at INT NOT NULL, expires INT NOT NULL,
  revoked INT NOT NULL, version TEXT, days INT, address TEXT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at INT NOT NULL, action TEXT NOT NULL, licence_id TEXT,
  detail TEXT, address TEXT);
CREATE TRIGGER IF NOT EXISTS audit_kept BEFORE DELETE ON audit BEGIN SELECT RAISE(ABORT, 'the audit log is kept'); END;
CREATE TRIGGER IF NOT EXISTS audit_fixed BEFORE UPDATE ON audit BEGIN SELECT RAISE(ABORT, 'the audit log is kept'); END;
"""


class Refused(Exception):
    """Shown to the person activating."""


def load_key(path: str) -> tuple[Ed25519PrivateKey, str, str]:
    """Private key, its id, its public half (base64)."""
    key = serialization.load_pem_private_key(Path(path).read_bytes(), None)
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return key, hashlib.sha256(public).hexdigest()[:12], base64.b64encode(public).decode()


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def check_request(body) -> dict:
    """Only the agreed fields, in the agreed shapes: a check-in has no room for anything else."""
    ok = (isinstance(body, dict) and REQUEST_FIELDS <= set(body) <= REQUEST_FIELDS | {"code"}
          and isinstance(body["licence_id"], str) and re.fullmatch(r"[A-Z0-9]{8}", body["licence_id"])
          and isinstance(body["nonce"], str) and re.fullmatch(r"[0-9a-f]{32}", body["nonce"])
          and isinstance(body["version"], str) and re.fullmatch(r"[\w.+-]{0,40}", body["version"])
          and type(body["days"]) is int and 0 <= body["days"] < 100_000
          and isinstance(body["machine"], dict) and set(body["machine"]) <= PARTS
          and all(isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v) for v in body["machine"].values())
          and ("code" not in body or (isinstance(body["code"], str) and len(body["code"]) <= 64)))
    if not ok:
        raise Refused("The request is not in the expected form.")
    return body


class Store:
    def __init__(self, database: str, key_path: str, clock=time.time):
        self.database, self.clock = database, clock
        self.key, self.key_id, self.public = load_key(key_path)
        with self._db() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            if db.in_transaction:
                db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def _audit(self, db, action, licence_id, detail="", address=""):
        db.execute("INSERT INTO audit(at, action, licence_id, detail, address) VALUES (?,?,?,?,?)",
                   (int(self.clock()), action, licence_id, detail, address))

    def note(self, action, licence_id, detail="", address=""):
        with self._db() as db:
            self._audit(db, action, licence_id, detail, address)

    @staticmethod
    def _find(db, licence_id):
        row = db.execute("SELECT * FROM licences WHERE id=?", (licence_id,)).fetchone()
        if row is None:
            raise Refused("No such licence.")
        return row

    # --- admin

    @staticmethod
    def _new_code(licence_id):
        secret = "".join(secrets.choice(ALPHABET) for _ in range(32))  # 160 bits
        return "-".join([licence_id, *(secret[i:i + 8] for i in range(0, 32, 8))])

    def issue(self, holder, expires, *, not_before=None, features=("loupe", "triage"), lease_hours=72):
        now = int(self.clock())
        if expires <= now:
            raise Refused("The expiry date has passed.")
        if not 1 <= lease_hours <= 24 * 92:
            raise Refused("A lease lasts between 1 hour and 92 days.")
        licence_id = "".join(secrets.choice(ALPHABET) for _ in range(8))
        code = self._new_code(licence_id)
        with self._db() as db:
            db.execute("INSERT INTO licences VALUES (?,?,?,?,?,?,?,NULL,?,?)", (
                licence_id, holder, now, not_before or now, expires, json.dumps(sorted(features)), lease_hours,
                _hash(code), now + CODE_SECONDS))
            self._audit(db, "issue", licence_id, f"expires {expires}")
        return licence_id, code

    def extend(self, licence_id, expires):
        with self._db() as db:
            old = self._find(db, licence_id)["expires"]
            db.execute("UPDATE licences SET expires=? WHERE id=?", (expires, licence_id))
            self._audit(db, "extend", licence_id, f"{old} -> {expires}")

    def set_feature(self, licence_id, feature, on):
        with self._db() as db:
            features = set(json.loads(self._find(db, licence_id)["features"]))
            features = features | {feature} if on else features - {feature}
            db.execute("UPDATE licences SET features=? WHERE id=?", (json.dumps(sorted(features)), licence_id))
            self._audit(db, "feature", licence_id, f"{feature} {'on' if on else 'off'}")

    def revoke(self, licence_id, reason=""):
        with self._db() as db:
            self._find(db, licence_id)
            db.execute("UPDATE licences SET revoked=coalesce(revoked, ?) WHERE id=?", (int(self.clock()), licence_id))
            self._audit(db, "revoke", licence_id, reason)

    def rebind(self, licence_id):
        """A new code for a replaced or repaired machine. The old machine gets no more leases."""
        code = self._new_code(licence_id)
        with self._db() as db:
            self._find(db, licence_id)
            db.execute("UPDATE machines SET retired=? WHERE licence_id=? AND retired IS NULL",
                       (int(self.clock()), licence_id))
            db.execute("UPDATE licences SET code_hash=?, code_until=? WHERE id=?",
                       (_hash(code), int(self.clock()) + CODE_SECONDS, licence_id))
            self._audit(db, "rebind", licence_id)
        return code

    def rows(self, licence_id=None):
        with self._db() as db:
            found = [dict(r) for r in db.execute("SELECT * FROM licences WHERE ? IS NULL OR id=? ORDER BY issued",
                                                 (licence_id, licence_id))]
            for row in found:
                del row["code_hash"]
                row["code_valid_until"] = row.pop("code_until")
                row["features"] = json.loads(row["features"])
                machine = db.execute("SELECT activated FROM machines WHERE licence_id=? AND retired IS NULL",
                                     (row["id"],)).fetchone()
                lease = db.execute("SELECT at, expires, version FROM leases WHERE licence_id=? ORDER BY at DESC LIMIT 1",
                                   (row["id"],)).fetchone()
                row["activated"] = machine["activated"] if machine else None
                row["last_check_in"], row["lease_until"], row["version"] = tuple(lease) if lease else (None,) * 3
            if licence_id and found:
                found[0]["history"] = [dict(r) for r in db.execute(
                    "SELECT at, action, detail, address FROM audit WHERE licence_id=? ORDER BY id", (licence_id,))]
        return found

    # --- the client's machine

    def answer(self, body, address=""):
        """Activation (with a code) or renewal: the signed licence and a fresh lease."""
        body = check_request(body)
        now, licence_id = int(self.clock()), body["licence_id"]
        try:
            with self._db() as db:
                row = self._find(db, licence_id)
                machine = db.execute("SELECT * FROM machines WHERE licence_id=? AND retired IS NULL",
                                     (licence_id,)).fetchone()
                if "code" in body:
                    if not secrets.compare_digest(_hash(body["code"]), row["code_hash"]):
                        raise Refused("The activation code is not valid.")
                    if row["revoked"]:
                        raise Refused("This licence has been stopped.")
                    if machine and (now > machine["activated"] + REPEAT_SECONDS
                                    or not same_machine(json.loads(machine["parts"]), body["machine"])):
                        raise Refused("This activation code has already been used.")
                    if machine is None:
                        if now > row["code_until"]:
                            raise Refused("This activation code has lapsed. Ask for a new one.")
                        if not same_machine(body["machine"], body["machine"]):
                            raise Refused("Too few of this machine's identifiers could be read to tie the licence to it.")
                        db.execute("INSERT INTO machines(licence_id, parts, activated) VALUES (?,?,?)",
                                   (licence_id, json.dumps(body["machine"], sort_keys=True), now))
                        machine = db.execute("SELECT * FROM machines WHERE licence_id=? AND retired IS NULL",
                                             (licence_id,)).fetchone()
                        self._audit(db, "activate", licence_id, f"{len(body['machine'])} identifiers", address)
                if machine is None:
                    raise Refused("This licence has not been activated.")
                bound = json.loads(machine["parts"])
                if not same_machine(bound, body["machine"]):
                    raise Refused("This licence is in use on a different machine.")
                licence = {"licence_id": licence_id, "holder": row["holder"], "machine": bound, "issued": row["issued"],
                           "not_before": row["not_before"], "expires": row["expires"],
                           "features": json.loads(row["features"]), "lease_hours": row["lease_hours"]}
                lease = {"licence_id": licence_id, "lease_id": secrets.token_hex(8), "server_time": now,
                         "expires": min(now + row["lease_hours"] * 3600, row["expires"]), "nonce": body["nonce"],
                         "revoked": bool(row["revoked"])}
                db.execute("INSERT INTO leases VALUES (?,?,?,?,?,?,?,?)", (
                    lease["lease_id"], licence_id, now, lease["expires"], lease["revoked"], body["version"],
                    body["days"], address))
        except Refused as refused:
            self.note("refused", licence_id, str(refused), address)
            raise
        return {"licence": sign("loupe-licence", licence, self.key, self.key_id),
                "lease": sign("loupe-lease", lease, self.key, self.key_id)}


def from_environment() -> Store:
    credentials = os.environ.get("CREDENTIALS_DIRECTORY")  # systemd hands the service the key here
    key = os.path.join(credentials, "licence.key") if credentials else os.environ.get(
        "LOUPE_LICENCE_KEY", "/root/.config/loupe-licence/licence.key")
    return Store(os.environ.get("LOUPE_ACTIVATION_DB", "/var/lib/loupe-activation/activation.db"), key)
