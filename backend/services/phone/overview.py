"""A phone's overview (lx-phoneopen A, B, C): what a person needs first on opening a phone.

- whose phone it is: the owner a person set (a name, a number or both, with the reason), else Loupe's suggestion
  with where it came from, never presented as verified; and the clues a person decides from: accounts and e-mail
  addresses on the device, the names the device gives itself, its own numbers, and the production folder;
- the device and extraction: model, extraction type and date, the tool and its version, the report file and the
  production folder it came from;
- counts by the kinds a person looks for first, each with the list it opens.

Every value is read from the report header, the read views or a person's decision. Nothing here is a model reading.
"""
from __future__ import annotations

import re
from urllib.parse import quote

from sqlalchemy import text

from services.phone import identities, readings

ACCOUNT_LIMIT = 40
# Header items that hold the names a device gives itself (the name in Settings, the Bluetooth name, the computer it
# synced with). Each is shown with what it is.
DEVICE_NAME_WORDS = (("DeviceInfoOwnerName", "Device name in its settings"),
                     ("DeviceInfoBluetoothDeviceName", "Bluetooth name"),
                     ("DeviceInfoSyncHostName", "Computer it synced with"),
                     ("Hotspot AP Name", "Wi-Fi hotspot name"))
HEADER_ACCOUNT_ITEMS = (("DeviceInfoAppleID", "Apple ID"),)
HEADER_NUMBER_ITEMS = ("MSISDN", "LastUsedMSISDN")
SUB_WORDS = {"email": "E-mail address", "apple_id": "Apple ID"}


def _uniq(values):
    seen, out = set(), []
    for v in values:
        v = (v or "").strip()
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    return out


# Sources the report names by an internal word, in words a person can follow; the report's own word stays in
# brackets so the line can be found in Cellebrite Reader (lx-walkfix E).
APP_SOURCE_WORDS = {
    "IdentityServices": "Apple iMessage and FaceTime contact records (IdentityServices)",
    "iPhoneRecentsLog": "The phone's list of recent contacts (iPhoneRecentsLog)",
}
NO_APP_WORDS = "App not named in the report"


def _app_base(app: str | None) -> str | None:
    """"iMessage: someone@icloud.com" and "iMessage" are one app to a reader; the part after the colon is the
    account, shown among the accounts."""
    if not app:
        return None
    return app.split(":", 1)[0].strip() or app


def folder_path(conn, evidence_file_id) -> str | None:
    """The production folder a report arrived in, as the folders read in Evidence: "Discovery / Phones / Item 3"."""
    if not evidence_file_id:
        return None
    rows = conn.execute(text(
        "WITH RECURSIVE up(id, name, parent_id, depth) AS (SELECT d.id, d.name, d.parent_id, 0 FROM evidence_folders d "
        "JOIN evidence_files f ON f.folder_id = d.id WHERE f.id = :f UNION ALL SELECT d.id, d.name, d.parent_id, "
        "up.depth + 1 FROM evidence_folders d JOIN up ON d.id = up.parent_id WHERE up.depth < 50) "
        "SELECT name FROM up ORDER BY depth DESC"), {"f": evidence_file_id}).fetchall()
    return " / ".join(r[0] for r in rows if r[0]) or None


def owner_name_decision(conn, extraction_id):
    """The latest owner name a person set (``set_phone_owner`` with ``owner_name``), or None."""
    r = conn.execute(text(
        "SELECT id, after, actor_name, created_at, reason FROM adjudications WHERE subject_type = 'phone_extraction' "
        "AND subject_id = :e AND decision = 'set_phone_owner' AND after ? 'owner_name' ORDER BY subject_sequence DESC "
        "LIMIT 1"), {"e": str(extraction_id)}).one_or_none()
    if r is None or not (r.after or {}).get("owner_name"):
        return None
    return {"name": r.after["owner_name"], "by": r.actor_name, "at": r.created_at.isoformat() if r.created_at else None,
            "reason": r.reason, "decision_id": str(r.id)}


def suggestion_words(cand) -> str:
    """Where Loupe's suggested owner name came from, in a sentence a person can check."""
    detail = cand.get("basis_detail") or {}
    sent = detail.get("owner_party")
    if sent:
        return "The name on %s %s this phone sent." % (format(sent, ","), "message or call" if sent == 1 else
                                                         "messages and calls")
    if detail.get("account_field"):
        return "The name on an account set up on this phone."
    return "A name this phone's own records give its user."


