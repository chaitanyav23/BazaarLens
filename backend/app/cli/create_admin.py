# Copyright (c) 2026 Bazaar Lens. All Rights Reserved.
"""Controlled local CLI utility for creating Bazaar Lens user accounts."""

from __future__ import annotations

import argparse
import getpass
import sqlite3
import sys
from pathlib import Path

from app.core.config import load_settings
from app.db.auth_repository import MIN_PASSWORD_LENGTH, VALID_USER_ROLES, create_user
from app.db.connection import open_connection


def _read_password(*, from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    first = getpass.getpass("Enter password (min 12 chars): ")
    confirm = getpass.getpass("Confirm password: ")
    if first != confirm:
        raise ValueError("Passwords do not match.")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a Bazaar Lens user account locally (stores scrypt hash only)."
    )
    parser.add_argument("--username", required=True, help="Unique login username (>= 3 chars).")
    parser.add_argument("--display-name", required=True, help="Human-readable display name.")
    parser.add_argument(
        "--role",
        default="ADMIN",
        choices=sorted(VALID_USER_ROLES),
        help="Account role (default: ADMIN).",
    )
    parser.add_argument(
        "--db-path",
        default=None,
        help="Optional explicit SQLite database path (defaults to configured BL_SQLITE_DB_PATH).",
    )
    parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read password from stdin instead of interactive prompt (never pass password in argv).",
    )
    args = parser.parse_args(argv)

    try:
        password = _read_password(from_stdin=args.password_stdin)
        if len(password) < MIN_PASSWORD_LENGTH:
            raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")

        settings = load_settings()
        target_db = Path(args.db_path).resolve() if args.db_path else settings.sqlite_db_path
        conn = open_connection(target_db)
        try:
            user = create_user(
                conn,
                username=args.username,
                display_name=args.display_name,
                role=args.role,
                password=password,
            )
        finally:
            conn.close()
    except sqlite3.IntegrityError:
        print("Error: A user with that username already exists.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(
        f"Created user_id={user['user_id']} username={user['username']} "
        f"role={user['role']} display_name={user['display_name']!r}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
