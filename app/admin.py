from __future__ import annotations

import getpass
import sys

import bcrypt

from app.auth import AuthState
from app.logging_config import setup_logging


def reset_password() -> None:
    setup_logging()
    password = getpass.getpass("New password: ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        print("Passwords do not match.", file=sys.stderr)
        sys.exit(1)
    if len(password) < 12:
        print("Password must be at least 12 characters.", file=sys.stderr)
        sys.exit(1)

    password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    AuthState(password_hash=password_hash, must_change_password=False).save()
    print("Password set. All lockout state has been cleared.")


if __name__ == "__main__":
    reset_password()