def best_name(cands):
    """Loupe's suggested owner name among a phone's owner candidates: the best tier, then the most used, then by name.
    The one rule for every screen, so a phone's tag and its "Whose phone" card name the same person."""
    names = sorted((c for c in cands if c["candidate_kind"] == "name" and is_person_name(c.get("name"))),
                   key=lambda c: (c["tier"] is None, c["tier"] or 0, -(c["occurrences"] or 0), c["name"]))
    return names[0] if names else None


# a phone book's own label placeholder ("_$!<Other>!$_", "_$!<Mobile>!$_"), never a person's name
_LABEL_PLACEHOLDER = re.compile(r"^_\$!<.*>!\$_$")


def is_person_name(name) -> bool:
    """A name can be offered as whose phone it is: it has a letter or digit ("…." and "🖤" alone do not) and is not a
    phone book's label placeholder."""
    n = (name or "").strip()
    return bool(n) and any(ch.isalnum() for ch in n) and not _LABEL_PLACEHOLDER.match(n)


def with_suggested_name(owner: dict, best) -> dict:
    """A phone summary's owner, named as the owner card names it: a person's choice stays; otherwise Loupe's suggested
    name (``best_name``) replaces a name taken from a contact entry or a record, so the phone tag ("PH5 · Fenna
    Merriweather?") and the card agree. The suggestion is read from the phone's own records (messages it sent, its
    accounts), so its basis is ``name_in_record``, one of the bases the screens know. With no suggested name the owner
    is unchanged."""
    if owner.get("owner_basis") == "manual" or not best or owner.get("name") == best["name"]:
        return owner
    return {**owner, "name": best["name"], "name_basis": "name_in_record"}


def owner_block(conn, case_id, extraction_id, own, shown, day) -> dict:
    """Whose phone: a person's choice first, else Loupe's suggestion marked as one, with every clue."""
    ext = str(extraction_id)
    named = owner_name_decision(conn, ext)
    number = own.get("decided")
    cands = own.get("candidates") or []
    best = best_name(cands)
    suggested = {"name": best["name"], "words": suggestion_words(best)} if best else None
    computed = (own.get("computed") or {}).get("identity_key")
    suggested_number = None
    if computed:
        tier = (own.get("computed") or {}).get("tier")
        suggested_number = {"identity_key": computed, "text": shown.get(computed) or computed,
                            "words": "Read from the phone's own device information." if tier == 1 else
                            "The number this phone's sent messages come from most often."}
    person = None
    if named or number:
        latest = max((d for d in (named, number) if d), key=lambda d: d.get("at") or "")
        person = {"name": (named or {}).get("name"),
                  "number": shown.get((number or {}).get("identity_keys", [None])[0]) if number else None,
                  "by": latest.get("by"), "at": day(latest.get("at")), "reason": (named or {}).get("reason")}
    return {"set_by_person": person, "suggested": suggested, "suggested_number": suggested_number}


_GUID = re.compile(r"^[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$")
# a system name rather than a person's (vnd.sec.contact.phone, primary.sim.account_name)
_SYSTEM_NAME = re.compile(r"^[a-z0-9_]+(\.[a-z0-9_]+){2,}$")
APP_ENTRY_LIMIT = 200


def _service_words(service):
    """The service an account belongs to, as the report names it; a device's internal code for it says nothing."""
    s = (service or "").strip()
    return None if not s or _GUID.match(s) or re.match(r"^[a-z0-9_]+(\.[a-z0-9_]+)+$", s) else s


