"""Set up the phones (pd-trust D): the decisions for investigators, counted, and the system owner's real problems.

``page(conn, case_id)`` gives, in the order the screen shows them:

- ``owners``: every phone whose owner no person has confirmed, with Loupe's suggestion marked as one, the clues and
  their sources (``facts.owner``), and the number a one-click confirm sets; a phone still being read is listed
  without an action and is not counted; ``confirmed`` lists the phones a person has settled;
- ``zone``: the case time zone, chosen or proposed with its reason (``streams.the_case_zone``);
- ``same``: people saved under different names or numbers on the phones whom Loupe suggests are one person
  (``identity_decisions.suggestions``, strong and moderate only), with the names each phone saves and why;
  ``same_faint`` counts the weaker ones, left to the full review;
- ``problems``: for the system owner, only real ones: a report read part way, a report that could not be read, and
  a reading whose counts differ from the report;
- ``count``: decisions for investigators (owners to confirm, a zone nobody chose, same-person suggestions) and
  ``count_words``, the page's opening line.

A reading Loupe made that waits for a person's check is not a decision for investigators and is not counted here: the
records it touched carry "Read by Loupe" until someone checks it.
"""
from __future__ import annotations

from sqlalchemy import text

from services.phone import streams

READING = ("received", "detecting", "counting", "capturing", "reconciling")
FAILED = ("not_readable", "failed", "cancelled")
SAME_LEVELS = ("strong", "moderate")
MAX_CLUES = 4
# the strongest clues first: what other phones save the number as, the device's own number, what it sent
CLUE_ORDER = {"Other phones in this case": 0, "Device information": 1, "Messages it sent": 2, "Accounts": 3,
              "The production": 4}


def _n(v) -> str:
    return format(int(v or 0), ",")


def _plural(n, one, many) -> str:
    return "%s %s" % (_n(n), one if n == 1 else many)


def _quoted(names) -> str:
    q = ["“%s”" % n for n in names]
    return q[0] if len(q) == 1 else "%s and %s" % (", ".join(q[:-1]), q[-1])


def _clues(raw, tags) -> list:
    """The strongest clues first, at most two from one source so the row shows different kinds of evidence; another
    phone is named by its tag ("PH8"), as everywhere on the phone screens."""
    out, per = [], {}
    for c in sorted(raw, key=lambda c: CLUE_ORDER.get(c["source"], len(CLUE_ORDER))):
        what = c["what"]
        if c.get("kind") == "saved_elsewhere" and c.get("phone"):
            what = "Its number is saved on %s as" % (tags.get(c["phone"]) or {}).get("tag", "another phone")
        per[c["source"]] = per.get(c["source"], 0) + 1
        if per[c["source"]] <= 2:
            out.append({"what": what, "value": c["value"], "source": c["source"]})
    return out


def _owner_entry(conn, case_id, p, tags) -> dict:
    from services.phone import facts_memo
    ext = p["extraction_id"]
    base = {"extraction_id": ext, "tag": p["tag"], "short_name": p["short_name"], "device": p.get("device"),
            "label": p["label"]}
    if p["capture_state"] in READING:
        return dict(base, state="reading", who="Still being read", suggested=False, clues=[{
            "what": "Loupe looks for clues to the owner when reading ends", "value": None, "source": "Reading"}],
            identity_key=None, counts=False)
    if p["capture_state"] in FAILED:
        return dict(base, state="unread", who="Not read", suggested=False, clues=[], identity_key=None, counts=False)
    o = facts_memo.build(conn, case_id, ext, "owner", facts_memo.stamp(conn, case_id, ext))
    clues = _clues(o["clues"], tags)
    if o["confirmed"]:
        c = o["confirmed"]
        return dict(base, state="confirmed", who=c["name"] or c["number"], by=c["by"], on=c["on"], suggested=False,
                    clues=clues[:MAX_CLUES], identity_key=None, counts=False)
    sn = o.get("suggested_number") or {}
    who = (o.get("suggested") or {}).get("name") or sn.get("text")
    return dict(base, state="suggested" if who else "unknown", who=who or "Not known", suggested=bool(who),
                suggested_words=o.get("suggested_words"), clues=clues[:MAX_CLUES],
                clues_more=max(0, o["clues_total"] - len(clues[:MAX_CLUES])), identity_key=sn.get("identity_key"),
                set_link=o["set_link"], counts=True)


def _names(conn, case_id, keys, tags) -> dict:
    """``{identity_key: [(tag, name)]}``: the names the case's active phones save each identity under."""
    out: dict = {}
    for k, ext, name in conn.execute(text(
            "SELECT i.identity_key, n.extraction_id, n.name FROM phone_identity_names n JOIN phone_identities i ON "
            "i.id = n.identity_id JOIN phone_interpretation_state st ON st.extraction_id = n.extraction_id AND "
            "st.generation = n.generation JOIN phone_extractions e ON e.id = n.extraction_id AND e.standing = 'active' "
            "WHERE i.case_id = :c AND i.identity_key = ANY(:k) AND n.is_phone_name ORDER BY n.occurrences DESC, n.name"),
            {"c": str(case_id), "k": list(keys)}):
        tag = (tags.get(str(ext)) or {}).get("tag", "a phone")
        if (tag, name) not in out.setdefault(k, []):
            out[k].append((tag, name))
    return out


def _tags(ts) -> str:
    ts = list(dict.fromkeys(ts))
    return ts[0] if len(ts) == 1 else "%s and %s" % (", ".join(ts[:-1]), ts[-1])


