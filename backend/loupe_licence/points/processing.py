"""Check point: evidence sent for processing."""
from loupe_licence._core import Gate  # harden: the whole verifier is copied here

_gate = Gate("processing", "loupe")
require = _gate.require
