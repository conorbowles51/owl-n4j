"""Check point: case search and search by meaning."""
from loupe_licence._core import Gate  # harden: the whole verifier is copied here

_gate = Gate("search", "loupe")
require = _gate.require
