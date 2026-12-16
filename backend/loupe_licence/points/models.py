"""Check point: text, vision and embedding model calls."""
from loupe_licence._core import Gate  # harden: the whole verifier is copied here

_gate = Gate("models", None)
require = _gate.require