def _same_entry(s, names, dossiers) -> dict:
    """One "Are these the same person?" row: who (the names the phones save, after the dossier's person when there
    is one) and why, each sentence starting with fixed words so an identifier is never recapitalised."""
    idents = s["identities"]
    saved: dict = {}
    for i in idents:
        for t, n in names.get(i["identity_key"], []):
            saved.setdefault(n, []).append(t)
    person = dossiers.get(s.get("dossier_id"))
    distinct = [n for n in saved if n != person]
    values = [i["value_display"] for i in idents]
    joined = " and ".join(values)
    if person:
        who = "%s and %s" % (person, _quoted(distinct[:4])) if distinct else "%s and %s" % (person, joined)
    elif saved:
        who = _quoted(list(saved)[:4])
    else:
        who = joined
    reasons = {r["reason"] for r in s["reasons"]}
    bits = []
    if "same_card" in reasons:
        bits.append("One contact card holds %s." % joined)
    if "dossier_contact" in reasons and person:
        bits.append("The dossier for %s lists %s." % (person, joined))
    if "owner_accounts" in reasons:
        bits.append("The accounts of one phone hold %s." % joined)
    if "same_handle" in reasons:
        bits.append("Both are the handle %s in the same app." % values[0])
    if "number_change" in reasons:
        bits.append("One number stops being used as the other starts.")
    if "financial_identifier" in reasons:
        bits.append("An account identifier on a statement links them.")
    if not bits and len(values) == 1 and len(saved) > 1:
        bits.append("Each name is saved with the same number, %s." % values[0])
    if "name_only" in reasons and not bits:
        bits.append("Only the name is the same; nothing else links them.")
    names_words = "; ".join("\u201c%s\u201d on %s" % (n, _tags(ts)) for n, ts in list(saved.items())[:4])
    if names_words:
        bits.append("Saved as %s%s." % (names_words, "; and %s more" % _n(len(saved) - 4) if len(saved) > 4 else ""))
    return {"id": s["id"], "who": who, "why": " ".join(bits), "level": s.get("level"),
            "identity_keys": [i["identity_key"] for i in idents], "dossier_id": s.get("dossier_id"),
            "new_person_name": next(iter(saved), None), "reasons": sorted(reasons),
            "expected_revision": s["expected_revision"]}


def _problems(conn, case_id, phones) -> list:
    from services.phone import facts_memo
    out = []
    for p in phones:
        ext, tag = p["extraction_id"], p["tag"]
        link = "/cases/%s/phones/%s/complete" % (case_id, ext)
        if p["capture_state"] in FAILED:
            out.append({"kind": "unread", "extraction_id": ext, "tag": tag,
                        "title": "%s's report could not be read" % tag,
                        "words": "Nothing from this report is in Loupe. Add the report again from Evidence; if it "
                                 "fails again, the file itself needs checking.", "link": None})
            continue
        if p["capture_state"] in READING:
            continue
        d = facts_memo.build(conn, case_id, ext, "completeness", facts_memo.stamp(conn, case_id, ext))
        if not d["whole"]:
            st = d.get("stop") or {}
            out.append({"kind": "partly_read", "extraction_id": ext, "tag": tag,
                        "title": "%s's report stopped part way" % tag,
                        "words": "%s Investigators see what is missing on %s's own check." % (
                            st.get("words") or "Reading stopped part way through the report.", tag),
                        "link": link})
        elif d["differences"]:
            out.append({"kind": "differs", "extraction_id": ext, "tag": tag,
                        "title": "%s differs from its report" % tag,
                        "words": d["answer"]["headline"], "link": link})
    return out


def page(conn, case_id) -> dict:
    from services.phone import identity_decisions, records
    from services.phone.readings import phone_tags
    states = {str(r.id): r.capture_state for r in conn.execute(text(
        "SELECT id, capture_state::text AS capture_state FROM phone_extractions WHERE case_id = :c AND standing = "
        "'active'"), {"c": str(case_id)})}
    phones = []
    for p in records.phones(conn, case_id, counts=False):
        if p["extraction_id"] in states:
            phones.append(dict(p, capture_state=states[p["extraction_id"]]))
    tags = phone_tags(conn, case_id)
    owners = [_owner_entry(conn, case_id, p, tags) for p in phones]
    zone = streams.the_case_zone(conn, case_id)
    identity_decisions.compute_suggestions(conn, case_id)
    sugg = identity_decisions.suggestions(conn, case_id)
    strong = [s for s in sugg if s.get("level") in SAME_LEVELS]
    names = _names(conn, case_id, {i["identity_key"] for s in strong for i in s["identities"]}, tags)
    dids = [s["dossier_id"] for s in strong if s.get("dossier_id")]
    dossiers = {str(r[0]): r[1] for r in conn.execute(text(
        "SELECT id, display_name FROM case_profiles WHERE id = ANY(CAST(:d AS uuid[]))"), {"d": dids})} if dids else {}
    same = [_same_entry(s, names, dossiers) for s in strong]
    problems = _problems(conn, case_id, phones)
    to_confirm = [o for o in owners if o["counts"]]
    count = len(to_confirm) + (0 if zone["basis"] == "case_setting" else 1) + len(same)
    words = "%s for investigators. %s for your system owner." % (
        _plural(count, "decision", "decisions") if count else "No decisions",
        _plural(len(problems), "thing", "things") if problems else "Nothing")
    return {"case_id": str(case_id), "count": count, "count_words": words,
            "owners": [o for o in owners if o["state"] != "confirmed"],
            "confirmed": [o for o in owners if o["state"] == "confirmed"],
            "zone": {"name": zone["name"], "state": "chosen" if zone["basis"] == "case_setting" else
                     "proposed" if zone["basis"] == "proposed_from_reports" else "unset",
                     "note": zone.get("note"), "proposal": zone.get("proposal")},
            "same": same, "same_faint": sum(1 for s in sugg if s.get("level") not in SAME_LEVELS),
            "problems": problems, "phones": len(phones)}
