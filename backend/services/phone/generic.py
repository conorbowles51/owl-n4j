"""Generic interpretation by value role (02 section 5).

Every record of every type, known or not, is read by the role its values play: TimeStamp values become time
values (one timeline entry each), nested Coordinates become location points, nested Parties become
participations, String values become searchable texts, nested StreetAddresses become written address text, and
every record gets a summary. No list of record types drives this; the only names used are the value types and the
participant containers of 5.3 and the location parents of 5.4, which the spec fixes.

One pass per extraction, streamed in ordinal order (a parent always precedes its descendants, measured on the
captures), with the context of the current top-level record's subtree held in memory. Rows are written with
COPY under generation n+1, then generation n is deleted, in the caller's transaction (5.7).
"""
from __future__ import annotations

import io
import json
import time
import uuid
from collections import defaultdict

from sqlalchemy import text

from services.phone import body as B
from services.phone import fold as F
from services.phone import identifiers, ids
from services.phone import values as V

GENERIC_VERSION = "generic-3"  # 2: records under RelatedModels carry the related_copy flag (02 decision 39)
# 3: a record whose first text is its app (Source) and that has a Name is titled by the Name (``record_title``)
BATCH = 5000
FLUSH_ROWS = 20000
# A copy of a record from another source (``isrelated="True"`` under ``RelatedModels``, 02 decision 39) and everything
# nested inside it: interpreted like any record, flagged on every row it derives so it can be marked and not counted
# as a second source of the same fact.
RELATED_COPY = "related_copy"
# A value of such a copy equal to its owner's value in the same field: the same fact read from a second source. It stays
# on the record and in search; lists of events and evidence read it once, from the owner.
SAME_AS_OWNER = "same_as_owner"

SENSITIVE_DEFAULT = frozenset({
    ("Password", "Data"), ("Password", "GenericAttribute"), ("WirelessNetwork", "Password"),
    ("UserAccount", "Password"), ("CreditCard", "CreditCardNumber"), ("Cookie", "Value"), ("Autofill", "Value"),
    ("DictionaryWord", "Word"), ("KeyValueModel", "Value"),
})
ADDRESS_PARTS = ("Street1", "Street2", "HouseNumber", "City", "State", "PostalCode", "Country", "Neighborhood")
SPECIAL_CONTAINERS = {
    ("Chat", "Participants"): "participant", ("ChatActivity", "Participant"): "activity_subject",
    ("CalendarEntry", "Attendees"): "attendee", ("SocialMediaActivity", "Author"): "author",
    ("FileUpload", "Owner"): "owner_of_item", ("ForwardedMessageData", "OriginalSender"): "original_sender",
}
RECIPIENT_CONTAINERS = {"To": "recipient", "Cc": "cc", "Bcc": "bcc"}

COMMON = ("case_id", "extraction_id", "document_index", "ordinal", "record_uid", "root_record_uid", "locator",
          "model_type", "interpretation_level", "mapping_version_id", "mapping_row_id", "deleted_state",
          "decoding_confidence", "flags", "generation")
COLUMNS = {
    "phone_time_values": COMMON + (
        "time_uid", "body_path", "field_name", "field_path", "value_index", "instant", "local_wall_time",
        "original_text", "formatted_text", "original_offset_minutes", "offset_state", "producer_format",
        "format_mismatch", "offset_present", "effective_instant", "instant_basis", "field_meaning", "semantics",
        "is_event_time", "meaning_mapping_row_id", "meaning_mapping_version_id", "meaning_level"),
    "phone_location_points": COMMON + (
        "point_uid", "coordinate_record_uid", "lat", "lon", "lat_text", "lon_text", "elevation_m", "accuracy_m",
        "accuracy_basis", "precision_text", "source_kind", "affiliation", "instant", "end_instant", "time_field"),
    "phone_unplaced_records": COMMON + ("reason",),
    "phone_participations": COMMON + (
        "participation_uid", "party_record_uid", "container_field", "role", "role_basis", "role_in_record",
        "is_phone_owner", "identifier_raw", "name_in_record", "identity_key", "date_read", "date_delivered",
        "date_played", "region_basis", "identity_kind", "identity_subkind"),
    "phone_texts": COMMON + (
        "text_uid", "body_path", "field_name", "field_path", "value_index", "value", "value_folded",
        "effective_value", "is_sensitive"),
    "phone_address_texts": COMMON + ("address_uid", "field_path", "address_text"),
    "phone_record_summaries": COMMON + (
        "parent_record_uid", "is_top_level", "title", "first_instant", "has_time", "has_point",
        "participant_count", "direction", "duration_seconds", "user_mapping", "source_index", "file_id"),
}
DERIVED_TABLES = tuple(COLUMNS)
# Rows the mappings derive (02 section 6.9); swapped by generation with the generic rows (5.7).
MAPPED_TABLES = ("phone_comm_events", "phone_threads")
# Identity rows of one phone (02 sections 8.5, 8.6); swapped by generation too.
IDENTITY_TABLES = ("phone_identity_sightings", "phone_identity_names", "phone_owner_candidates")
GENERATION_TABLES = DERIVED_TABLES + MAPPED_TABLES + IDENTITY_TABLES