def named_accounts(conn, extraction_id) -> list:
    """Accounts set up on the phone with a user name or a name (the report's UserAccount records), once per value:
    the account a person signed in with (Instagram, Snapchat, Gmail), with its service where the report names one."""
    out, seen = [], {}
    for value, service in conn.execute(text(
            "SELECT t.effective_value, sv.effective_value FROM phone_texts t JOIN phone_interpretation_state st ON "
            "st.extraction_id = t.extraction_id AND st.generation = t.generation LEFT JOIN phone_texts sv ON "
            "sv.record_uid = t.record_uid AND sv.generation = t.generation AND sv.field_name = 'ServiceType' AND "
            "sv.value_index = 0 WHERE t.extraction_id = :e AND t.model_type = 'UserAccount' AND t.field_name IN "
            "('Username', 'Name') ORDER BY t.record_uid, t.field_name DESC, t.value_index"), {"e": str(extraction_id)}):
        v = (value or "").strip()
        if not v or not any(ch.isalpha() for ch in v) or _SYSTEM_NAME.match(v):
            continue
        words = _service_words(service)
        if v.lower() in seen:
            if words and not seen[v.lower()]["services"].count(words):
                seen[v.lower()]["services"].append(words)
            continue
        seen[v.lower()] = {"value": v, "services": [words] if words else []}
        out.append(seen[v.lower()])
    return [{"what": ("%s account" % ", ".join(a["services"][:3])) if a["services"] else
             ("E-mail address" if "@" in a["value"] else "Account"),
             "value": a["value"], "where": "An account set up on the phone"} for a in out]


def clues(conn, case_id, extraction_id, items, container) -> dict:
    """The facts a person weighs to decide whose phone this is, those that point to a person first (lx-walkfix C):
    the Apple ID, accounts set up on the phone with a user name, e-mail addresses and numbers. Entries the phone's
    apps saved in its keychain (keys, tokens, saved Wi-Fi and device names), seen only in the report's saved-password
    records, are counted apart: on the 2 Dec walk they filled the first 40 lines of a phone's clues."""
    ext = str(extraction_id)
    accounts = []
    for name, words in HEADER_ACCOUNT_ITEMS:
        for v in _uniq(items.get(name) or ()):
            accounts.append({"what": words, "value": v, "where": "Device information in the report"})
    have = {a["value"].lower() for a in accounts}
    for a in named_accounts(conn, ext):
        if a["value"].lower() not in have:
            have.add(a["value"].lower())
            accounts.append(a)
    rows = conn.execute(text(
        "SELECT i.kind, i.subkind, i.value_display, o.basis_detail, NOT EXISTS (SELECT 1 FROM phone_identity_sightings g "
        "JOIN phone_record_summaries s ON s.record_uid = g.record_uid AND s.generation = g.generation WHERE "
        "g.extraction_id = o.extraction_id AND g.identity_id = o.identity_id AND g.generation = st.generation AND "
        "NOT (g.context = 'account_field' AND s.model_type = 'Password')) AS keychain_only FROM pv_owner_candidate o "
        "JOIN phone_identities i ON i.id = o.identity_id JOIN phone_interpretation_state st ON st.extraction_id = "
        "o.extraction_id WHERE o.extraction_id = :e AND o.candidate_kind = 'account' ORDER BY o.occurrences DESC, "
        "i.value_display"), {"e": ext}).fetchall()
    from services.phone.labels import APP_WORDS
    person, app_entries = [], []
    for r in rows:
        value = r.value_display or ""
        if value.lower() in have:
            continue
        have.add(value.lower())
        if r.kind == "app_user" and r.keychain_only:
            app_entries.append(value)
            continue
        sub = (r.subkind or "").split("_")[0].lower()
        what = SUB_WORDS.get(r.subkind or "") or ("E-mail address" if r.kind == "email" else
                                                  "%s account" % APP_WORDS[sub] if sub in APP_WORDS else
                                                  "Number or account id" if r.kind == "other" else "Account")
        detail = r.basis_detail or {}
        where = ("An account set up on the phone" if detail.get("account_field") and not detail.get("owner_party") else
                 "Sends this phone's messages (%s)" % format(detail.get("owner_party") or 0, ","))
        person.append({"what": what, "value": value, "where": where})
    accounts += person
    total = len(accounts)
    device_names = [{"what": words, "value": v} for name, words in DEVICE_NAME_WORDS for v in _uniq(items.get(name) or ())]
    numbers = _uniq([v for n in HEADER_NUMBER_ITEMS for v in items.get(n) or ()])
    return {"accounts": accounts[:ACCOUNT_LIMIT], "accounts_total": total, "device_names": device_names,
            "numbers": numbers, "imei": _uniq(items.get("IMEI") or ()), "file_name": container,
            "app_entries": app_entries[:APP_ENTRY_LIMIT], "app_entries_total": len(app_entries)}


