"""Check point: the triage tool's start and each stage."""
from loupe_licence._core import Gate  # harden: the whole verifier is copied here

_gate = Gate("triage", "triage")
require = _gate.require