class Held(RuntimeError):
    """A document's reconciliation differs and no person has accepted it (02 decision 37)."""


# ---- role of a participant (5.3) -----------------------------------------------------------------------------

def participant_role(parent_type, container, role_value, is_owner, direction):
    """Returns (role, basis, flags)."""
    flags = []
    if container == "From":
        if role_value == "To":
            flags.append("role_conflict")
        return "sender", "container", flags
    if container in RECIPIENT_CONTAINERS:
        if role_value == "From":
            flags.append("role_conflict")
        return RECIPIENT_CONTAINERS[container], "container", flags
    if parent_type == "Call" and container == "Parties":
        if role_value == "From":
            return "caller", "role", flags
        if role_value == "To":
            return "callee", "role", flags
        if (is_owner is True and direction == "Outgoing") or (is_owner is False and direction == "Incoming"):
            return "caller", "direction_inferred", flags
        if (is_owner is True and direction == "Incoming") or (is_owner is False and direction == "Outgoing"):
            return "callee", "direction_inferred", flags
        return "unknown", "direction_inferred", flags
    special = SPECIAL_CONTAINERS.get((parent_type, container))
    if special:
        return special, "container", flags
    return "party:%s" % container, "container", flags


# A Location record a photos app wrote ("Media Locations", Google Photos' "Media Probably Captured") says where a
# photo or video was taken, never where this phone was: a received photo keeps the sender's place (demo Phone 5's two
# warehouse "positions", 17 Nov). Such a point is a ``media_place``; pattern of life decides from the photo's file
# whether this phone took it (places.media_origin), and the together, area and map readers keep it apart from
# positions. The categories are the two photo ones measured on live (17 Nov: 622 + 1,204 records); "Snapchat Gallery
# Upload" (2,740) is not shown to be a photo's place and stays as it was. *Reverse if* a production is shown to write a
# device fix under one of these categories; *extend* when another photo category is measured.
MEDIA_PLACE_KIND = "media_place"
MEDIA_CATEGORIES = frozenset({"media locations", "media probably captured"})


def is_media_category(category):
    return bool(category) and str(category).strip().lower() in MEDIA_CATEGORIES


def source_kind(parent_type, parent_origin, category=None):
    if parent_type == "Location" and is_media_category(category):
        return MEDIA_PLACE_KIND
    if parent_type == "Location" and parent_origin in (None, "Device"):
        return "device_location"
    if parent_type == "WirelessNetwork":
        return "wifi"
    return "other:%s" % (parent_type or "(none)")


# ---- COPY writer -------------------------------------------------------------------------------------------------

def _copy_text(v):
    if v is None:
        return "\\N"
    if isinstance(v, bool):
        return "t" if v else "f"
    if isinstance(v, (list, tuple)):
        # The array literal then goes through COPY's own escaping like any other value. Without it COPY read the
        # array's backslash-quote as a bare quote, which ended the element early: a real phone's mail sender
        # ("'Car lnsurance'" <info@...>, 10 Nov) failed every interpretation pass.
        s = "{" + ",".join('"%s"' % str(x).replace("\\", "\\\\").replace('"', '\\"') for x in v) + "}"
    else:
        s = v.isoformat() if hasattr(v, "isoformat") else str(v)
    return s.replace("\\", "\\\\").replace("\t", "\\t").replace("\n", "\\n").replace("\r", "\\r")


# Write pacing (02 section 1.3, decision 46): after each flush the writer pauses PACE times as long as the flush took,
# so a pass leaves the database to other work part of the time. The sweep process sets it; tests run unpaced.
PACE = {"factor": 0.0}


def pace(seconds):
    if PACE["factor"] > 0 and seconds > 0:
        time.sleep(min(30.0, PACE["factor"] * seconds))


