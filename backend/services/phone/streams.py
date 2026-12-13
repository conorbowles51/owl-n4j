"""The one query for communication events (docs/cellebrite/03 sections 3.1, 4.5, 4.7; D-1, D-4).

Every screen that lists messages, calls, emails, voicemail or group activity (Conversations, the Timeline lens,
the Search pivot, Export, Graph edge detail, People counts) calls these functions with the same ``StreamFilter``;
no screen writes its own join, so the same question gives the same count everywhere (A3).

- ``index_comm_events``: the exact total under the filter, per-day counts in the display zone, the count with no
  time, the copies collapsed, and a snapshot token.
- ``window_comm_events``: rows of one day (or the no-time group) by offset within that day, against the same
  snapshot. The offset is bounded by one day's count, so deep scrolling never scans earlier days.
- ``locate_comm_event``: the day and offset of one event, so any screen can open a stream at it.

Rules carried here:

- **Rows without time are never dropped** (3.1 rule 5): they form the ``No time recorded`` group, counted in every
  total; newest first puts the group first.
- **Both sides of a call.** A party row with role ``owner_implicit`` (02 fills it when the record names no owner
  party) and a party marked as the phone's owner with no identifier both stand for the phone's owner, so a
  participant filter on the owner's number finds them (C-4; the cause of v1's one-call defect).
- **Copies** (3.4): with ``collapse_copies`` one row per ``dup_group_uid`` among the matching copies (the copy with
  the most fields filled, then the lowest record id), and ``copies`` lists every copy. ``Show every copy`` lists
  each record.
- Sort is by instant then ``event_uid`` (3.2), so equal times keep one order on every screen and reload.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlalchemy import text

from services.phone import attachment_absence as AB

from services.phone import fold as F
from services.phone import labels as L
from services.phone import replies as R
from services.phone import time_display as T
from services.phone.filters import StreamFilter, snapshot
from services.phone.ids import phone_ids

WINDOW_MAX = 1000
FULL_LOAD_ROWS = 5000  # D-2, settled from 03 section 20.3: see 03 section 19
SENDER_SQL = "(p.role IN ('sender','caller','author','original_sender') OR p.implied_role IN ('sender','caller'))"
RECIPIENT_SQL = "(p.role IN ('recipient','cc','bcc','callee') OR p.implied_role IN ('recipient','callee'))"
# the party that sent this copy (not the original author of a forwarded message): directions are counted by it
ACTUAL_SENDER_SQL = "(p.role IN ('sender','caller','author') OR p.implied_role IN ('sender','caller'))"
# A participant key that stands for the owner of each phone in scope (07 J-3 "Between A and B" with one person).
PHONE_OWNER = "owner:this-phone"
# How full a copy is: Conversations shows the fullest copy of each group (3.4)
POPULATED_SQL = ("(ev.body IS NOT NULL)::int + (ev.subject IS NOT NULL)::int + (ev.app IS NOT NULL)::int + "
                 "(ev.sort_instant IS NOT NULL)::int + (ev.thread_key IS NOT NULL)::int + "
                 "(ev.call_duration_s IS NOT NULL)::int + (ev.status IS NOT NULL)::int")
PARTY_KEY_SQL = ("coalesce(p.identity_key, CASE WHEN p.role = 'owner_implicit' OR p.is_phone_owner IS TRUE "
                 "THEN ok.k END)")
CALL_STATUS = {"established": "answered", "missed": "missed", "rejected": "declined", "canceled": "cancelled",
               "cancelled": "cancelled", "busyline": "busy", "voicemail": "went to voicemail",
               "notestablishedunknownreason": "not connected", "unknown": "status not recorded"}
GROUP_CHAT_TYPES = ("Group", "Broadcast")
NO_THREAD_PREFIX = "none:"
NO_THREAD_TITLE = "Not in a conversation"


class StaleSnapshot(Exception):
    """A window asked for under a snapshot that no longer matches (3.1 rule 3): HTTP 409 ``stale_snapshot``."""


class NotInCase(LookupError):
    pass


# ---- zone ----------------------------------------------------------------------------------------------------------

USUAL_ZONES = ("America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "America/Anchorage",
               "Pacific/Honolulu", "America/Puerto_Rico")


def _count(n: int, one: str, many: str) -> str:
    return "%d %s" % (n, one if n == 1 else many)


def propose_zone(zones) -> dict:
    """The zone Loupe proposes for a case no one has set, from each active phone's own zone as its report states it
    (``None`` when the report states none). Zones with the same everyday name count together (Detroit and New York
    are both Eastern Time); the name most phones state wins and its most common zone is proposed. Phones that state
    no zone, or one Loupe does not recognise, are counted and said. A tie between names proposes nothing: UTC, with
    the reason. Analysis software's own zone (``examiner_zone``) is never used: it says where the report was made,
    not where the phone was."""
    zones = list(zones)
    total = len(zones)
    valid = [z for z in zones if z and T.valid_zone(z)]
    unknown = sum(1 for z in zones if z and not T.valid_zone(z))
    none = sum(1 for z in zones if not z)
    families: dict = defaultdict(list)
    for z in valid:
        families[T.zone_name(z)].append(z)
    ranked = sorted(families.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    if not ranked:
        note = None
        if unknown:
            note = "The time zone in the report is not one Loupe recognises. Times are shown in UTC."
        elif total:
            note = ("No phone report states a time zone. Times are shown in UTC until someone chooses the case "
                    "time zone.")
        return {"name": "UTC", "basis": "utc_default", "note": note, "confirmed": False, "proposal": None}
    if len(ranked) > 1 and len(ranked[0][1]) == len(ranked[1][1]):
        said = " and ".join("%s on %s" % (name, _count(len(zs), "phone", "phones")) for name, zs in ranked)
        return {"name": "UTC", "basis": "utc_default", "confirmed": False, "proposal": None,
                "note": "The phones' reports state different time zones (%s). Times are shown in UTC until someone "
                        "chooses the case time zone." % said}
    family, members = ranked[0]
    # a tie inside one name goes to the zone people usually mean by it (New York over Detroit for Eastern Time)
    zone = sorted(set(members), key=lambda z: (-members.count(z), z not in USUAL_ZONES, z))[0]
    parts = ["%d of %d %s %s" % (len(members), total, "phone states" if total == 1 else "phones state", family)]
    for name, zs in ranked[1:]:
        parts.append("%d %s %s" % (len(zs), "states" if len(zs) == 1 else "state", name))
    if none:
        parts.append("%d %s no time zone" % (none, "states" if none == 1 else "state"))
    if unknown:
        parts.append("%d %s a zone Loupe does not recognise" % (unknown, "states" if unknown == 1 else "state"))
    words = ("Proposed from the phones' reports: %s. Confirm it or choose another." % "; ".join(parts) if total > 1
             else "Proposed from the phone's report, which states %s. Confirm it or choose another." % family)
    return {"name": zone, "basis": "proposed_from_reports", "note": words, "confirmed": False,
            "proposal": {"zone": zone, "family": family, "phones": total, "agree": len(members), "none": none,
                         "unknown": unknown, "others": [{"name": n, "phones": len(zs)} for n, zs in ranked[1:]]}}


def case_zone(conn, case_id) -> dict:
    """The zone the case's phone times are shown in. Inside a phone screen request (``view_zone.viewer_scope``) by a
    person who chose their own view zone: that zone, basis ``own_view``, with the case's zone under ``case``.
    Otherwise the case time zone (``the_case_zone``)."""
    from services.phone import view_zone
    own = view_zone.active_own_zone(conn, case_id)
    case = the_case_zone(conn, case_id)
    if own and T.valid_zone(own) and own != case["name"]:
        return {"name": own, "basis": "own_view", "confirmed": True, "proposal": None, "case": case,
                "note": "Your own choice, just for you. The case's time zone is %s." % T.zone_name(case["name"])}
    return case


def the_case_zone(conn, case_id) -> dict:
    """The case time zone (4.6): the zone a person chose for the case; else the one proposed from the phones' reports
    (``propose_zone``), marked unconfirmed with where it came from; else UTC with the reason."""
    z = conn.execute(text("SELECT time_zone FROM case_display_settings WHERE case_id = :c"), {"c": case_id}).scalar()
    if z:
        return {"name": z, "basis": "case_setting", "note": None, "confirmed": True, "proposal": None}
    return propose_zone(r[0] for r in conn.execute(text(
        "SELECT device_zone FROM pv_extraction WHERE case_id = :c AND standing = 'active'"), {"c": case_id}))


def resolve_zone(conn, f: StreamFilter) -> dict:
    """The zone a list is shown in (3.2): phone, case or UTC, with its basis and any fallback stated."""
    mode = f.zone.mode
    if mode == "utc":
        out = {"name": "UTC", "basis": "chosen_utc", "note": None}
    elif mode == "phone":
        phone = f.zone.phone or (f.phones[0] if len(f.phones) == 1 else None)
        row = conn.execute(text(
            "SELECT device_zone, device_zone_basis FROM pv_extraction WHERE extraction_id = CAST(:e AS uuid) AND "
            "case_id = :c"), {"e": phone, "c": f.case_id}).first() if phone else None
        if row and row.device_zone:
            out = {"name": row.device_zone, "basis": row.device_zone_basis or "device_metadata", "note": None}
        else:
            out = case_zone(conn, f.case_id)
            out["note"] = "This phone's time zone is not stated in the report. Times are shown in the case time zone."
    else:
        out = case_zone(conn, f.case_id)
    if not T.valid_zone(out["name"]):
        # The report's zone text is kept as written when it is not a zone name (capture flag
        # device_zone_not_a_zone_name); the list is shown in UTC and says so, as thread documents do.
        out = {"name": "UTC", "basis": "utc_default",
               "note": "The time zone in the report is not one Loupe recognises. Times are shown in UTC."}
    out["mode"] = mode
    out["display_name"] = T.zone_name(out["name"])
    return out


# ---- the filter as SQL ---------------------------------------------------------------------------------------------

def _person_keys(conn, case_id, keys) -> dict:
    """``{key: [every key linked to the same person]}`` for ``expand_person_identities``."""
    out = {k: [k] for k in keys}
    for r in conn.execute(text(
            "SELECT a.identity_key AS k, array_agg(DISTINCT b.identity_key) AS ks FROM pv_identity a JOIN pv_identity b "
            "ON b.case_id = a.case_id AND b.person_id = a.person_id WHERE a.case_id = :c AND a.person_id IS NOT NULL "
            "AND a.identity_key = ANY(:k) GROUP BY a.identity_key"), {"c": case_id, "k": list(keys)}):
        out[r.k] = sorted(set(r.ks) | {r.k})
    return out


class Query:
    """The WHERE clause and parameters of one ``StreamFilter`` over ``phone_comm_events ev`` at the current generation
    of active phones (the rows ``pv_comm_event`` returns), with ``ok`` the owner key of each phone."""

    def __init__(self, conn, f: StreamFilter, owner_keys: dict):
        self.conn, self.f, self.owner_keys = conn, f, owner_keys
        self.params = {"case": f.case_id,
                       "oe": [e for e in owner_keys if owner_keys[e]],
                       "ok": [owner_keys[e][0] for e in owner_keys if owner_keys[e]]}
        self.where = ["ev.case_id = :case"]
        self._n = 0
        self._build()

    def _p(self, value):
        self._n += 1
        name = "p%d" % self._n
        self.params[name] = value
        return ":" + name

    FROM = ("phone_comm_events ev "
            "JOIN phone_interpretation_state st ON st.extraction_id = ev.extraction_id AND st.generation = ev.generation "
            "JOIN phone_extractions e ON e.id = ev.extraction_id AND e.standing = 'active' "
            "LEFT JOIN unnest(CAST(:oe AS uuid[]), CAST(:ok AS text[])) AS ok(e, k) ON ok.e = ev.extraction_id")

    def party(self, keys, side=None):
        cond = {"s": SENDER_SQL, "r": RECIPIENT_SQL, "a": ACTUAL_SENDER_SQL, None: "true"}[side]
        keys = list(keys)
        match = "%s = ANY(CAST(%s AS text[]))" % (PARTY_KEY_SQL, self._p([k for k in keys if k != PHONE_OWNER]))
        if PHONE_OWNER in keys:  # each phone's own owner (07 J-3: Between A and B, B the owner of the phone)
            # on a phone with no known owner key, the report's own IsPhoneOwner mark still names the owner's part
            match = "(%s OR %s = ok.k OR (ok.k IS NULL AND p.is_phone_owner))" % (match, PARTY_KEY_SQL)
        return ("EXISTS (SELECT 1 FROM phone_participations p WHERE p.record_uid = ev.record_uid AND "
                "p.generation = ev.generation AND %s AND %s)" % (cond, match))

    def is_group(self):
        return ("(EXISTS (SELECT 1 FROM phone_threads t WHERE t.thread_key = ev.thread_key AND t.generation = "
                "ev.generation AND t.chat_type IN ('Group','Broadcast')) OR (SELECT count(DISTINCT %s) FROM "
                "phone_participations p WHERE p.record_uid = ev.record_uid AND p.generation = ev.generation) > 2)"
                % PARTY_KEY_SQL)

    def member(self, keys):
        keys = list(keys)
        # every conversation on a phone is its owner's; a phone with no known owner key is not left out
        own = " OR ok.k IS NULL OR ok.k = ANY(t.party_identity_keys)" if PHONE_OWNER in keys else ""
        return "(%s OR EXISTS (SELECT 1 FROM phone_threads t WHERE t.thread_key = ev.thread_key AND t.generation = " \
               "ev.generation AND (t.party_identity_keys && CAST(%s AS text[])%s)))" % (
                   self.party(keys), self._p([k for k in keys if k != PHONE_OWNER]), own)

    def _build(self):
        f, w = self.f, self.where
        if f.phones:
            w.append("ev.extraction_id = ANY(CAST(%s AS uuid[]))" % self._p(f.phones))
        if f.threads:
            # "none:<phone>" is the pseudo-thread of a phone's events that sit in no conversation (thread_list).
            keys = [t for t in f.threads if not t.startswith(NO_THREAD_PREFIX)]
            if f.with_calls and keys:
                # pd-chat B: a one-to-one chat's calls with the same person on the same phone, as slim lines
                keys = keys + [k for k in calls_for_threads(self.conn, f.case_id, keys, self.owner_keys) if k not in keys]
            loose = [t[len(NO_THREAD_PREFIX):] for t in f.threads if t.startswith(NO_THREAD_PREFIX)]
            parts = []
            if keys:
                parts.append("ev.thread_key = ANY(CAST(%s AS text[]))" % self._p(keys))
            if loose:
                parts.append("(ev.thread_key IS NULL AND ev.extraction_id = ANY(CAST(%s AS uuid[])))"
                             % self._p(phone_ids(loose)))
            w.append("(%s)" % " OR ".join(parts))
        if f.selection:  # the records frozen in a selection of this case, read once and hash-joined
            w.append("ev.record_uid IN (SELECT CAST(unnest(s.record_uids) AS uuid) FROM phone_selections s WHERE "
                     "s.id = CAST(%s AS uuid) AND s.case_id = CAST(%s AS uuid))" % (self._p(f.selection),
                                                                                    self._p(f.case_id)))
        if f.apps:
            w.append(choice_sql("app", f.apps, self._p))
        if f.kinds:
            w.append("ev.kind = ANY(CAST(%s AS text[]))" % self._p(list(f.kinds)))
        if f.directions:
            w.append("ev.direction = ANY(CAST(%s AS text[]))" % self._p(list(f.directions)))
        if f.deleted_states:
            w.append(choice_sql("deleted_state", f.deleted_states, self._p))
        if f.call_statuses:
            w.append(choice_sql("call_status", f.call_statuses, self._p))
        dated = []
        if f.from_instant:
            dated.append("ev.sort_instant >= %s" % self._p(f.from_instant))
        if f.to_instant:
            dated.append("ev.sort_instant <= %s" % self._p(f.to_instant))
        if dated:
            w.append("((%s)%s)" % (" AND ".join(dated), " OR ev.sort_instant IS NULL" if f.include_no_time else ""))
        elif not f.include_no_time:
            w.append("ev.sort_instant IS NOT NULL")
        self._flags()
        if f.text.query.strip():
            if f.text.exact_characters:
                q = F.fold(f.text.query, exact=True)
                cond = "position(%s in lower(t.effective_value)) > 0" % self._p(q)
            else:
                q = F.fold(f.text.query)
                cond = "t.value_folded LIKE %s" % self._p("%" + q.replace("\\", "\\\\").replace("%", "\\%")
                                                           .replace("_", "\\_") + "%")
                # a phone number typed any way also finds it stored any way (search/number_words.py)
                from services.search import number_words
                number = number_words.sql("t.value_folded", f.text.query, self._p)
                if number:
                    cond = "(%s OR %s)" % (cond, number)
            if q:
                # the record's own text, or a child record's text (an attachment's name): two index lookups per
                # event; as one OR the child lookup ran once per event and text pair (1,050 ms -> 66 ms measured on
                # the synthetic phones, same counts)
                own = ("EXISTS (SELECT 1 FROM phone_texts t WHERE t.extraction_id = ev.extraction_id AND "
                       "t.generation = ev.generation AND t.record_uid = ev.record_uid AND NOT t.is_sensitive AND %s) OR EXISTS (SELECT 1 "
                       "FROM phone_record_summaries s JOIN phone_texts t ON t.record_uid = s.record_uid WHERE "
                       "s.parent_record_uid = ev.record_uid AND s.generation = ev.generation AND t.extraction_id = "
                       "ev.extraction_id AND t.generation = ev.generation AND NOT t.is_sensitive AND %s)" % (cond, cond))
                tr_cond = None
                if f.text.translations:
                    tr_cond = (("position(%s in lower(coalesce(tr.corrected_text, tr.text))) > 0" % self._p(q))
                               if f.text.exact_characters else
                               ("coalesce(tr.corrected_text_folded, tr.text_folded) LIKE %s" % self._p(
                                   "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")))
                    own = "%s OR EXISTS (SELECT 1 FROM phone_translations tr WHERE %s AND %s)" % (
                        own, TRANSLATION_OF_EV_SQL, tr_cond)
                w.append("(%s)" % own)
                if not f.text.exact_characters:
                    # The records whose text (or a child's text) matches, from the text indexes, so the query starts
                    # at the matches through ix_phone_comm_events_record instead of testing every event of every
                    # phone against them. Only a necessary condition, wider than the two tests above (any generation),
                    # so what matches is unchanged. Phone reference 1, 14 phones, "dinner": the counts read 38,000
                    # pages and took 9.5 s without it (the plan in LX-PHONESEARCH-STATUS.md).
                    more = ""
                    if tr_cond:
                        # the messages whose English holds the words, from the case's translations (wider than the
                        # test above: any translation, current or not), in the same one list: an OR of two lists
                        # made Postgres test every event of every phone (Phone reference 1, "Lucia": 0.2 s -> 1.7 s)
                        more = (" UNION ALL SELECT ce.record_uid FROM phone_translations tr JOIN phone_comm_events ce ON "
                                "ce.event_uid = tr.source_key AND ce.case_id = tr.case_id WHERE tr.case_id = CAST(:case "
                                "AS uuid) AND tr.source_type = 'message' AND tr.state = 'done' AND %s" % tr_cond)
                    w.append("ev.record_uid IN (SELECT t.record_uid FROM phone_texts t WHERE t.case_id = CAST(:case AS uuid) "
                             "AND NOT t.is_sensitive AND %s UNION ALL SELECT s.parent_record_uid FROM phone_texts t "
                             "JOIN phone_record_summaries s ON s.record_uid = t.record_uid WHERE t.case_id = CAST(:case AS uuid) "
                             "AND NOT t.is_sensitive AND s.parent_record_uid IS NOT NULL AND %s%s)" % (cond, cond, more))
        self._participants()
        if f.significant_only:
            from services.phone import significant
            keys = significant.identity_keys(self.conn, f.case_id)
            self.where.append(self.party(keys) if keys else "false")

    def _flags(self):
        fl, w = self.f.flags, self.where

        def tri(value, cond):
            if value is True:
                w.append(cond)
            elif value is False:
                w.append("NOT %s" % cond)

        tri(fl.carved, "false")  # no production marks carving yet (02 section 12.2: is_carved false)
        tri(fl.unreadable, "EXISTS (SELECT 1 FROM phone_record_summaries s WHERE s.parent_record_uid = ev.record_uid "
                           "AND s.generation = ev.generation AND s.model_type = 'ScrambledMessageData')")
        tri(fl.synced, "EXISTS (SELECT 1 FROM phone_record_summaries s WHERE s.record_uid = ev.record_uid AND "
                       "s.generation = ev.generation AND lower(coalesce(s.user_mapping, '')) LIKE 'sync%')")
        # Two lookups by key: as one OR, Postgres compared each event with the phone's every file reference and did
        # not finish in 120 s on 4,902 events and 17,203 references (measured 5 Nov). A jump target to another record
        # is not a file (media.thread_attachments): 15,666 of those references, on calls and messages with nothing
        # attached.
        tri(fl.has_attachment, "(EXISTS (SELECT 1 FROM phone_file_references r WHERE r.extraction_id = ev.extraction_id "
                               "AND r.document_index = ev.document_index AND r.record_ordinal = ev.ordinal AND "
                               "r.resolution <> 'model') OR EXISTS (SELECT 1 FROM phone_record_summaries s JOIN "
                               "phone_file_references r ON r.extraction_id = ev.extraction_id AND r.document_index = "
                               "ev.document_index AND r.record_ordinal = s.ordinal WHERE s.parent_record_uid = "
                               "ev.record_uid AND s.generation = ev.generation AND r.resolution <> 'model'))")

    def _participants(self):
        f = self.f
        if not f.participants:
            self.between_groups = None
            return
        expand = _person_keys(self.conn, f.case_id, f.participants) if f.expand_person_identities else \
            {k: [k] for k in f.participants}
        sets = [expand[k] for k in f.participants]
        mode, w = f.participant_mode, self.where
        self.between_groups = None
        if mode == "any":
            w.append(self.party(sorted({k for s in sets for k in s})))
        elif mode == "all":
            w.extend(self.party(s) for s in sets)
        elif mode == "sent_by":
            w.append(self.party(sets[0], "s"))
            if len(sets) == 2:
                w.append(self.party(sets[1], "r"))
        elif mode == "sent_to":
            w.append(self.party(sets[0], "r"))
            if len(sets) == 2:
                w.append(self.party(sets[1], "s"))
        else:  # between
            a, b = sets
            direct = "((%s AND %s) OR (%s AND %s))" % (self.party(a, "s"), self.party(b, "r"), self.party(b, "s"),
                                                       self.party(a, "r"))
            group = "((%s AND %s) OR (%s AND %s))" % (self.party(a, "s"), self.member(b), self.party(b, "s"),
                                                      self.member(a))
            if f.group_scope == "direct":
                self.between_index = len(w)
                w.append("(%s AND NOT %s)" % (direct, self.is_group()))
                self.between_groups = "(%s AND %s)" % (group, self.is_group())
            else:
                w.append("((%s AND NOT %s) OR (%s AND %s))" % (direct, self.is_group(), group, self.is_group()))

    def where_sql(self, extra=()):
        return " AND ".join(list(self.where) + list(extra))

    def matched_sql(self, extra=(), columns=()):
        """Matching events with the copy rank and count (3.4); ``columns``: more ``expr AS name`` items computed per
        row before the copies are ranked."""
        populated = POPULATED_SQL
        grp = "coalesce(ev.extraction_id::text || ':' || ev.dup_group_uid, ev.event_uid::text)"
        cols = "".join("%s, " % c for c in columns)
        return ("SELECT ev.*, %srow_number() OVER (PARTITION BY %s ORDER BY %s DESC, ev.record_uid) AS copy_rank, "
                "count(*) OVER (PARTITION BY %s) AS copy_count FROM %s WHERE %s"
                % (cols, grp, populated, grp, self.FROM, self.where_sql(extra)))


# A choice of values of one event column; None chooses "not recorded" (NULL, and for a call's outcome an empty
# status too, as reports write both). The lists' filter and the counts of pd-facts build the same condition here.
BLANK_IS_NONE = ("call_status",)


# The translation a message is matched by: the latest finished one (finished_at, then id, as Search orders them) of
# the message's text in effect now, and only one that translated it; a person's correction is what is matched.
TRANSLATION_OF_EV_SQL = (
    "tr.case_id = ev.case_id AND tr.source_type = 'message' AND tr.source_key = ev.event_uid AND tr.state = 'done' AND "
    "tr.outcome = 'translated' AND tr.source_sha256 = encode(sha256(convert_to(coalesce(ev.body, ''), 'UTF8')), 'hex') "
    "AND NOT EXISTS (SELECT 1 FROM phone_translations t2 WHERE t2.case_id = tr.case_id AND t2.source_type = 'message' "
    "AND t2.source_key = tr.source_key AND t2.state = 'done' AND (t2.finished_at > tr.finished_at OR (t2.finished_at = "
    "tr.finished_at AND t2.id < tr.id)))")


def choice_sql(column, values, p) -> str:
    named = [v for v in values if v is not None]
    parts = ["ev.%s = ANY(CAST(%s AS text[]))" % (column, p(named))] if named else []
    if None in values:
        parts.append("ev.%s IS NULL" % column if column not in BLANK_IS_NONE else
                     "coalesce(ev.%s, '') = ''" % column)
    return "(%s)" % " OR ".join(parts)


def _query(conn, f, ctx=None):
    ctx = ctx or L.LabelContext(conn, f.case_id, f.names.mode)
    return Query(conn, f, {e: o["keys"] for e, o in ctx.owners.items()}), ctx


def _shown(f):
    return "copy_rank = 1" if f.collapse_copies else "true"


def limits_for(conn, f: StreamFilter) -> list:
    """A phone in scope that is still being read, failed or was only partly read (3.8, 4.2)."""
    rows = conn.execute(text(
        "SELECT extraction_id, state FROM pv_extraction WHERE case_id = :c AND standing = 'active' AND state <> "
        "'ingested'" + (" AND extraction_id = ANY(CAST(:p AS uuid[]))" if f.phones else "")),
        {"c": f.case_id, "p": f.phones}).fetchall()
    out = _owner_unknown_limits(conn, f)
    if not rows:
        return out
    from services.phone import readings
    names = readings.phone_labels(conn, f.case_id)
    for ext, state in rows:
        label = names.get(str(ext), "A phone")
        msg = ("%s's report could only be partly read. Results from %s are incomplete. See Phone summary."
               % (label, label)) if state in ("partial", "failed") else \
            "%s is still being read. Results will be incomplete until it finishes." % label
        out.append({"kind": "phone_incomplete", "phone": str(ext), "state": state, "shown": None, "total": None,
                    "message": msg})
    return out


def _owner_unknown_limits(conn, f: StreamFilter) -> list:
    """When the filter names "the owner of each phone", a phone in scope with no known owner is named: there, only
    the parts the report itself marks as the owner's (IsPhoneOwner) can count."""
    if PHONE_OWNER not in (f.participants or []):
        return []
    ctx = L.LabelContext(conn, f.case_id, f.names.mode)
    phones = [str(r[0]) for r in conn.execute(text(
        "SELECT id FROM phone_extractions WHERE case_id = :c AND standing = 'active'" +
        (" AND id = ANY(CAST(:p AS uuid[]))" if f.phones else "") + " ORDER BY created_at, id"),
        {"c": f.case_id, "p": f.phones})]
    known = {str(e) for e, o in ctx.owners.items() if o.get("keys")}
    from services.phone import readings
    names = readings.phone_labels(conn, f.case_id)
    return [{"kind": "owner_unknown", "phone": p, "state": None, "shown": None, "total": None,
             "message": "No owner is known for %s. There, only the parts its report marks as the owner's count as "
                        "the owner's; set the owner on the phone summary to count the rest." % names.get(p, "a phone")}
            for p in phones if p not in known]