def device_block(conn, case_id, extraction_id, x, items, container, report_file) -> dict:
    first = lambda *n: readings._first(items, n)  # noqa: E731
    make = first("DeviceInfoSelectedManufacturer", "DeviceInfoDetectedPhoneVendor")
    os_words = " ".join(v for v in (first("DeviceInfoOSType"), first("DeviceInfoOSVersion")) if v) or None
    pa = first("UFED_PA_Version")
    unit = first("DeviceInfoUnitVersion")
    tool = []
    if pa:
        tool.append("Cellebrite Physical Analyzer %s" % pa)
    if unit:
        tool.append("Cellebrite UFED %s" % unit)
    if not tool and x.producer:
        tool.append(x.producer)
    types = _uniq(items.get("ExtractionType") or ()) or ([x.extraction_type] if x.extraction_type else [])
    return {"make": make, "model": readings.device_words(items), "os": os_words,
            "extraction_types": types, "extraction_start": first("DeviceInfoExtractionStartDateTime"),
            "extraction_month": readings.extraction_month(items, container), "tool": tool,
            "report_file": report_file, "received_as": container}


# Counts of a phone read in full change only when it is read again (a new generation) or a file is added: kept per
# (case, phone, reading, files) so a second opening does not count half a million records again (2.5-3 s on the
# largest live phone). A phone still being read is never kept.
_COUNTS: dict = {}
_COUNTS_MAX = 256