class Writer:
    def __init__(self, conn, columns=None):
        self.columns = dict(COLUMNS, **(columns or {}))
        self.raw = conn.connection.driver_connection
        self.buf = defaultdict(list)
        self.counts = defaultdict(int)
        self.pending = 0

    def add(self, table, row):
        self.buf[table].append(row)
        self.counts[table] += 1
        self.pending += 1
        if self.pending >= FLUSH_ROWS:
            self.flush()

    def flush(self):
        started = time.monotonic()
        self._flush()
        pace(time.monotonic() - started)

    def _flush(self):
        for table, rows in self.buf.items():
            if not rows:
                continue
            cols = self.columns[table]
            data = io.StringIO()
            for r in rows:
                data.write("\t".join(_copy_text(r.get(c)) for c in cols))
                data.write("\n")
            with self.raw.cursor() as cur:
                with cur.copy("COPY %s (%s) FROM STDIN" % (table, ", ".join(cols))) as cp:
                    cp.write(data.getvalue())
            rows.clear()
        self.pending = 0


# ---- the pass ------------------------------------------------------------------------------------------------------

def record_title(model_type, first_text, first_field, name_text) -> str:
    """``<type> <text>``: the record's first text, or its Name when that first text is the app it came from (Source).
    A contact, chat or account titled by its app named WhatsApp on every row of a list (8 Dec: 31,259 contacts)."""
    shown = name_text if first_field == "Source" and name_text else first_text
    return model_type if not shown else "%s %s" % (model_type, shown[:120])


class _Ctx:
    """What a descendant needs from an ancestor."""
    __slots__ = ("type", "uid", "ordinal", "doc", "prefix", "container", "first_time", "accuracy", "precision",
                 "origin", "category", "affiliation", "direction", "summary", "has_point", "point_problem", "positionable", "deleted_state",
                 "decoding_confidence", "locator", "root_uid", "source", "facts")


def _first_text(fmap, name):
    for f in fmap.get(name, ()):
        for v in f.real_values:
            if v.text is not None:
                return v.text
    return None


