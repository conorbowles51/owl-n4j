"""Address lookup mode per case, and the automatic lookups (Neil 2026-11-04).

Two modes, set per case on its settings page by its owner (or an admin), with a system-wide default:

- ``auto``: addresses found in evidence are sent to the outside address service on their own. Ingestion marks them
  ``not_run`` (it never sends); one worker per host (``run_auto_lookups_forever``) picks them up within a minute and
  looks each one up, one a second, re-reading the case's mode before every address, so switching a case to ``flag``
  stops at once and switching it to ``auto`` looks up what is waiting.
- ``flag``: they wait in the map's Needs review panel until a person clicks Look up (routers.graph).

Whatever either mode places is a machine placement (services.neo4j.graph_edit_service.apply_looked_up_location):
the service, the mode, who asked ("automatic" here), and when, shown "not confirmed" until a person confirms it or
moves the pin. An address the service answered before is not asked again automatically (one request per new
address); a person can still click Look up for a fresh answer.
"""

from __future__ import annotations

import asyncio
import fcntl
import logging
import os
import tempfile
from threading import Event
from typing import Optional
from uuid import UUID

from postgres.models.case import Case
from postgres.session import get_background_session

log = logging.getLogger(__name__)

AUTO = "auto"
FLAG = "flag"
MODES = (AUTO, FLAG)
MODE_WORDS = {
    AUTO: "Automatic: addresses found in evidence are looked up on their own",
    FLAG: "Only when a person clicks Look up",
}
PASS_SECONDS = 30
UNAVAILABLE_PAUSE_SECONDS = 300
BATCH = 50
_LOCK_PATH = os.path.join(tempfile.gettempdir(), "loupe-address-lookup.lock")


def default_mode() -> str:
    """The system-wide default (ADDRESS_LOOKUP_DEFAULT); 'flag' unless set to 'auto'. It was 'auto' (Neil, 4 Nov);
    since 13 Dec addresses wait for a person's click by default, because automatic lookups placed names and
    nicknames as far-off places (cf-map). A case whose owner chose a mode keeps it."""
    value = os.environ.get("ADDRESS_LOOKUP_DEFAULT", "").strip().lower()
    return value if value in MODES else FLAG


def case_mode(case_id: str | UUID) -> tuple[str, Optional[str]]:
    """(the mode in force for the case, the mode set on the case or None for the default)."""
    with get_background_session() as db:
        case = db.get(Case, UUID(str(case_id)))
        chosen = case.address_lookup_mode if case is not None else None
    return (chosen or default_mode()), chosen


def auto_case_ids() -> list[str]:
    """Cases not archived whose lookup is automatic, set on the case or by the default."""
    with get_background_session() as db:
        # archived cases are not worked: their addresses are not sent on their own
        rows = db.query(Case.id, Case.address_lookup_mode).filter(Case.archived.is_(False)).all()
    fallback = default_mode()
    return [str(case_id) for case_id, chosen in rows if (chosen or fallback) == AUTO]


def look_up_waiting(case_id: str, stop: Event | None = None) -> dict[str, int]:
    """Look up the case's waiting addresses while its mode stays automatic. Returns counts per outcome
    ('placed', 'no_match', 'unavailable', 'stopped')."""
    from services.geo_rescan_service import AUTOMATIC, LOOKUP_SERVICE_NAME, GeocoderUnavailable, geocode_with_cache
    from services.neo4j_service import neo4j_service

    from services import address_auto_rules as rules

    counts: dict[str, int] = {}
    _, waiting = neo4j_service.addresses_waiting(case_id, limit=BATCH)
    region = rules.case_region(neo4j_service.case_address_texts(case_id))[0] if waiting else None
    for row in waiting:
        if (stop is not None and stop.is_set()) or case_mode(case_id)[0] != AUTO:
            counts["stopped"] = counts.get("stopped", 0) + 1
            break
        # Only text that names a place is sent, bounded to the case's own state (services.address_auto_rules).
        plan = rules.plan(row["address"], region)
        if plan.action != rules.SEND:
            _not_placed(neo4j_service, case_id, row["key"], plan.action)
            counts[plan.action] = counts.get(plan.action, 0) + 1
            continue
        try:
            found = geocode_with_cache(plan.query, requested_by=AUTOMATIC)
        except GeocoderUnavailable:
            counts["unavailable"] = counts.get("unavailable", 0) + 1
            break  # the service is not answering: the address stays waiting and is tried on a later pass
        if found and not rules.in_state(found, plan.expect_state):
            _not_placed(neo4j_service, case_id, row["key"], rules.OUTSIDE_REGION)
            counts[rules.OUTSIDE_REGION] = counts.get(rules.OUTSIDE_REGION, 0) + 1
            continue
        if found:
            try:
                neo4j_service.apply_looked_up_location(
                    row["key"], case_id=case_id, query=plan.query, result=found, requested_by=AUTOMATIC,
                    requested_by_name=None, service=LOOKUP_SERVICE_NAME, mode=AUTO,
                    region_added=region if plan.region_added else None,
                )
                counts["placed"] = counts.get("placed", 0) + 1
            except LookupError:
                pass  # a person placed it meanwhile
        else:
            # Answered with no match: listed in Needs review as "Looked up: no match found" (a person can retry).
            neo4j_service.record_lookup_outcome(
                row["key"], case_id=case_id, outcome="no_match", requested_by=AUTOMATIC, requested_by_name=None,
                status="failed",
            )
            counts["no_match"] = counts.get("no_match", 0) + 1
    return counts


