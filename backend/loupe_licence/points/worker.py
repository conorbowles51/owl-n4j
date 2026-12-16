"""Check point: evidence worker jobs and their model calls."""
from loupe_licence._core import Gate  # harden: the whole verifier is copied here

_gate = Gate("worker", "loupe")
require = _gate.require