class Interpreter:
    def __init__(self, conn, extraction_id, case_id, generation, sensitive, positionable_types, marks=None):
        """``marks``: what the loaded mappings decide for this extraction (``mappings.apply.plan``), stamped on
        each row as it is written: ``time`` and ``text`` keyed by (type, field), ``party`` by (parent type,
        container, Role value or ``*``), ``record`` by type."""
        marks = marks or {}
        self.m_time, self.m_text = marks.get("time", {}), marks.get("text", {})
        self.m_time_fallback = marks.get("time_fallback", {})  # type -> (version, rule, level, [fields])
        self.m_party, self.m_record = marks.get("party", {}), marks.get("record", {})
        self.region = marks.get("region") or ("US", "assumed_default")  # 8.3: (region, basis)
        self.m_meaning = marks.get("meaning", {})  # (type, field) -> candidates (6.5b rows), see _meaning
        self._facts = (None, None)
        self.conn = conn
        self.ext = extraction_id
        self.case = case_id
        self.gen = generation
        self.sensitive = sensitive
        self.positionable = positionable_types
        self.w = Writer(conn)
        from services.phone import corrections as _corrections  # 02 section 10.3: effective values
        self.corr = _corrections.current(conn, extraction_id)
        self.offsets = _corrections.clock_offsets(conn, extraction_id)
        self._effective = _corrections.effective_instant
        self._zone_time = _corrections.zone_time
        self.offsetless_zone = _corrections.decided_setting(conn, extraction_id, "apply_phone_zone_to_offsetless",
                                                            "offsetless_zone")
        self.ctx = {}
        self.subtree = []
        self.copies = set()  # (document, ordinal) of the current subtree's related copies and what they hold
        self.stats = defaultdict(int)

    def _common(self, doc, ordinal, uid, root_uid, model_type, deleted_state, dc, flags=(), suffix=""):
        if (doc, ordinal) in self.copies:
            flags = [*flags, RELATED_COPY]
        return {"case_id": self.case, "extraction_id": self.ext, "document_index": doc, "ordinal": ordinal,
                "record_uid": uid, "root_record_uid": root_uid,
                "locator": "%s/%d/r%d%s" % (self.ext, doc, ordinal, suffix), "model_type": model_type,
                "interpretation_level": "generic", "mapping_version_id": None, "mapping_row_id": None,
                "deleted_state": deleted_state,
                "decoding_confidence": dc, "flags": list(flags), "generation": self.gen}

    def _meaning(self, row, cand, fmap, model_type, ds, dc, offset_state):
        """The timestamp-meaning row (6.5b) for one time value, from its record's own fields and context.
        ``cand``: [(version id, rows, rule-id prefix, {rule id: level}, {rule id: corrected outputs})]."""
        from services.phone.mappings import rows as R
        cached = self._facts
        if cached[0] is not fmap:
            cached = self._facts = (fmap, {
                "fields": {k: [v.text for fv in fl for v in fv.real_values] for k, fl in fmap.items()},
                "context": {"party_is_owner": V.parse_boolean(_first_text(fmap, "IsPhoneOwner"))
                            if model_type == "Party" else None, "deleted_state": ds, "decoding_confidence": dc}})
        facts = dict(cached[1], context=dict(cached[1]["context"], offset_state=offset_state))
        for version_id, rule_rows, prefix, levels, corrected in cand:
            r = R.match(rule_rows, model_type, row["field_name"], facts)
            if r is not None:
                rid = prefix + r["row_id"]
                out = corrected.get(rid) or r["outputs"]
                row.update(field_meaning=out.get("meaning"), semantics=out.get("semantics"),
                           meaning_mapping_row_id=rid, meaning_mapping_version_id=version_id,
                           meaning_level=levels.get(rid, "applied_unconfirmed"))
                return

    def finish_subtree(self):
        for c in self.subtree:
            s = c.summary
            if c.positionable and not c.has_point and not c.point_problem:
                self.w.add("phone_unplaced_records", dict(self._common(c.doc, c.ordinal, c.uid, c.root_uid, c.type,
                                                                       c.deleted_state, c.decoding_confidence),
                                                          reason="no_coordinate"))
                self.stats["unplaced:no_coordinate:%s" % c.type] += 1
            s["has_point"] = c.has_point
            self.w.add("phone_record_summaries", s)
        self.subtree = []
        self.ctx = {}
        self.copies = set()

    def record(self, doc, ordinal, parent, top, model_type, body, stamps):
        uid = ids.record_uid(self.ext, doc, ordinal)
        root_uid = ids.record_uid(self.ext, doc, top)
        attrs = B.model_attrs(body)
        ds, dc = attrs.get("deleted_state"), attrs.get("decoding_confidence")
        pctx = self.ctx.get(parent) if parent is not None else None
        if parent is not None and pctx is None:
            self.stats["orphan_records"] += 1
        if attrs.get("isrelated") == "True" or (parent is not None and (doc, parent) in self.copies):
            self.copies.add((doc, ordinal))
            self.stats["related_copies"] += 1
        container = pctx.container.get(ordinal) if pctx else None  # (field, kind, index)
        prefix = (pctx.prefix + "%s[%d]." % (container[0], container[2])) if container else ""
        fields = list(B.fields(body))
        fmap = defaultdict(list)
        for f in fields:
            fmap[f.name].append(f)
        c = _Ctx()
        c.type, c.uid, c.ordinal, c.doc, c.prefix = model_type, uid, ordinal, doc, prefix
        c.deleted_state, c.decoding_confidence, c.root_uid = ds, dc, root_uid
        c.container, c.first_time, c.has_point, c.point_problem = {}, None, False, False
        c.facts = set()  # (field, value) this record states, for a copy of it to compare with
        copy_of = pctx if pctx is not None and attrs.get("isrelated") == "True" else None
        c.positionable = model_type in self.positionable
        c.accuracy = _first_text(fmap, "GpsHorizontalAccuracy")
        c.precision = _first_text(fmap, "Precision")
        c.origin = _first_text(fmap, "Origin")
        c.category = _first_text(fmap, "Category")
        c.source = pctx.source if pctx is not None else _first_text(fmap, "Source")  # 8.2 A1: the top-level Source
        c.affiliation = _first_text(fmap, "DeviceLocationAffiliation") or _first_text(fmap, "AccountLocationAffiliation")
        c.direction = None
        title_text, first_instant, has_time, duration, user_mapping = None, None, False, None, None
        time_rows = []  # written after the record's fields: an event-time fallback may mark one of them
        title_field, name_text = None, None
        for f in fields:
            if f.kind in B.MODEL_FIELD_KINDS:
                for i, o in enumerate(f.children):
                    c.container[o] = (f.name, f.kind, i)
                continue
            for v in f.real_values:
                if v.type == "TimeStamp":
                    st = stamps.get(v.body_path)
                    if st is None:
                        self.stats["timestamp_without_capture_row"] += 1
                        continue
                    pfmt = V.producer_format(v.attrs)
                    mismatch = V.format_mismatch(pfmt, st["offset_state"])
                    fpath = prefix + (f.name or "")
                    fixed = self.corr.get((uid, fpath, v.index))
                    eff, basis = self._effective(st["instant"], fixed[0] if fixed else None, self.offsets)
                    if eff is None and self.offsetless_zone and st["local_wall_time"] is not None:
                        # 4.1 rule 2: instant and wall time stay as captured; only the effective instant is decided
                        eff, moved = self._effective(self._zone_time(st["local_wall_time"], self.offsetless_zone), None,
                                                     self.offsets)
                        basis = "zone_and_clock" if moved == "clock_offset" else "zone_decision"
                    if fixed or basis in ("clock_offset", "zone_decision", "zone_and_clock"):
                        self.stats["effective_" + basis] += 1
                    c.facts.add((f.name, eff))
                    marks_t = ["format_mismatch"] if mismatch else []
                    if copy_of is not None and (f.name, eff) in copy_of.facts:
                        marks_t = marks_t + [SAME_AS_OWNER]
                    row = dict(
                        self._common(doc, ordinal, uid, root_uid, model_type, ds, dc, marks_t, "/" + v.body_path),
                        time_uid=uuid.uuid5(uid, v.body_path), body_path=v.body_path, field_name=f.name,
                        field_path=prefix + (f.name or ""), value_index=v.index, instant=st["instant"],
                        local_wall_time=st["local_wall_time"], original_text=st["original_text"],
                        formatted_text=st["formatted_text"], original_offset_minutes=st["original_offset_minutes"],
                        offset_state=st["offset_state"], producer_format=pfmt, format_mismatch=mismatch,
                        offset_present=V.offset_present(st["offset_state"]), effective_instant=eff,
                        instant_basis=basis, field_meaning=None, semantics=None,
                        is_event_time=False)
                    mk = self.m_time.get((model_type, f.name))
                    if mk:
                        row.update(mapping_version_id=mk[0], mapping_row_id=mk[1], interpretation_level=mk[2],
                                   is_event_time=mk[3])
                    cand = self.m_meaning.get((model_type, f.name))
                    if cand:
                        self._meaning(row, cand, fmap, model_type, ds, dc, st["offset_state"])
                    time_rows.append(row)
                    self.stats["time_values"] += 1
                    has_time = True
                    if c.first_time is None:
                        c.first_time = (eff, f.name)
                    if eff is not None and (first_instant is None or eff < first_instant):
                        first_instant = eff
                elif v.type == "String":
                    if v.text is None or v.text == "":
                        continue
                    sens = (model_type, f.name) in self.sensitive
                    fixed = self.corr.get((uid, prefix + (f.name or ""), v.index))
                    eff_text = fixed[0] if fixed else v.text  # search matches the effective text (10.3)
                    if fixed:
                        self.stats["effective_corrected_text"] += 1
                    c.facts.add((f.name, eff_text))
                    marks_x = [SAME_AS_OWNER] if copy_of is not None and (f.name, eff_text) in copy_of.facts else []
                    row = dict(
                        self._common(doc, ordinal, uid, root_uid, model_type, ds, dc, marks_x, "/" + v.body_path),
                        text_uid=uuid.uuid5(uid, "text/" + v.body_path), body_path=v.body_path, field_name=f.name,
                        field_path=prefix + (f.name or ""), value_index=v.index, value=v.text,
                        value_folded=F.fold(eff_text), effective_value=eff_text, is_sensitive=sens)
                    mk = self.m_text.get((model_type, f.name))
                    if mk:
                        row.update(mapping_version_id=mk[0], mapping_row_id=mk[1], interpretation_level=mk[2])
                    self.w.add("phone_texts", row)
                    self.stats["texts"] += 1
                    if title_text is None and not sens:
                        title_text, title_field = v.text, f.name
                    if name_text is None and not sens and f.name == "Name":
                        name_text = v.text
                elif v.type == "ModelDirections" and c.direction is None:
                    c.direction = v.text
                elif v.type == "TimeSpan" and duration is None:
                    duration = V.parse_timespan(v.text)[0]
                elif v.type == "DecodingSourceOptions" and user_mapping is None:
                    user_mapping = v.text
        fallback = self.m_time_fallback.get(model_type)
        if fallback and time_rows and not any(r["is_event_time"] for r in time_rows):
            # The type's event-time field is absent from this record: its first fallback field present (in the
            # mapping's order) is when it happened, under the fallback rule a person confirms (cf-phoneapps).
            for name in fallback[3]:
                hit = next((r for r in time_rows if r["field_name"] == name and r["field_path"] == prefix + name), None)
                if hit is not None:
                    hit.update(mapping_version_id=fallback[0], mapping_row_id=fallback[1],
                               interpretation_level=fallback[2], is_event_time=True)
                    self.stats["event_time_fallback"] += 1
                    break
        for row in time_rows:
            self.w.add("phone_time_values", row)
        if model_type == "Coordinate":
            self._coordinate(doc, ordinal, uid, root_uid, ds, dc, fmap, pctx)
        elif model_type == "Party" and pctx is not None:
            self._party(doc, ordinal, uid, ds, dc, fmap, pctx, container, stamps)
        elif model_type == "StreetAddress":
            self._address(doc, ordinal, uid, root_uid, ds, dc, fmap, pctx, container)
        elif model_type == "CellTower":
            self.w.add("phone_unplaced_records", dict(self._common(doc, ordinal, uid, root_uid, model_type, ds, dc),
                                                      reason="cell_identity_only"))
            self.stats["unplaced:cell_identity_only:CellTower"] += 1
        title = record_title(model_type, title_text, title_field, name_text)
        c.summary = dict(self._common(doc, ordinal, uid, root_uid, model_type, ds, dc),
                         parent_record_uid=pctx.uid if pctx else (ids.record_uid(self.ext, doc, parent)
                                                                  if parent is not None else None),
                         is_top_level=parent is None, title=title, first_instant=first_instant, has_time=has_time,
                         has_point=False, participant_count=0, direction=(c.direction or "").lower() or None,
                         duration_seconds=duration, user_mapping=user_mapping, source_index=attrs.get("source_index"),
                         file_id=attrs.get("file_id"))
        mk = self.m_record.get(model_type)
        if mk:
            c.summary.update(mapping_version_id=mk[0], mapping_row_id=mk[1], interpretation_level=mk[2])
        self.ctx[ordinal] = c
        self.subtree.append(c)
        self.stats["records"] += 1

    def _coordinate(self, doc, ordinal, uid, root_uid, ds, dc, fmap, pctx):
        owner = pctx  # the positioned record, or the Coordinate itself when top-level
        p = V.parse_coordinate(_first_text(fmap, "Latitude"), _first_text(fmap, "Longitude"),
                               _first_text(fmap, "Elevation"), _first_text(fmap, "GpsHorizontalAccuracy"),
                               owner.accuracy if owner else None, owner.precision if owner else None)
        rec_doc, rec_ord, rec_uid, rec_type = (owner.doc, owner.ordinal, owner.uid, owner.type) if owner else \
            (doc, ordinal, uid, "Coordinate")
        rec_ds, rec_dc = (owner.deleted_state, owner.decoding_confidence) if owner else (ds, dc)
        if not p["is_point"]:
            self.w.add("phone_unplaced_records", dict(self._common(rec_doc, rec_ord, rec_uid, root_uid, rec_type,
                                                                   rec_ds, rec_dc, p["flags"]),
                                                      reason=p["flags"][0]))
            self.stats["unplaced:%s:%s" % (p["flags"][0], rec_type)] += 1
            if owner:
                owner.point_problem = True
            return
        instant, time_field = (owner.first_time if owner and owner.first_time else (None, None))
        self.w.add("phone_location_points", dict(
            self._common(rec_doc, rec_ord, rec_uid, root_uid, rec_type, rec_ds, rec_dc, p["flags"]),
            point_uid=uuid.uuid5(uid, "point"), coordinate_record_uid=uid, lat=p["lat"], lon=p["lon"],
            lat_text=_first_text(fmap, "Latitude"), lon_text=_first_text(fmap, "Longitude"),
            elevation_m=p["elevation_m"], accuracy_m=p["accuracy_m"], accuracy_basis=p["accuracy_basis"],
            precision_text=p["precision_text"], source_kind=source_kind(owner.type if owner else None,
                                                                        owner.origin if owner else None,
                                                                        owner.category if owner else None),
            affiliation=owner.affiliation if owner else None, instant=instant, end_instant=None,
            time_field=time_field))
        self.stats["points"] += 1
        self.stats["points:%s" % rec_type] += 1
        if owner:
            owner.has_point = True

    def _party(self, doc, ordinal, uid, ds, dc, fmap, pctx, container, stamps):
        role_value = _first_text(fmap, "Role")
        owner_text = _first_text(fmap, "IsPhoneOwner")
        is_owner = V.parse_boolean(owner_text)
        cname = container[0] if container else None
        role, basis, flags = participant_role(pctx.type, cname, role_value, is_owner, pctx.direction)

        def party_time(name):
            for f in fmap.get(name, ()):
                for v in f.real_values:
                    st = stamps.get(v.body_path)
                    if st is not None:
                        return st["instant"]
            return None

        mk = self.m_party.get((pctx.type, cname, role_value)) or self.m_party.get((pctx.type, cname, "*"))
        if mk:
            role, basis = mk[3], "mapping"
        row = dict(
            self._common(pctx.doc, pctx.ordinal, pctx.uid, pctx.root_uid, pctx.type, ds, dc, flags),
            participation_uid=uuid.uuid5(uid, "participation"), party_record_uid=uid, container_field=cname,
            role=role, role_basis=basis, role_in_record=role_value, is_phone_owner=is_owner,
            identifier_raw=_first_text(fmap, "Identifier"), name_in_record=_first_text(fmap, "Name"),
            identity_key=None, date_read=party_time("DateRead"), date_delivered=party_time("DateDelivered"),
            date_played=party_time("DatePlayed"))
        if mk:
            row.update(mapping_version_id=mk[0], mapping_row_id=mk[1], interpretation_level=mk[2])
        ident = identifiers.classify(row["identifier_raw"], context={"app": pctx.source, "name_only": not row["identifier_raw"]},
                                     region=self.region[0], region_basis=self.region[1])
        if ident is not None:
            row.update(identity_key=ident.identity_key, identity_kind=ident.kind, identity_subkind=ident.subkind,
                       region_basis=ident.region_basis)
            self.stats["identities:%s" % ident.kind] += 1
            if ident.region_basis == "assumed_default":
                self.stats["numbers_assumed_region"] += 1
        self.w.add("phone_participations", row)
        self.stats["participations"] += 1
        pctx.summary["participant_count"] += 1

    def _address(self, doc, ordinal, uid, root_uid, ds, dc, fmap, pctx, container):
        parts = [_first_text(fmap, p) for p in ADDRESS_PARTS]
        joined = ", ".join(p for p in parts if p)
        if not joined:
            return
        owner = pctx
        rec = (owner.doc, owner.ordinal, owner.uid, owner.type) if owner else (doc, ordinal, uid, "StreetAddress")
        path = (owner.prefix + "%s[%d]" % (container[0], container[2])) if owner and container else "StreetAddress"
        self.w.add("phone_address_texts", dict(self._common(rec[0], rec[1], rec[2], root_uid, rec[3], ds, dc),
                                               address_uid=uuid.uuid5(uid, "address"), field_path=path,
                                               address_text=joined))
        self.stats["addresses"] += 1


