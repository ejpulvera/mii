"""Administrator commands, run on the server or locally:

    python -m mii.cli create-user --email a@clinic.example --name "A. Admin" --role administrator
    python -m mii.cli unlock-user --email a@clinic.example
    python -m mii.cli init-db        (local development only; production uses `alembic upgrade head`)
    python -m mii.cli seed-demo --cases 500 --by t@clinic.example   (load tests; refused in production)
    python -m mii.cli verify-db      (after restoring a backup: schema, links, append-only audit log, counts)

The password is typed at a hidden prompt, or read from MII_NEW_PASSWORD for scripted set-ups.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys

from mii.db.session import create_all, engine, session_scope
from mii.domain.access import Role
from mii.services import demo, ops
from mii.services.auth import AccountError, create_user, find_user, unlock_user
from mii.settings import Settings


def _password() -> str:
    if pw := os.environ.get("MII_NEW_PASSWORD"):
        return pw
    first = getpass.getpass("Password (at least 12 characters): ")
    if first != getpass.getpass("Repeat the password: "):
        raise AccountError("The two passwords are different.")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m mii.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("create-user", help="create an account")
    c.add_argument("--email", required=True)
    c.add_argument("--name", required=True)
    c.add_argument("--role", required=True, choices=[r.value for r in Role])
    u = sub.add_parser("unlock-user", help="unlock an account after 5 failed sign-ins")
    u.add_argument("--email", required=True)
    sub.add_parser("init-db", help="create the tables locally without Alembic")
    d = sub.add_parser("seed-demo", help="add synthetic analysed cases for load tests (not in production)")
    d.add_argument("--cases", type=int, default=500)
    d.add_argument("--by", required=True, help="e-mail of the technologist recorded as creator")
    sub.add_parser("verify-db", help="check a restored database (restore drill)")
    args = parser.parse_args(argv)

    try:
        if args.command == "init-db":
            create_all()
            print("Tables created.")
        elif args.command == "create-user":
            with session_scope() as s:
                user = create_user(s, email=args.email, full_name=args.name, role=args.role, password=_password())
                print(f"Created {user.email} ({user.role}).")
        elif args.command == "unlock-user":
            with session_scope() as s:
                user = unlock_user(s, args.email)
                print(f"Unlocked {user.email}.")
        elif args.command == "verify-db":
            checks = ops.verify(engine())
            for c in checks:
                print(f"{'ok  ' if c.ok else 'FAIL'}  {c.name}: {c.detail}")
            return 0 if all(c.ok for c in checks) else 1
        elif args.command == "seed-demo":
            with session_scope() as s:
                user = find_user(s, args.by)
                if user is None:
                    raise AccountError(f"No account {args.by}.")
                added = demo.seed(s, args.cases, created_by=user.user_id, environment=Settings().environment)
                print(f"Added {added} synthetic cases (PT-{demo.DEMO_YEAR}-NNNN).")
    except (AccountError, demo.DemoError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
