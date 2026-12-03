"""A person's own view zone ("just for me"): the zone one person reads a case's phone times in, beside the case's zone.

The case time zone is the case's choice (``streams.case_zone``, set by someone who can edit the case). Anyone who can
view the case, viewers included, may pick a different zone for their own view. It is stored per person per case in
``phone_person_settings.view_zone`` and never changes what anyone else sees.

How it reaches the screens: the routers that serve phone screens carry ``viewer_scope`` as a dependency. For one
request it records who is asking, and ``streams.case_zone`` then answers with that person's own zone when they chose
one (basis ``own_view``, with the case's zone beside it). Nothing outside such a request sees it: exports, background
jobs, the agent and every other router keep the case's zone, because exports for counsel print times in the case zone.
An export route inside a scoped router is left out by its path (``_EXPORT_PARTS``).
"""
from __future__ import annotations

import contextvars
from typing import Optional

from fastapi import Depends, Request
from sqlalchemy import text

_VIEWER: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("phone_viewer_zone", default=None)

# Paths whose output leaves the screen (files, previews of files): always in the case's zone.
_EXPORT_PARTS = ("/export", "/download", "/originals", "/report")


def own_zone(conn, case_id, user_id) -> Optional[str]:
    """The zone this person chose for their own view of this case, or None."""
    if not user_id:
        return None
    return conn.execute(text("SELECT view_zone FROM phone_person_settings WHERE case_id = CAST(:c AS uuid) AND "
                             "user_id = CAST(:u AS uuid)"), {"c": str(case_id), "u": str(user_id)}).scalar()


def active_own_zone(conn, case_id) -> Optional[str]:
    """The asking person's own zone for this case inside a scoped screen request; None anywhere else."""
    scope = _VIEWER.get()
    if scope is None:
        return None
    key = str(case_id)
    memo = scope["zones"]
    if key not in memo:
        memo[key] = own_zone(conn, case_id, scope["user_id"])
    return memo[key]


def remember(case_id, zone: Optional[str]) -> None:
    """After a save in the same request, later reads see the new choice."""
    scope = _VIEWER.get()
    if scope is not None:
        scope["zones"][str(case_id)] = zone


def _viewer_scope():
    from routers.users import get_current_db_user  # the dependency the scope reads the person from

    async def viewer_scope(request: Request, user=Depends(get_current_db_user)):
        """Router dependency: for this request, phone times follow the asking person's own zone (see the module
        note)."""
        path = request.url.path
        if any(part in path for part in _EXPORT_PARTS):
            yield
            return
        token = _VIEWER.set({"user_id": str(user.id), "zones": {}})
        try:
            yield
        finally:
            _VIEWER.reset(token)
    return viewer_scope


def __getattr__(name):
    """``viewer_scope`` is made on first use, so a process without the routers (the phone sweep, reading phone times
    in the case's zone) can import this module: importing ``routers.users`` here at load imported every router, and
    the phone routers import this module back (a circular import that failed when this module came first)."""
    if name == "viewer_scope":
        made = globals()["viewer_scope"] = _viewer_scope()
        return made
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


class scoped:
    """``with scoped(user_id):`` the same scope outside a request (tests, a script reading as a person)."""

    def __init__(self, user_id):
        self.user_id = user_id

    def __enter__(self):
        self.token = _VIEWER.set({"user_id": str(self.user_id), "zones": {}})
        return self

    def __exit__(self, *exc):
        _VIEWER.reset(self.token)