def shown_count(conn, f: StreamFilter) -> int:
    """How many rows the list under ``f`` shows (copies collapsed when the filter collapses them): the number a
    count elsewhere must equal when it links to that list."""
    q, _ = _query(conn, f)
    return int(conn.execute(text("WITH m AS (%s) SELECT count(*) FROM m WHERE %s" % (q.matched_sql(), _shown(f))),
                            q.params).scalar() or 0)


DELETED_STATES = ("Deleted", "Trash")


def shown_counts(conn, f: StreamFilter, weeks=(), ctx=None) -> dict:
    """``shown_count`` for several lists at once, in two reads: ``apps`` maps each app (None for "App not recorded")
    to the count under ``f`` with only that app chosen, ``deleted`` is the count with ``DELETED_STATES`` chosen, and
    ``weeks`` holds the count for each ``(from_instant, to_instant)`` pair with "only those with a time" on.

    Each is the same number ``shown_count`` gives for that filter. Ranking copies (3.4) keeps one row per copy group
    among the rows a filter matches, so a collapsed count is the number of distinct copy groups among them, and each
    extra choice is the same condition ``Query`` writes for it. The Phone summary asked ``shown_count`` once per app,
    once per busiest week and once for the deleted, each a ranked read of the phone's every event (15 reads, about 4 s
    each at load 80, on the largest phone of the walked case)."""
    if f.apps or f.deleted_states or f.from_instant or f.to_instant:
        raise ValueError("shown_counts adds the app, deletion and time choices itself; the base filter has none")
    q, _ = _query(conn, f, ctx)
    n = ("count(DISTINCT coalesce(ev.extraction_id::text || ':' || ev.dup_group_uid, ev.event_uid::text))%s"
         if f.collapse_copies else "count(*)%s")
    apps = {r[0]: int(r[1]) for r in conn.execute(text(
        "SELECT ev.app, %s FROM %s WHERE %s GROUP BY ev.app" % (n % "", q.FROM, q.where_sql())), q.params)}
    params = dict(q.params, ps_deleted=list(DELETED_STATES))
    cols = [n % " FILTER (WHERE ev.deleted_state = ANY(CAST(:ps_deleted AS text[])))"]
    for i, (start, end) in enumerate(weeks):
        g = StreamFilter.model_validate({"case_id": f.case_id, "from_instant": start, "to_instant": end})
        params["ps_from%d" % i], params["ps_to%d" % i] = g.from_instant, g.to_instant
        cols.append(n % (" FILTER (WHERE ev.sort_instant >= :ps_from%d AND ev.sort_instant <= :ps_to%d)" % (i, i)))
    row = conn.execute(text("SELECT %s FROM %s WHERE %s" % (", ".join(cols), q.FROM, q.where_sql())), params).one()
    return {"apps": apps, "deleted": int(row[0]), "weeks": [int(v) for v in row[1:]]}


