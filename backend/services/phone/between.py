"""Between two people, across phones (pd-search, design Between.dc.html): the picker's choices.

``choices`` answers what the page needs before (and beside) the conversation itself, which is ``person_across`` with
``with_keys``:

- ``owners``: each phone in scope with its owner as a person to choose (the people a case is usually about);
- ``people``: the people with the most messages and calls in the case, to choose from beyond the owners;
- ``often`` (when a first person is chosen): who that person is most in touch with across the phones in scope, each
  with the number of messages and calls ``person_across(first, with_keys=them)`` lists, so a chip's number is the
  number the conversation opens with (COMMON rule 3: one count per fact).

A person is a set of identity keys widened to every key linked to the same reviewed person (``person_across``'s
rule). Counts here are counted, never estimated: the ranking reads every message and call of the first person once
and counts each counterpart's contacts with ``person_across.contacts``.

Decisions (reverse by editing the constant): ``OFTEN_MAX`` = 6 chips, ``PEOPLE_MAX`` = 40 people in the picker
beyond the owners (the rest are found by typing, the identity picker's search).
"""
from __future__ import annotations

from collections import Counter

from sqlalchemy import text

from services.phone import person_across as PA
from services.phone import streams

OFTEN_MAX = 6
PEOPLE_MAX = 40


def _groups(conn, case_id, keys) -> dict:
    """``{group id: sorted keys}`` for ``keys``: keys linked to one reviewed person form one group."""
    widened = streams._person_keys(conn, str(case_id), sorted(set(keys)))
    out = {}
    for k in sorted(set(keys)):
        ks = tuple(sorted(widened.get(k, [k])))
        out[ks] = list(ks)
    return out


def _name(conn, case_id, keys) -> str:
    return PA._person_label(conn, case_id, keys, PA._names(conn, case_id, keys))["name"]


def in_touch(conn, case_id, keys, phones=None, top=OFTEN_MAX) -> list[dict]:
    """Who the person ``keys`` is most in touch with on ``phones``: ``[{keys, name, messages, calls, n}]``, most
    first. ``messages`` and ``calls`` are the contacts ``person_across(keys, with_keys=their keys)`` lists (copies on
    several phones once), counted by the same function on the same rows."""
    case_id = str(case_id)
    scope = PA.active_phones(conn, case_id, phones)
    mine = set(PA.person_keys(conn, case_id, keys))
    rows, _, _ = PA._events(conn, case_id, sorted(mine), scope)
    parties = PA._parties(conn, [r.event_uid for r in rows])
    others = {k for ps in parties.values() for k in ps} - mine
    if not others:
        return []
    groups = _groups(conn, case_id, others)
    # a group's copies bound its contacts from above (each contact has at least one copy), so groups are recounted
    # exactly in order of copies until no group left can reach the last of the first ``top``: the result is exact
    key_group = {k: g for g, ks in groups.items() for k in ks}
    copies = Counter()
    for r in rows:
        for g in {key_group[k] for k in parties.get(str(r.event_uid), set()) if k in key_group}:
            copies[g] += 1
    out = []
    for g, c in copies.most_common():
        if len(out) >= top and c < sorted(x["n"] for x in out)[-top]:
            break
        ks = set(groups[g])
        sub = [r for r in rows if parties.get(str(r.event_uid), set()) & ks]
        contacts = PA.contacts(sub, scope)
        msgs = sum(1 for c in contacts if sub[c[0]].kind == "message")
        out.append({"keys": sorted(ks), "name": _name(conn, case_id, sorted(ks)), "messages": msgs,
                    "calls": len(contacts) - msgs, "n": len(contacts)})
    out.sort(key=lambda x: (-x["n"], x["name"]))
    return out[:top]


def owners(conn, case_id, scope) -> list[dict]:
    """Each phone in scope with its owner as a person: ``[{extraction_id, phone, keys, name}]``; a phone whose owner
    is not known has ``keys`` empty and ``name`` None."""
    from services.phone import labels as L
    ctx = L.LabelContext(conn, str(case_id), "phone")
    out = []
    for e in scope:
        ks = list((ctx.owners.get(e) or {}).get("keys") or [])
        keys = PA.person_keys(conn, case_id, ks) if ks else []
        out.append({"extraction_id": e, "phone": ctx.phone_label(e), "keys": keys,
                    "name": PA._owner_name(ctx, e) if ks else None})
    return out


def people(conn, case_id, limit=PEOPLE_MAX) -> list[dict]:
    """The people with the most messages and calls in the case (the identity list's order, groups left out), one
    entry per person: ``[{keys, name, events}]``."""
    from services.phone import people as P
    reg = P.registry(conn, str(case_id), limit=limit * 2)
    seen = set()
    out = []
    for it in reg["items"]:
        if not it["can_be_a_person"] or not it["event_count"]:
            continue
        keys = PA.person_keys(conn, case_id, [it["identity_key"]])
        if tuple(keys) in seen:
            continue
        seen.add(tuple(keys))
        name = (it.get("person") or {}).get("display_name") or next((n["name"] for n in it["names"]), None) \
            or it["value_display"] or it["identity_key"]
        out.append({"keys": keys, "name": name, "events": it["event_count"]})
        if len(out) >= limit:
            break
    return out


def choices(conn, case_id, a_keys=None, phones=None) -> dict:
    """The picker's choices: ``{owners, people, first, often}``; ``first`` is the first person's name and keys when
    ``a_keys`` is given, and ``often`` who they are most in touch with."""
    case_id = str(case_id)
    scope = PA.active_phones(conn, case_id, phones)
    out = {"case_id": case_id, "phones": scope, "owners": owners(conn, case_id, scope),
           "people": people(conn, case_id), "first": None, "often": []}
    if a_keys:
        keys = PA.person_keys(conn, case_id, a_keys)
        out["first"] = {"keys": keys, "name": _name(conn, case_id, keys)}
        out["often"] = in_touch(conn, case_id, keys, scope)
    return out
