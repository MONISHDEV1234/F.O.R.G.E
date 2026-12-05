"""
app/manage.py — Command-line administration for a F.O.R.G.E. install.

Without FORGE_DEV_DEMO_MODE=1 no users exist, so this is how the first admin is created:

    cd backend
    venv/bin/python -m app.manage create-user admin --role admin
    venv/bin/python -m app.manage list-users
    venv/bin/python -m app.manage set-password admin
    venv/bin/python -m app.manage delete-user old_operator

Passwords are prompted (never passed on the command line) unless --password-stdin is used.
"""

from __future__ import annotations

import argparse
import getpass
import re
import sys

from app.core.db import execute, fetchall, fetchone, init_db
from app.core.security import VALID_ROLES, hash_password

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.\-]{3,32}$")
MIN_PASSWORD_LEN = 8


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        pw = sys.stdin.readline().rstrip("\n")
    else:
        pw = getpass.getpass("Password: ")
        if getpass.getpass("Repeat password: ") != pw:
            raise SystemExit("Passwords do not match.")
    if len(pw) < MIN_PASSWORD_LEN:
        raise SystemExit(f"Password must be at least {MIN_PASSWORD_LEN} characters.")
    return pw


def cmd_create_user(args: argparse.Namespace) -> int:
    if not USERNAME_RE.match(args.username):
        raise SystemExit("Username must be 3-32 characters: letters, digits, '_', '.', '-'.")
    if fetchone("SELECT 1 FROM users WHERE username = ?", (args.username,)) is not None:
        raise SystemExit(f"User '{args.username}' already exists (use set-password to change it).")
    pw = _read_password(args.password_stdin)
    execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (args.username, hash_password(pw), args.role),
        commit=True,
    )
    print(f"Created user '{args.username}' with role '{args.role}'.")
    return 0


def cmd_set_password(args: argparse.Namespace) -> int:
    if fetchone("SELECT 1 FROM users WHERE username = ?", (args.username,)) is None:
        raise SystemExit(f"User '{args.username}' not found.")
    pw = _read_password(args.password_stdin)
    execute("UPDATE users SET password_hash = ? WHERE username = ?", (hash_password(pw), args.username), commit=True)
    print(f"Password updated for '{args.username}'.")
    return 0


def cmd_delete_user(args: argparse.Namespace) -> int:
    cur = execute("DELETE FROM users WHERE username = ?", (args.username,), commit=True)
    if not cur.rowcount:
        raise SystemExit(f"User '{args.username}' not found.")
    print(f"Deleted user '{args.username}'.")
    return 0


def cmd_list_users(_args: argparse.Namespace) -> int:
    rows = fetchall("SELECT username, role FROM users ORDER BY username")
    if not rows:
        print("No users. Create one with: python -m app.manage create-user <name> --role admin")
    for r in rows:
        print(f"{r['username']:<32} {r['role']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m app.manage", description="F.O.R.G.E. administration")
    sub = ap.add_subparsers(dest="command", required=True)

    c = sub.add_parser("create-user", help="Create a user")
    c.add_argument("username")
    c.add_argument("--role", choices=VALID_ROLES, default="operator")
    c.add_argument("--password-stdin", action="store_true", help="Read the password from stdin")
    c.set_defaults(func=cmd_create_user)

    s = sub.add_parser("set-password", help="Reset a user's password")
    s.add_argument("username")
    s.add_argument("--password-stdin", action="store_true")
    s.set_defaults(func=cmd_set_password)

    d = sub.add_parser("delete-user", help="Delete a user")
    d.add_argument("username")
    d.set_defaults(func=cmd_delete_user)

    ls = sub.add_parser("list-users", help="List users")
    ls.set_defaults(func=cmd_list_users)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    init_db()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