# ---- index ---------------------------------------------------------------------------------------------------------

def index_comm_events(conn, f: StreamFilter) -> dict:
    """Envelope (4.2) with ``items: [{day, count, offsets}]`` in the display zone, ``no_time_count``, ``zone`` and,
    for ``between`` under ``direct``, ``group_totals``."""
    q, _ = _query(conn, f)
    zone = resolve_zone(conn, f)
    q.params["zone"] = "UTC" if T.is_utc(zone["name"]) else zone["name"]
    rows = conn.execute(text(
        "WITH m AS (%s) SELECT CASE WHEN sort_instant IS NULL THEN NULL ELSE ((CASE WHEN sort_instant < TIMESTAMPTZ '0001-01-02 00:00Z' THEN TIMESTAMP '0001-01-01' WHEN sort_instant >= TIMESTAMPTZ '9999-12-30 00:00Z' THEN TIMESTAMP '9999-12-31' ELSE sort_instant AT TIME ZONE :zone END))::date "
        "END AS day, count(*) FILTER (WHERE %s) AS n, count(*) FILTER (WHERE %s AND kind = 'call') AS calls, "
        "count(*) FILTER (WHERE %s AND kind = 'message') AS messages, count(*) AS records FROM m GROUP BY 1"
        % (q.matched_sql(), _shown(f), _shown(f), _shown(f))), q.params).fetchall()
    phones = conn.execute(text("WITH m AS (%s) SELECT count(DISTINCT extraction_id) FROM m WHERE %s"
                               % (q.matched_sql(), _shown(f))), q.params).scalar()
    days = sorted(((r.day, int(r.n)) for r in rows if r.day is not None and r.n), key=lambda x: x[0],
                  reverse=f.sort == "newest_first")
    no_time = sum(int(r.n) for r in rows if r.day is None)
    events = sum(int(r.n) for r in rows)
    records = sum(int(r.records) for r in rows)
    calls = sum(int(r.calls) for r in rows)
    out = envelope(conn, f, counts={"events": events, "records": records, "collapsed_copies": records - events,
                                    "no_time": no_time, "calls": calls,
                                    "messages": sum(int(r.messages) for r in rows),
                                    "phones": int(phones or 0)},
                   items=[{"day": d.isoformat(), "count": n, "offsets": T.day_offsets(d, zone["name"]),
                           "header": T.format_day_header(d), "zone_label": T.zone_label(d, zone["name"])}
                          for d, n in days])
    out["no_time_count"] = no_time
    out["zone"] = {"name": zone["name"], "label": zone["display_name"], "basis": zone["basis"], "mode": zone["mode"],
                   "note": zone["note"]}
    out["full_load_rows"] = FULL_LOAD_ROWS
    out["no_time_position"] = "first" if f.sort == "newest_first" else "last"
    out["sort"] = f.sort
    if q.between_groups:
        g = conn.execute(text("SELECT count(*) AS events, count(DISTINCT ev.thread_key) AS threads FROM %s WHERE %s"
                              % (q.FROM, " AND ".join([w for i, w in enumerate(q.where) if i != q.between_index] +
                                                       [q.between_groups]))), q.params).first()
        out["group_totals"] = {"threads": int(g.threads), "events": int(g.events)}
    return out