# ---- orchestration ----------------------------------------------------------------------------------------------

def _stamps_for(conn, ext, doc, lo, hi):
    out = defaultdict(dict)
    for r in conn.execute(text(
            "SELECT owner_ordinal, body_path, instant, local_wall_time, original_text, formatted_text, "
            "original_offset_minutes, offset_state FROM phone_timestamps WHERE extraction_id = :e AND "
            "document_index = :d AND owner_kind = 'record' AND owner_ordinal BETWEEN :lo AND :hi"),
            {"e": ext, "d": doc, "lo": lo, "hi": hi}):
        m = r._mapping
        out[m["owner_ordinal"]][m["body_path"]] = dict(m)
    return out


def positionable_types(conn):
    """Types whose records are places (5.4): a Location without a Position is counted ``not_positionable``.
    CellTower is counted separately (``cell_identity_only``); other parents that sometimes carry a Coordinate
    (a message sharing a location, a search) are not places when they carry none."""
    return frozenset({"Location"})


def held_documents(conn, ext):
    """Documents whose latest reconciliation differs and whose differences no person has accepted
    (``accept_phone_reconciliation_difference``, 02 decision 37)."""
    from services.phone import corrections
    return [h["document_index"] for h in corrections.held_reconciliations(conn, ext) if h["accepted"] is None]


