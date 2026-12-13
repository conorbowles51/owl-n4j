"""High-signal read-only MCP helpers filling year-scale movement and contact gaps.

1. ``phone_movement_summary``: summarizes phone location observations over a broad window
   (e.g. an entire calendar year) into top spatial clusters (~1.1 km) and chronological
   daily summaries, with unplaced/undated coverage counts and ``rec://`` sample citations.
   An agent can survey a full year in 1-2 calls before zooming into specific days via
   ``phone_places`` or ``get_activity_timeline``.
2. ``phone_contacts_in_period``: date-filtered communication summary for a person or phone,
   returning totals by kind, first/last contact in the window, and top counterparties
   contacted during that period.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from services import map_point_kind


PLACE_CAVEAT = (
    "Device position recorded by the phone, not proof of who carried it. "
    "Coordinates are grouped into ~1.1 km cells (2 decimal places) for overview; "
    "call phone_places or get_activity_timeline to inspect individual points on specific dates."
)


def _iso(dt: Any) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(dt)


def _try_reverse_geocode(lat: float, lon: float) -> str | None:
    """Best-effort offline reverse geocoding when local geocoder is available (never makes network calls)."""
    try:
        from services.pattern_of_life import places as pol_places

        label = pol_places.reverse_geocode(lat, lon)
        if isinstance(label, str) and label.strip():
            return label.strip()
        if isinstance(label, dict):
            parts = [label.get("name") or label.get("city"), label.get("admin1"), label.get("country")]
            joined = ", ".join(str(p) for p in parts if p)
            return joined or None
    except Exception:
        return None
    return None


def _resolve_extraction_ids(conn, case_id: str, *, person: str | None = None, phone: str | None = None) -> tuple[list[str], dict[str, Any]]:
    from services.agent import phone_cross_tools as pct
    from services.agent import phone_tools as pt
    from services.phone import records as phone_records

    if person or phone:
        subj = pct._subject(conn, case_id, person, phone)
        return [str(e) for e in subj["extraction_ids"]], subj["subject"]

    phones = phone_records.phones(conn, case_id)
    active = [str(p["extraction_id"]) for p in phones if p.get("standing") == "active"]
    if not active:
        active = [str(p["extraction_id"]) for p in phones]
    return active, {"scope": "all_case_phones", "phones": len(active)}


def _cluster_key(lat: float, lon: float) -> tuple[float, float]:
    return (round(float(lat), 2), round(float(lon), 2))


def phone_movement_summary(
    conn,
    case_id: str,
    *,
    person: str | None = None,
    phone: str | None = None,
    start: str | None = None,
    end: str | None = None,
    zone: str = "device",
    offset: int = 0,
    limit: int = 90,
) -> dict[str, Any]:
    """Summarize phone movements over a date range (e.g. a full calendar year) by spatial cluster and day."""
    from services.agent import phone_cross_tools as pct
    from services.agent import phone_tools as pt
    from services.pattern_of_life import places as pol_places
    from services.phone import map as phone_map

    try:
        ext_ids, subject = _resolve_extraction_ids(conn, case_id, person=person, phone=phone)
    except Exception as exc:
        return {
            "available": False,
            "case_id": str(case_id),
            "reason": str(exc),
            "days": [],
            "top_clusters": [],
        }

    if not ext_ids:
        return {
            "available": False,
            "case_id": str(case_id),
            "subject": subject,
            "reason": "This case has no phone extractions.",
            "days": [],
            "top_clusters": [],
        }

    a = pt._instant(start)
    b = pt._instant(end, end=True)
    if a and b and b <= a:
        raise ValueError("The end date must be on or after the start date.")

    z, zname = pct._zone(conn, case_id, ext_ids, zone)
    lim = max(1, min(int(limit or 90), 366))
    off = max(0, int(offset or 0))

    # Prefer projected Pattern-of-Life observations (includes GPS, Wi-Fi anchors, cell towers, text places);
    # fall back to raw pv_location_point when no pol_place_observation rows exist yet.
    where_pol = ["extraction_id = ANY(CAST(:e AS uuid[]))", "lat IS NOT NULL", "lon IS NOT NULL"]
    params: dict[str, Any] = {"e": ext_ids}
    if a is not None:
        where_pol.append("end_utc >= :a")
        params["a"] = a
    if b is not None:
        where_pol.append("start_utc < :b")
        params["b"] = b

    source_table = "pol_place_observation"
    rows = conn.execute(
        text(
            "SELECT record_uid, extraction_id, kind, source_kind, lat, lon, radius_m, start_utc AS instant "
            f"FROM pol_place_observation WHERE {' AND '.join(where_pol)} "
            "ORDER BY start_utc ASC"
        ),
        params,
    ).fetchall()

    if not rows:
        where_raw = ["case_id = :c", "extraction_id = ANY(CAST(:e AS uuid[]))", "lat IS NOT NULL", "lon IS NOT NULL"]
        raw_params: dict[str, Any] = {"c": str(case_id), "e": ext_ids}
        if a is not None:
            where_raw.append("instant >= :a")
            raw_params["a"] = a
        if b is not None:
            where_raw.append("instant < :b")
            raw_params["b"] = b
        rows = conn.execute(
            text(
                "SELECT record_uid, extraction_id, model_type AS kind, source_kind, lat, lon, "
                "accuracy_m AS radius_m, instant "
                f"FROM pv_location_point WHERE {' AND '.join(where_raw)} "
                "ORDER BY instant ASC NULLS LAST"
            ),
            raw_params,
        ).fetchall()
        source_table = "pv_location_point"

    by_source: dict[str, int] = defaultdict(int)
    by_kind: dict[str, int] = defaultdict(int)
    by_point_kind: dict[str, int] = {k: 0 for k in map_point_kind.KINDS}
    clusters_all: dict[tuple[float, float], dict[str, Any]] = {}
    days_map: dict[str, dict[tuple[float, float], dict[str, Any]]] = defaultdict(dict)
    day_totals: dict[str, int] = defaultdict(int)
    min_lat = max_lat = min_lon = max_lon = None
    undated_in_rows = 0

    for r in rows:
        lat = float(r.lat)
        lon = float(r.lon)
        if lat == 0.0 and lon == 0.0:
            continue
        min_lat = lat if min_lat is None else min(min_lat, lat)
        max_lat = lat if max_lat is None else max(max_lat, lat)
        min_lon = lon if min_lon is None else min(min_lon, lon)
        max_lon = lon if max_lon is None else max(max_lon, lon)

        src = str(r.source_kind or "unknown")
        knd = str(r.kind or "unknown")
        by_source[src] += 1
        by_kind[knd] += 1
        # recorded by the phone, or estimated by Loupe (a WiFi network given nearby GPS fixes, a tower from a list)
        pk = map_point_kind.pol_kind(src)
        by_point_kind[pk] += 1

        inst = r.instant
        if inst is None:
            undated_in_rows += 1
            local_day = "undated"
            iso_inst = None
        else:
            if inst.tzinfo is None:
                inst = inst.replace(tzinfo=timezone.utc)
            local_day = inst.astimezone(z).date().isoformat()
            iso_inst = inst.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

        ck = _cluster_key(lat, lon)
        rec = f"rec://{r.record_uid}" if r.record_uid else None
        rad = float(r.radius_m) if r.radius_m is not None else None

        cl = clusters_all.get(ck)
        if cl is None:
            cl = {
                "lat": ck[0],
                "lon": ck[1],
                "observations": 0,
                "days": set(),
                "first_seen": iso_inst,
                "last_seen": iso_inst,
                "min_radius_m": rad,
                "sources": set(),
                "point_kinds": set(),
                "sample_rec": rec,
            }
            clusters_all[ck] = cl
        cl["observations"] += 1
        if local_day != "undated":
            cl["days"].add(local_day)
        if iso_inst:
            if cl["first_seen"] is None or iso_inst < cl["first_seen"]:
                cl["first_seen"] = iso_inst
            if cl["last_seen"] is None or iso_inst > cl["last_seen"]:
                cl["last_seen"] = iso_inst
        if rad is not None and (cl["min_radius_m"] is None or rad < cl["min_radius_m"]):
            cl["min_radius_m"] = rad
        cl["sources"].add(src)
        cl["point_kinds"].add(pk)
        if cl["sample_rec"] is None and rec:
            cl["sample_rec"] = rec

        if local_day != "undated":
            day_totals[local_day] += 1
            dcl = days_map[local_day].get(ck)
            if dcl is None:
                dcl = {
                    "lat": ck[0],
                    "lon": ck[1],
                    "observations": 0,
                    "first_seen": iso_inst,
                    "last_seen": iso_inst,
                    "min_radius_m": rad,
                    "sample_rec": rec,
                }
                days_map[local_day][ck] = dcl
            dcl["observations"] += 1
            if iso_inst:
                if dcl["first_seen"] is None or iso_inst < dcl["first_seen"]:
                    dcl["first_seen"] = iso_inst
                if dcl["last_seen"] is None or iso_inst > dcl["last_seen"]:
                    dcl["last_seen"] = iso_inst
            if rad is not None and (dcl["min_radius_m"] is None or rad < dcl["min_radius_m"]):
                dcl["min_radius_m"] = rad

    # Format top 30 clusters with optional offline place names
    sorted_clusters = sorted(
        clusters_all.values(),
        key=lambda c: (-len(c["days"]), -c["observations"], c["first_seen"] or ""),
    )
    place_labels: dict[tuple[float, float], str | None] = {}
    top_clusters: list[dict[str, Any]] = []
    for c in sorted_clusters[:30]:
        ck = (c["lat"], c["lon"])
        label = _try_reverse_geocode(c["lat"], c["lon"])
        place_labels[ck] = label
        top_clusters.append({
            "lat": c["lat"],
            "lon": c["lon"],
            "place_label": label,
            "days_seen": len(c["days"]),
            "observations": c["observations"],
            "first_seen": c["first_seen"],
            "last_seen": c["last_seen"],
            "min_radius_m": round(c["min_radius_m"], 1) if c["min_radius_m"] is not None else None,
            "sources": sorted(c["sources"]),
            "point_kinds": sorted(c["point_kinds"]),
            "sample_rec": c["sample_rec"],
        })

    # Format chronological days with pagination
    all_days = sorted(days_map.keys())
    page_days = all_days[off : off + lim]
    days_out: list[dict[str, Any]] = []
    for day_str in page_days:
        day_clusters = sorted(
            days_map[day_str].values(),
            key=lambda c: (-c["observations"], c["first_seen"] or ""),
        )
        formatted_clusters = []
        for c in day_clusters[:10]:
            ck = (c["lat"], c["lon"])
            label = place_labels.get(ck)
            formatted_clusters.append({
                "lat": c["lat"],
                "lon": c["lon"],
                **({"place_label": label} if label else {}),
                "observations": c["observations"],
                "first_seen": c["first_seen"],
                "last_seen": c["last_seen"],
                "min_radius_m": round(c["min_radius_m"], 1) if c["min_radius_m"] is not None else None,
                "sample_rec": c["sample_rec"],
            })
        days_out.append({
            "date": day_str,
            "observations": day_totals[day_str],
            "distinct_clusters": len(day_clusters),
            "clusters": formatted_clusters,
        })

    # Coverage metadata (undated + unplaced records)
    try:
        undated_total = pol_places.undated_positions(conn, ext_ids)
    except Exception:
        undated_total = undated_in_rows

    unplaced_summary: dict[str, Any] | None = None
    try:
        ms = phone_map.summary(
            conn,
            case_id,
            {
                "phones": ext_ids,
                "source_kinds": [],
                "affiliations": [],
                "from_instant": a.isoformat() if a else None,
                "to_instant": b.isoformat() if b else None,
                "include_no_time": a is None and b is None,
            },
        )
        unplaced_summary = {
            "total_location_records": ms.get("total"),
            "positioned": ms.get("positioned"),
            "not_positionable": ms.get("not_positionable"),
        }
    except Exception:
        unplaced_summary = None

    next_offset = off + len(days_out) if off + len(days_out) < len(all_days) else None
    bbox = (
        {"min_lat": round(min_lat, 5), "max_lat": round(max_lat, 5), "min_lon": round(min_lon, 5), "max_lon": round(max_lon, 5)}
        if min_lat is not None
        else None
    )

    return {
        "available": True,
        "case_id": str(case_id),
        "subject": subject,
        "window": {"start": start, "end": end},
        "zone": zname,
        "source_table": source_table,
        "total_observations": sum(by_source.values()),
        "distinct_clusters_total": len(clusters_all),
        "days_with_observations": len(all_days),
        "returned_days": len(days_out),
        "offset": off,
        "has_more": next_offset is not None,
        "next_offset": next_offset,
        "undated_positions": undated_total,
        "bbox": bbox,
        "by_source": dict(sorted(by_source.items())),
        "by_kind": dict(sorted(by_kind.items())),
        "by_point_kind": by_point_kind,
        "unplaced_summary": unplaced_summary,
        "top_clusters": top_clusters,
        "days": days_out,
        "caveat": PLACE_CAVEAT + (
            " %s of these positions were not recorded by the phone: Loupe estimated them (a WiFi network placed at"
            " the same phone's GPS fixes nearby in time, or a cell tower from a reference list); their point_kinds"
            " say looked_up." % "{:,}".format(by_point_kind[map_point_kind.LOOKED_UP])
            if by_point_kind[map_point_kind.LOOKED_UP] else "") + (
            " %s were placed on the map by a person from written words (point_kind placed_by_person)."
            % "{:,}".format(by_point_kind[map_point_kind.PLACED_BY_PERSON])
            if by_point_kind[map_point_kind.PLACED_BY_PERSON] else ""),
        "coverage": (
            f"Summarized {sum(by_source.values()):,} position observation(s) across {len(all_days)} day(s) "
            f"and {len(clusters_all)} ~1.1 km cluster(s) (showing {len(days_out)} day(s) in {zname})."
        ),
    }


def phone_contacts_in_period(
    conn,
    case_id: str,
    *,
    person: str | None = None,
    phone: str | None = None,
    start: str | None = None,
    end: str | None = None,
    include_groups: bool = True,
    limit: int = 50,
) -> dict[str, Any]:
    """Date-filtered communication summary: total messages/calls, first/last contact, and top counterparties."""
    from services.agent import phone_cross_tools as pct
    from services.agent import phone_tools as pt
    from services.phone import streams
    from services.phone.filters import StreamFilter
    from services.phone.readings import phone_labels

    if not person and not phone:
        raise ValueError("Provide a person (name, number, email, handle, or identity_key) or a phone.")

    a = pt._instant(start)
    b = pt._instant(end, end=True)
    if a and b and b <= a:
        raise ValueError("The end date must be on or after the start date.")

    lim = max(1, min(int(limit or 50), 200))
    keys: list[str] = []
    ext_ids: list[str] = []
    subject_info: dict[str, Any] = {}

    if phone:
        ext_ids, unknown = pt._phone_ids(conn, case_id, [phone])
        if unknown:
            return {
                "available": False,
                "case_id": str(case_id),
                "reason": f"Not in this case. There is no phone {phone} in this case.",
                "counterparties": [],
            }
        subject_info["phone"] = phone

    if person:
        resolved_keys, problem, detail = pt._resolve_people(conn, case_id, [person])
        if not problem:
            keys = resolved_keys
            subject_info["person"] = person
            subject_info["identity_keys"] = keys
        else:
            # Fall back to dossier-linked phone identities / owned phones if the name is a dossier title.
            try:
                subj = pct._subject(conn, case_id, person, None)
                ext_ids = ext_ids or [str(e) for e in subj["extraction_ids"]]
                subject_info["subject"] = subj["subject"]
            except Exception:
                return pt._people_problem("contacts_in_period", case_id, problem, detail)

    f = StreamFilter.model_validate({
        "case_id": str(case_id),
        "phones": ext_ids,
        "participants": keys,
        "participant_mode": "any",
        "group_scope": "include_groups" if include_groups else "direct",
        "from_instant": a,
        "to_instant": b,
        "include_no_time": a is None and b is None,
        "zone": {"mode": "case"},
    })
    idx = streams.index_comm_events(conn, f)
    counts = idx["counts"]
    total = int(counts.get("events") or 0)

    first = last = None
    if idx["items"]:
        d0, d1 = idx["items"][0]["day"], idx["items"][-1]["day"]
        w0 = streams.window_comm_events(conn, f, snapshot_token=idx["snapshot"], day=d0, offset=0, limit=1)
        first = pt._row_out(w0["items"][0]) if w0["items"] else None
        n1 = idx["items"][-1]["count"]
        w1 = streams.window_comm_events(conn, f, snapshot_token=idx["snapshot"], day=d1, offset=max(0, n1 - 1), limit=1)
        last = pt._row_out(w1["items"][0]) if w1["items"] else None

    # Rank counterparties communicating in the same window
    ev_where = ["ev.case_id = :c"]
    params: dict[str, Any] = {"c": str(case_id), "lim": lim}
    if ext_ids:
        ev_where.append("ev.extraction_id = ANY(CAST(:e AS uuid[]))")
        params["e"] = ext_ids
    if a is not None:
        ev_where.append("ev.sort_instant >= :a")
        params["a"] = a
    if b is not None:
        ev_where.append("ev.sort_instant < :b")
        params["b"] = b
    if not include_groups:
        ev_where.append(
            "(SELECT count(DISTINCT cp2.identity_key) FROM pv_comm_party cp2 "
            "WHERE cp2.case_id = ev.case_id AND cp2.event_uid = ev.event_uid) <= 2"
        )
    if keys:
        ev_where.append(
            "EXISTS (SELECT 1 FROM pv_comm_party sp WHERE sp.case_id = :c "
            "AND sp.event_uid = ev.event_uid AND sp.identity_key = ANY(CAST(:k AS text[])))"
        )
        params["k"] = keys

    exclude_self = "AND cp.identity_key <> ALL(CAST(:k AS text[]))" if keys else ""

    cp_rows = conn.execute(
        text(
            "SELECT cp.identity_key, "
            "count(DISTINCT ev.event_uid) AS total_events, "
            "count(DISTINCT ev.event_uid) FILTER (WHERE ev.kind = 'call') AS calls, "
            "count(DISTINCT ev.event_uid) FILTER (WHERE ev.kind <> 'call') AS messages, "
            "min(ev.sort_instant) AS first_seen, "
            "max(ev.sort_instant) AS last_seen "
            "FROM pv_comm_event ev "
            "JOIN pv_comm_party cp ON cp.case_id = ev.case_id AND cp.event_uid = ev.event_uid "
            f"WHERE {' AND '.join(ev_where)} AND cp.identity_key IS NOT NULL {exclude_self} "
            "GROUP BY cp.identity_key "
            "ORDER BY total_events DESC, cp.identity_key ASC "
            "LIMIT :lim"
        ),
        params,
    ).fetchall()

    cp_keys = [r.identity_key for r in cp_rows]
    ident_map: dict[str, Any] = {}
    names_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if cp_keys:
        labels = phone_labels(conn, case_id)
        for r in conn.execute(
            text(
                "SELECT identity_id, identity_key, kind, value_display "
                "FROM pv_identity WHERE case_id = :c AND identity_key = ANY(CAST(:ck AS text[]))"
            ),
            {"c": str(case_id), "ck": cp_keys},
        ):
            ident_map[r.identity_key] = r
        id_to_key = {r.identity_id: r.identity_key for r in ident_map.values()}
        if id_to_key:
            for n in conn.execute(
                text(
                    "SELECT identity_id, extraction_id, name, first_record_uid "
                    "FROM pv_identity_name WHERE case_id = :c AND is_phone_name = true "
                    "AND identity_id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"c": str(case_id), "ids": [str(i) for i in id_to_key.keys()]},
            ):
                k = id_to_key.get(n.identity_id)
                if k:
                    names_map[k].append({
                        "phone": labels.get(str(n.extraction_id)),
                        "name": n.name,
                        "rec": f"rec://{n.first_record_uid}" if n.first_record_uid else None,
                    })

    counterparties = []
    for r in cp_rows:
        ident = ident_map.get(r.identity_key)
        counterparties.append({
            "identity_key": r.identity_key,
            "kind": ident.kind if ident else None,
            "value": ident.value_display if ident else r.identity_key,
            "saved_names": names_map.get(r.identity_key, [])[:5],
            "total_events": int(r.total_events),
            "messages": int(r.messages),
            "calls": int(r.calls),
            "first_seen": _iso(r.first_seen),
            "last_seen": _iso(r.last_seen),
        })

    return {
        "available": True,
        "case_id": str(case_id),
        "subject": subject_info,
        "window": {"start": start, "end": end},
        "include_groups": bool(include_groups),
        "zone": idx["zone"]["label"],
        "total_events": total,
        "counts": {
            "messages": int(counts.get("messages") or 0),
            "calls": int(counts.get("calls") or 0),
            "no_time": int(counts.get("no_time") or 0),
            "phones": int(counts.get("phones") or 0),
        },
        "first_contact": first,
        "last_contact": last,
        "counterparties_returned": len(counterparties),
        "counterparties": counterparties,
        "coverage": (
            f"Counted {total:,} communication event(s) on {int(counts.get('phones') or 0)} phone(s) "
            f"(times in {idx['zone']['label']}); ranked top {len(counterparties)} counterparty identity(ies)."
        ),
    }