def app_counts(conn, f: StreamFilter) -> dict:
    """Every app in scope with its count (03 section 6.4), under the whole filter except the apps themselves, so
    choosing one app leaves the others on offer. ``app`` null is the events whose report names no app."""
    g = f.model_copy(update={"apps": [], "threads": []})
    q, _ = _query(conn, g)
    # Each app's count is what choosing that app alone lists. Copies are ranked across apps, so an SMS and its app copy
    # count once in each app they sit in, not under whichever copy ranked first. The total comes from the index.
    n = ("count(DISTINCT coalesce(extraction_id::text || ':' || dup_group_uid, event_uid::text))" if g.collapse_copies
         else "count(*)")
    rows = conn.execute(text("WITH m AS (%s) SELECT app, %s AS n FROM m GROUP BY app ORDER BY 2 DESC, 1"
                             % (q.matched_sql(), n)), q.params).fetchall()
    return envelope(conn, g, items=[{"app": r.app, "count": int(r.n)} for r in rows],
                    counts={"apps": sum(1 for r in rows if r.app is not None)})


def envelope(conn, f, *, counts=None, items=(), limits=None) -> dict:
    lim = limits_for(conn, f) if limits is None else limits
    return {"case_id": f.case_id, "snapshot": snapshot(conn, f), "complete": not lim, "limits": lim,
            "counts": counts or {}, "items": list(items)}


# ---- window --------------------------------------------------------------------------------------------------------

def _day_cond(q, f, zone, day, until=None):
    if day is None:
        return ["ev.sort_instant IS NULL"]
    last = until or day
    start, end = T.day_bounds(min(day, last), zone)[0], T.day_bounds(max(day, last), zone)[1]
    return ["ev.sort_instant >= %s" % q._p(start), "ev.sort_instant < %s" % q._p(end)]