def interpret(conn, extraction_id, generation, sensitive=SENSITIVE_DEFAULT, marks=None, progress=None) -> dict:
    """Write generation ``generation`` of the generic rows for one extraction (no delete, no commit), stamped
    with the mapping ``marks`` when given. ``progress(records_done)`` is called after each batch."""
    meta = conn.execute(text("SELECT case_id FROM phone_extractions WHERE id = :e"), {"e": extraction_id}).one()
    it = Interpreter(conn, extraction_id, meta[0], generation, sensitive, positionable_types(conn), marks)
    rows = conn.execute(text(
        "SELECT document_index, ordinal, parent_ordinal, top_ordinal, model_type, body FROM phone_records "
        "WHERE extraction_id = :e ORDER BY document_index, ordinal").execution_options(
        stream_results=True, yield_per=BATCH), {"e": extraction_id})
    batch = []
    state = {"doc": None, "done": 0}

    def run(batch):
        groups = defaultdict(list)
        for row in batch:
            groups[row[0]].append(row[1])
        stamps = {d: _stamps_for(conn, extraction_id, d, min(o), max(o)) for d, o in groups.items()}
        for d, o, p, t, mt, body in batch:
            if (p is None or d != state["doc"]) and it.subtree:
                it.finish_subtree()
            state["doc"] = d
            it.record(d, o, p, t, mt, body, stamps[d].get(o, {}))
        state["done"] += len(batch)
        if progress is not None:
            progress(state["done"])

    # Timestamps are read per batch on a second statement while the record cursor stays open.
    for row in rows:
        batch.append(row)
        if len(batch) >= BATCH:
            run(batch)
            batch = []
    if batch:
        run(batch)
    it.finish_subtree()
    it.w.flush()
    out = dict(it.stats)
    out.update({"rows:%s" % k: v for k, v in it.w.counts.items()})
    return out


