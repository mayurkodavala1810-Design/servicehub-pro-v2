"""Operator commands. Usage (from backend/):

python -m app.cli create-platform-admin you@example.com "Your Name"
"""

import argparse
import getpass
import sys

from app.db.session import get_session_factory
from app.modules.auth.service import add_user


def create_platform_admin(email: str, full_name: str, password: str) -> None:
    with get_session_factory()() as db:
        add_user(db, email=email, password=password, full_name=full_name, platform_admin=True)
        db.commit()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    admin = sub.add_parser("create-platform-admin", help="Create the first platform administrator")
    admin.add_argument("email")
    admin.add_argument("full_name")
    args = parser.parse_args(argv)

    password = getpass.getpass("Password (min 10 chars): ")
    if len(password) < 10 or password != getpass.getpass("Repeat password: "):
        print("Passwords must match and be at least 10 characters.", file=sys.stderr)
        return 1
    create_platform_admin(args.email, args.full_name, password)
    print(f"Platform admin {args.email} created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