def _order(f, day):
    if day is None:
        return "event_uid"
    d = "DESC" if f.sort == "newest_first" else "ASC"
    return "sort_instant %s, event_uid %s" % (d, d)


def window_comm_events(conn, f: StreamFilter, *, snapshot_token, day, offset=0, limit=200, until_day=None) -> dict:
    """Rows of one day (or the no-time group, ``day`` null) by offset. With ``until_day``, the rows of every day from
    ``day`` to ``until_day`` (either order, both included) in one list, in the order each day's own window lists them,
    so a list that loads a whole short result asks once per 1,000 rows, not once per day (followups 4 Dec: a 647-message
    chat over 173 days took 173 requests and about 45 s)."""
    if snapshot(conn, f) != snapshot_token:
        raise StaleSnapshot()
    limit = max(1, min(int(limit), WINDOW_MAX))
    q, ctx = _query(conn, f)
    zone = resolve_zone(conn, f)
    day_d = date.fromisoformat(day) if day else None
    until_d = date.fromisoformat(until_day) if (until_day and day_d) else None
    # Copies are ranked inside the day: under rule v1 every copy of a group has the same instant, so a group never
    # spans two days and the ranks equal those the index counted (3.4; tested by the window sums). A run of days
    # ranks the same for the same reason, and sorts by instant, so it lists each day as that day's window does.
    rows = conn.execute(text(
        "WITH m AS (%s) SELECT * FROM m WHERE %s ORDER BY %s OFFSET %d LIMIT %d"
        % (q.matched_sql(_day_cond(q, f, zone["name"], day_d, until_d)), _shown(f), _order(f, day_d), max(0, int(offset)),
           limit)), q.params).fetchall()
    items = build_rows(conn, ctx, rows, zone["name"], f)
    return envelope(conn, f, items=items)


def locate_comm_event(conn, f: StreamFilter, *, snapshot_token, event_uid) -> dict:
    if snapshot(conn, f) != snapshot_token:
        raise StaleSnapshot()
    q, _ = _query(conn, f)
    zone = resolve_zone(conn, f)
    q.params["target"] = event_uid
    row = conn.execute(text("WITH m AS (%s) SELECT sort_instant, event_uid, extraction_id, dup_group_uid, %s AS shown "
                            "FROM m WHERE event_uid = CAST(:target AS uuid)" % (q.matched_sql(), _shown(f))),
                       q.params).first()
    if row is None:
        raise NotInCase("event not in this result")
    if not row.shown:
        # A collapsed copy: the list shows its group's displayed copy, so that is where the reader lands (3.4).
        q.params.update(ge=row.extraction_id, gd=row.dup_group_uid)
        row = conn.execute(text("WITH m AS (%s) SELECT sort_instant, event_uid FROM m WHERE copy_rank = 1 AND "
                                "extraction_id = :ge AND dup_group_uid = :gd" % q.matched_sql()), q.params).first()
        q.params["target"] = row.event_uid
    day = T.day_of(row.sort_instant, zone["name"]) if row.sort_instant else None
    cmp = ">" if f.sort == "newest_first" else "<"
    before = ("(sort_instant, event_uid) %s (CAST(:ti AS timestamptz), CAST(:target AS uuid))" % cmp) if day else \
        "event_uid < CAST(:target AS uuid)"
    q.params["ti"] = row.sort_instant
    n = conn.execute(text("WITH m AS (%s) SELECT count(*) FROM m WHERE %s AND %s"
                          % (q.matched_sql(_day_cond(q, f, zone["name"], day)), _shown(f), before)),
                     q.params).scalar()
    return {"day": day.isoformat() if day else None, "offset": int(n)}


# ---- find in these results (03 section 3.1 rule 4, 07 section 4.8, test UX-2) ------------------------------------

FIND_MAX = 10_000


class FindTooLarge(ValueError):
    def __init__(self, total):
        super().__init__("%s matches is more than one search lists (%s). Add a word or a filter to narrow it; nothing "
                         "was listed." % ("{:,}".format(total), "{:,}".format(FIND_MAX)))
        self.total = total


def find_in_results(conn, f: StreamFilter, *, snapshot_token, query, exact=False) -> dict:
    """Every row of the whole result (not only the rows in view) whose text holds ``query``, as ``(day, offset)`` in
    exactly the order the windows list, with the true total. The search is the stream's own text search (folded, or
    exact characters), applied on top of the list's filter; a result with more than ``FIND_MAX`` matches is refused
    with its count rather than cut."""
    import re
    if snapshot(conn, f) != snapshot_token:
        raise StaleSnapshot()
    q, _ = _query(conn, f)
    zone = resolve_zone(conn, f)
    zn = "UTC" if T.is_utc(zone["name"]) else zone["name"]
    fx = f.model_copy(update={"text": f.text.model_copy(update={"query": query, "exact_characters": bool(exact)})})
    qx, _ = _query(conn, fx)
    sx = re.sub(r":p(\d+)\b", r":fx\1", qx.matched_sql())
    params = dict(q.params, zone=zn, **{re.sub(r"^p(\d+)$", r"fx\1", k): v for k, v in qx.params.items()
                                         if re.fullmatch(r"p\d+", k)})
    d = "DESC" if f.sort == "newest_first" else "ASC"
    day = "CASE WHEN sort_instant IS NULL THEN NULL ELSE ((CASE WHEN sort_instant < TIMESTAMPTZ '0001-01-02 00:00Z' THEN TIMESTAMP '0001-01-01' WHEN sort_instant >= TIMESTAMPTZ '9999-12-30 00:00Z' THEN TIMESTAMP '9999-12-31' ELSE sort_instant AT TIME ZONE :zone END))::date END"
    order = "CASE WHEN sort_instant IS NULL THEN NULL ELSE sort_instant END %s, CASE WHEN sort_instant IS NULL THEN " \
            "event_uid END ASC, CASE WHEN sort_instant IS NOT NULL THEN event_uid END %s" % (d, d)
    # with copies collapsed a row stands for its whole copy group, so a match in any copy finds the row shown (the
    # list's own search ranks copies after searching and would show that copy); otherwise each row is itself
    grp = "coalesce(extraction_id::text || ':' || dup_group_uid, event_uid::text)" if f.collapse_copies else \
        "event_uid::text"
    base = ("WITH m AS (%s), r AS (SELECT event_uid, %s AS g, %s AS day, row_number() OVER (PARTITION BY %s ORDER BY "
            "%s) - 1 AS offset_in_day FROM m WHERE %s), x AS (SELECT DISTINCT %s AS g FROM (%s) mx) "
            % (q.matched_sql(), grp, day, day, order, _shown(f), grp, sx))
    total = int(conn.execute(text(base + "SELECT count(*) FROM r JOIN x USING (g)"), params).scalar() or 0)
    if total > FIND_MAX:
        raise FindTooLarge(total)
    nulls = "FIRST" if f.sort == "newest_first" else "LAST"
    rows = conn.execute(text(base + "SELECT r.day, r.offset_in_day, r.event_uid FROM r JOIN x USING (g) "
                                    "ORDER BY r.day %s NULLS %s, r.offset_in_day" % (d, nulls)), params).fetchall()
    return {"query": query, "exact": bool(exact), "total": total,
            "matches": [{"day": r.day.isoformat() if r.day else None, "offset": int(r.offset_in_day),
                         "event_uid": str(r.event_uid)} for r in rows]}


# ---- rows ----------------------------------------------------------------------------------------------------------

def call_words(row) -> str | None:
    if row.kind != "call":
        return None
    parts = ["Video call" if row.video else "Call"]
    if row.call_duration_s is not None:
        s = int(round(float(row.call_duration_s)))
        m, s = divmod(s, 60)
        parts.append(("%d min %d s" % (m, s)) if m else "%d s" % s)
    st = (row.call_status or "").replace(" ", "").lower()
    if st:
        parts.append(CALL_STATUS.get(st, row.call_status))
    return ", ".join(parts)


def _norm_path(path: str) -> str:
    return path.replace("\\", "/").strip().lower()


def distinct_attachments(items: list) -> list:
    """Each distinct file once, in report order. One message can reach the same file by several references: the
    message's jump target, its attachment record's file field, and the path the report gives for it (on Guillen's
    Phone 1, 1,357 of 1,417 messages with attachments, 2 Dec). A reference with no file of its own is dropped when
    another reference of the same message found a file at the same path, so a file that plays is never also called
    missing (1,431 messages). A path found nowhere, or a second copy at another path, stays. An attachment record
    with no reference at all shows once, unless another reference of the message names the same file."""
    out, uids, paths, bare = [], set(), set(), set()
    found = {a["_path"] for a in items if a["file_uid"] and a["_path"]}
    # UXP-01 (3 Dec): a reference with no file whose name is a file the message shows is that file again, reached
    # by another path; it is not called missing beside the picture that is shown
    found_names = {p.rsplit("/", 1)[-1] for p in found}
    named = {a["_path"].rsplit("/", 1)[-1] for a in items if a["_path"]}
    for a in items:
        key, path = a["file_uid"], a.pop("_path")
        if a["verification"] == "record_only":
            # an attachment record with no reference: once, and not when another reference of the message names it
            ident = ((a["filename"] or "").lower(), a.get("url"), a["category"])
            if ident in bare or (a["filename"] and a["filename"].lower() in named):
                continue
            bare.add(ident)
        elif key:
            if key in uids:
                continue
            uids.add(key)
        elif path and (path in found or path in paths or path.rsplit("/", 1)[-1] in found_names):
            continue
        if path:
            paths.add(path)
        out.append(a)
    return out


