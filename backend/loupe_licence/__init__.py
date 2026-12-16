"""Loupe licences on the machine that runs Loupe. Design: licence/DESIGN.md.

In the repo this is a no-op (``_build.ENFORCED`` is False). ``licence/build/harden.py`` turns it on in a shipped image.
"""
from .errors import LicenceLocked

__all__ = ["LicenceLocked"]
