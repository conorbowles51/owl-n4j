"""Check point: a service starting."""
from loupe_licence._core import Gate  # harden: the whole verifier is copied here

_gate = Gate("startup", "loupe")
require = _gate.require