def counts_block(conn, case_id, extraction_id, conv, base, *, complete: bool = False) -> list:
    """Counts by kind, messages first (split by app, then texts), each with the list it opens."""
    ext = str(extraction_id)
    st = conn.execute(text("SELECT generation, interpreted_at, updated_at FROM phone_interpretation_state WHERE "
                           "extraction_id = CAST(:e AS uuid)"), {"e": ext}).first()
    gen = st.generation if st else None
    # the same reads the summary's change stamp uses for these tables: a new reading or a file added moves the key
    held = tuple(conn.execute(text("SELECT count(*), max(verified_at) FROM phone_files WHERE extraction_id = "
                                   "CAST(:e AS uuid)"), {"e": ext}).one())
    key = (str(case_id), ext, tuple(st) if st else None, held)
    if complete and gen is not None and key in _COUNTS:
        return [dict(c) for c in _COUNTS[key]]
    out = []
    phone = "%s/phones/%s" % (base, ext)

    def records(model):
        return "%s/records/%s?placement=top" % (phone, quote(model, safe=""))
    apps: dict = {}
    texts: dict = {}
    for app, model, n in conn.execute(text(
            "SELECT app, model_type, count(*) FROM pv_comm_event WHERE extraction_id = CAST(:e AS uuid) AND kind = 'message' "
            "GROUP BY app, model_type"), {"e": ext}):
        # A text the phone kept as an SMS or MMS record is counted on the text line whatever source it names, as
        # Cellebrite counts it: 12 SMS of the walked iPhone name iPhoneRecentsLog, so the overview said 1,121 SMS
        # against Cellebrite's 1,133 (lx-walkfix E). The messages total is unchanged.
        if model in ("SMS", "MMS"):
            texts[model] = texts.get(model, 0) + int(n)
            continue
        b = _app_base(app)
        a = apps.setdefault(b, {"n": 0, "raw": []})
        a["n"] += int(n)
        if app not in a["raw"]:
            a["raw"].append(app)
    messages = sum(a["n"] for a in apps.values()) + sum(texts.values())
    entry = {"key": "messages", "words": "Messages", "count": messages, "link": "%s?kinds=message" % conv,
             "group": "messages"}
    # The overview counts the report's records, as Cellebrite does; lists show a message found twice once. Said here
    # so the two numbers are never a puzzle (lx-walkfix E: 7,251 here, 7,250 on the phone's day, one copy).
    copies = messages - int(conn.execute(text(
        "SELECT count(DISTINCT coalesce(dup_group_uid, event_uid::text)) FROM pv_comm_event WHERE extraction_id = "
        "CAST(:e AS uuid) AND kind = 'message'"), {"e": ext}).scalar() or 0)
    if copies > 0:
        entry["note"] = ("%s of them %s a copy of another message the report records twice; lists show %s once." % (
            format(copies, ","), "is" if copies == 1 else "are", "it" if copies == 1 else "each"))
    out.append(entry)
    for b, a in sorted(apps.items(), key=lambda kv: (-kv[1]["n"], kv[0] or "")):
        raw = ",".join(quote(r, safe="") if r else "not-recorded" for r in a["raw"])
        out.append({"key": "app:%s" % (b or ""), "words": APP_SOURCE_WORDS.get(b or "", b) or NO_APP_WORDS, "count": a["n"],
                    "link": "%s?kinds=message&apps=%s" % (conv, raw), "group": "messages", "part": True})
    for model, words in (("SMS", "Text messages (SMS)"), ("MMS", "Picture messages (MMS)")):
        if texts.get(model):
            out.append({"key": model.lower(), "words": words, "count": texts[model], "group": "messages", "part": True,
                        "link": "%s/records/%s?placement=top" % (phone, model)})
    by_type = {m: int(n) for m, n in conn.execute(text(
        "SELECT model_type, count(*) FROM phone_record_summaries WHERE extraction_id = CAST(:e AS uuid) AND generation = :g AND "
        "is_top_level GROUP BY model_type"), {"e": ext, "g": gen})}
    in_events = {m for (m,) in conn.execute(text(
        "SELECT DISTINCT model_type FROM pv_comm_event WHERE extraction_id = CAST(:e AS uuid) AND model_type IN ('SMS', 'MMS')"),
        {"e": ext})}
    # Text messages a phone keeps as SMS or MMS records: counted here from the records themselves when they are not
    # among the messages above, so the overview never shows a phone of hundreds of texts as holding a handful.
    for model, words in (("SMS", "Text messages (SMS)"), ("MMS", "Picture messages (MMS)")):
        if by_type.get(model) and model not in in_events:
            out.append({"key": model.lower(), "words": words, "count": by_type[model], "link": records(model),
                        "group": "messages", "apart": True})
    for kind, words in (("call", "Calls"), ("email", "E-mails")):
        n = conn.execute(text("SELECT count(*) FROM pv_comm_event WHERE extraction_id = CAST(:e AS uuid) AND kind = :k"),
                         {"e": ext, "k": kind}).scalar() or 0
        if n or kind == "call":
            out.append({"key": kind, "words": words, "count": int(n), "link": "%s?kinds=%s" % (conv, kind)})
    out.append({"key": "contacts", "words": "Contacts", "count": by_type.get("Contact", 0), "link": records("Contact")})
    files = {c: int(n) for c, n in conn.execute(text(
        "SELECT category, count(*) FROM pv_file WHERE extraction_id = CAST(:e AS uuid) GROUP BY category"), {"e": ext})}
    for cat, words in (("Image", "Pictures"), ("Video", "Videos"), ("Audio", "Audio files, voice notes included")):
        out.append({"key": cat.lower(), "words": words, "count": files.get(cat, 0),
                    "link": "%s/records/media?category=%s" % (phone, cat)})
    for model, words in (("Location", "Locations"), ("VisitedPage", "Web pages visited"),
                         ("SearchedItem", "Searches typed"), ("Note", "Notes"), ("CalendarEntry", "Calendar entries")):
        n = by_type.get(model, 0)
        if n or model in ("Location", "VisitedPage", "Note"):
            out.append({"key": model.lower(), "words": words, "count": n, "link": records(model)})
    out.append({"key": "files", "words": "Files of every kind", "count": sum(files.values()),
                "link": "%s/records/media" % phone})
    if complete and gen is not None:
        while len(_COUNTS) >= _COUNTS_MAX:
            try:
                _COUNTS.pop(next(iter(_COUNTS)))
            except (StopIteration, KeyError, RuntimeError):  # another request emptied it first
                break
        _COUNTS[key] = [dict(c) for c in out]
    return out