def build_rows(conn, ctx: L.LabelContext, rows, zone: str, f: StreamFilter) -> list:
    """``StreamRow`` (03 section 4.5) for each event row, with labels, attachments, copies and badges."""
    if not rows:
        return []
    uids = [r.record_uid for r in rows]
    from services.phone import phone_setup
    zone_decided = phone_setup.zone_decided_times(conn, f.case_id, uids)
    parties = defaultdict(list)
    for p in conn.execute(text(
            "SELECT p.record_uid, p.identity_key, p.role, p.implied_role, p.role_in_record, p.name_in_record, "
            "p.identifier_raw, p.is_phone_owner, p.date_read, p.date_played, p.extraction_id FROM phone_participations p "
            "JOIN phone_interpretation_state st ON st.extraction_id = p.extraction_id AND st.generation = p.generation "
            "WHERE p.record_uid = ANY(:u) ORDER BY p.record_uid, p.ordinal, p.participation_uid"), {"u": uids}):
        parties[p.record_uid].append(p)
    ctx.load([p.identity_key for ps in parties.values() for p in ps])
    atts = defaultdict(list)
    shown = set(uids)
    # The rows and their child records are named first and asked for by id. Asked in one statement, Postgres cannot
    # see how few they are and joins every file reference to every record of every phone: 222 ms for any window, of
    # about 270 ms of database time (lx-convspeed, 5 Nov); by id it is 4 ms.
    children = {c.record_uid: c for c in conn.execute(text(
        "SELECT s.record_uid, s.parent_record_uid, s.document_index, s.ordinal, s.model_type, s.deleted_state FROM phone_record_summaries s JOIN "
        "phone_interpretation_state st ON st.extraction_id = s.extraction_id AND st.generation = s.generation WHERE "
        "s.parent_record_uid = ANY(:u)"), {"u": uids})}

    def report_order(a):
        """The message's own attachments, then its child records' in report order. Stated here: with no order asked
        for, the plan decided it, and 19 of 19,814 rows changed order between two reads of the same data."""
        child = children.get(a.record_uid)
        return ((child.document_index, child.ordinal) if child is not None and a.record_uid not in shown else (-1, -1),
                a.body_path or "", a.reference_text or "", str(a.file_uid))

    linked = set()
    in_folders = defaultdict(list)
    for a in sorted(conn.execute(text(
            "SELECT a.record_uid, a.file_uid, a.mechanism, a.body_path, a.reference_text, a.resolution, a.resolved, f.local_path, "
            "f.category, f.verification, a.extraction_id FROM pv_attachment_link a "
            "LEFT JOIN pv_file f ON f.file_uid = a.file_uid "
            # a jump target to another record is not a file, so it is not listed as an attachment
            "WHERE a.resolution <> 'model' AND a.record_uid = ANY(CAST(:w AS uuid[]))"),
            {"w": sorted({*uids, *children}, key=str)}), key=report_order):
        linked.add(a.record_uid)
        path = a.local_path or a.reference_text or ""
        # a row in the list keeps its own attachments, even when it is also another row's child record
        child = children.get(a.record_uid)
        atts[child.parent_record_uid if child is not None and a.record_uid not in shown else a.record_uid].append({"file_uid": str(a.file_uid) if a.file_uid else None,
                                  "filename": path.replace("\\", "/").rsplit("/", 1)[-1] or None,
                                  "category": a.category, "verification": a.verification if a.file_uid else
                                  ("missing" if not a.resolved else
                                   "in_folders" if a.resolution == "container_entry" else None),
                                  "mechanism": a.mechanism, "_path": _norm_path(path),
                                  "_rec": a.record_uid, "_npath": AB.norm(a.local_path or a.reference_text)})
        if not a.file_uid and a.resolution == "container_entry":
            in_folders[(a.record_uid, a.body_path, a.reference_text)].append((a.extraction_id, atts[
                child.parent_record_uid if child is not None and a.record_uid not in shown else a.record_uid][-1]))
    if in_folders:
        # A path found only in the production's folders names its folder entry, so the chat can show the file
        # (cf-phonefix 13 Dec: 3,666 such references on 3 phones said "cannot be shown here"). Asked by record id,
        # only when the window has such a path.
        for e in conn.execute(text(
                "SELECT s.record_uid, r.body_path, r.reference_text, min(r.container_relpath) AS relpath FROM "
                "phone_record_summaries s JOIN phone_file_references r ON r.extraction_id = s.extraction_id AND "
                "r.document_index = s.document_index AND r.record_ordinal = s.ordinal WHERE s.record_uid = "
                "ANY(CAST(:u AS uuid[])) AND r.resolution = 'container_entry' AND r.container_relpath IS NOT NULL "
                "GROUP BY 1, 2, 3"), {"u": sorted({str(k[0]) for k in in_folders})}):
            for extraction_id, item in in_folders.get((e.record_uid, e.body_path, e.reference_text), ()):
                item["entry"] = {"extraction_id": str(extraction_id), "relpath": e.relpath}
    # An attachment the report records with no file reference at all (a picture known only by its name and its web
    # address, a sticker): listed from the attachment record itself, after the message's files. Without it the
    # message looked empty (lx-walkfix B: 1,683 Guillen messages on 3 phones hid such an attachment, 1,527 of them
    # showed an empty bubble, 2 Dec).
    bare = sorted((c for c in children.values() if c.model_type == "Attachment" and c.record_uid not in linked
                   and c.record_uid not in shown), key=lambda c: (c.document_index, c.ordinal))
    if bare:
        fields = defaultdict(dict)
        for x in conn.execute(text(
                "SELECT s.record_uid, f -> 1 ->> 'name' AS name, f -> 3 -> 0 ->> 2 AS value FROM phone_record_summaries s "
                "JOIN phone_records r ON r.extraction_id = s.extraction_id AND r.document_index = s.document_index AND "
                "r.ordinal = s.ordinal CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(r.body -> 3) = "
                "'array' THEN r.body -> 3 ELSE '[]'::jsonb END) f WHERE s.record_uid = ANY(CAST(:a AS uuid[])) AND "
                "f -> 3 -> 0 ->> 0 = 'value' AND f -> 1 ->> 'name' IN ('Filename', 'Title', 'ContentType', 'URL')"),
                {"a": [str(c.record_uid) for c in bare]}):
            fields[x.record_uid].setdefault(x.name, x.value)
        for c in bare:
            fl = fields.get(c.record_uid, {})
            atts[c.parent_record_uid].append({
                "file_uid": None, "filename": (fl.get("Filename") or fl.get("Title") or "").strip() or None,
                "category": fl.get("ContentType"), "verification": "record_only", "mechanism": "attachment_record",
                "url": fl.get("URL"), "_path": "", "_rec": c.record_uid, "_npath": ""})
    for k in list(atts):
        atts[k] = distinct_attachments(atts[k])
    # why an attachment shows no file: deleted on the phone, not in the report, or not read by Loupe (the call notes)
    AB.mark_stream_attachments(conn, rows, atts, children)
    copies = defaultdict(list)
    groups = sorted({(str(r.extraction_id), r.dup_group_uid) for r in rows if r.dup_group_uid})
    if groups:
        for c in conn.execute(text(
                "SELECT ev.extraction_id, ev.dup_group_uid, ev.record_uid, ev.app FROM pv_comm_event ev WHERE "
                "ev.case_id = :c AND (ev.extraction_id::text || ':' || ev.dup_group_uid) = ANY(:g) ORDER BY "
                "ev.record_uid"), {"c": f.case_id, "g": ["%s:%s" % g for g in groups]}):
            copies[(str(c.extraction_id), c.dup_group_uid)].append(c)
    titles = {t.thread_key: t.title_in_record for t in conn.execute(text(
        "SELECT thread_key, title_in_record FROM pv_thread WHERE case_id = :c AND thread_key = ANY(:k)"),
        {"c": f.case_id, "k": sorted({r.thread_key for r in rows if r.thread_key})})}
    # a translation asked for (05 17.5) travels with its message, under the original
    from services.phone import translate
    translations = translate.latest_for(conn, f.case_id, "message", [r.event_uid for r in rows if r.body])
    links = R.for_rows(conn, ctx, rows, zone)
    out = []
    for r in rows:
        ext = str(r.extraction_id)
        ps = parties.get(r.record_uid, [])
        senders = [p for p in ps if p.role in L.SENDER_ROLES or p.implied_role in ("sender", "caller")]
        recips = [p for p in ps if p.role in L.RECIPIENT_ROLES or p.implied_role in ("recipient", "callee")]
        others = [p for p in ps if p not in senders and p not in recips]

        def lab(p):
            return ctx.label(ext, identity_key=p.identity_key, name_in_record=p.name_in_record,
                             identifier_raw=p.identifier_raw, is_phone_owner=p.is_phone_owner, role=p.role)

        frm = lab(senders[0]) if senders else None
        to = [lab(p) for p in recips] or ([lab(p) for p in others] if not senders else [])
        owner_p = next((p for p in ps if p.is_phone_owner or p.role == "owner_implicit"), None)
        group = copies.get((ext, r.dup_group_uid), []) if r.dup_group_uid else []
        flags = row_flags(r)
        row = {
            "event_uid": str(r.event_uid), "record_uid": str(r.record_uid), "kind": r.kind,
            "phone": {"extraction_id": ext, "label": ctx.phone_label(ext)}, "app": r.app,
            "thread": {"thread_key": r.thread_key, "title": titles.get(r.thread_key)} if r.thread_key else None,
            "direction": r.direction,
            "time": T.time_block(r.sort_instant, zone, offset_present=r.sort_instant is not None,
                                 time_field=r.time_field,
                                 zone_decided=(str(r.record_uid), r.time_field) in zone_decided),
            "from": frm, "to": to, "body": r.body, "subject": r.subject,
            "call": {"duration_s": float(r.call_duration_s) if r.call_duration_s is not None else None,
                     "status": r.call_status, "video": r.video, "words": call_words(r)} if r.kind == "call" else None,
            "attachments": atts.get(r.record_uid, []),
            "flags": flags,
            "copies": {"count": int(r.copy_count) if f.collapse_copies else 1,
                       "record_uids": [str(c.record_uid) for c in group] or [str(r.record_uid)],
                       "apps": [c.app for c in group] if group else ([r.app] if r.app else [])},
            "owner_read": {"date_read": T.iso(owner_p.date_read) if owner_p and owner_p.date_read else None,
                           "date_played": T.iso(owner_p.date_played) if owner_p and owner_p.date_played else None},
            "interpretation_level": r.interpretation_level,
            "translation": translations.get(str(r.event_uid)),
            "replies": links[r.record_uid]["replies"] if r.record_uid in links else [],
            "forward": links[r.record_uid]["forward"] if r.record_uid in links else None,
        }
        row["line"] = L.line_text(frm, to)
        out.append(row)
    return out


