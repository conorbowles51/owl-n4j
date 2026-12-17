"""Give one person a guide made for them (lx-adam-fieldtest C): an operator's command, never a route.

    python -m services.guidance_assign <email> field-test main=<case id> money=<case id>
    python -m services.guidance_assign <email> field-test --remove

Every case named must say "(synthetic)" in its title and the person must already be a member of it: the guide opens
doors that are there and never makes one.
"""
from __future__ import annotations

import re
import sys
from uuid import UUID

from sqlalchemy import text

from services import guidance

GUIDES = {"field-test": ("main", "money")}


class AssignRefused(Exception):
    pass


def assign(conn, email: str, guide: str, cases: dict[str, str]) -> dict:
    if guide not in GUIDES:
        raise AssignRefused(f"There is no guide called {guide}.")
    user_id = conn.execute(text("SELECT id FROM users WHERE lower(email) = lower(:e) AND is_active"), {"e": email}).scalar()
    if user_id is None:
        raise AssignRefused(f"No active account for {email}.")
    if cases and set(cases) != set(GUIDES[guide]):
        raise AssignRefused(f"{guide} needs a case for each of: {', '.join(GUIDES[guide])}.")
    for role, case_id in cases.items():
        case_id = str(UUID(case_id))
        title = conn.execute(text("SELECT title FROM cases WHERE id = :c AND deleted_at IS NULL"), {"c": case_id}).scalar()
        if title is None:
            raise AssignRefused(f"{role}: there is no such case.")
        if not re.search(r"\(synthetic\)", title, re.I):
            raise AssignRefused(f"{role}: the case title does not say (synthetic), so the guide is not assigned to it.")
        if conn.execute(text("SELECT 1 FROM case_memberships WHERE case_id = :c AND user_id = :u"),
                        {"c": case_id, "u": str(user_id)}).scalar() is None:
            raise AssignRefused(f"{role}: {email} is not a member of that case. Add them first.")
    return guidance.assign(conn, user_id, guide, {role: str(UUID(c)) for role, c in cases.items()})


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    email, guide, rest = argv[0], argv[1], argv[2:]
    cases = {} if rest == ["--remove"] else dict(pair.split("=", 1) for pair in rest)
    from postgres.session import _get_engine
    try:
        with _get_engine().begin() as conn:
            out = assign(conn, email, guide, cases)
    except (AssignRefused, ValueError) as exc:
        print("REFUSED:", exc, file=sys.stderr)
        return 1
    print(f"{email}: {guide} {out['assigned'].get(guide) or 'removed'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
