"""python -m loupe_licence activate CODE | renew | status | agent | request FILE [CODE] | install FILE"""
import json
import logging
import random
import sys
import time

from . import client
from .errors import LicenceLocked

RENEW_SECONDS = 6 * 3600
RETRY_SECONDS = 600


def agent() -> None:
    """Renew every 6 hours; after a failure, try again in 10 minutes. Before activation it waits."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    while True:
        wait = RETRY_SECONDS
        try:
            lease = client.renew()
            wait = RENEW_SECONDS
            logging.info("licence check %s", "stopped by the server" if lease["revoked"] else "renewed")
        except LicenceLocked as locked:
            logging.warning("licence: %s", locked.message)
            wait = 30 if locked.code == "no_licence" else RETRY_SECONDS
        except client.CheckInFailed as failed:
            logging.warning("licence check not renewed: %s", failed)
        except Exception:  # noqa: BLE001 - the agent must outlive one bad cycle
            logging.exception("licence check not renewed")
        time.sleep(wait * random.uniform(0.95, 1.05))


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
        elif command != "status" or rest:
            print(__doc__, file=sys.stderr)
            return 2
    except (LicenceLocked, client.CheckInFailed) as exc:
        print(exc, file=sys.stderr)
        return 1
    answer = client.status()
    print(json.dumps(answer, indent=1))
    return 1 if answer["locked"] else 0
