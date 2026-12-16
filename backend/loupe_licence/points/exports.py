"""Check point: exports. With ``export_after_expiry`` in the licence, an expired licence still lets a case be exported."""
from loupe_licence._core import B, Gate, LicenceLocked, licence_dir, load, open_document  # noqa: F401  # harden: the whole verifier is copied here

_gate = Gate("exports", "loupe")


def _open_after_expiry() -> bool:
    try:
        body = open_document("loupe-licence", load("licence.json"), B.LICENCE_KEYS)
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    return "export_after_expiry" in body["features"]


def require() -> None:
    try:
        _gate.require()
    except LicenceLocked as locked:
        if locked.code != "licence_expired" or not _open_after_expiry():
            raise
