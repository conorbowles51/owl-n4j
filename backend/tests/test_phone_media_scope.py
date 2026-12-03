"""One phone's Media count reads only that phone's carrying links (lx-walkfix D: one phone of Phone reference 1 read
all 271,666 links of its 14 phones, 62 s of a 62 s count, 3 Dec). A file and every reference to it belong to one
phone, so the numbers are the same."""
from services.phone import media


class _Conn:
    def __init__(self):
        self.sql = []

    def execute(self, stmt, params=None):
        self.sql.append(str(stmt))

        class R:
            def one(self):
                return (0, 0, 0, 0)

            def scalar(self):
                return 0

            def fetchall(self):
                return []

            def first(self):
                return None

            def __iter__(self):
                return iter(())
        return R()


def _carried(sql):
    return [s for s in sql if "FROM pv_attachment_link l" in s]


def test_one_phones_count_reads_that_phones_links_only():
    conn = _Conn()
    media.index(conn, "00000000-0000-0000-0000-000000000001", {"phones": ["00000000-0000-0000-0000-0000000000aa"]})
    assert _carried(conn.sql)
    assert all("l.extraction_id = ANY(CAST(:phones AS uuid[]))" in s for s in _carried(conn.sql))


def test_every_phone_reads_every_link():
    conn = _Conn()
    media.index(conn, "00000000-0000-0000-0000-000000000001", {})
    assert _carried(conn.sql)
    assert not any("ANY(:phones)" in s for s in _carried(conn.sql))


def test_one_phones_filter_lists_read_that_phones_links_only():
    conn = _Conn()
    media.facets(conn, "00000000-0000-0000-0000-000000000001", {"phones": ["00000000-0000-0000-0000-0000000000aa"]})
    outer = [q for q in conn.sql if "FROM pv_attachment_link l2" in q]
    assert len(outer) == 2
    assert all("l2.extraction_id = ANY(CAST(:phones AS uuid[]))" in q for q in outer)
