"""A phone's app use, navigation, accounts and saved passwords, each as one list (cf-phoneapps B to E).

Every row is one record of the report, read from its own fields as the report wrote them (a person's correction
of a text value is used, with the report's value kept beside it), and opens that record. Nothing is inferred: an app
name is the report's own, or the name the same phone's installed-app record gives the same app id (the row says so).

``app_use``: what the phone was doing between two times. App launches, closes and spans of use (``AppsUsageLog``),
per-app use with foreground and background time (``ApplicationUsage``), and, unless left out, the screen, lock and
power events the report records (``DeviceEvent`` whose ``Value`` is one of ``SCREEN_VALUES``, and
``PoweringEvent``). Decision, reversed by editing ``SCREEN_VALUES``: typing, notification and plug events are not
listed here; they stay under Device activity in Day by day. Time order, records with no time last.

``navigation``: trips and routes (``Journey``, with their start, end and way points), searches and places recorded
by a maps, ride or navigation app (``SearchedItem`` and ``Location`` whose ``Source`` names one of
``timeline_lens.NAV_APPS``), each with the positions the record holds. Time order.

``accounts``: each app's accounts and user names: the accounts set up on the phone (``UserAccount``, with the user
ids, e-mail addresses and numbers nested in them) and the account names of saved logins (``Password`` records that
name an ``Account``). The ids nested in contacts belong to the contacts, not the phone's user, and are not listed.
Ordered by app, then account; searchable.

``passwords``: every record holding a saved secret (``sensitive.fields``): saved passwords, keys and tokens, account
passwords, Wi-Fi passwords, autofill values and cards. The secret is masked here; showing one goes through
``sensitive.reveal``, which logs who showed which first. ``shown`` lists those logs for this phone.

Lists are read in windows (``LIMIT``); ``total`` is the exact count for the filters, never the window's.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
from datetime import datetime, timezone

from sqlalchemy import text

from services.phone import body as B
from services.phone import fold as F
from services.phone import sensitive
from services.phone import streams
from services.phone import time_display as T
from services.phone import timeline_lens as TL

LISTS = ("app_use", "navigation", "accounts", "passwords")
LIST_WORDS = {"app_use": "App use", "navigation": "Navigation", "accounts": "Accounts and user names",
              "passwords": "Saved passwords"}
PAGE = 200
MAX_PAGE = 500
MAX_QUERY = 200
APP_TYPES = ("AppsUsageLog", "ApplicationUsage")
SCREEN_VALUES = ("Display on", "Display off", "Locked", "Unlocked", "Power on", "Power off")
NAV_TYPES = ("Journey", "SearchedItem", "Location")
ACCOUNT_TYPES = ("UserAccount", "Password")
ACCOUNT_NESTED = ("UserID", "EmailAddress", "PhoneNumber")
SECRET_TYPES = ("Password", "UserAccount", "WirelessNetwork", "Autofill", "CreditCard")
TIME_FIELDS = ("StartTime", "EndTime", "TimeStamp", "LastLaunch", "TimeCreated", "DateCreated", "DateModified",
               "LastUsedDate", "LastConnection", "LastAutoConnection")
ACTION_WORDS = {"Launch": "Opened", "Close": "Closed"}
PASSWORD_KIND = {"Default": "Password", "Key": "Key", "Secret": "Secret", "Token": "Token"}
SECRET_KIND = {"UserAccount": "Account password", "WirelessNetwork": "Wi-Fi password", "Autofill": "Autofill entry",
               "CreditCard": "Card"}
PART_WORDS = {"app": "App opened or closed", "summary": "App use summary", "screen": "Screen, lock and power",
              "trip": "Trips and routes", "search": "Maps searches", "place": "Places from maps apps",
              "account": "Accounts set up on the phone", "login": "Saved logins",
              "secret": "Saved secrets"}


class NotFound(LookupError):
    pass


class BadRequest(ValueError):
    pass


class StaleWindow(RuntimeError):
    pass


# ---- scope ----------------------------------------------------------------------------------------------------------

def _phone(conn, case_id, extraction_id):
    r = conn.execute(text(
        "SELECT e.id, st.generation FROM phone_extractions e JOIN phone_interpretation_state st ON st.extraction_id = "
        "e.id WHERE e.case_id = CAST(:c AS uuid) AND e.id = CAST(:e AS uuid) AND e.standing = 'active'"),
        {"c": str(case_id), "e": str(extraction_id)}).first()
    if r is None:
        raise NotFound("That phone is not in this case.")
    return str(r[0]), int(r[1])


def _nav_regex() -> str:
    return TL.NAV_REGEX


def _instant(value, zone):
    """A time typed in the screen's zone (``2024-03-08T19:00``), or an ISO instant with an offset, as UTC."""
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise BadRequest("That time cannot be read: %s." % value) from exc
    if d.tzinfo is None:
        d = d.replace(tzinfo=T.tz(zone))
    return d.astimezone(timezone.utc)


