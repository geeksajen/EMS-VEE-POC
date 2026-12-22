"""Account rescue from the command line (run from backend/), e.g. when the
admin password is lost:

    python manage_users.py list
    python manage_users.py reset-password admin
"""
from __future__ import annotations

import argparse
import secrets
import sys

from sqlalchemy import select

from app.auth.service import bootstrap_admin, reset_password
from app.database import SessionLocal, engine
from app.migrate import migrate
from app.models import User


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("reset-password").add_argument("username")
    args = ap.parse_args()

    migrate(engine)
    with SessionLocal() as db:
        first = bootstrap_admin(db)
        if first:
            print(f"Created account 'admin' with one-time password: {first}")
        if args.cmd == "list":
            for u in db.scalars(select(User).order_by(User.username)):
                print(f"{u.username:<24} {u.role:<9} {'active' if u.active else 'inactive'}")
        elif not first:
            user = db.get(User, args.username.strip().lower())
            if user is None:
                print("no such user", file=sys.stderr)
                return 1
            password = secrets.token_urlsafe(12)
            reset_password(db, user, password, actor="system:cli")
            print(f"One-time password for '{user.username}': {password}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
