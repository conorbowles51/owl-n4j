"""Check point: every request."""
from loupe_licence._core import Gate  # harden: the whole verifier is copied here

_gate = Gate("api", "loupe")
require = _gate.require
