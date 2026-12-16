"""python -m loupe_licence activate CODE | renew | status [--json] | agent | request FILE [CODE] | install FILE"""
import json
import logging
import random
import sys
import time
from datetime import datetime, timezone

from . import client
from .errors import LicenceLocked

RETRY_SECONDS = 600


def agent() -> None:
    """Renew every 6 hours; after a failure, try again in 10 minutes. Before activation it waits."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    while True:
        wait = RETRY_SECONDS
        try:
            lease = client.renew()
            wait = client.RENEW_SECONDS
            logging.info("licence check %s", "stopped by the server" if lease["revoked"] else "renewed")
        except LicenceLocked as locked:
            logging.warning("licence: %s", locked.message)
            wait = 30 if locked.code == "no_licence" else RETRY_SECONDS
        except client.CheckInFailed as failed:
            logging.warning("licence check not renewed: %s", failed)
        except Exception:  # noqa: BLE001 - the agent must outlive one bad cycle
            logging.exception("licence check not renewed")
        time.sleep(wait * random.uniform(0.95, 1.05))


def describe(status: dict) -> str:
    """The status in words, one fact per line."""
    if not status["enforced"]:
        return "This build of Loupe does not need a licence."

    def moment(seconds: int) -> str:
        return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [status["message"] if status["locked"] else "Loupe is licensed on this machine."]
    if "licence_id" in status:
        lines += [f"Licence:       {status['licence_id']}", f"Ends:          {moment(status['expires'])}"]
    if "last_renewal" in status:
        left = max(0, status["lease_expires"] - int(time.time())) // 3600
        lines += [f"Last renewal:  {moment(status['last_renewal'])}", f"Next renewal:  {moment(status['next_renewal'])}",
                  f"Offline time left: {left} hours"]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    command, rest = (argv[0] if argv else ""), argv[1:]
    try:
        if command == "activate" and len(rest) == 1:
            client.activate(rest[0])
        elif command == "renew" and not rest:
            client.renew()
        elif command == "request" and len(rest) in (1, 2):
            client.make_request_file(*rest)
            print(f"Request written to {rest[0]}")
            return 0
        elif command == "install" and len(rest) == 1:
            client.install_file(rest[0])
        elif command == "agent" and not rest:
            agent()
        elif command != "status" or rest not in ([], ["--json"]):
            print(__doc__, file=sys.stderr)
            return 2
    except (LicenceLocked, client.CheckInFailed) as exc:
        print(exc, file=sys.stderr)
        return 1
    answer = client.status()
    print(json.dumps(answer, indent=1) if rest == ["--json"] else describe(answer))
    return 1 if answer["locked"] else 0