# ---- cursors --------------------------------------------------------------------------------------------------------

def _shape(*parts) -> str:
    return hashlib.sha256(json.dumps([str(p) for p in parts]).encode()).hexdigest()[:16]


def _encode(obj) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).decode().rstrip("=")


def _decode(cursor, shape):
    try:
        cur = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
    except (ValueError, TypeError) as exc:
        raise BadRequest("That list position cannot be read.") from exc
    if not isinstance(cur, dict) or cur.get("s") != shape:
        raise StaleWindow("This list changed because the phone was read again. It starts again from the top.")
    return cur


# ---- reading records ------------------------------------------------------------------------------------------------

def _texts(conn, case_id, ext, gen, uids, field_names=None) -> dict:
    """{record_uid: {field: [value, ...]}} with a person's current correction used in place of the report's value,
    and {record_uid: {field: original}} for the corrected ones. Sensitive values are left out (``_secrets``)."""
    out, orig = {}, {}
    if not uids:
        return out, orig
    p = {"c": str(case_id), "e": ext, "g": gen, "u": sorted(uids)}
    q = ("SELECT t.record_uid, t.field_name, t.field_path, t.value_index, t.value, c.corrected_text FROM phone_texts t "
         "LEFT JOIN phone_value_corrections c ON c.record_uid = t.record_uid AND c.field_path = t.field_path AND "
         "c.value_index = t.value_index AND c.superseded_by_id IS NULL AND c.case_id = t.case_id "
         "WHERE t.case_id = CAST(:c AS uuid) AND t.extraction_id = CAST(:e AS uuid) AND t.generation = :g AND "
         "t.record_uid = ANY(CAST(:u AS uuid[])) AND NOT t.is_sensitive")
    if field_names:
        q += " AND t.field_name = ANY(CAST(:f AS text[]))"
        p["f"] = list(field_names)
    for r in conn.execute(text(q + " ORDER BY t.record_uid, t.field_path, t.value_index"), p):
        u = str(r.record_uid)
        v = r.corrected_text if r.corrected_text is not None else r.value
        if r.corrected_text is not None and r.corrected_text != r.value:
            orig.setdefault(u, {})[r.field_name] = r.value
        if v is None or not str(v).strip():
            continue
        vals = out.setdefault(u, {}).setdefault(r.field_name, [])
        if v not in vals:
            vals.append(v)
    return out, orig


def _times(conn, case_id, ext, gen, uids) -> dict:
    """{record_uid: {field: instant}}: the first value of each time field, as Loupe places it (``effective_instant``)."""
    out = {}
    if not uids:
        return out
    for r in conn.execute(text(
            "SELECT record_uid, field_name, effective_instant FROM phone_time_values WHERE case_id = CAST(:c AS uuid) "
            "AND extraction_id = CAST(:e AS uuid) AND generation = :g AND record_uid = ANY(CAST(:u AS uuid[])) AND "
            "field_name = ANY(CAST(:f AS text[])) AND effective_instant IS NOT NULL ORDER BY record_uid, field_name, "
            "value_index"), {"c": str(case_id), "e": ext, "g": gen, "u": sorted(uids), "f": list(TIME_FIELDS)}):
        out.setdefault(str(r.record_uid), {}).setdefault(r.field_name, r.effective_instant)
    return out


def _bodies(conn, ext, rows) -> dict:
    """{record_uid: body} for summary rows carrying document_index and ordinal."""
    if not rows:
        return {}
    keys = {(int(r.document_index), int(r.ordinal)): str(r.record_uid) for r in rows}
    out = {}
    for r in conn.execute(text(
            "SELECT document_index, ordinal, body FROM phone_records WHERE extraction_id = CAST(:e AS uuid) AND "
            "(document_index, ordinal) IN (SELECT * FROM unnest(CAST(:d AS smallint[]), CAST(:o AS int[])))"),
            {"e": ext, "d": [k[0] for k in keys], "o": [k[1] for k in keys]}):
        out[keys[(int(r.document_index), int(r.ordinal))]] = r.body
    return out


def _body_value(body, name):
    v = B.first_value(body, name) if body else None
    return v.text if v is not None and v.text not in (None, "") else None


