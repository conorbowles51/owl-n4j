"""Chat never reads a phone's recorded positions; asked where a phone was, it must not call them missing.

24 Dec, showcase copy (5,654 positions in force, three phones together on 13 Mar, 10 Apr and 15 May): asked where the
phones were on those evenings, Chat answered "Nothing in the case record places Kell's phone or Okafor's phone" because
none of its passages held positions. The model is now told, with the case's count, that Chat did not read them. These
tests fail on the code before that change.
"""
from __future__ import annotations

import unittest
from contextlib import contextmanager
from unittest.mock import patch

from tests.test_rag_graph_evidence import CASE, FakeSession, _chunks, _graph

QUESTION = ("On the evenings just before the theft nights, where were Travis Kell's phone, Desmond Okafor's phone "
            "and the prepaid phone?")


class _Engine:
    def __init__(self, count=None, error=None):
        self.count, self.error, self.sql = count, error, []

    @contextmanager
    def connect(self):
        engine = self

        class Conn:
            def execute(self, stmt, params=None):
                engine.sql.append((str(stmt), params))
                if engine.error:
                    raise engine.error

                class R:
                    def scalar(self):
                        return engine.count
                return R()
        yield Conn()


def _answer(question, engine):
    import services.rag_service as rag

    entities, graph = _graph()
    session = FakeSession({}, {})
    sent = {}

    class Neo4j:
        def session(self):
            return session

        def get_context_for_nodes(self, keys, case_id):
            return graph

    class LLM:
        provider, model_id, last_prompt, last_raw_response = "fake", "fake", "", ""

        def answer_question_with_prompt(self, question, context, conversation_history=None):
            sent["context"] = context
            return "answer", "prompt"

    class Vectors:
        chunk_collection = _chunks()

    service = rag.RAGService.__new__(rag.RAGService)
    service.neo4j = Neo4j()
    from contextvars import ContextVar
    service._active_llm = ContextVar("t", default=None)
    with patch.object(rag, "QUESTION_CLASSIFICATION_ENABLED", False), \
            patch.object(rag, "vector_db_service", Vectors()), \
            patch("postgres.session._get_engine", lambda: engine), \
            patch.object(rag.RAGService, "_retrieve_chunks", lambda self, *a, **k: []), \
            patch.object(rag.RAGService, "_phone_windows", lambda self, *a, **k: []), \
            patch.object(rag.RAGService, "_phone_contact_passages", lambda self, *a, **k: []), \
            patch.object(rag.RAGService, "_case_search_start", staticmethod(lambda *a, **k: None)), \
            patch.object(rag.RAGService, "_case_search_passages", lambda self, *a, **k: []), \
            patch.object(rag.RAGService, "_retrieve_entities", lambda self, *a, **k: [dict(e) for e in entities]), \
            patch.object(rag.RAGService, "_pin_citations", lambda self, case_id, answer: (answer, 0)), \
            patch.object(rag.RAGService, "_build_result_graph", lambda self, **k: {"nodes": [], "links": []}):
        service.answer_question(question, case_id=CASE, llm_context=LLM())
    return sent["context"]


class PositionsNotRead(unittest.TestCase):
    def test_a_where_question_on_a_case_with_positions_tells_the_model_chat_did_not_read_them(self):
        engine = _Engine(count=5654)
        context = _answer(QUESTION, engine)
        self.assertIn("PHONE POSITIONS NOT READ", context)
        self.assertIn("5,654 phone positions", context)
        self.assertIn("Never write that a phone or person has no location record", context)
        self.assertIn("Who overlaps with whom", context)
        sql, params = engine.sql[-1]
        self.assertIn("pol_place_observation", sql)
        self.assertIn("standing = 'active'", sql, "only positions in force are counted")
        self.assertEqual(params, {"c": CASE})

    def test_a_question_not_about_place_gets_no_note_and_no_count(self):
        engine = _Engine(count=5654)
        context = _answer("What did Travis Kell pay Lena Marsh?", engine)
        self.assertNotIn("PHONE POSITIONS NOT READ", context)
        self.assertFalse([s for s, _ in engine.sql if "pol_place_observation" in s])

    def test_a_case_without_positions_gets_no_note(self):
        self.assertNotIn("PHONE POSITIONS NOT READ", _answer(QUESTION, _Engine(count=0)))

    def test_an_unreadable_count_still_says_chat_did_not_read_positions(self):
        context = _answer(QUESTION, _Engine(error=RuntimeError("db down")))
        self.assertIn("PHONE POSITIONS NOT READ", context)
        self.assertIn("Chat does not read phone positions", context)

    def test_place_words(self):
        from services.rag_service import RAGService
        for q in ("Where was Kell on 13 March?", "Were the three phones together?", "Did Okafor travel to Dublin?",
                  "Who met at the yard?", "What is Kell's location history?", "Did Brianna go to the bank?"):
            self.assertTrue(RAGService._PLACE_QUESTION.search(q), q)
        for q in ("How much did Kell pay Marsh?", "Who sent the message about the van?"):
            self.assertFalse(RAGService._PLACE_QUESTION.search(q), q)


if __name__ == "__main__":
    unittest.main()