def overview(conn, case_id, extraction_id, x, own, shown, day, conv, with_counts: bool = True) -> dict:
    ext = str(extraction_id)
    items = identities.header_items(conn, ext)
    row = conn.execute(text(
        "SELECT c.original_name, c.evidence_file_id, d.path, f.metadata ->> 'relative_path' AS relative_path FROM "
        "phone_extractions e LEFT JOIN phone_extraction_containers c ON c.id = e.first_container_id LEFT JOIN "
        "phone_extraction_documents d ON d.extraction_id = e.id AND d.document_index = 0 LEFT JOIN evidence_files f ON "
        "f.id = c.evidence_file_id WHERE e.id = :e"), {"e": ext}).one()
    container = row.original_name
    report_file = (row.path or "").replace("\\", "/").rsplit("/", 1)[-1] or None
    base = "/cases/%s" % case_id
    labels = readings.phone_labels(conn, case_id)
    named = conn.execute(text(
        "SELECT actor_name, created_at FROM adjudications WHERE subject_type = 'phone_extraction' AND subject_id = :e "
        "AND decision = 'set_phone_label' ORDER BY subject_sequence DESC LIMIT 1"), {"e": ext}).one_or_none()
    return {
        "name": {"label": labels.get(ext), "set_by_person": bool(named), "by": named.actor_name if named else None,
                 "report_label": readings.report_labels(conn, case_id).get(ext) if named else None,
                 "at": day(named.created_at.isoformat()) if named and named.created_at else None},
        "owner": owner_block(conn, case_id, ext, own, shown, day),
        "clues": clues(conn, case_id, ext, items, container),
        "device": device_block(conn, case_id, ext, x, items, container, report_file),
        "folder": folder_path(conn, row.evidence_file_id),
        # the folders the report sat in on the uploader's computer, when it was uploaded as part of a folder
        "uploaded_from": " / ".join(p for p in (row.relative_path or "").replace("\\", "/").split("/")[:-1] if p) or None,
        "counts": counts_block(conn, case_id, ext, conv, base, complete=x.state == "ingested") if with_counts else None,
    }


def _extraction(conn, case_id, ext):
    x = conn.execute(text("SELECT * FROM pv_extraction WHERE case_id = :c AND extraction_id = CAST(:e AS uuid)"),
                     {"c": case_id, "e": ext}).first()
    if x is None:
        raise LookupError(ext)
    return x


def counts(conn, case_id, extraction_id) -> list:
    """The counts by kind alone (GET /api/phones/<id>/overview/counts). Raises ``LookupError`` for a phone not in
    the case."""
    ext = str(extraction_id)
    x = _extraction(conn, case_id, ext)
    base = "/cases/%s" % case_id
    conv = "%s/phones/%s/records/conversations" % (base, ext)
    return counts_block(conn, case_id, ext, conv, base, complete=x.state == "ingested")


def build(conn, case_id, extraction_id, with_counts: bool = True) -> dict:
    """The overview of one phone (GET /api/phones/<id>/overview): read on its own, so opening a phone does not wait
    for the full summary. Raises ``LookupError`` for a phone not in the case."""
    from services.phone import records, streams
    from services.phone import time_display as T
    ext = str(extraction_id)
    x = _extraction(conn, case_id, ext)
    zname = streams.case_zone(conn, case_id)["name"]

    def day(v):
        return T.format_day_header(T.day_of(v, zname)) if v else None
    own = identities.owner(conn, ext)
    keys = [c["identity_key"] for c in own["candidates"] if c["identity_key"]]
    shown = {r[0]: r[1] for r in conn.execute(text(
        "SELECT identity_key, value_display FROM phone_identities WHERE case_id = :c AND identity_key = ANY(:k)"),
        {"c": case_id, "k": keys})} if keys else {}
    conv = "/cases/%s/phones/%s/records/conversations" % (case_id, ext)
    out = overview(conn, case_id, ext, x, own, shown, day, conv, with_counts)
    out["extraction_id"] = ext
    out["standing"] = x.standing
    out["state"] = x.state
    out["reconciliation"] = x.reconciliation_state
    progress = None if x.state == "ingested" else records._progress(conn, ext)
    out["reading_progress"] = progress
    # times written with no offset have no place in time until an investigator chooses a zone on Set up
    # (setup_guide: the one waiting item the overview does not settle in place; the owner is set here)
    out["times_without_zone"] = conn.execute(text(
        "SELECT count(*) FROM phone_time_values t JOIN phone_interpretation_state s ON s.extraction_id = t.extraction_id "
        "AND s.generation = t.generation WHERE t.case_id = :c AND t.extraction_id = CAST(:e AS uuid) AND "
        "t.effective_instant IS NULL AND t.local_wall_time IS NOT NULL"), {"c": case_id, "e": ext}).scalar() or 0
    return out