def _span_seconds(value):
    """A report time span (``00:04:12``, ``1.02:03:04``) in seconds, or None."""
    if not value:
        return None
    m = re.match(r"^(?:(\d+)\.)?(\d+):(\d{2}):(\d{2})(?:\.\d+)?$", str(value).strip())
    if not m:
        return None
    d, h, mi, s = (int(x) if x else 0 for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + s


def duration_words(seconds) -> str | None:
    if seconds is None or seconds < 0:
        return None
    seconds = int(round(seconds))
    if seconds < 60:
        return "%d s" % seconds
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    if h:
        return "%d h %d min" % (h, m)
    return "%d min %d s" % (m, s) if s else "%d min" % m


def _time(instant, zone, field):
    return T.time_block(instant, zone, time_field=field) if instant is not None else None


def _first(d, *names):
    for n in names:
        if d.get(n):
            return d[n][0]
    return None


def _installed_names(conn, case_id, ext, gen) -> dict:
    """{app id folded: name} from the phone's own installed-app records."""
    out = {}
    rows = conn.execute(text(
        "SELECT t.record_uid, t.field_name, t.value FROM phone_texts t WHERE t.case_id = CAST(:c AS uuid) AND "
        "t.extraction_id = CAST(:e AS uuid) AND t.generation = :g AND t.model_type = 'InstalledApplication' AND "
        "t.field_name IN ('Identifier', 'Name') AND t.value_index = 0"), {"c": str(case_id), "e": ext, "g": gen})
    by = {}
    for r in rows:
        by.setdefault(str(r.record_uid), {})[r.field_name] = r.value
    for d in by.values():
        if d.get("Identifier") and d.get("Name"):
            out.setdefault(d["Identifier"].strip().lower(), d["Name"].strip())
    return out


def _base_row(r, zone):
    return {"record_uid": str(r.record_uid), "model_type": r.model_type,
            "deleted": (r.deleted_state or "") in ("Deleted", "Trash"), "copy": "related_copy" in (r.flags or []),
            "time": None, "end": None, "duration": None, "app": None, "app_id": None, "app_from": None, "what": None,
            "state": None, "account": None, "source": None, "positions": [], "corrected": {}}


# ---- time-ordered lists (app use, navigation) -----------------------------------------------------------------------

def _timed_parts(conn, case_id, ext, gen, name, screen):
    """[(part, SQL condition on ``s``, params)] of a time-ordered list."""
    p = {"c": str(case_id), "e": ext, "g": gen}
    if name == "app_use":
        parts = [("app", "s.model_type = 'AppsUsageLog'", {}), ("summary", "s.model_type = 'ApplicationUsage'", {})]
        if screen:
            parts.append(("screen", "(s.model_type = 'PoweringEvent' OR (s.model_type = 'DeviceEvent' AND s.record_uid IN "
                                    "(SELECT t.record_uid FROM phone_texts t WHERE t.case_id = CAST(:c AS uuid) AND "
                                    "t.extraction_id = CAST(:e AS uuid) AND t.generation = :g AND t.model_type = "
                                    "'DeviceEvent' AND t.field_name = 'Value' AND t.value_index = 0 AND t.value = "
                                    "ANY(CAST(:sv AS text[])))))", {"sv": list(SCREEN_VALUES)}))
        return parts, p
    nav = ("s.record_uid IN (SELECT t.record_uid FROM phone_texts t WHERE t.case_id = CAST(:c AS uuid) AND "
           "t.extraction_id = CAST(:e AS uuid) AND t.generation = :g AND t.model_type = '%s' AND t.field_name = "
           "'Source' AND lower(t.value) ~ :nav)")
    p["nav"] = _nav_regex()
    return [("trip", "s.model_type = 'Journey'", {}),
            ("search", "s.model_type = 'SearchedItem' AND " + nav % "SearchedItem", {}),
            ("place", "s.model_type = 'Location' AND " + nav % "Location", {})], p


def timed(conn, case_id, extraction_id, name, *, start=None, end=None, screen=True, cursor=None, limit=PAGE,
          zone=None) -> dict:
    """One window of a time-ordered list (``app_use`` or ``navigation``) for one phone."""
    if name not in ("app_use", "navigation"):
        raise BadRequest("Unknown list: %s." % name)
    limit = max(1, min(int(limit or PAGE), MAX_PAGE))
    ext, gen = _phone(conn, case_id, extraction_id)
    zone = zone or streams.case_zone(conn, case_id)["name"]
    t0, t1 = _instant(start, zone), _instant(end, zone)
    if t0 and t1 and t0 > t1:
        raise BadRequest("The start is after the end.")
    parts, p = _timed_parts(conn, case_id, ext, gen, name, screen)
    for _, _, extra in parts:
        p.update(extra)
    base = ["s.extraction_id = CAST(:e AS uuid)", "s.generation = :g", "s.is_top_level"]
    if t0 or t1:
        base.append("s.first_instant IS NOT NULL")
    if t0:
        base.append("s.first_instant >= :t0")
        p["t0"] = t0
    if t1:
        base.append("s.first_instant < :t1")
        p["t1"] = t1
    where = " AND ".join(base)
    case_part = "CASE %s END" % " ".join("WHEN %s THEN '%s'" % (cond, part) for part, cond, _ in parts)
    any_part = " OR ".join("(%s)" % cond for _, cond, _ in parts)
    counts = {part: 0 for part, _, _ in parts}
    for r in conn.execute(text("SELECT %s AS part, count(*) FROM phone_record_summaries s WHERE %s AND (%s) GROUP BY 1"
                               % (case_part, where, any_part)), p):
        counts[r[0]] = int(r[1])
    shape = _shape(ext, gen, name, t0, t1, screen)
    after = ""
    if cursor:
        cur = _decode(cursor, shape)
        p.update(cd=int(cur["d"]), co=int(cur["o"]))
        if cur.get("k") is None:
            after = " AND s.first_instant IS NULL AND (s.document_index, s.ordinal) > (:cd, :co)"
        else:
            p["ck"] = cur["k"]
            after = (" AND (s.first_instant IS NULL OR (s.first_instant, s.document_index, s.ordinal) > "
                     "(CAST(:ck AS timestamptz), :cd, :co))")
    p["lim"] = limit + 1
    # one ordered scan per kind of record (the list index is per type), merged
    subs = ["(SELECT s.record_uid, s.model_type, s.document_index, s.ordinal, s.first_instant, s.deleted_state, "
            "s.flags, '%s' AS part FROM phone_record_summaries s WHERE %s AND (%s)%s ORDER BY s.first_instant NULLS "
            "LAST, s.document_index, s.ordinal LIMIT :lim)" % (part, where, cond, after) for part, cond, _ in parts]
    rows = conn.execute(text("SELECT * FROM (%s) u ORDER BY first_instant NULLS LAST, document_index, ordinal LIMIT "
                             ":lim" % " UNION ALL ".join(subs)), p).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    out_rows = (_app_rows if name == "app_use" else _nav_rows)(conn, case_id, ext, gen, rows, zone)
    nxt = None
    if more and rows:
        last = rows[-1]
        nxt = _encode({"s": shape, "k": T.iso(last.first_instant), "d": int(last.document_index),
                       "o": int(last.ordinal)})
    total = sum(counts.values())
    return {"list": name, "label": LIST_WORDS[name], "extraction_id": ext, "zone": zone,
            "from": T.iso(t0), "to": T.iso(t1), "screen": bool(screen) if name == "app_use" else None,
            "total": total, "parts": [{"key": k, "label": PART_WORDS[k], "count": n} for k, n in counts.items()],
            "rows": out_rows, "next_cursor": nxt}


def _app_rows(conn, case_id, ext, gen, rows, zone) -> list:
    uids = [str(r.record_uid) for r in rows]
    texts, orig = _texts(conn, case_id, ext, gen, uids)
    times = _times(conn, case_id, ext, gen, uids)
    bodies = _bodies(conn, ext, rows)
    names = _installed_names(conn, case_id, ext, gen)
    out = []
    for r in rows:
        u = str(r.record_uid)
        x = _base_row(r, zone)
        d, tm, body = texts.get(u, {}), times.get(u, {}), bodies.get(u)
        x["part"] = r.part
        x["source"] = _first(d, "Source")
        x["corrected"] = orig.get(u, {})
        start = tm.get("StartTime") or tm.get("TimeStamp") or r.first_instant
        x["time"] = _time(start, zone, "StartTime" if tm.get("StartTime") else "TimeStamp" if tm.get("TimeStamp") else None)
        if r.part == "screen":
            x["what"] = _first(d, "Value") or ("%s %s" % (_body_value(body, "Element") or "Phone",
                                                         (_body_value(body, "Event") or "").lower())).strip()
            x["state"] = _body_value(body, "EventType")
            out.append(x)
            continue
        app_id = _first(d, "Identifier")
        name = _first(d, "Name")
        x["app_id"] = app_id
        if name:
            x["app"], x["app_from"] = name, "report"
        elif app_id and app_id.strip().lower() in names:
            x["app"], x["app_from"] = names[app_id.strip().lower()], "installed_apps"
        else:
            x["app"], x["app_from"] = app_id or x["source"], "report"
        end = tm.get("EndTime")
        x["end"] = _time(end, zone, "EndTime")
        if start is not None and end is not None and end >= start:
            x["duration"] = duration_words((end - start).total_seconds())
        if r.part == "app":
            action = _body_value(body, "Action")
            x["what"] = ACTION_WORDS.get(action or "", action) or ("In use" if end is not None else "In use from")
            sub = _first(d, "SubModule")
            if sub:
                x["state"] = sub
        else:
            active = _span_seconds(_body_value(body, "ActiveTime"))
            background = _span_seconds(_body_value(body, "BackgroundTime"))
            bits = []
            if active is not None:
                bits.append("in use on screen %s" % duration_words(active))
            if background is not None:
                bits.append("in the background %s" % duration_words(background))
            launches = _body_value(body, "LaunchCount")
            if launches:
                bits.append("opened %s times" % launches)
            x["what"] = "Use summed up"
            x["state"] = (", ".join(bits)[:1].upper() + ", ".join(bits)[1:]) if bits else None
        out.append(x)
    return out


def _children(conn, ext, gen, rows, bodies) -> dict:
    """{record_uid: {field: [nested record_uid, ...]}} of the records nested in each row's model fields (a nested
    record is in its parent's document), read in one query."""
    want = {}
    for r in rows:
        u = str(r.record_uid)
        for f in B.fields(bodies.get(u) or ["model", {}, None, []]):
            if f.kind in B.MODEL_FIELD_KINDS and f.children and f.name != "RelatedModels":
                want.setdefault(u, {})[f.name] = [(int(r.document_index), int(o)) for o in f.children]
    keys = sorted({k for fs in want.values() for v in fs.values() for k in v})
    if not keys:
        return {}
    found = {}
    for r in conn.execute(text(
            "SELECT s.document_index, s.ordinal, s.record_uid FROM phone_record_summaries s WHERE s.extraction_id = "
            "CAST(:e AS uuid) AND s.generation = :g AND (s.document_index, s.ordinal) IN (SELECT * FROM unnest(CAST(:d "
            "AS smallint[]), CAST(:o AS int[])))"), {"e": ext, "g": gen, "d": [k[0] for k in keys],
                                                    "o": [k[1] for k in keys]}):
        found[(int(r.document_index), int(r.ordinal))] = str(r.record_uid)
    return {u: {f: [found[k] for k in v if k in found] for f, v in fs.items()} for u, fs in want.items()}


def _points(conn, case_id, uids) -> dict:
    out = {}
    if not uids:
        return out
    for r in conn.execute(text(
            "SELECT DISTINCT ON (record_uid) record_uid, lat, lon, accuracy_m FROM pv_location_point WHERE case_id = "
            "CAST(:c AS uuid) AND record_uid = ANY(CAST(:u AS uuid[])) AND lat IS NOT NULL AND lon IS NOT NULL ORDER "
            "BY record_uid, instant NULLS LAST, point_uid"), {"c": str(case_id), "u": sorted(set(uids))}):
        out[str(r.record_uid)] = {"lat": float(r.lat), "lon": float(r.lon),
                                  "radius_m": float(r.accuracy_m) if r.accuracy_m is not None else None}
    return out


def _place_words(d) -> str | None:
    w = _first(d, "Name", "Description", "PositionAddress")
    return w


def _nav_rows(conn, case_id, ext, gen, rows, zone) -> list:
    uids = [str(r.record_uid) for r in rows]
    bodies = _bodies(conn, ext, [r for r in rows if r.part == "trip"])
    kids = _children(conn, ext, gen, [r for r in rows if r.part == "trip"], bodies)
    kid_uids = [k for v in kids.values() for lst in v.values() for k in lst]
    texts, orig = _texts(conn, case_id, ext, gen, uids + kid_uids)
    times = _times(conn, case_id, ext, gen, uids)
    pts = _points(conn, case_id, uids + kid_uids)
    out = []
    for r in rows:
        u = str(r.record_uid)
        x = _base_row(r, zone)
        d, tm = texts.get(u, {}), times.get(u, {})
        x["part"] = r.part
        x["source"] = _first(d, "Source")
        x["app"] = x["source"]
        x["corrected"] = orig.get(u, {})
        start = tm.get("StartTime") or tm.get("TimeStamp") or r.first_instant
        x["time"] = _time(start, zone, "StartTime" if tm.get("StartTime") else "TimeStamp" if tm.get("TimeStamp") else None)
        if r.part == "trip":
            end = tm.get("EndTime")
            x["end"] = _time(end, zone, "EndTime")
            if start is not None and end is not None and end >= start:
                x["duration"] = duration_words((end - start).total_seconds())
            k = kids.get(u, {})
            legs = []
            for role, field in (("from", "FromPoint"), ("via", "WayPoints"), ("to", "ToPoint")):
                for c in k.get(field, []):
                    pt = pts.get(c)
                    legs.append({"role": role, "record_uid": c, "words": _place_words(texts.get(c, {})),
                                 **({"lat": pt["lat"], "lon": pt["lon"], "radius_m": pt["radius_m"]} if pt else {})})
            frm = next((g["words"] for g in legs if g["role"] == "from" and g["words"]), None)
            to = next((g["words"] for g in legs if g["role"] == "to" and g["words"]), None)
            x["what"] = _first(d, "Name") or (" to ".join(w for w in (frm, to) if w) or None)
            x["legs"] = legs
            x["positions"] = [{"role": g["role"], "lat": g["lat"], "lon": g["lon"], "radius_m": g["radius_m"]}
                              for g in legs if "lat" in g]
            via = sum(1 for g in legs if g["role"] == "via")
            x["state"] = "%d way point%s" % (via, "" if via == 1 else "s") if via else None
        else:
            x["what"] = _first(d, "Value") if r.part == "search" else _place_words(d)
            pt = pts.get(u)
            if pt:
                x["positions"] = [dict(pt, role="at")]
        out.append(x)
    return out


# ---- whole-phone lists (accounts, passwords) ------------------------------------------------------------------------

def _top(conn, ext, gen, types):
    return conn.execute(text(
        "SELECT s.record_uid, s.model_type, s.document_index, s.ordinal, s.first_instant, s.deleted_state, s.flags "
        "FROM phone_record_summaries s WHERE s.extraction_id = CAST(:e AS uuid) AND s.generation = :g AND "
        "s.is_top_level AND s.model_type = ANY(CAST(:t AS text[]))"), {"e": ext, "g": gen, "t": list(types)}).fetchall()


def _app_of(model_type, d) -> str | None:
    if model_type == "UserAccount":
        return _first(d, "ServiceType", "Source", "ServiceIdentifier")
    if model_type == "Password":
        return _first(d, "Service", "Server", "Label", "Source", "ServiceIdentifier")
    if model_type == "WirelessNetwork":
        return "Wi-Fi networks"
    if model_type == "Autofill":
        return _first(d, "Source")
    return _first(d, "Source")


def _matches(row, terms) -> bool:
    hay = " ".join(str(v) for v in (row.get("app"), row.get("account"), row.get("app_id"), row.get("what"),
                                    *(row.get("also") or [])) if v)
    words, digits = terms
    f = F.fold(hay)
    return words in f or (bool(digits) and digits in re.sub(r"\D", "", hay))


def _terms(q):
    from services.search import number_words
    q = (q or "").strip()[:MAX_QUERY]
    folded = F.fold(q)
    if not folded:
        return None
    return folded, number_words.number_digits(q)


def _window(rows, key, cursor, limit, shape):
    rows.sort(key=key)
    start = 0
    if cursor:
        start = int(_decode(cursor, shape).get("n") or 0)
    page = rows[start:start + limit]
    nxt = _encode({"s": shape, "n": start + limit}) if start + limit < len(rows) else None
    return page, nxt


def accounts(conn, case_id, extraction_id, *, q=None, cursor=None, limit=PAGE, zone=None) -> dict:
    limit = max(1, min(int(limit or PAGE), MAX_PAGE))
    ext, gen = _phone(conn, case_id, extraction_id)
    zone = zone or streams.case_zone(conn, case_id)["name"]
    tops = _top(conn, ext, gen, ACCOUNT_TYPES)
    uids = [str(r.record_uid) for r in tops]
    texts, orig = _texts(conn, case_id, ext, gen, uids)
    times = _times(conn, case_id, ext, gen, uids)
    nested = {}
    acct = [str(r.record_uid) for r in tops if r.model_type == "UserAccount"]
    if acct:
        for r in conn.execute(text(
                "SELECT t.root_record_uid, t.model_type, t.value FROM phone_texts t WHERE t.case_id = CAST(:c AS uuid) "
                "AND t.extraction_id = CAST(:e AS uuid) AND t.generation = :g AND t.root_record_uid = ANY(CAST(:u AS "
                "uuid[])) AND t.model_type = ANY(CAST(:m AS text[])) AND t.field_name IN ('Value', 'Address', "
                "'Number') AND NOT t.is_sensitive ORDER BY t.root_record_uid, t.ordinal, t.value_index"),
                {"c": str(case_id), "e": ext, "g": gen, "u": acct, "m": list(ACCOUNT_NESTED)}):
            lst = nested.setdefault(str(r.root_record_uid), [])
            if r.value and r.value not in lst:
                lst.append(r.value)
    rows, counts = [], {"account": 0, "login": 0}
    for r in tops:
        u = str(r.record_uid)
        d = texts.get(u, {})
        if r.model_type == "UserAccount":
            account = _first(d, "Username", "Name")
            part = "account"
        else:
            account = _first(d, "Account")
            if not account:
                continue  # a key or token with no account name: under Saved passwords only
            part = "login"
        x = _base_row(r, zone)
        x.update(part=part, app=_app_of(r.model_type, d), account=account, source=_first(d, "Source"),
                 app_id=_first(d, "ServiceIdentifier"), corrected=orig.get(u, {}),
                 also=[v for v in nested.get(u, []) if v != account])
        if r.model_type == "UserAccount":
            names = [v for v in d.get("Name", []) + d.get("Username", []) if v != account]
            x["also"] = names + x["also"]
            x["what"] = "Account set up on the phone"
            t = times.get(u, {}).get("TimeCreated")
        else:
            x["what"] = "Saved login"
            t = times.get(u, {}).get("DateCreated")
        x["time"] = _time(t, zone, "TimeCreated" if r.model_type == "UserAccount" else "DateCreated")
        counts[part] += 1
        rows.append(x)
    terms = _terms(q)
    if terms:
        rows = [x for x in rows if _matches(x, terms)]
    apps = {}
    for x in rows:
        k = x["app"] or "App not named"
        apps[k] = apps.get(k, 0) + 1
    shape = _shape(ext, gen, "accounts", q or "")
    page, nxt = _window(rows, lambda x: (F.fold(x["app"] or "~"), F.fold(x["account"] or ""), x["record_uid"]),
                        cursor, limit, shape)
    return {"list": "accounts", "label": LIST_WORDS["accounts"], "extraction_id": ext, "zone": zone, "q": q or None,
            "total": len(rows), "all": sum(counts.values()),
            "parts": [{"key": k, "label": PART_WORDS[k], "count": n} for k, n in counts.items()],
            "apps": [{"app": a, "count": n} for a, n in sorted(apps.items(), key=lambda kv: (-kv[1], F.fold(kv[0])))],
            "rows": page, "next_cursor": nxt,
            "not_listed": "User names saved inside contacts belong to those contacts and are on their contact records."}


def _secret_rows(conn, case_id, ext, gen, zone) -> list:
    tops = _top(conn, ext, gen, SECRET_TYPES)
    if not tops:
        return []
    uids = [str(r.record_uid) for r in tops]
    secret = {}
    for r in conn.execute(text(
            "SELECT t.record_uid, t.model_type, t.field_name, t.value_index FROM phone_texts t WHERE t.case_id = "
            "CAST(:c AS uuid) AND t.extraction_id = CAST(:e AS uuid) AND t.generation = :g AND t.record_uid = "
            "ANY(CAST(:u AS uuid[])) AND t.is_sensitive AND t.record_uid = t.root_record_uid ORDER BY t.record_uid, "
            "t.field_path, t.value_index"), {"c": str(case_id), "e": ext, "g": gen, "u": uids}):
        if sensitive.is_sensitive(r.model_type, r.field_name):
            secret.setdefault(str(r.record_uid), []).append((r.field_name, int(r.value_index)))
    keep = [r for r in tops if str(r.record_uid) in secret]
    keep_uids = [str(r.record_uid) for r in keep]
    texts, orig = _texts(conn, case_id, ext, gen, keep_uids)
    times = _times(conn, case_id, ext, gen, keep_uids)
    bodies = _bodies(conn, ext, keep)
    out = []
    for r in keep:
        u = str(r.record_uid)
        d, body = texts.get(u, {}), bodies.get(u)
        x = _base_row(r, zone)
        x["part"] = "secret"
        x["corrected"] = orig.get(u, {})
        x["source"] = _first(d, "Source")
        if r.model_type == "Password":
            x["what"] = PASSWORD_KIND.get(_body_value(body, "Type") or "", "Saved password")
            x["account"] = _first(d, "Account")
        elif r.model_type == "UserAccount":
            x["what"] = SECRET_KIND[r.model_type]
            x["account"] = _first(d, "Username", "Name")
        elif r.model_type == "WirelessNetwork":
            x["what"] = SECRET_KIND[r.model_type]
            x["account"] = _first(d, "SSId", "BSSId")
        elif r.model_type == "Autofill":
            x["what"] = SECRET_KIND[r.model_type]
            x["account"] = _first(d, "Key")
        else:
            x["what"] = SECRET_KIND.get(r.model_type, "Saved secret")
            x["account"] = _first(d, "NameOnCard", "Name")
        x["app"] = _app_of(r.model_type, d)
        x["app_id"] = _first(d, "ServiceIdentifier", "AccessGroup")
        vals = {}
        for fv in B.fields(body or ["model", {}, None, []]):
            for v in fv.real_values:
                vals[(fv.name, v.index)] = v.text
        x["secrets"] = [{"field": f, "index": i, "masked": sensitive.masked(r.model_type, f, vals.get((f, i)))}
                        for f, i in secret[u]]
        tm = times.get(u, {})
        t = tm.get("DateModified") or tm.get("DateCreated") or tm.get("TimeCreated") or tm.get("LastUsedDate")
        x["time"] = _time(t, zone, None)
        out.append(x)
    return out


def shown(conn, case_id, ext, zone) -> list:
    """Who showed which saved secret of this phone, and when, newest first."""
    return [{"record_uid": str(r.record_uid), "field": r.field_path, "index": r.value_index, "by": r.actor_name,
             "email": r.actor_email, "at": T.iso(r.revealed_at), "at_words": T.format_full(r.revealed_at, zone)}
            for r in conn.execute(text(
                "SELECT record_uid, field_path, value_index, actor_name, actor_email, revealed_at FROM "
                "phone_sensitive_reveals WHERE case_id = CAST(:c AS uuid) AND extraction_id = CAST(:e AS uuid) ORDER BY "
                "revealed_at DESC, record_uid LIMIT 500"), {"c": str(case_id), "e": ext})]


def passwords(conn, case_id, extraction_id, *, q=None, cursor=None, limit=PAGE, zone=None) -> dict:
    limit = max(1, min(int(limit or PAGE), MAX_PAGE))
    ext, gen = _phone(conn, case_id, extraction_id)
    zone = zone or streams.case_zone(conn, case_id)["name"]
    rows = _secret_rows(conn, case_id, ext, gen, zone)
    every = len(rows)
    terms = _terms(q)
    if terms:
        rows = [x for x in rows if _matches(x, terms)]
    kinds = {}
    for x in rows:
        kinds[x["what"]] = kinds.get(x["what"], 0) + 1
    shape = _shape(ext, gen, "passwords", q or "")
    page, nxt = _window(rows, lambda x: (F.fold(x["app"] or "~"), F.fold(x["account"] or ""), x["record_uid"]),
                        cursor, limit, shape)
    log = shown(conn, case_id, ext, zone)
    return {"list": "passwords", "label": LIST_WORDS["passwords"], "extraction_id": ext, "zone": zone, "q": q or None,
            "total": len(rows), "all": every,
            "parts": [{"key": k, "label": k, "count": n} for k, n in sorted(kinds.items(), key=lambda kv: -kv[1])],
            "rows": page, "next_cursor": nxt, "shown": log, "shown_total": len(log),
            "hidden_words": ("Each value is hidden until you press Show. Showing one records your name and the time, "
                             "and it is hidden again when you leave this page.")}


def counts(conn, case_id, extraction_id) -> dict:
    """How many records each list holds on this phone, for the phone page's links."""
    ext, gen = _phone(conn, case_id, extraction_id)
    out = {}
    for name in ("app_use", "navigation"):
        parts, p = _timed_parts(conn, case_id, ext, gen, name, True)
        for _, _, extra in parts:
            p.update(extra)
        out[name] = int(conn.execute(text(
            "SELECT count(*) FROM phone_record_summaries s WHERE s.extraction_id = CAST(:e AS uuid) AND s.generation = "
            ":g AND s.is_top_level AND (%s)" % " OR ".join("(%s)" % c for _, c, _ in parts)), p).scalar() or 0)
    p = {"c": str(case_id), "e": ext, "g": gen}
    top = ("SELECT count(*) FROM phone_record_summaries s WHERE s.extraction_id = CAST(:e AS uuid) AND s.generation = :g "
           "AND s.is_top_level AND ")
    named = ("EXISTS (SELECT 1 FROM phone_texts t WHERE t.record_uid = s.record_uid AND t.generation = s.generation AND "
             "t.field_name = '%s' AND NOT t.is_sensitive AND btrim(coalesce((SELECT c.corrected_text FROM "
             "phone_value_corrections c WHERE c.record_uid = t.record_uid AND c.field_path = t.field_path AND "
             "c.value_index = t.value_index AND c.superseded_by_id IS NULL AND c.case_id = t.case_id), t.value)) <> '')")
    # the Accounts list: every account set up on the phone, and each saved login that names its account
    out["accounts"] = int(conn.execute(text(top + "(s.model_type = 'UserAccount' OR (s.model_type = 'Password' AND %s))"
                                            % (named % "Account")), p).scalar() or 0)
    pairs = sorted(f for f in sensitive.fields() if f[0] in SECRET_TYPES)
    p.update(st=[a for a, _ in pairs], sf=[b for _, b in pairs])
    out["passwords"] = int(conn.execute(text(
        top + "s.model_type = ANY(CAST(:st AS text[])) AND EXISTS (SELECT 1 FROM phone_texts t WHERE t.record_uid = "
        "s.record_uid AND t.generation = s.generation AND t.root_record_uid = s.record_uid AND t.is_sensitive AND "
        "(t.model_type, t.field_name) IN (SELECT * FROM unnest(CAST(:st AS text[]), CAST(:sf AS text[]))))"), p).scalar() or 0)
    return {"extraction_id": ext, "counts": out,
            "lists": [{"key": k, "label": LIST_WORDS[k], "count": out[k]} for k in LISTS]}
