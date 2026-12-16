"""The licence check. ``harden.py`` copies this whole file into each check point, so every shipped point holds its own
verifier and public keys; keep it free of imports from the rest of the package except the two marked lines."""
import base64
import glob
import hashlib
import hmac
import json
import os
import threading
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from loupe_licence import _build as B  # harden: build values
from loupe_licence.errors import LicenceLocked

CLOCK_TOLERANCE = 600
CHECK_SECONDS = 2
FILES_SECONDS = 3600
MACHINE_SECONDS = 60
MARK_SECONDS = 60
FILES = ("licence.json", "lease.json")


def licence_dir() -> str:
    return os.environ.get("LOUPE_LICENCE_DIR", "/var/lib/loupe/licence")


def mark_dirs() -> list[str]:
    """Where the highest time seen is kept: the licence folder always, and any folder named at install."""
    more = [p for p in os.environ.get("LOUPE_LICENCE_MARK_DIRS", "").split(":") if p]
    return [os.path.join(p, ".loupe-time") for p in dict.fromkeys([licence_dir(), *more])]


# --- signatures

def open_document(kind: str, document: dict, keys: dict) -> dict:
    """The body, once its signature is verified; ValueError otherwise."""
    key = keys.get(document.get("key_id"))
    if key is None:
        raise ValueError("unknown key")
    body = document["body"]
    text = kind + "\n" + json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(
            base64.b64decode(document["signature"]), text.encode())
    except Exception as exc:
        raise ValueError("bad signature") from exc
    return body


# --- the machine

def _read(path: str) -> str | None:
    try:
        with open(path, "rb") as f:
            text = f.read(4096).decode("utf-8", "ignore")
    except OSError:
        return None
    return "".join(c for c in text if c.isprintable()).strip() or None


def _disk_serial(path: str) -> str | None:
    """Serial of the physical disk holding ``path`` (through partitions, LVM and encryption)."""
    try:
        dev = os.stat(path).st_dev
        node = os.path.realpath(f"/sys/dev/block/{os.major(dev)}:{os.minor(dev)}")
    except OSError:
        return None
    for _ in range(8):
        if os.path.exists(os.path.join(node, "partition")):
            node = os.path.dirname(node)
        below = sorted(glob.glob(os.path.join(node, "slaves", "*")))
        if not below:
            break
        node = os.path.realpath(below[0])
    for name in ("device/serial", "device/vpd_pg80", "device/wwid", "wwid", "serial"):
        value = _read(os.path.join(node, name))
        if value:
            return value
    return None


def machine_parts() -> dict[str, str]:
    """The readable identifiers of this machine, unhashed. They stay on the machine."""
    parts = {
        "machine_id": _read("/run/loupe-host/machine-id") or _read("/etc/machine-id"),
        "board": _read("/sys/class/dmi/id/product_uuid"),
        "disk": _disk_serial(licence_dir()),
    }
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="ignore") as f:
            parts["cpu"] = next((line.split(":", 1)[1].strip() for line in f if line.startswith("model name")), None)
    except OSError:
        parts["cpu"] = None
    gpus = sorted(filter(None, (_read(p) for p in glob.glob("/sys/class/drm/card[0-9]*/device/unique_id"))))
    parts["gpu"] = ",".join(dict.fromkeys(gpus)) or None
    return {name: value.lower() for name, value in parts.items() if value}


def hash_parts(parts: dict[str, str], licence_id: str) -> dict[str, str]:
    return {name: hashlib.sha256(f"loupe-machine\n{licence_id}\n{name}\n{value}".encode()).hexdigest()
            for name, value in parts.items()}


def same_machine(bound: dict[str, str], here: dict[str, str]) -> bool:
    """One bound part may differ or be unreadable."""
    if len(bound) < 3 or not set(bound) - {"cpu"}:
        return False
    return sum(1 for name, value in bound.items() if here.get(name) != value) <= 1


# --- the highest time seen

def _mark_mac(lease_signature: str, seen: int) -> str:
    return hmac.new(lease_signature.encode(), f"seen\n{seen}".encode(), "sha256").hexdigest()


def _mark_path(folder: str, lease_signature: str) -> str:
    return os.path.join(folder, hashlib.sha256(lease_signature.encode()).hexdigest()[:24])


