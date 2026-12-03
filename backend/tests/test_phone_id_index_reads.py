"""Phone reads compare the phone id as a uuid, never as text (followups, 3 Dec 2026).

``extraction_id::text = ANY(:p)`` lets no index serve the read, so each read the whole table. Measured read-only on the
largest live phone (200,836 events): location count 2.2 s -> 3 ms, file count 2.1 s -> 0.04 s, record summaries
4.7 s -> 0.2 s, events 2.3 s -> 0.3 s once the parameter is cast instead of the column. The phone version table
(``phone_interpretation_state st``, one row per phone) is exempt: it holds 49 rows."""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from services.phone.ids import phone_ids

ROOT = Path(__file__).resolve().parents[1] / "services"
TEXT_COMPARE = re.compile(r"\b(\w+)\.extraction_id::text\s*(=|IN\b)")


def test_no_phone_read_compares_the_phone_id_as_text():
    found = []
    for path in sorted(list((ROOT / "phone").rglob("*.py")) + list((ROOT / "phone_analysis").rglob("*.py"))):
        for n, line in enumerate(path.read_text().splitlines(), 1):
            for m in TEXT_COMPARE.finditer(line):
                if m.group(1) != "st":
                    found.append("%s:%d %s" % (path.relative_to(ROOT), n, line.strip()))
    assert not found, "cast the parameter, not the column:\n" + "\n".join(found)


def test_phone_ids_keeps_uuids_and_leaves_out_what_never_matched_a_phone():
    a = uuid.uuid4()
    assert phone_ids([a, str(a).upper(), "not-a-phone", None, ""]) == [str(a), str(a)]
    assert phone_ids(None) == []