PURGE_BATCH = 20000


def purge_generations_before(engine, extraction_id, generation, batch=PURGE_BATCH) -> dict:
    """Delete rows of earlier generations after the swap has committed, in short paced transactions (5.7,
    decision 46). The read views show only the current generation, so nothing a reader sees changes; a purge
    cut short is finished by the next one (``sweep.purge_leftovers`` at worker start, or the next pass).

    Each batch resumes after the last row it deleted (a TID range scan, physical order), so a table is read
    about once per purge; a plain ``LIMIT`` scan would re-read every dead row of the earlier batches each time
    (most rows match, so the planner does not use the case index). A last plain pass catches any row the
    ordered walk passed over, so the result does not depend on scan order."""
    with engine.connect() as conn:
        case_id = conn.execute(text("SELECT case_id FROM phone_extractions WHERE id = :e"),
                               {"e": extraction_id}).scalar()
    where = "case_id = :c AND extraction_id = :e AND generation < :g"
    args = {"c": case_id, "e": extraction_id, "g": generation, "n": batch}
    deleted = {}
    for t in dict.fromkeys(GENERATION_TABLES):
        n, last = 0, "(0,0)"
        while True:
            started = time.monotonic()
            with engine.begin() as conn:
                conn.execute(text("SET LOCAL enable_seqscan = off"))  # take the TID range scan
                ctids = conn.execute(text(
                    "SELECT ctid::text FROM %s WHERE ctid > CAST(:last AS tid) AND %s LIMIT :n" % (t, where)),
                    dict(args, last=last)).scalars().all()
                if ctids:
                    conn.execute(text("DELETE FROM %s WHERE ctid = ANY(CAST(:ids AS tid[]))" % t), {"ids": ctids})
            n += len(ctids)
            pace(time.monotonic() - started)
            if len(ctids) < batch:
                break
            last = max(ctids, key=lambda c: tuple(int(x) for x in c.strip("()").split(",")))
        while True:  # anything the ordered walk did not reach
            with engine.begin() as conn:
                r = conn.execute(text("DELETE FROM %s WHERE ctid = ANY(ARRAY(SELECT ctid FROM %s WHERE %s LIMIT :n))"
                                      % (t, t, where)), args)
            n += r.rowcount
            if r.rowcount < batch:
                break
        deleted[t] = n
    return deleted