def read_marks(lease_signature: str) -> list[int]:
    found = []
    for folder in mark_dirs():
        try:
            with open(_mark_path(folder, lease_signature), encoding="utf-8") as f:
                mark = json.load(f)
            if hmac.compare_digest(mark["mac"], _mark_mac(lease_signature, int(mark["seen"]))):
                found.append(int(mark["seen"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def write_marks(lease_signature: str, seen: int) -> int:
    """How many places took the record."""
    written = 0
    for folder in mark_dirs():
        path = _mark_path(folder, lease_signature)
        temp = f"{path}.{os.getpid()}.{threading.get_ident()}"
        try:
            os.makedirs(folder, mode=0o700, exist_ok=True)
            with open(temp, "w", encoding="utf-8") as f:
                json.dump({"seen": seen, "mac": _mark_mac(lease_signature, seen)}, f)
            os.replace(temp, path)
            written += 1
        except OSError:
            continue
    return written


# --- the check

def load(name: str) -> dict | None:
    try:
        with open(os.path.join(licence_dir(), name), encoding="utf-8") as f:
            document = json.load(f)
    except FileNotFoundError:
        return None
    except ValueError:
        return {}
    return document if isinstance(document, dict) else {}


def examine(now: int, here: dict[str, str]) -> dict:
    """The licence body, once everything holds; LicenceLocked otherwise."""
    document, lease_document = load(FILES[0]), load(FILES[1])
    if document is None:
        raise LicenceLocked("no_licence")
    try:
        licence = open_document("loupe-licence", document, B.LICENCE_KEYS)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise LicenceLocked("bad_licence") from None
    if not same_machine(licence["machine"], hash_parts(here, licence["licence_id"])):
        raise LicenceLocked("other_machine")
    if lease_document is None:
        raise LicenceLocked("records_missing")
    try:
        lease = open_document("loupe-lease", lease_document, B.LICENCE_KEYS)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise LicenceLocked("bad_lease") from None
    if lease["licence_id"] != licence["licence_id"]:
        raise LicenceLocked("bad_lease")
    if lease["revoked"]:
        raise LicenceLocked("revoked")
    marks = read_marks(lease_document["signature"])
    if not marks:
        raise LicenceLocked("records_missing")
    seen = max(marks)
    if now < max(seen, lease["server_time"]) - CLOCK_TOLERANCE:
        raise LicenceLocked("clock")
    if now >= seen + MARK_SECONDS and not write_marks(lease_document["signature"], now):
        raise LicenceLocked("records_unwritable")
    if now < licence["not_before"]:
        raise LicenceLocked("not_yet")
    if now >= licence["expires"]:
        raise LicenceLocked("licence_expired", licence["expires"])
    if now >= lease["expires"]:
        raise LicenceLocked("lease_expired", lease["server_time"])
    return licence


def _package_dir() -> str:
    """The package this very check runs from: the list is read beside it, wherever the image put it."""
    folder = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(folder) if os.path.basename(folder) == "points" else folder


def check_files() -> None:
    """The shipped program files match the signed list made when the image was built."""
    try:
        package = _package_dir()
        with open(os.path.join(package, B.SHIPPED_LIST), encoding="utf-8") as f:
            files = open_document("loupe-files", json.load(f), B.RELEASE_KEYS)["files"]
        for path, expected in files.items():
            with open(os.path.join(package, path), "rb") as f:
                if hashlib.sha256(f.read()).hexdigest() != expected:
                    raise ValueError(path)
        if not files:
            raise ValueError("empty list")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise LicenceLocked("changed_files") from None


class Gate:
    """One check point. An answer is kept for two seconds, so a busy page does not verify a signature per call."""

    def __init__(self, point: str, feature: str | None = None):
        self.point, self.feature = point, feature
        self._lock = threading.Lock()
        self._until = self._files_until = self._machine_until = 0.0
        self._here: dict[str, str] = {}
        self._licence: dict | None = None
        self._refusal: tuple | None = None

    def licence(self) -> dict | None:
        """The licence body; None when this build does not enforce licences. LicenceLocked when locked."""
        if not B.ENFORCED:
            return None
        with self._lock:
            tick = time.monotonic()
            if tick >= self._until:
                self._licence, self._refusal = None, ("check_failed",)
                try:
                    if tick >= self._files_until:
                        check_files()
                        self._files_until = tick + FILES_SECONDS
                    if tick >= self._machine_until:
                        self._here = machine_parts()
                        self._machine_until = tick + MACHINE_SECONDS
                    self._licence = examine(int(time.time()), self._here)
                    self._refusal = None
                except LicenceLocked as locked:
                    self._refusal = (locked.code, locked.when)
                except Exception:  # noqa: BLE001 - anything unexpected stays locked
                    self._refusal = ("check_failed",)
                self._until = tick + CHECK_SECONDS
            if self._refusal:
                raise LicenceLocked(*self._refusal)
            return self._licence

    def require(self) -> None:
        licence = self.licence()
        if licence is not None and self.feature and self.feature not in licence["features"]:
            raise LicenceLocked("feature")