def row_flags(r) -> list:
    """Badge words (3.5) in priority order."""
    flags = []
    if r.interpretation_level == "applied_unconfirmed":
        flags.append("Mapped by the system, not yet confirmed")
    elif r.interpretation_level == "generic":
        flags.append("Generic reading")
    ds = (r.deleted_state or "").lower()
    if ds == "deleted":
        flags.append("Deleted")
    elif ds == "trash":
        flags.append("In trash")
    elif ds == "unknown":
        flags.append("Deletion state unknown")
    if r.sort_instant is None:
        flags.append(T.NO_TIME)
    return flags


# ---- threads -------------------------------------------------------------------------------------------------------

UNREADABLE_SQL = ("EXISTS (SELECT 1 FROM phone_record_summaries s WHERE s.parent_record_uid = m.record_uid AND "
                  "s.generation = m.generation AND s.model_type = 'ScrambledMessageData')")


def thread_titles(conn, case_id, keys, ctx=None) -> dict:
    """``{thread_key: {title, extraction_id, phone}}`` for named threads, with the titles ``thread_list`` gives them,
    without reading the case's events. A key that is not a current thread of the case is left out. ``ctx``: the
    request's ``LabelContext`` (phone names) when the caller has one; building it reads every phone's owner."""
    _, ctx = _query(conn, StreamFilter(case_id=str(case_id)), ctx)
    rows = conn.execute(text(
        "SELECT thread_key, extraction_id, title_in_record, party_identity_keys FROM pv_thread WHERE case_id = :c AND "
        "thread_key = ANY(:k)"), {"c": str(case_id), "k": [k for k in keys if not k.startswith(NO_THREAD_PREFIX)]}).fetchall()
    ctx.load({k for t in rows for k in (t.party_identity_keys or [])[:5]})
    out = {}
    for t in rows:
        ext = str(t.extraction_id)
        labels = [ctx.label(ext, identity_key=k) for k in (t.party_identity_keys or [])[:5]]
        names = L.thread_title_names(labels)
        out[t.thread_key] = {"title": t.title_in_record or ", ".join(n for n in names if n) or (
                                 "The app's system messages" if any(L.is_system_party(x) for x in labels) else "(untitled)"),
                             "extraction_id": ext, "phone": ctx.phone_label(ext)}
    loose = [k[len(NO_THREAD_PREFIX):] for k in keys if k.startswith(NO_THREAD_PREFIX)]
    if loose:
        for ext in conn.execute(text("SELECT id::text FROM phone_extractions WHERE case_id = :c AND standing = 'active' "
                                     "AND id::text = ANY(:e)"), {"c": str(case_id), "e": loose}).scalars():
            out[NO_THREAD_PREFIX + ext] = {"title": NO_THREAD_TITLE, "extraction_id": ext, "phone": ctx.phone_label(ext)}
    return out


def thread_list(conn, f: StreamFilter, *, sort: str = "recent") -> dict:
    """Every thread with events under the filter, in one response (03 section 6.3; C-5). ``threads`` in the filter is
    ignored. Each row: phone, app, chat type, title, the first five participants and their count, first and last
    instant, counts under the filter and in total, deleted count, whether any event is unreadable, and the review
    mark (07 section 6.1). A phone's events that sit in no conversation are one more row, "Not in a conversation",
    so the list always covers every matching event."""
    from services.phone import review_marks
    g = f.model_copy(update={"threads": []})
    q, ctx = _query(conn, g)
    zone = resolve_zone(conn, g)
    rows = conn.execute(text(
        "WITH m AS (%s) SELECT m.extraction_id, coalesce(m.thread_key, :none || m.extraction_id::text) AS tk, "
        "count(*) AS n, min(m.sort_instant) AS first_i, max(m.sort_instant) AS last_i, "
        "count(*) FILTER (WHERE lower(coalesce(m.deleted_state, '')) IN ('deleted','trash')) AS deleted, "
        "count(*) FILTER (WHERE %s) AS unreadable, max(m.app) AS app, "
        # the last event's words, for the row's preview (pd-chat A): its own text as written, never reworded
        "(array_agg(left(m.body, 160) ORDER BY m.sort_instant DESC NULLS LAST, m.event_uid DESC))[1] AS last_body, "
        "(array_agg(m.kind ORDER BY m.sort_instant DESC NULLS LAST, m.event_uid DESC))[1] AS last_kind "
        "FROM (SELECT m.*, row_number() OVER ("
        "PARTITION BY coalesce(m.extraction_id::text || ':' || m.dup_group_uid, m.event_uid::text), m.thread_key "
        "ORDER BY m.copy_rank) AS thread_rank FROM m) m WHERE %s "
        "GROUP BY m.extraction_id, 2" % (q.matched_sql(), UNREADABLE_SQL,
                                        "thread_rank = 1" if g.collapse_copies else "true")),
        dict(q.params, none=NO_THREAD_PREFIX)).fetchall()
    meta = {t.thread_key: t for t in conn.execute(text(
        "SELECT thread_key, extraction_id, app, thread_kind, chat_type, title_in_record, event_count, "
        "party_identity_keys FROM pv_thread WHERE case_id = :c" + (" AND extraction_id = ANY(CAST(:p AS uuid[]))"
                                                                  if f.phones else "")),
        {"c": f.case_id, "p": f.phones})}
    loose_totals = {str(r[0]): int(r[1]) for r in conn.execute(text(
        "SELECT ev.extraction_id, count(*) FROM phone_comm_events ev JOIN phone_interpretation_state st ON "
        "st.extraction_id = ev.extraction_id AND st.generation = ev.generation JOIN phone_extractions e ON "
        "e.id = ev.extraction_id AND e.standing = 'active' WHERE e.case_id = :c AND ev.thread_key IS NULL "
        "GROUP BY 1"), {"c": f.case_id})}
    total_threads = len(meta) + sum(1 for e in loose_totals if not f.phones or e in f.phones)
    keys = {k for t in meta.values() for k in (t.party_identity_keys or [])[:5]}
    ctx.load(keys)
    marks = review_marks.marks(conn, f.case_id)
    owner_keys = {e: o["keys"] for e, o in ctx.owners.items()}
    calls_with = _call_threads_by_person(meta, owner_keys)
    items = []
    from services.phone import phone_setup
    decided = phone_setup.zone_decided_instants(conn, f.case_id, [r.last_i for r in rows])
    for r in rows:
        ext = str(r.extraction_id)
        loose = r.tk.startswith(NO_THREAD_PREFIX)
        t = None if loose else meta.get(r.tk)
        members = list(t.party_identity_keys or []) if t else []
        labels = [ctx.label(ext, identity_key=k) for k in members[:5]]
        names = L.thread_title_names(labels)
        if loose:
            title = NO_THREAD_TITLE
        else:
            title = (t.title_in_record if t and t.title_in_record else ", ".join(n for n in names if n)) or (
                "The app's system messages" if any(L.is_system_party(x) for x in labels) else "(untitled)")
        total = loose_totals.get(ext, int(r.n)) if loose else (int(t.event_count) if t else int(r.n))
        mark = marks.get(r.tk)
        items.append({"thread_key": r.tk, "phone": {"extraction_id": ext, "label": ctx.phone_label(ext)},
                      "app": (t.app if t else None) or r.app, "chat_type": t.chat_type if t else None,
                      "thread_kind": t.thread_kind if t else ("none" if loose else None), "title": title,
                      "participants": labels, "participant_count": len(members),
                      "first_instant": T.iso(r.first_i), "last_instant": T.iso(r.last_i),
                      "last_full": T.format_decided(r.last_i, zone["name"], T.ZONE_BASES[0] if r.last_i in decided else None)
                      if r.last_i else T.NO_TIME,
                      "event_count": int(r.n), "event_count_total": total, "deleted_count": int(r.deleted),
                      "has_unreadable": int(r.unreadable) > 0,
                      "review": review_marks.review_words(mark, total) if mark else None,
                      "tab": thread_tab(t.thread_kind if t else None, t.chat_type if t else None, len(members)),
                      "last_text": r.last_body if r.last_body and r.last_body.strip() else None,
                      "last_kind": r.last_kind,
                      "call_threads": _calls_for(calls_with, t, owner_keys)})
    _sort_threads(items, sort)
    # Copies are shown once per thread, not once per case: a copy of a message in another thread (an SMS and its
    # app copy) still counts in its own thread, so no thread drops out of the list (review of 03-3).
    # A thread with messages added since its review is partly reviewed and counts as not yet reviewed (J-13b).
    reviewed = sum(1 for i in items if i["review"] and not i["review"]["added_since"])
    partly = sum(1 for i in items if i["review"] and i["review"]["added_since"])
    # flat numbers: the list's counts are one number each ("tab_chats", "tab_groups", "tab_calls")
    tabs = {"tab_" + k: sum(1 for i in items if i["tab"] == k) for k in THREAD_TABS}
    out = envelope(conn, g, items=items, counts={"threads": len(items), "threads_total": total_threads,
                                                 "reviewed": reviewed, "partly_reviewed": partly,
                                                 "not_reviewed": len(items) - reviewed, **tabs})
    out["sort"] = sort
    return out


