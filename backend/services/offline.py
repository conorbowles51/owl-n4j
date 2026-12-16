"""An installation with no way out (LOUPE_OFFLINE=1, the client's machine): nothing is asked of an outside service.

The install also runs the app on a network that has no route out, so this switch is not what keeps case material in:
it is what makes each feature that would have asked say plainly that it did not, instead of failing after a timeout.
A service held on the machine itself is still asked (``held_here``).
"""
from __future__ import annotations

import os


def offline() -> bool:
    return (os.environ.get("LOUPE_OFFLINE") or "").strip().lower() in {"1", "true", "yes", "on"}


PLACES = ("This installation works offline and holds no address service, so addresses cannot be looked up. "
          "Move the pin by hand to place one.")
TIMESTAMPS = "This installation works offline, so no outside time-stamping service can be asked."


def refuse(message: str) -> None:
    """Raise ValueError with the plain reason when this installation is offline."""
    if offline():
        raise ValueError(message)
