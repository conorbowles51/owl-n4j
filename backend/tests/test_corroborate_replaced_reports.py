"""A replaced phone report stays readable, but its records are the same phone again. Who overlaps with whom counts only
the reports in force against its size limit, and the weighing counts only them as phones: a case of 6 phones whose 4
reports were replaced (36,511 records in force, 55,045 with the replaced ones) is read, and weighed as 6 phones, not 10."""
import re

from services.corroborate import overlaps as O
from services.corroborate import store as st

C = "case-1"
EXTRACTIONS = {"old1": "superseded", "new1": "active", "p2": "active"}
COMM = [("old1", "the side one works")] * 3 + [("new1", "the side one works")] * 2 + [("p2", "ok")]
POS = [("old1", 39.2441, -76.6387), ("new1", 39.2441, -76.6387), ("p2", 39.2441, -76.6387)]


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def scalar(self):
        return self.rows[0][0] if self.rows else None

    def fetchall(self):
        return list(self.rows)

    def __iter__(self):
        return iter(self.rows)


class FakeDB:
    """Answers the handful of count and position reads by hand, honouring the active-report condition when it is
    in the SQL and ignoring nothing else: a read that leaves the condition out sees the replaced report too."""

    def execute(self, sql, params=None):
        q = " ".join(str(sql).split())
        active = st.ACTIVE_PHONE in q
        ok = (lambda e: EXTRACTIONS[e] == "active") if active else (lambda e: True)
        if q.startswith("SELECT count(*) FROM phone_comm_events"):
            want = (params or {}).get("p")
            pat = re.compile(re.escape(want.strip("%")), re.I) if want else None
            return _Result([(sum(1 for e, b in COMM if ok(e) and (pat is None or pat.search(b))),)])
        if q.startswith("SELECT count(*) FROM pol_place_observation"):
            return _Result([(sum(1 for e, *_ in POS if ok(e)),)])
        if q.startswith("SELECT count(DISTINCT extraction_id) FROM pol_place_observation"):
            return _Result([(len({e for e, *_ in POS if ok(e)}),)])
        if q.startswith("SELECT extraction_id, start_utc::date, lat, lon FROM pol_place_observation"):
            return _Result([(e, "2024-05-15", la, lo) for e, la, lo in POS if ok(e)])
        raise AssertionError(q)


def test_the_size_limit_counts_only_reports_in_force():
    assert O.case_size(FakeDB(), C) == 2 + 1 + 2  # 3 messages and 3 positions, less the replaced report's 3 and 1


def test_a_replaced_report_is_not_a_second_phone_near_a_place():
    s = st.CaseStore(FakeDB(), C)
    out = s.place_stats(39.2441, -76.6387, 150)
    assert out["phones_near"] == 2 and out["phones_total"] == 2


def test_a_message_kept_in_a_replaced_report_counts_once():
    assert st.CaseStore(FakeDB(), C).phrase_counts(["the side one works"]) == {"the side one works": 2}
