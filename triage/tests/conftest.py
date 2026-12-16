import os
import sys
import types
from pathlib import Path

if os.environ.get("TRIAGE_CODE") == "installed":                    # the compiled code of a shipped image
    import loupe_triage.pipeline
    assert loupe_triage.pipeline.__file__.endswith(".so"), loupe_triage.pipeline.__file__
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
try:
    import loupe_licence  # noqa: F401
except ImportError:                                   # the tests of the cuts do not need the licence package
    points = types.ModuleType("loupe_licence.points")
    points.triage = types.SimpleNamespace(require=lambda: None)
    sys.modules["loupe_licence"] = types.ModuleType("loupe_licence")
    sys.modules["loupe_licence.points"] = points

FIXTURE = Path(os.environ.get("TRIAGE_FIXTURE", "/fixture"))
