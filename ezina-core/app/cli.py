"""Command line.

  python -m app.cli create-admin --email you@ezina.ai --first A --last B
  python -m app.cli delete-farmer --phone +254712345678      (testing only: CORE_ALLOW_FARMER_DELETE=true)
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from app.accounts import normalize_email, user_by_email
from app.config import get_settings
from app.database import Database, utcnow
from app.models import Role, User
from app.security import hash_password, password_problem


async def create_admin(email: str, first: str, last: str, password: str) -> str:
    db = Database(get_settings().database_url)
    try:
        async with db.sessionmaker() as s, s.begin():
            if await user_by_email(s, email) is not None:
                return "exists"
            s.add(User(email=normalize_email(email), first_name=first, last_name=last, role=Role.ADMIN.value,
                       password_hash=hash_password(password), email_verified_at=utcnow()))
        return "created"
    finally:
        await db.dispose()


async def run_delete_farmer(c, phone: str, yes: bool, ask=input) -> int:
    """`delete-farmer`: show what goes, ask for the phone number to confirm, delete."""
    from app.farmer_delete import LABELS, counts, delete_farmer, find, phone_e164
    if not c.settings.core_allow_farmer_delete:
        print("Deleting farmers is turned off. For testing only, set CORE_ALLOW_FARMER_DELETE=true in .env.",
              file=sys.stderr)
        return 2
    async with c.db.sessionmaker() as s:
        t = await find(s, phone=phone)
        n = await counts(s, t) if t else None
    if t is None or n is None:
        print("No farmer or WhatsApp conversation for this number; nothing to delete.")
        return 1
    print(f"Farmer: {t.name or '(not registered yet)'}, {t.phone}. This deletes, permanently:")
    for k, v in n.items():
        if v:
            print(f"  {LABELS[k]}: {v}")
    if not yes and phone_e164(ask(f"Type the phone number ({t.phone}) to confirm: ")) != t.phone:
        print("Not confirmed; nothing deleted.")
        return 1
    result = await delete_farmer(c, phone=t.phone, by="cli")
    if result is None:
        print("Nothing left to delete.")
        return 1
    extra = f" ({result['files_not_deleted']} files could not be deleted; see the log)" if result["files_not_deleted"] else ""
    print(f"Deleted. The number can register again from its next WhatsApp message{extra}.")
    return 0


def delete_farmer_cmd(phone: str, yes: bool) -> int:
    from app.container import Container

    async def go() -> int:
        c = Container.build(get_settings())
        try:
            return await run_delete_farmer(c, phone, yes)
        finally:
            await c.aclose()
    return asyncio.run(go())


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("create-admin", help="create an admin user (asks for the password)")
    a.add_argument("--email", required=True)
    a.add_argument("--first", required=True)
    a.add_argument("--last", required=True)
    d = sub.add_parser("delete-farmer", help="testing only: delete a farmer and all their data by phone number")
    d.add_argument("--phone", required=True, help="the WhatsApp number, e.g. +254712345678")
    d.add_argument("--yes", action="store_true", help="don't ask to confirm")
    args = p.parse_args(argv)
    if args.cmd == "delete-farmer":
        return delete_farmer_cmd(args.phone, args.yes)
    password = getpass.getpass("Password: ")
    problem = password_problem(password, email=args.email, names=(args.first, args.last))
    if problem:
        print(problem, file=sys.stderr)
        return 1
    if getpass.getpass("Confirm password: ") != password:
        print("The passwords don't match.", file=sys.stderr)
        return 1
    result = asyncio.run(create_admin(args.email, args.first, args.last, password))
    print("Admin created." if result == "created" else "A user with this email already exists; nothing changed.")
    return 0 if result == "created" else 1


if __name__ == "__main__":
    raise SystemExit(main())