# ---- existing points: photo places stored before MEDIA_PLACE_KIND (followups m111723091510458) ----------------------

def reclassify_media_places(conn, case_id=None, apply=False) -> dict:
    """Points already written as a device position or app record whose Location says a photos app wrote it get the
    kind the writer gives them now (``source_kind`` above, the same category rule), and each changed phone's place
    observations are rebuilt by pattern of life. Dry run unless ``apply``; returns counts per case and kind."""
    cond = ("p.model_type = 'Location' AND p.source_kind <> :k AND t.extraction_id = p.extraction_id AND "
            "t.generation = p.generation AND t.record_uid = p.record_uid AND t.field_name = 'Category' AND "
            "t.value_index = 0 AND lower(btrim(t.value)) = ANY(:cats)" + (" AND p.case_id = CAST(:c AS uuid)" if case_id else ""))
    params = {"k": MEDIA_PLACE_KIND, "cats": sorted(MEDIA_CATEGORIES), "c": str(case_id) if case_id else None}
    rows = conn.execute(text(
        "SELECT p.case_id, p.extraction_id, p.source_kind, count(*) FROM phone_location_points p, phone_texts t WHERE "
        + cond + " GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"), params).fetchall()
    out = {"points": sum(int(r[3]) for r in rows), "by_case": {}, "applied": bool(apply), "rebuilt": {}}
    for r in rows:
        out["by_case"].setdefault(str(r[0]), {}).setdefault(r[2], 0)
        out["by_case"][str(r[0])][r[2]] += int(r[3])
    if not apply or not rows:
        return out
    conn.execute(text("UPDATE phone_location_points p SET source_kind = :k FROM phone_texts t WHERE " + cond), params)
    from services.pattern_of_life import places
    for ext in sorted({str(r[1]) for r in rows}):
        st = places.build(conn, ext)
        out["rebuilt"][ext] = {k: v for k, v in st.items() if k.startswith(("media:", "observations:"))}
    return out
