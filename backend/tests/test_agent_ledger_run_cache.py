"""One agent run reads a ledger capture once per scope while the rows it read are unchanged
(services.agent.ledger_run_cache); a changed row, a missing fingerprint or another database reads it again.
Every ledger view reads a shared capture without changing it: test_agent_financial_ledger_tools.SharedCaptureTests."""
import unittest
from unittest.mock import MagicMock, patch

CASE = "00000000-0000-0000-0000-0000000000aa"


class LedgerRunCacheTests(unittest.TestCase):
    def session(self):
        session = MagicMock()
        session.connection.return_value.dialect.name = "postgresql"
        return session

    def cache_with(self, fingerprints):
        from services.agent.ledger_run_cache import LedgerRunCache
        cache = LedgerRunCache()
        patches = [patch("services.financial.view_cache.fingerprint", side_effect=fingerprints),
                   patch("services.financial.view_cache._load_tables", return_value={"financial_transactions": "uuid"}),
                   patch("services.agent.ledger_run_cache.event")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return cache

    def test_an_unchanged_capture_is_read_once(self):
        cache = self.cache_with([("fp",), ("fp",)])
        captures = []

        def compute():
            captures.append(1)
            return {"available": True, "readings": [{"row": {"amount_minor": "5"}}]}
        session = self.session()
        first = cache.read(session, ("k",), CASE, self._recording(compute))
        second = cache.read(session, ("k",), CASE, compute)
        self.assertEqual(len(captures), 1)
        self.assertIs(second, first)
        self.assertEqual(cache.stats["hits"], 1)

    def test_a_changed_row_reads_the_capture_again(self):
        cache = self.cache_with([("fp1",), ("fp2",), ("fp2",)])
        values = iter([{"available": True, "v": 1}, {"available": True, "v": 2}])
        session = self.session()
        self.assertEqual(cache.read(session, ("k",), CASE, self._recording(lambda: next(values)))["v"], 1)
        self.assertEqual(cache.read(session, ("k",), CASE, self._recording(lambda: next(values)))["v"], 2)
        self.assertEqual(cache.stats["changed"], 1)

    def test_off_when_no_fingerprint_or_not_postgresql(self):
        cache = self.cache_with([None, None])
        session = self.session()
        calls = []
        cache.read(session, ("k",), CASE, self._recording(lambda: calls.append(1) or {"available": True}))
        cache.read(session, ("k",), CASE, self._recording(lambda: calls.append(1) or {"available": True}))
        self.assertEqual(len(calls), 2)
        sqlite = MagicMock()
        sqlite.connection.return_value.dialect.name = "sqlite"
        cache.read(sqlite, ("k",), CASE, lambda: calls.append(1) or {"available": True})
        self.assertEqual(len(calls), 3)

    def nested_cache(self):
        """A cache whose fingerprint always agrees, with a cursor event that runs every active listener."""
        from services.agent.ledger_run_cache import LedgerRunCache
        listeners = []
        fake_event = MagicMock()
        fake_event.listen.side_effect = lambda conn, name, fn: listeners.append(fn)
        fake_event.remove.side_effect = lambda conn, name, fn: listeners.remove(fn)
        stamps = []
        patches = [patch("services.financial.view_cache.fingerprint",
                         side_effect=lambda conn, tables, case: stamps.append(tuple(sorted(tables))) or ("fp",)),
                   patch("services.financial.view_cache._load_tables",
                         return_value={"financial_transactions": "uuid", "financial_judgements": "uuid"}),
                   patch("services.agent.ledger_run_cache.event", fake_event)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        def sql(table):
            for fn in list(listeners):
                fn(None, None, "SELECT * FROM " + table, None, None, False)
        return LedgerRunCache(), sql, stamps

    def test_a_kept_read_used_inside_another_adds_its_tables(self):
        """A prepared read that uses a kept capture is checked against the capture's tables too: a changed payment
        must not leave a page read from the old one (the kept capture's own SQL does not run on a hit)."""
        cache, sql, stamps = self.nested_cache()
        session = self.session()

        def capture():
            sql("financial_transactions")
            return {"available": True}

        def prepared():
            cache.read(session, ("capture",), CASE, capture)
            sql("financial_judgements")
            return {"available": True}
        cache.read(session, ("capture",), CASE, capture)
        cache.read(session, ("prepared", "q"), CASE, prepared, group="prepared")
        self.assertEqual(cache._groups["prepared"][("prepared", "q")][0],
                         ("financial_judgements", "financial_transactions"))

    def test_prepared_reads_never_push_a_capture_out(self):
        cache, sql, _ = self.nested_cache()
        session = self.session()

        def value():
            sql("financial_transactions")
            return {"available": True}
        cache.read(session, ("capture",), CASE, value)
        for query in range(5):
            cache.read(session, ("prepared", query), CASE, value, group="prepared")
        self.assertIn(("capture",), cache._entries)
        self.assertEqual(len(cache._groups["prepared"]), 2)

    @staticmethod
    def _recording(compute):
        """The SQL a capture runs names the tables it read (the cache records them through a cursor event)."""
        from services.agent import ledger_run_cache

        def run():
            listener = ledger_run_cache.event.listen.call_args[0][2]
            listener(None, None, "SELECT * FROM financial_transactions", None, None, False)
            return compute()
        return run


if __name__ == "__main__":
    unittest.main()
