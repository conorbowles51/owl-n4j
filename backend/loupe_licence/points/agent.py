"""Check point: agent runs and their tool calls."""
from loupe_licence._core import Gate  # harden: the whole verifier is copied here

_gate = Gate("agent", "loupe")
require = _gate.require
