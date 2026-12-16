"""loupe-licence: issue, extend, stop and list licences. Run as root on the activation server."""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

os.umask(0o077)
from store import Refused, from_environment  # noqa: E402

TIMES = {"issued", "not_before", "expires", "revoked", "activated", "last_check_in", "lease_until", "code_valid_until",
         "at"}


def day(text: str) -> int:
    """The end of that day, UTC."""
    return int(datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()) + 86399


def shown(value, name=""):
    if isinstance(value, list):
        return [shown(v) for v in value]
    if isinstance(value, dict):
        return {k: shown(v, k) for k, v in value.items()}
    if name in TIMES and value:
        return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return value


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="loupe-licence")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("issue", help="make a licence and its activation code")
    p.add_argument("--holder", required=True)
    p.add_argument("--expires", required=True, type=day, metavar="YYYY-MM-DD")
    p.add_argument("--lease-hours", type=int, default=72)
    p.add_argument("--export-after-expiry", action="store_true")
    p = commands.add_parser("extend", help="set a new expiry date")
    p.add_argument("licence")
    p.add_argument("--to", dest="expires", required=True, type=day, metavar="YYYY-MM-DD")
    p = commands.add_parser("export-after-expiry", help="let cases be exported after the licence expires")
    p.add_argument("licence")
    p.add_argument("switch", choices=["on", "off"])
    p = commands.add_parser("revoke", help="stop a licence")
    p.add_argument("licence")
    p.add_argument("--reason", default="")
    for name, text in (("rebind", "a new code, for a replaced machine"), ("show", "one licence and its history")):
        commands.add_parser(name, help=text).add_argument("licence")
    commands.add_parser("list", help="every licence")
    p = commands.add_parser("answer", help="answer a request file from a machine with no internet")
    p.add_argument("request", type=Path)
    p.add_argument("reply", type=Path)
    args = parser.parse_args(argv)
    store = from_environment()
    # The service runs as its own user: a database root has just made must be that user's.
    folder = os.stat(os.path.dirname(store.database) or ".")
    os.chown(store.database, folder.st_uid, folder.st_gid)
    try:
        if args.command == "issue":
            features = ["loupe", "triage", *(["export_after_expiry"] if args.export_after_expiry else [])]
            licence_id, code = store.issue(args.holder, args.expires, features=features, lease_hours=args.lease_hours)
            print(f"Licence:         {licence_id}\nEnds:            {shown(args.expires, 'expires')}\nMachines:        1\n"
                  f"Activation code: {code}\nThe code works once, within 7 days, and is not shown again.")
            return 0
        if args.command == "rebind":
            print(f"Activation code (shown once): {store.rebind(args.licence)}")
            return 0
        if args.command == "answer":
            args.reply.write_text(json.dumps(store.answer(json.loads(args.request.read_text()), "file")))
            print(f"Answer written to {args.reply}")
            return 0
        if args.command == "extend":
            store.extend(args.licence, args.expires)
        elif args.command == "revoke":
            store.revoke(args.licence, args.reason)
        elif args.command == "export-after-expiry":
            store.set_feature(args.licence, "export_after_expiry", args.switch == "on")
        rows = store.rows(None if args.command == "list" else args.licence)
        if args.command != "list" and not rows:
            raise Refused("No such licence.")
        print(json.dumps(shown(rows), indent=1))
    except Refused as refused:
        print(refused, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
