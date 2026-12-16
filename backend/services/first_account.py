"""The one account of a new installation, with a generated password printed once (deploy/local/loupe start).

  python -m services.first_account EMAIL

Does nothing when the installation already has an account. The password is not stored or logged anywhere else.
"""
from __future__ import annotations

import contextlib
import io
import secrets
import sys

# No letters or digits that are mistaken for another when read from paper.
ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generated_password(groups: int = 5, length: int = 5) -> str:
    """Five groups of five, about 145 bits."""
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(length)) for _ in range(groups))


def make(db, email: str) -> str | None:
    """The new account's password, or None when there is an account already."""
    from postgres.models.user import User
    from routers.setup import InitialUserRequest, create_initial_user

    if db.query(User.id).first() is not None:
        return None
    password = generated_password()
    create_initial_user(InitialUserRequest(email=email, name="Administrator", password=password), db)
    return password


def main(argv: list[str]) -> int:
    email = argv[0] if argv else "admin@loupe.machine"
    with contextlib.redirect_stdout(io.StringIO()):  # modules say what they found as they load: not for this reader
        from postgres.session import get_db

        sessions = get_db()
        try:
            password = make(next(sessions), email)
        finally:
            sessions.close()
    if password is None:
        print("This installation already has an account; nothing was changed.")
    else:
        print(f"\nThe account of this installation. Write the password down now: it is not shown again.\n"
              f"  Email:    {email}\n  Password: {password}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