def _not_placed(neo4j_service, case_id: str, key: str, outcome: str) -> None:
    """Not sent, or answered outside the case's state: listed in Needs review with why, for a person to place."""
    neo4j_service.record_lookup_outcome(
        key, case_id=case_id, outcome=outcome, requested_by="automatic", requested_by_name=None, status="failed",
    )


def _take_host_lock():
    try:
        handle = open(_LOCK_PATH, "a")
    except OSError:
        return None
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def run_pass(stop: Event) -> dict[str, int]:
    """One pass over every automatic case, by the one worker on this host holding the lock."""
    totals: dict[str, int] = {}
    for case_id in auto_case_ids():
        if stop.is_set():
            break
        try:
            counts = look_up_waiting(case_id, stop)
        except Exception:
            # one case's failure never starves the cases after it; this case is tried again next pass
            log.exception("Automatic address lookups failed for case %s", case_id)
            totals["case_failed"] = totals.get("case_failed", 0) + 1
            continue
        if not counts.get("unavailable") and not stop.is_set():
            # the addresses typed on the case's dossiers, under the same mode (services.dossier_addresses)
            try:
                from services import dossier_addresses
                for outcome, n in dossier_addresses.look_up_waiting(case_id, stop).items():
                    key = "unavailable" if outcome == "unavailable" else "dossier_" + outcome
                    counts[key] = counts.get(key, 0) + n
            except Exception:
                log.exception("Automatic dossier address lookups failed for case %s", case_id)
                counts["dossier_case_failed"] = counts.get("dossier_case_failed", 0) + 1
        for outcome, n in counts.items():
            totals[outcome] = totals.get(outcome, 0) + n
        if counts.get("unavailable"):
            break
    return totals


async def run_auto_lookups_forever():
    """Started by main.py in every backend worker; only the one holding the host lock does the lookups."""
    lock = None
    while True:
        stop = Event()
        try:
            if lock is None:
                lock = await asyncio.to_thread(_take_host_lock)
            pause = PASS_SECONDS
            if lock is not None:
                work = asyncio.create_task(asyncio.to_thread(run_pass, stop))
                try:
                    totals = await asyncio.shield(work)
                except asyncio.CancelledError:
                    stop.set()
                    await work
                    raise
                if any(totals.get(k) for k in ("placed", "no_match", "unavailable")):
                    log.info("Automatic address lookups: %s", totals)
                if totals.get("unavailable"):
                    pause = UNAVAILABLE_PAUSE_SECONDS
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Automatic address lookups will retry")
        await asyncio.sleep(pause if lock is not None else PASS_SECONDS)


def recheck_automatic_pins(case_id: str, apply: bool = False) -> dict:
    """Unconfirmed automatic pins checked against the rule that now decides what is sent (services.address_auto_rules).

    A pin the rule would not have sent, or whose answer lies outside the state the text or the case names, is taken
    off the map; the pin stays on the entity as withdrawn. One whose text gets the case's state added is looked up
    again by the automatic lookup; the others wait in Needs review for a person. Dry run unless ``apply``.
    """
    from services import address_auto_rules as rules
    from services.neo4j_service import neo4j_service

    region, basis = rules.case_region(neo4j_service.case_address_texts(case_id))
    out: dict = {"case_id": case_id, "region": region, "region_basis": basis, "apply": apply, "pins": 0,
                 "kept": 0, "look_up_again": 0, "withdrawn": {}, "examples": {}}
    for pin in neo4j_service.automatic_pins(case_id):
        out["pins"] += 1
        plan = rules.plan(pin["address"], region)
        answer = {"formatted_address": pin.get("formatted_address") or ""}
        if plan.action == rules.SEND and rules.in_state(answer, plan.expect_state):
            out["kept"] += 1
            continue
        if plan.action == rules.SEND and plan.region_added:
            status, outcome, label = "not_run", None, "look_up_again"
            out["look_up_again"] += 1
        else:
            status = "failed"
            outcome = plan.action if plan.action != rules.SEND else rules.OUTSIDE_REGION
            label = outcome
            out["withdrawn"][outcome] = out["withdrawn"].get(outcome, 0) + 1
        out["examples"].setdefault(label, [])
        if len(out["examples"][label]) < 8:
            out["examples"][label].append("%s -> %s" % (pin["address"], (pin.get("formatted_address") or "")[:60]))
        if apply:
            neo4j_service.withdraw_automatic_pin(
                pin["key"], case_id=case_id, outcome=outcome, status=status,
                reason="automatic lookup rule: %s" % label)
    return out


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Check a case's unconfirmed automatic pins against the lookup rule")
    parser.add_argument("--recheck", required=True, metavar="CASE_ID")
    parser.add_argument("--apply", action="store_true", help="withdraw them (default: dry run)")
    args = parser.parse_args()
    print(json.dumps(recheck_automatic_pins(args.recheck, apply=args.apply), indent=1, ensure_ascii=False))