THREAD_SORTS = ("recent", "first", "volume", "unreviewed", "name")
# pd-chat A: the list's three tabs. Every thread is in exactly one, so the three counts add up to the list's count.
THREAD_TABS = ("chats", "groups", "calls")


def thread_tab(kind, chat_type, members: int) -> str:
    """Calls for a call log; groups for the group chat types the stream knows (Group, Broadcast), an SMS group, or a
    chat with more than two people (chat_type is often absent); every other thread, emails and events in no
    conversation included, is a chat."""
    if kind == "call_log":
        return "calls"
    if (chat_type in GROUP_CHAT_TYPES or "group" in (chat_type or "").lower() or kind == "sms_group"
            or (kind == "chat" and members > 2)):
        return "groups"
    return "chats"


def _others(t, owner_keys: dict) -> frozenset:
    """The thread's people other than its phone's owner. ``owner_keys``: ``{phone id: [owner identity keys]}``."""
    owner = set(owner_keys.get(str(t.extraction_id)) or ())
    return frozenset(k for k in (t.party_identity_keys or []) if k not in owner)


def _call_threads_by_person(meta: dict, owner_keys: dict) -> dict:
    """``{(phone, the one other person): [call log thread keys]}``: the calls a one-to-one chat shows as slim lines."""
    out = defaultdict(list)
    for t in meta.values():
        if t.thread_kind == "call_log":
            others = _others(t, owner_keys)
            if len(others) == 1:
                out[(str(t.extraction_id), next(iter(others)))].append(t.thread_key)
    return out


def _calls_for(calls_with: dict, t, owner_keys: dict) -> list:
    """A one-to-one chat's call threads with the same person on the same phone, in key order; none for any other."""
    if t is None or thread_tab(t.thread_kind, t.chat_type, len(t.party_identity_keys or [])) != "chats":
        return []
    others = _others(t, owner_keys)
    return sorted(calls_with.get((str(t.extraction_id), next(iter(others))), [])) if len(others) == 1 else []


def calls_for_threads(conn, case_id, keys: list, owner_keys: dict) -> list:
    """The call log threads that ``thread_list`` names for these chats (``call_threads``), read for the stream filter's
    ``with_calls``."""
    rows = conn.execute(text(
        "SELECT t.thread_key, t.extraction_id, t.thread_kind, t.chat_type, t.party_identity_keys FROM pv_thread t "
        "WHERE t.case_id = :c AND (t.thread_key = ANY(:k) OR t.thread_kind = 'call_log')"),
        {"c": str(case_id), "k": list(keys)}).fetchall()
    calls_with = _call_threads_by_person({r.thread_key: r for r in rows}, owner_keys)
    return sorted({c for r in rows if r.thread_key in keys for c in _calls_for(calls_with, r, owner_keys)})


def _sort_threads(items, sort):
    """6.5: last activity (default), first activity, message count, unreviewed first, name. Undated last."""
    if sort == "first":
        items.sort(key=lambda x: (x["first_instant"] is None, x["first_instant"] or ""))
    elif sort == "volume":
        items.sort(key=lambda x: (-x["event_count"], x["title"].lower()))
    elif sort == "name":
        items.sort(key=lambda x: (x["title"].lower(), x["thread_key"]))
    else:
        items.sort(key=lambda x: x["last_instant"] or "", reverse=True)
        items.sort(key=lambda x: x["last_instant"] is None)
        if sort == "unreviewed":
            items.sort(key=lambda x: not (x["review"] is None or x["review"]["added_since"] > 0))


def participant_list(conn, f: StreamFilter, labels_for: int | None = None, ctx=None) -> dict:
    """People mode (6.3): every identity taking part in an event under the filter, complete in one call, with its
    event count, first and last instant, phones and apps. The owner side is the phone owner's key (D-31).
    ``labels_for``: only the first n (most events first) get a full label; the others carry their key alone (the
    Phones page shows 8 of 12,876 on Phone reference 1, and labelling every one cost about 4 s). ``ctx``: a
    ``LabelContext`` of the case in the filter's names mode, to reuse one already built."""
    q, ctx = _query(conn, f, ctx)
    rows = conn.execute(text(
        "WITH m AS (%s) SELECT k, count(DISTINCT m.event_uid) AS n, min(m.sort_instant) AS first_i, "
        "max(m.sort_instant) AS last_i, array_agg(DISTINCT m.extraction_id::text) AS phones, "
        "array_remove(array_agg(DISTINCT m.app), NULL) AS apps FROM ("
        "SELECT m.*, %s AS k FROM m JOIN phone_participations p ON "
        "p.record_uid = m.record_uid AND p.generation = m.generation LEFT JOIN unnest(CAST(:oe AS uuid[]), "
        "CAST(:ok AS text[])) AS ok(e, k) ON ok.e = m.extraction_id WHERE %s) m WHERE k IS NOT NULL GROUP BY k"
        % (q.matched_sql(), PARTY_KEY_SQL, _shown(f))), q.params).fetchall()
    if labels_for is not None:
        # the order labels give (most events, then the label's text) needs the labels of every row tied with the
        # last one labelled
        rows = sorted(rows, key=lambda r: -int(r.n))
        cut = int(rows[labels_for - 1].n) if 0 < labels_for <= len(rows) else None
        labelled = [r for r in rows if cut is None or int(r.n) >= cut] if labels_for > 0 else []
    else:
        labelled = rows
    ctx.load([r.k for r in labelled])
    items = []
    for i, r in enumerate(labelled):
        ext = sorted(r.phones)[0]
        label = ctx.label(ext, identity_key=r.k)
        items.append({"label": label, "events": int(r.n), "first_instant": T.iso(r.first_i),
                      "last_instant": T.iso(r.last_i), "phones": sorted(ctx.phone_label(e) for e in r.phones),
                      "apps": sorted(r.apps or [])})
    items.sort(key=lambda x: (-x["events"], L.label_text(x["label"]).lower()))
    for r in rows[len(labelled):]:
        items.append({"label": {"identity_key": r.k, "name": None, "identifier": None, "unlabelled": True},
                      "events": int(r.n), "first_instant": T.iso(r.first_i), "last_instant": T.iso(r.last_i),
                      "phones": [], "apps": sorted(r.apps or [])})
    return envelope(conn, f, items=items, counts={"participants": len(items)})
