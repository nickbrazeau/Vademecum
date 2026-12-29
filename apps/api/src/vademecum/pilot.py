"""Local site enrollment for the hosted pilot. Never opens a resident database."""

from __future__ import annotations

import argparse
import asyncio
import re
import sqlite3
import sys
from contextlib import closing
from datetime import date

from .config import ConfigError, Settings, get_settings
from .db import COMMON_DATABASE_FILENAME, connect, prepare_common_database
from .storage import membership
from .tenancy import SharedStoreResolver, Workspaces


def remove_person(
    common: sqlite3.Connection, settings: Settings, resolver: SharedStoreResolver, *, account: str, site_id: str
) -> None:
    """Everything of one person, for good. The enrollment stays as an ended one, because ended ones count.

    The sign-in goes last. The handle is found by it, so a removal that was cut off is completed by asking again.
    """
    if common.execute("SELECT 1 FROM site_residents WHERE resident_id = ?", (account,)).fetchone():
        membership.set_status(common, account=account, site_id=site_id, status="graduated")
    resolver.revoke_all_for(account)
    asyncio.run(Workspaces(settings, open_services=lambda workspace: None).delete(account, person=True))
    resolver.forget(account)


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--site", required=True, help="Internal site code")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("create-site").add_argument("--name", required=True)
    grant = sub.add_parser("enroll", help="Enroll a verified invitation account or renew its end date")
    grant.add_argument("--handle", required=True)
    grant.add_argument("--role", choices=("director", "resident"), required=True)
    grant.add_argument("--through", type=date.fromisoformat, help="Last day of access, required for residents")
    member = sub.add_parser("member-status")
    member.add_argument("--handle", required=True)
    member.add_argument("status", choices=("active", "suspended", "graduated"))
    remove = sub.add_parser("remove", help="Delete one person's records and sign-in for good")
    remove.add_argument("--handle", required=True)
    sub.add_parser("site-status").add_argument("status", choices=("active", "suspended"))
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", args.site):
        parser.error("Use a short site code with letters, digits, dashes or underscores.")
    settings = get_settings()
    if not settings.pilot_enabled:
        parser.error("Set VADEMECUM_PILOT_ENABLED=true for an isolated pilot directory.")
    try:
        root = settings.prepare()
        path = root / COMMON_DATABASE_FILENAME
        prepare_common_database(path)
        with closing(connect(path, existing=True)) as common:
            if args.command == "create-site":
                if not 1 <= len(args.name.strip()) <= 200:
                    raise ValueError("Provide a display name of up to 200 characters.")
                membership.create_site(common, args.site, args.name.strip())
            elif args.command == "site-status":
                membership.set_status(common, site_id=args.site, status=args.status)
            else:
                resolver = SharedStoreResolver(root / "mcp" / "access.sqlite3")
                account = resolver.account_for_enrollment(args.handle, disabled=args.command == "remove")
                if account is None:
                    raise ValueError("Register with an invitation first and verify the active handle.")
                if args.command == "remove":
                    remove_person(common, settings, resolver, account=account, site_id=args.site)
                elif args.command == "enroll":
                    membership.enroll(common, account=account, site_id=args.site, role=args.role, through=args.through)
                else:
                    membership.set_status(common, account=account, site_id=args.site, status=args.status)
                    if args.status != "active":
                        resolver.revoke_all_for(account)
    except (ValueError, ConfigError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (sqlite3.Error, OSError, OverflowError):
        print("Could not apply that change. Check the date, site and invitation store.", file=sys.stderr)
        return 2
    print("Pilot access updated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
