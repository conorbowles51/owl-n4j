"""
RAG Service - orchestrates context retrieval and AI question answering.

Handles:
- Hybrid retrieval: chunk search + entity search + graph traversal
- Cypher query generation and execution for structural questions
- Question classification (semantic vs structural vs hybrid)
- Re-ranking of retrieved results
- Answer synthesis with citation support
"""

import json
import os
import re
import sys
import time
from contextvars import ContextVar
from typing import Dict, List, Optional, Any

from services.neo4j_service import neo4j_service
from services.llm_service import llm_service
from config import (
    VECTOR_SEARCH_ENABLED, VECTOR_SEARCH_TOP_K,
    HYBRID_FILTERING_ENABLED,
    CHUNK_SEARCH_ENABLED, CHUNK_SEARCH_TOP_K,
    ENTITY_SEARCH_ENABLED, ENTITY_SEARCH_TOP_K, GRAPH_TRAVERSAL_DEPTH,
    QUESTION_CLASSIFICATION_ENABLED,
    RERANK_ENABLED, RERANK_METHOD, RERANK_TOP_CHUNKS, RERANK_TOP_ENTITIES, CONTEXT_TOKEN_BUDGET,
    EMBEDDING_PROVIDER, EMBEDDING_MODEL,
)
from services.vector_search_settings import get_confidence_threshold
from utils.prompt_trace import log_section

# Try to import vector DB services (optional)
try:
    from services.vector_db_service import vector_db_service
    from services.embedding_service import embedding_service
    VECTOR_DB_AVAILABLE = embedding_service is not None and VECTOR_SEARCH_ENABLED
except (ImportError, ValueError, AttributeError):
    VECTOR_DB_AVAILABLE = False
    vector_db_service = None
    embedding_service = None


def _document_key(file_name: str) -> str:
    """The graph's document key for a file name (the same rule as the evidence engine's normalize_document_key)."""
    key = re.sub(r"[\s_]+", "-", str(file_name).strip().lower())
    key = re.sub(r"[^a-z0-9\-]", "", key)
    return re.sub(r"-+", "-", key).strip("-")


class RAGService:
    """Service for RAG-based question answering over the graph."""

    def __init__(self):
        self.neo4j = neo4j_service
        self.llm = llm_service
        self._active_llm: ContextVar[Any] = ContextVar("rag_active_llm", default=None)

    def _get_llm(self):
        return self._active_llm.get() or self.llm.create_context()

    # =====================
    # Schema & Context Builders (preserved from original)
    # =====================

    def _build_schema_info(self, graph_summary: Dict) -> str:
        """Build schema description for Cypher generation."""
        entity_types = list(graph_summary.get("entity_types", {}).keys())
        rel_types = list(graph_summary.get("relationship_types", {}).keys())

        # Build list of available entities with their keys
        entities_by_type = {}
        for entity in graph_summary.get("entities", []):
            etype = entity.get("type", "Unknown")
            if etype not in entities_by_type:
                entities_by_type[etype] = []
            entities_by_type[etype].append({
                "name": entity.get("name"),
                "key": entity.get("key")
            })

        # Format entities list
        entities_list = []
        for etype, entities in entities_by_type.items():
            entities_list.append(f"\n{etype}:")
            for e in entities[:30]:  # Limit per type to avoid token explosion
                entities_list.append(f"  - name: '{e['name']}', key: '{e['key']}'")
            if len(entities) > 30:
                entities_list.append(f"  ... and {len(entities) - 30} more")

        entities_str = "\n".join(entities_list)
        rel_types_str = ", ".join(rel_types) if rel_types else "None"

        return f"""=== GRAPH SCHEMA ===

ENTITY TYPES: {', '.join(entity_types)}

RELATIONSHIP TYPES (use ONLY these exact types): {rel_types_str}

ENTITY PROPERTIES: key, name, summary, notes
RELATIONSHIP PROPERTIES: (relationships have no custom properties, only use type())

=== AVAILABLE ENTITIES ===
{entities_str}

=== RULES ===
1. Use ONLY the relationship types listed above - do not invent types like PAYMENT, TRANSACTION, etc.
2. Use ONLY the exact 'key' values from the entities list
3. For relationship info, use type(r) to get the relationship type name
4. Entity properties are: key, name, summary, notes (no 'type' property - use labels(n)[0] instead)

=== EXAMPLE QUERIES ===
- Find a person: MATCH (p:Person {{key: 'john-smith'}}) RETURN p.name, p.summary
- Find connections: MATCH (a {{key: 'some-key'}})-[r]-(b) RETURN a.name, type(r), b.name
- Find specific relationship: MATCH (a)-[r:TRANSFERRED_TO]->(b) RETURN a.name, b.name
- Get entity type: MATCH (n {{key: 'some-key'}}) RETURN n.name, labels(n)[0] AS type
"""

    def _build_full_context(self, graph_summary: Dict, max_entities: int = 200) -> str:
        """Build context string from full graph summary."""
        lines = [
            "=== INVESTIGATION GRAPH OVERVIEW ===",
            f"Total Entities: {graph_summary.get('total_nodes', 0)}",
            f"Total Relationships: {graph_summary.get('total_relationships', 0)}",
            "",
            "Entity Types:",
        ]

        for etype, count in graph_summary.get("entity_types", {}).items():
            lines.append(f"  - {etype}: {count}")

        lines.append("")
        lines.append("Relationship Types:")
        for rtype, count in graph_summary.get("relationship_types", {}).items():
            lines.append(f"  - {rtype}: {count}")

        lines.append("")
        lines.append("=== ENTITIES ===")

        entities = graph_summary.get("entities", [])
        total_entities = len(entities)

        if total_entities > max_entities:
            lines.append(f"Showing {max_entities} of {total_entities} entities (most relevant):")
            entities_with_content = [e for e in entities if e.get("summary") or e.get("notes")]
            entities_without_content = [e for e in entities if not (e.get("summary") or e.get("notes"))]
            entities_with_content.sort(key=lambda e: len(e.get("summary", "") + e.get("notes", "")), reverse=True)
            entities_to_show = entities_with_content[:max_entities]
            if len(entities_to_show) < max_entities:
                remaining = max_entities - len(entities_to_show)
                entities_to_show.extend(entities_without_content[:remaining])
            entities = entities_to_show
        else:
            entities.sort(key=lambda e: len(e.get("summary", "") + e.get("notes", "")), reverse=True)
            entities = entities[:max_entities]

        for entity in entities:
            lines.append(f"\n[{entity['type']}] {entity['name']} (key: {entity['key']})")
            if entity.get("summary"):
                summary = entity["summary"]
                if len(summary) > 1000:
                    summary = summary[:1000] + "..."
                lines.append(f"  Summary: {summary}")
            if entity.get("notes"):
                notes = entity["notes"]
                if len(notes) > 800:
                    notes = notes[:800] + "..."
                lines.append(f"  Notes: {notes}")

        if total_entities > max_entities:
            lines.append(f"\n... and {total_entities - max_entities} more entities")

        return "\n".join(lines)

    def _build_focused_context(self, node_context: Dict) -> str:
        """Build context string from selected nodes."""
        lines = [
            "=== SELECTED ENTITIES AND CONNECTIONS ===",
        ]

        for entity in node_context.get("selected_entities", []):
            lines.append(f"\n[{entity['type']}] {entity['name']} (key: {entity['key']})")

            if entity.get("summary"):
                lines.append(f"  Summary: {entity['summary']}")

            if entity.get("notes"):
                notes = entity["notes"]
                if len(notes) > 500:
                    notes = notes[:500] + "..."
                lines.append(f"  Notes: {notes}")

            if entity.get("connections"):
                lines.append("  Connections:")
                for conn in entity["connections"]:
                    direction = "\u2192" if conn["direction"] == "outgoing" else "\u2190"
                    lines.append(
                        f"    {direction} [{conn['relationship']}] {conn['name']} ({conn['type']})"
                    )
                    if conn.get("summary"):
                        lines.append(f"       Summary: {conn['summary'][:200]}")

        return "\n".join(lines)

    def _format_document_summary(self, doc_results: List[Dict]) -> str:
        """Format a summary of document search results for display in the answer.

        Groups chunks by document, shows best relevance per doc,
        and lists doc-scoped (selected) documents first.
        """
        if not doc_results:
            return ""

        # Group by document: track best distance, best page, and doc-scoped status
        doc_info = {}  # filename -> {best_distance, best_page, doc_scoped, chunk_count}
        for chunk in doc_results:
            metadata = chunk.get("metadata", {})
            filename = metadata.get("filename", metadata.get("doc_name", chunk.get("id", "Unknown")))
            distance = chunk.get("distance")
            is_doc_scoped = chunk.get("_doc_scoped", False)

            # The passage's page, or None when its metadata gives none: an unknown page is never page 1.
            from services.case_citations import chunk_cite, chunk_page
            page_start = chunk_page(metadata)
            cite = chunk_cite({**metadata, "filename": filename})

            if filename not in doc_info:
                doc_info[filename] = {
                    "best_distance": distance,
                    "best_page": page_start,
                    "cite": cite,
                    "doc_scoped": is_doc_scoped,
                    "chunk_count": 1,
                }
            else:
                doc_info[filename]["chunk_count"] += 1
                if is_doc_scoped:
                    doc_info[filename]["doc_scoped"] = True
                if distance is not None:
                    current_best = doc_info[filename]["best_distance"]
                    if current_best is None or distance < current_best:
                        doc_info[filename]["best_distance"] = distance
                        doc_info[filename]["best_page"] = page_start
                        doc_info[filename]["cite"] = cite

        # Sort: doc-scoped first, then by best distance
        sorted_docs = sorted(
            doc_info.items(),
            key=lambda x: (not x[1]["doc_scoped"], x[1]["best_distance"] or float("inf"))
        )

        lines = [
            "**\U0001f4c4 Relevant Documents Found:**",
            ""
        ]

        # Compute relative relevance: normalise distances to 0-100% range
        # using the best and worst distances in the result set
        all_distances = [info["best_distance"] for _, info in sorted_docs if info["best_distance"] is not None]
        min_dist = min(all_distances) if all_distances else 0
        max_dist = max(all_distances) if all_distances else 1
        dist_range = max_dist - min_dist if max_dist > min_dist else 1.0

        for i, (filename, info) in enumerate(sorted_docs, 1):
            distance = info["best_distance"]
            if distance is not None:
                # Normalised relevance: closest = 100%, furthest = ~10%
                normalised = 1.0 - ((distance - min_dist) / dist_range)
                relevance_score = max(10.0, normalised * 90.0 + 10.0)
            else:
                relevance_score = None

            from urllib.parse import quote
            doc_link = info.get("cite") or f"doc://{quote(filename, safe='')}"
            line = f"{i}. [**{filename}**]({doc_link})"
            if relevance_score is not None:
                line += f" (Relevance: {relevance_score:.1f}%)"
            if info["doc_scoped"]:
                line += " \U0001f4cd"  # 📍 pin emoji for selected doc
            lines.append(line)

        lines.append("")
        lines.append("These sources were analyzed to answer your question.")
        lines.append("")

        return "\n".join(lines)

    # =====================
    # Neo4j Helpers (preserved from original)
    # =====================

    def _get_document_nodes_from_neo4j(self, doc_ids: List[str]) -> List[Dict]:
        """Get Document nodes from Neo4j by vector_db_id."""
        if not doc_ids:
            return []

        try:
            cypher = """
            MATCH (d:Document)
            WHERE d.vector_db_id IN $doc_ids
            RETURN
                id(d) AS neo4j_id,
                d.id AS id,
                d.key AS key,
                d.name AS name,
                labels(d)[0] AS type,
                d.summary AS summary,
                d.notes AS notes,
                properties(d) AS properties
            """
            results = self.neo4j.run_cypher(cypher, params={"doc_ids": doc_ids})

            nodes = []
            for record in results:
                props = record.get("properties") or {}
                node = {
                    "neo4j_id": record.get("neo4j_id"),
                    "id": record.get("id") or record.get("key"),
                    "key": record.get("key"),
                    "name": record.get("name") or record.get("key"),
                    "type": record.get("type") or "Document",
                    "summary": record.get("summary"),
                    "notes": record.get("notes"),
                    "properties": props,
                }
                nodes.append(node)

            return nodes
        except Exception as e:
            print(f"[RAG] Error getting document nodes: {e}")
            return []

    def _classify_selected_keys(
        self,
        selected_keys: List[str],
        case_id: Optional[str] = None,
    ) -> tuple:
        """
        Classify selected_keys into document keys and entity keys
        by querying Neo4j for node labels.

        Returns:
            Tuple of (doc_keys: List[str], entity_keys: List[str])
        """
        if not selected_keys:
            return [], []

        try:
            with self.neo4j.session() as session:
                case_filter = "AND n.case_id = $case_id" if case_id else ""
                query = f"""
                MATCH (n)
                WHERE n.key IN $keys {case_filter}
                RETURN n.key AS key, labels(n) AS labels
                """
                params = {"keys": selected_keys}
                if case_id:
                    params["case_id"] = case_id
                results = session.run(query, **params)

                doc_keys = []
                entity_keys = []
                for record in results:
                    key = record["key"]
                    labels = record["labels"]
                    if "Document" in labels:
                        doc_keys.append(key)
                    else:
                        entity_keys.append(key)

                return doc_keys, entity_keys
        except Exception as e:
            print(f"[RAG] Error classifying selected keys: {e}")
            # Fall back: treat all as entity keys (backward-compatible)
            return [], selected_keys

    def _get_entities_for_documents(
        self,
        doc_keys: List[str],
        case_id: str,
        debug_log: Optional[Dict] = None,
    ) -> List[str]:
        """
        Query Neo4j for entity keys that have MENTIONED_IN relationships
        to the specified document(s).

        Returns:
            List of entity keys mentioned in the selected documents.
        """
        if not doc_keys or not case_id:
            return []
        try:
            with self.neo4j.session() as session:
                query = """
                    MATCH (entity)-[:MENTIONED_IN]->(doc:Document)
                    WHERE doc.key IN $doc_keys
                      AND doc.case_id = $case_id
                      AND entity.case_id = $case_id
                    RETURN DISTINCT entity.key AS key
                """
                results = session.run(query, doc_keys=doc_keys, case_id=case_id)
                entity_keys = [record["key"] for record in results if record["key"]]

                print(f"[RAG] Document-entity discovery: {len(entity_keys)} entities "
                      f"from {len(doc_keys)} documents")

                if debug_log is not None:
                    debug_log["doc_entity_discovery"] = {
                        "doc_keys": doc_keys,
                        "entity_keys_found": len(entity_keys),
                        "entity_keys": entity_keys[:30],
                    }

                return entity_keys
        except Exception as e:
            print(f"[RAG] Document-entity discovery error: {e}")
            return []

    def _get_documents_for_entities(
        self,
        entity_keys: List[str],
        case_id: str,
        limit: int = 500,
    ) -> List[str]:
        """Return source document keys linked to a bounded entity scope."""
        if not entity_keys or not case_id:
            return []
        try:
            with self.neo4j.session() as session:
                results = session.run(
                    """
                    MATCH (entity)-[:MENTIONED_IN]-(doc:Document)
                    WHERE entity.key IN $entity_keys
                      AND entity.case_id = $case_id
                      AND doc.case_id = $case_id
                    RETURN DISTINCT doc.key AS key
                    LIMIT $limit
                    """,
                    entity_keys=entity_keys,
                    case_id=case_id,
                    limit=max(1, min(int(limit), 2000)),
                )
                return [record["key"] for record in results if record["key"]]
        except Exception as exc:
            print(f"[RAG] Error finding documents for scoped entities: {exc}")
            return []

    def _chunk_space(self) -> str:
        """The distance space of the chunk collection (services/retrieval_fusion.py), read once."""
        space = getattr(self, "_chunk_space_cache", None)
        if space is None:
            from services.retrieval_fusion import collection_space
            collection = getattr(vector_db_service, "chunk_collection", None) if vector_db_service is not None else None
            try:
                space = collection_space(collection) if collection is not None else "l2"
            except Exception:  # noqa: BLE001 - Chroma's default
                space = "l2"
            self._chunk_space_cache = space
        return space

    def _chunk_doc_keys(self, doc_keys: List[str], case_id: Optional[str]) -> List[str]:
        """The passage keys of Document nodes: a node's key, and the document key of its file name.

        Passages carry ``doc_key``, the file name's document key (evidence-engine chunk_embed). A Document node made
        by the ledger's projection is keyed ``DOC-<hash>`` and one made by the extraction model by an entity id, so
        filtering passages by the node key alone found none of their passages (lx-retrieval C).
        """
        keys = [k for k in dict.fromkeys(doc_keys or []) if k]
        if not keys or not case_id:
            return keys
        try:
            with self.neo4j.session() as session:
                rows = session.run(
                    "MATCH (d:Document {case_id: $case_id}) WHERE d.key IN $keys RETURN d.key AS key, d.name AS name",
                    keys=keys, case_id=case_id)
                names = [row["name"] for row in rows if row["name"]]
        except Exception as exc:  # noqa: BLE001 - the node keys alone, as before
            print(f"[RAG] Error reading document names: {exc}")
            return keys
        return list(dict.fromkeys(keys + [k for k in (_document_key(n) for n in names) if k]))

    def _get_document_node_by_key(self, doc_key: str, case_id: str) -> Optional[Dict]:
        """Get a Document node from Neo4j by its key."""
        try:
            with self.neo4j.session() as session:
                result = session.run(
                    """
                    MATCH (d:Document {key: $doc_key, case_id: $case_id})
                    RETURN id(d) AS neo4j_id, d.key AS key, d.name AS name,
                           d.summary AS summary, d.notes AS notes,
                           properties(d) AS properties
                    """,
                    doc_key=doc_key, case_id=case_id,
                )
                record = result.single()
                if record:
                    return dict(record)
            return None
        except Exception as e:
            print(f"[RAG] Error getting document node by key: {e}")
            return None

    def _get_entity_nodes_from_neo4j(self, entity_keys: List[str], case_id: str = None) -> List[Dict]:
        """Get entity nodes from Neo4j by keys, optionally filtered by case_id."""
        if not entity_keys:
            return []

        try:
            from services.neo4j_service import parse_json_field
            case_filter = "AND n.case_id = $case_id" if case_id else ""
            query = f"""
            MATCH (n)
            WHERE n.key IN $keys AND NOT n:Document {case_filter}
            RETURN
                id(n) AS neo4j_id,
                n.id AS id,
                n.key AS key,
                n.name AS name,
                labels(n)[0] AS type,
                n.summary AS summary,
                n.notes AS notes,
                n.verified_facts AS verified_facts,
                n.ai_insights AS ai_insights
            """

            nodes = []
            BATCH_SIZE = 10
            for i in range(0, len(entity_keys), BATCH_SIZE):
                batch = entity_keys[i:i + BATCH_SIZE]
                with self.neo4j.session() as session:
                    params = {"keys": batch}
                    if case_id:
                        params["case_id"] = case_id
                    results = session.run(query, **params)

                    for record in results:
                        node = {
                            "neo4j_id": record.get("neo4j_id"),
                            "id": record.get("id") or record.get("key"),
                            "key": record.get("key"),
                            "name": record.get("name") or record.get("key"),
                            "type": record.get("type"),
                            "summary": record.get("summary"),
                            "notes": record.get("notes"),
                            "verified_facts": parse_json_field(record.get("verified_facts")),
                            "ai_insights": parse_json_field(record.get("ai_insights")),
                        }
                        nodes.append(node)

            return nodes
        except Exception as e:
            print(f"[RAG] Error getting entity nodes: {e}")
            return []

    def _get_relationships_between_nodes(self, node_keys: List[str]) -> List[Dict]:
        """Get relationships between given nodes."""
        if not node_keys or len(node_keys) < 2:
            return []

        try:
            with self.neo4j.session() as session:
                query = """
                MATCH (a)-[r]->(b)
                WHERE a.key IN $keys AND b.key IN $keys
                RETURN
                    a.key AS source,
                    b.key AS target,
                    type(r) AS type,
                    properties(r) AS properties
                """
                results = session.run(query, keys=node_keys)

                links = []
                for record in results:
                    link = {
                        "source": record["source"],
                        "target": record["target"],
                        "type": record["type"],
                        "properties": record.get("properties") or {},
                    }
                    links.append(link)

                return links
        except Exception as e:
            print(f"[RAG] Error getting relationships: {e}")
            return []

    # =====================
    # Cypher Query (preserved from original)
    # =====================

    # The chat shows at most this many rows of a generated query's answer and says when there were more.
    CYPHER_CONTEXT_ROWS = 20

    def _try_cypher_query(
        self,
        question: str,
        graph_summary: Dict,
        debug_log: Optional[Dict] = None,
        case_id: Optional[str] = None,
    ) -> Optional[str]:
        """
        Try to generate and execute a Cypher query for specific questions.
        Returns query results as formatted string, or None if not applicable.

        The model's query runs only inside the asking case: it must bind every node and relationship to
        $case_id (the case-scope grammar in services.agent.cypher_safety), the server supplies $case_id,
        and it runs in a READ transaction with a time limit, so the database refuses any write.
        """
        if not case_id:
            return None
        schema_info = self._build_schema_info(graph_summary)
        cypher = self._get_llm().generate_cypher(question, schema_info)
        print("Cypher: ", cypher)
        if not cypher:
            return None

        from services.agent.cypher_safety import UnsafeCypherError, run_case_cypher

        if debug_log is not None:
            debug_log["cypher_answer_query"] = {"generated_cypher": cypher}
        try:
            results, truncated = run_case_cypher(
                cypher, case_id=str(case_id), max_rows=self.CYPHER_CONTEXT_ROWS
            )
        except UnsafeCypherError as e:
            print(f"[RAG] Generated Cypher refused (not case-scoped read): {e}")
            if debug_log is not None:
                debug_log["cypher_answer_query"]["refused"] = str(e)
            return None
        except Exception as e:
            print(f"Cypher execution error: {e}")
            if debug_log is not None:
                debug_log["cypher_answer_query"]["error"] = str(e)
            return None

        if not results:
            if debug_log is not None:
                debug_log["cypher_answer_query"]["results"] = "No results"
            return None

        lines = [f"Query executed: {cypher}", "", "Results:"]
        for i, row in enumerate(results):
            lines.append(f"  {i + 1}. {row}")
        if truncated:
            lines.append(
                f"  (only the first {len(results)} rows are shown; the query returned more)"
            )

        if debug_log is not None:
            debug_log["cypher_answer_query"]["results"] = {
                "rows_returned": len(results),
                "truncated": truncated,
                "sample_results": results[:10],
            }
        return "\n".join(lines)

    # =====================
    # NEW: Hybrid Retrieval Helpers
    # =====================

    def _retrieve_chunks(
        self,
        question: str,
        case_id: Optional[str] = None,
        doc_keys: Optional[List[str]] = None,
        confidence_threshold: Optional[float] = None,
        debug_log: Optional[Dict] = None,
        strict_doc_scope: bool = False,
    ) -> List[Dict]:
        """Chunks by meaning; when meaning search fails, by the question's words, and the answer says so
        (lx-docsearch decision 1). Never a silent empty context."""
        from services import meaning_search
        try:
            found = self._retrieve_chunks_by_meaning(
                question, case_id, doc_keys=doc_keys, confidence_threshold=confidence_threshold,
                debug_log=debug_log, strict_doc_scope=strict_doc_scope)
        except Exception as exc:
            return self._retrieve_chunks_by_words(question, case_id, doc_keys=doc_keys, debug_log=debug_log,
                                                  strict_doc_scope=strict_doc_scope,
                                                  failure=meaning_search.describe_failure(exc))
        collection = getattr(vector_db_service, "chunk_collection", None) if VECTOR_DB_AVAILABLE else None
        if case_id and debug_log is not None and collection is not None:
            note = meaning_search.gap_sentence(meaning_search.vector_gap(case_id, collection=collection))
            if note:
                debug_log.setdefault("search_notes", []).append(note)
        return found

    def _retrieve_chunks_by_words(
        self,
        question: str,
        case_id: Optional[str],
        *,
        doc_keys: Optional[List[str]],
        debug_log: Optional[Dict],
        strict_doc_scope: bool,
        failure: tuple,
    ) -> List[Dict]:
        from services import meaning_search
        code, reason = failure
        if not case_id:
            return []
        if strict_doc_scope and not doc_keys:
            if debug_log is not None:
                debug_log["chunk_search"] = {"enabled": True, "source": "word", "strict_scope": True,
                                             "total_results": 0, "filtered_results": 0, "meaning_error": reason,
                                             "reason": "No source documents are linked to the scoped entities"}
            return []
        try:
            from uuid import UUID
            from sqlalchemy import select
            from postgres.models.evidence import EvidenceFile
            from postgres.session import get_background_session
            with get_background_session() as db:
                scoped_ids = None
                if doc_keys:
                    wanted = set(doc_keys)
                    scoped_ids = [fid for fid, name in db.execute(
                        select(EvidenceFile.id, EvidenceFile.original_filename)
                        .where(EvidenceFile.case_id == UUID(str(case_id)))).all()
                        if _document_key(name or "") in wanted]
                if strict_doc_scope:
                    found = meaning_search.word_search_documents(
                        db, case_id=case_id, query=question, limit=CHUNK_SEARCH_TOP_K, offset=0,
                        snippet_context=600, evidence_ids=scoped_ids)
                else:
                    found = meaning_search.word_search_documents(
                        db, case_id=case_id, query=question, limit=CHUNK_SEARCH_TOP_K, offset=0,
                        snippet_context=600)
                    if scoped_ids:
                        # The selected documents are searched on their own first, so a case-wide cut never
                        # drops them (as the meaning search's doc-scoped phase does).
                        scoped = meaning_search.word_search_documents(
                            db, case_id=case_id, query=question, limit=CHUNK_SEARCH_TOP_K, offset=0,
                            snippet_context=600, evidence_ids=scoped_ids)
                        seen = {d["evidence_file_id"] for d in scoped["documents"]}
                        for d in scoped["documents"]:
                            d["_doc_scoped"] = True
                        found["documents"] = scoped["documents"] + [
                            d for d in found["documents"] if d["evidence_file_id"] not in seen]
        except Exception as exc:
            note = ("Meaning search unavailable (%s), and the word search could not run either (%s); no document "
                    "text was searched for this answer." % (reason, type(exc).__name__))
            print(f"[RAG] Word search fallback error: {exc}")
            if debug_log is not None:
                debug_log["chunk_search"] = {"enabled": True, "source": "none", "error": str(exc)[:300],
                                             "meaning_error": reason}
                debug_log.setdefault("search_notes", []).append(note)
            return []
        chunks = []
        for doc in found["documents"]:
            for chunk in meaning_search.word_hit_chunks({"documents": [doc]}):
                chunk["_doc_scoped"] = bool(doc.get("_doc_scoped") or strict_doc_scope)
                chunks.append(chunk)
        note = meaning_search.fallback_note(reason, searchable_documents=found["searchable_documents"],
                                            case_documents=found["case_documents"])
        print(f"[RAG] {note} {found['total_documents']} document(s) matched; {len(chunks)} hit(s) used")
        if debug_log is not None:
            debug_log["chunk_search"] = {
                "enabled": True, "source": "word", "meaning_error": reason, "meaning_error_code": code,
                "terms_searched": found["terms_searched"], "phrase_searched": found["phrase_searched"],
                "terms_not_searched": found["terms_not_searched"],
                "total_documents": found["total_documents"], "returned_documents": found["returned_documents"],
                "total_results": len(chunks), "filtered_results": len(chunks),
                "case_documents": found["case_documents"], "searchable_documents": found["searchable_documents"],
            }
            notes = debug_log.setdefault("search_notes", [])
            notes.append(note)
            if found["total_documents"] > found["returned_documents"]:
                notes.append("%d documents hold the words; the answer read the first %d."
                             % (found["total_documents"], found["returned_documents"]))
        return chunks

    def _retrieve_chunks_by_meaning(
        self,
        question: str,
        case_id: Optional[str] = None,
        doc_keys: Optional[List[str]] = None,
        confidence_threshold: Optional[float] = None,
        debug_log: Optional[Dict] = None,
        strict_doc_scope: bool = False,
    ) -> List[Dict]:
        """
        Retrieve relevant text chunks via vector search.
        Falls back to document-level search if chunks collection is empty.

        When doc_keys is provided, uses two-phase retrieval:
        Phase 1: Retrieve chunks scoped to the selected document(s)
        Phase 2: Fill remaining budget from case-wide search

        Returns:
            List of result dicts with: id, text, metadata, distance
        """
        if not VECTOR_DB_AVAILABLE:
            raise RuntimeError("the vector store is not available")

        try:
            print("[RAG] Generating chunk embedding..."); sys.stdout.flush()
            query_embedding = embedding_service.generate_embedding(question)
            print("[RAG] Chunk embedding done"); sys.stdout.flush()
            # Enforce case_id isolation — never search without it
            if not case_id:
                if debug_log is not None:
                    debug_log["chunk_search"] = {"enabled": False, "reason": "No case_id provided"}
                return []
            vector_filter = {"case_id": case_id}
            # Read now, not at import: a change saved by an administrator applies from the next search.
            threshold = confidence_threshold if confidence_threshold is not None else get_confidence_threshold()

            if strict_doc_scope and not doc_keys:
                if debug_log is not None:
                    debug_log["chunk_search"] = {
                        "enabled": True,
                        "source": "scoped_chunks",
                        "strict_scope": True,
                        "total_results": 0,
                        "filtered_results": 0,
                        "reason": "No source documents are linked to the scoped entities",
                    }
                return []

            # Try chunk-level search first
            print("[RAG] Searching chunk vectors (ChromaDB)..."); sys.stdout.flush()
            chunk_count = vector_db_service.count_chunks()
            doc_scoped_count = 0

            if CHUNK_SEARCH_ENABLED and chunk_count > 0:
                # Phase 1: Document-scoped search (if doc_keys provided)
                doc_scoped_results = []
                if doc_keys:
                    if len(doc_keys) == 1:
                        doc_filter = {"$and": [{"case_id": case_id}, {"doc_key": doc_keys[0]}]}
                    else:
                        doc_filter = {"$and": [{"case_id": case_id}, {"doc_key": {"$in": doc_keys}}]}

                    doc_scoped_results = vector_db_service.search_chunks(
                        query_embedding=query_embedding,
                        top_k=CHUNK_SEARCH_TOP_K,
                        filter_metadata=doc_filter,
                    )
                    # Mark as doc-scoped for downstream boosting
                    for r in doc_scoped_results:
                        r["_doc_scoped"] = True
                    doc_scoped_count = len(doc_scoped_results)
                    print(f"[RAG] Doc-scoped chunk search: {doc_scoped_count} results "
                          f"from {len(doc_keys)} document(s)")

                # Phase 2: Case-wide search. A strict entity scope deliberately
                # excludes this fill step so unrelated case evidence cannot leak
                # into a Significant-layer answer.
                already_retrieved_ids = {r["id"] for r in doc_scoped_results}
                case_wide_all = [] if strict_doc_scope else vector_db_service.search_chunks(
                    query_embedding=query_embedding,
                    top_k=CHUNK_SEARCH_TOP_K,
                    filter_metadata=vector_filter,
                )
                case_wide_results = []
                for r in case_wide_all:
                    if r["id"] not in already_retrieved_ids:
                        r["_doc_scoped"] = False
                        case_wide_results.append(r)

                # Combine: doc-scoped first, then case-wide
                all_results = doc_scoped_results + case_wide_results

                # Log when no chunks found for this case
                if not all_results and chunk_count > 0:
                    print(f"[RAG] No chunks found for case_id={case_id} (total chunks: {chunk_count})")
                source = "scoped_chunks" if strict_doc_scope else "chunks"
            else:
                # No chunks available — return empty
                all_results = []
                source = "chunks"

            # Apply confidence threshold: the saved value is a maximum squared-L2 distance (the live collections'
            # space); it is applied as the cosine similarity it means, so a cosine collection reads it the same way
            from services.retrieval_fusion import min_similarity, similarity
            space = self._chunk_space()
            floor = min_similarity(threshold)
            filtered = []
            for r in all_results:
                distance = r.get("distance")
                if distance is None or similarity(distance, space) >= floor - 1e-12:
                    filtered.append(r)

            print(f"[RAG] Chunk search ({source}): {len(all_results)} total, {len(filtered)} after threshold ({threshold})"
                  + (f" ({doc_scoped_count} doc-scoped)" if doc_scoped_count else ""))

            if debug_log is not None:
                debug_log["chunk_search"] = {
                    "enabled": True,
                    "source": source,
                    "chunks_in_db": chunk_count,
                    "top_k": CHUNK_SEARCH_TOP_K if source == "chunks" else VECTOR_SEARCH_TOP_K,
                    "confidence_threshold": threshold,
                    "doc_keys": doc_keys or [],
                    "strict_scope": strict_doc_scope,
                    "doc_scoped_count": doc_scoped_count,
                    "total_results": len(all_results),
                    "filtered_results": len(filtered),
                    "results": [
                        {
                            "id": r["id"],
                            "doc_name": r.get("metadata", {}).get("doc_name", r.get("metadata", {}).get("filename", "Unknown")),
                            "distance": r.get("distance"),
                            "doc_scoped": r.get("_doc_scoped", False),
                            "text_preview": r.get("text", "")[:200] + "..." if len(r.get("text", "")) > 200 else r.get("text", ""),
                        }
                        for r in filtered[:10]
                    ],
                }

            return filtered

        except Exception as e:
            print(f"[RAG] Chunk search error: {e}")
            import traceback
            traceback.print_exc()
            raise

    def _retrieve_entities(
        self,
        question: str,
        case_id: Optional[str] = None,
        top_k: Optional[int] = None,
        debug_log: Optional[Dict] = None,
        allowed_entity_keys: Optional[List[str]] = None,
        query_embedding: Optional[List[float]] = None,
        vectors: Any = None,
    ) -> List[Dict]:
        """
        Retrieve relevant entities via vector search, then enrich from Neo4j. ``query_embedding`` and ``vectors``
        let a caller that has already embedded the question (the agent's document search) reuse it.

        Returns:
            List of entity dicts from Neo4j with verified_facts, ai_insights, and distance scores.
        """
        vectors = vectors if vectors is not None else vector_db_service
        if not ENTITY_SEARCH_ENABLED or (query_embedding is None and not VECTOR_DB_AVAILABLE):
            if debug_log is not None:
                debug_log["entity_search"] = {"enabled": False, "reason": "Disabled or unavailable"}
            return []

        if allowed_entity_keys is not None and not allowed_entity_keys:
            if debug_log is not None:
                debug_log["entity_search"] = {
                    "enabled": True,
                    "strict_scope": True,
                    "vector_results": 0,
                    "enriched_entities": 0,
                }
            return []

        top_k = top_k or ENTITY_SEARCH_TOP_K
        if allowed_entity_keys is not None:
            top_k = min(500, max(top_k, len(allowed_entity_keys) * 4))

        try:
            print("[RAG] Generating entity embedding..."); sys.stdout.flush()
            try:
                if query_embedding is None:
                    query_embedding = embedding_service.generate_embedding(question)
            except Exception as exc:
                return self._retrieve_entities_by_name(question, case_id, top_k=top_k, debug_log=debug_log,
                                                       allowed_entity_keys=allowed_entity_keys, exc=exc)
            print("[RAG] Entity embedding done"); sys.stdout.flush()
            if vectors is None:
                # No vector store: the meaning search cannot run. A failed embedding above still reaches the name search.
                if debug_log is not None:
                    debug_log["entity_search"] = {"enabled": False, "reason": "Disabled or unavailable"}
                return []

            # Enforce case_id isolation — never search without it
            if not case_id:
                if debug_log is not None:
                    debug_log["entity_search"] = {"enabled": False, "reason": "No case_id provided"}
                return []
            vector_filter = {"case_id": case_id}

            print("[RAG] Searching entity vectors (ChromaDB)..."); sys.stdout.flush()
            entity_results = vectors.search_entities(
                query_embedding=query_embedding,
                top_k=top_k,
                filter_metadata=vector_filter,
            )
            if allowed_entity_keys is not None:
                allowed = set(allowed_entity_keys)
                entity_results = [
                    item for item in entity_results if item.get("id") in allowed
                ]
            print(f"[RAG] Entity vector search done: {len(entity_results)} results"); sys.stdout.flush()

            # Log when no entities found for this case (do NOT fall back to unfiltered search)
            if not entity_results and case_id:
                print(f"[RAG] No entities found for case_id={case_id}")

            # Get full entity details from Neo4j (including verified_facts, connections)
            entity_keys = [r["id"] for r in entity_results if r.get("id")]
            if not entity_keys:
                if debug_log is not None:
                    debug_log["entity_search"] = {"enabled": True, "vector_results": 0, "enriched_entities": 0}
                return []

            enriched_entities = self._get_entity_nodes_from_neo4j(entity_keys, case_id=case_id)

            # Attach distance scores from vector search
            distance_map = {r["id"]: r.get("distance", 1.0) for r in entity_results}
            for entity in enriched_entities:
                entity["distance"] = distance_map.get(entity.get("key"), 1.0)

            print(f"[RAG] Entity search: {len(entity_results)} vector matches, {len(enriched_entities)} enriched from Neo4j")

            if debug_log is not None:
                debug_log["entity_search"] = {
                    "enabled": True,
                    "vector_results": len(entity_results),
                    "enriched_entities": len(enriched_entities),
                    "entity_keys": [e.get("key") for e in enriched_entities[:20]],
                    "strict_scope": allowed_entity_keys is not None,
                }

            return enriched_entities

        except Exception as e:
            print(f"[RAG] Entity search error: {e}")
            import traceback
            traceback.print_exc()
            if debug_log is not None:
                debug_log["entity_search"] = {"enabled": True, "error": str(e)}
            return []

    def _retrieve_entities_by_name(self, question, case_id, *, top_k, debug_log, allowed_entity_keys, exc):
        """Meaning search failed: entities by the existing graph name search, and the answer says so."""
        from services import meaning_search
        code, reason = meaning_search.describe_failure(exc)
        if not case_id:
            return []
        keys, matched = meaning_search.word_search_entity_keys(question, case_id=case_id, limit=top_k)
        if allowed_entity_keys is not None:
            allowed = set(allowed_entity_keys)
            keys = [k for k in keys if k in allowed]
        entities = self._get_entity_nodes_from_neo4j(keys, case_id=case_id) if keys else []
        for entity in entities:
            entity["distance"] = 1.0
            entity["_name_match"] = True
        note = "Entities were found by name instead of by meaning: %d matched." % len(entities)
        if matched > len(keys) and allowed_entity_keys is None:
            note = ("Entities were found by name instead of by meaning: %d matched the words; the %d holding "
                    "most of them were used." % (matched, len(entities)))
        if debug_log is not None:
            debug_log["entity_search"] = {"enabled": True, "source": "name", "meaning_error": reason,
                                          "meaning_error_code": code, "vector_results": 0,
                                          "enriched_entities": len(entities),
                                          "entity_keys": [e.get("key") for e in entities[:20]]}
            debug_log.setdefault("search_notes", []).append(note)
        return entities

    def _traverse_graph(
        self,
        entity_keys: List[str],
        case_id: Optional[str] = None,
        debug_log: Optional[Dict] = None,
        allowed_entity_keys: Optional[List[str]] = None,
    ) -> Dict:
        """
        Traverse the graph from matched entities to pull connected context.
        Uses existing neo4j_service.get_context_for_nodes() for 1-hop neighbors.

        Returns:
            Dict with 'selected_entities' list (same format as get_context_for_nodes)
        """
        if not entity_keys or not case_id:
            return {"selected_entities": []}

        try:
            # Process in batches to avoid large Neo4j queries
            BATCH_SIZE = 10
            all_entities = []
            for i in range(0, len(entity_keys), BATCH_SIZE):
                batch = entity_keys[i:i + BATCH_SIZE]
                print(f"[RAG] Graph traversal batch {i // BATCH_SIZE + 1}: {len(batch)} keys"); sys.stdout.flush()
                batch_context = self.neo4j.get_context_for_nodes(batch, case_id)
                all_entities.extend(batch_context.get("selected_entities", []))
            context = {"selected_entities": all_entities}

            if allowed_entity_keys is not None:
                allowed = set(allowed_entity_keys)
                scoped_entities = []
                for entity in all_entities:
                    if entity.get("key") not in allowed:
                        continue
                    scoped = dict(entity)
                    scoped["connections"] = [
                        connection
                        for connection in entity.get("connections", [])
                        if connection.get("key") in allowed
                    ]
                    scoped_entities.append(scoped)
                all_entities = scoped_entities
                context = {"selected_entities": all_entities}

            if debug_log is not None:
                debug_log["graph_traversal"] = {
                    "input_keys": entity_keys[:20],
                    "depth": GRAPH_TRAVERSAL_DEPTH,
                    "entities_returned": len(all_entities),
                }

            # Cap connections per entity to prevent memory explosion on hub nodes
            MAX_CONNECTIONS_PER_ENTITY = 25
            for entity in all_entities:
                conns = entity.get("connections", [])
                if len(conns) > MAX_CONNECTIONS_PER_ENTITY:
                    entity["connections"] = conns[:MAX_CONNECTIONS_PER_ENTITY]

            print(f"[RAG] Graph traversal: {len(entity_keys)} input keys -> {len(all_entities)} entities with connections")
            return context

        except Exception as e:
            print(f"[RAG] Graph traversal error: {e}")
            if debug_log is not None:
                debug_log["graph_traversal"] = {"error": str(e)}
            return {"selected_entities": []}

    def _graph_evidence(
        self,
        question: str,
        entity_results: List[Dict],
        graph_context: Dict,
        case_id: Optional[str],
        debug_log: Optional[Dict] = None,
        vectors: Any = None,
    ) -> List[Dict]:
        """The source passages behind the connections and entities in the context (services/graph_evidence.py)."""
        from services import graph_evidence as ge
        stats: Dict[str, Any] = {}
        vectors = vectors if vectors is not None else vector_db_service
        collection = getattr(vectors, "chunk_collection", None) if vectors is not None else None
        passages: List[Dict] = []
        if case_id and collection is not None:
            try:
                passages = ge.evidence_passages(question, entity_results, graph_context, case_id,
                                                session_factory=self.neo4j.session, collection=collection,
                                                stats=stats)
            except Exception as exc:  # noqa: BLE001 - the answer goes on with the graph's names and summaries
                print(f"[RAG] Graph evidence error: {exc}")
                stats["error"] = str(exc)[:300]
        elif case_id:
            stats["error"] = "the vector store is not available"
        if debug_log is not None:
            debug_log["graph_evidence"] = stats
        return passages

    MAX_TRAVERSAL_ENTITIES = 50

    def _traversal_keys(self, entity_results: List[Dict]) -> List[str]:
        """The entities whose connections are read: the closest 50 by distance."""
        keys = [e.get("key") for e in entity_results if e.get("key")]
        if len(keys) <= self.MAX_TRAVERSAL_ENTITIES:
            return keys
        ranked = sorted(entity_results, key=lambda e: e.get("distance") if e.get("distance") is not None else 1.0)
        return [e.get("key") for e in ranked[:self.MAX_TRAVERSAL_ENTITIES] if e.get("key")]

    def search_passages(
        self,
        question: str,
        case_id: str,
        chunks: List[Dict],
        *,
        query_embedding: Optional[List[float]] = None,
        vectors: Any = None,
        scope_entity_keys: Optional[List[str]] = None,
        debug_log: Optional[Dict] = None,
    ) -> List[Dict]:
        """The passages chat reads, for a caller that ran its own passage search (the agent's search_documents):
        entities by meaning, their connections, the passages behind those, all ranked with ``chunks`` by
        reciprocal rank fusion (services/retrieval_fusion.py). Best first; selected passages lead."""
        from services import retrieval_fusion
        debug_log = debug_log if debug_log is not None else {}
        entity_results = self._retrieve_entities(question, case_id, debug_log=debug_log,
                                                 allowed_entity_keys=scope_entity_keys,
                                                 query_embedding=query_embedding, vectors=vectors)
        graph_context = self._traverse_graph(self._traversal_keys(entity_results), case_id, debug_log=debug_log,
                                             allowed_entity_keys=scope_entity_keys)
        evidence = self._graph_evidence(question, entity_results, graph_context, case_id, debug_log, vectors=vectors)
        pinned, fused, stats = retrieval_fusion.fuse(list(chunks), evidence, entity_results)
        debug_log["fusion"] = stats
        return retrieval_fusion.select(pinned, fused, len(fused), stats)

    # =====================
    # NEW: Hybrid Context Builder
    # =====================

    def _build_hybrid_context(
        self,
        chunk_results: List[Dict],
        entity_results: List[Dict],
        graph_context: Dict,
        cypher_context: Optional[str] = None,
        question: str = "",
        model_context_window: Optional[int] = None,
        view_context_block: str = "",
    ) -> str:
        """
        Build a structured context string with multiple sections:
        - RELEVANT TEXT PASSAGES (from chunk/document search)
        - RELEVANT ENTITIES (from entity vector search with verified facts)
        - GRAPH CONNECTIONS (from graph traversal)
        - GRAPH QUERY RESULTS (from Cypher, if applicable)

        Enforces a total character budget scaled to the model's context window
        so the final context fits (approx 4 chars/token).
        """
        # Use 70% of the model's context window for context, leave 30% for
        # system prompt, question, and generated answer.
        if model_context_window and model_context_window > 0:
            MAX_CONTEXT_CHARS = int(model_context_window * 0.7 * 4)  # tokens -> chars
        else:
            MAX_CONTEXT_CHARS = 360000  # ~90k tokens, safe default for 128k models
        print(f"[RAG] Context budget: {MAX_CONTEXT_CHARS:,} chars "
              f"(model context window: {model_context_window or 'unknown'})")
        total_chars = 0
        sections = []

        if view_context_block:
            capped_view_context = view_context_block[: min(8000, MAX_CONTEXT_CHARS // 10)]
            total_chars += len(capped_view_context)
            sections.append(capped_view_context)

        # Section 1: Relevant Text Passages
        if chunk_results:
            lines = ["=== RELEVANT TEXT PASSAGES ===", ""]
            for i, chunk in enumerate(chunk_results, 1):
                metadata = chunk.get("metadata", {})
                doc_name = metadata.get("doc_name", metadata.get("filename", "Unknown"))
                page_start = metadata.get("page_start")
                page_end = metadata.get("page_end")
                page_info = ""
                if page_start and page_start != -1 and page_start != "-1":
                    page_start = int(page_start) if isinstance(page_start, str) else page_start
                    if page_end and page_end != -1 and page_end != "-1":
                        page_end = int(page_end) if isinstance(page_end, str) else page_end
                        if page_end != page_start:
                            page_info = f" (pages {page_start}-{page_end})"
                        else:
                            page_info = f" (page {page_start})"
                    else:
                        page_info = f" (page {page_start})"
                from services.case_citations import chunk_moment, clock
                if (moment := chunk_moment(metadata)) is not None:
                    page_info = f" (from {clock(moment)} to {clock(int(metadata.get('end_ms') or 0) // 1000)} of the recording)"
                distance = chunk.get("distance")
                doc_marker = " [SELECTED DOCUMENT]" if chunk.get("_doc_scoped") else ""
                lines.append(f"--- Passage {i}: {doc_name}{page_info}{doc_marker} ---")
                from services.case_citations import chunk_cite
                passage_cite = metadata.get("cite") or chunk_cite({**metadata, "filename": doc_name})
                if passage_cite and not metadata.get("no_cite"):  # a count has no document to open
                    lines.append(f"Cite: {passage_cite}")
                for about in chunk.get("_about") or ([chunk["about"]] if chunk.get("about") else []):
                    lines.append(f"Source of: {about}")
                if chunk.get("quote"):
                    lines.append(f'Quote: "{chunk["quote"]}"')
                if distance is not None and not str(chunk.get("id") or "").startswith("phone"):
                    from services.retrieval_fusion import similarity
                    lines.append(f"Relevance: {similarity(distance, self._chunk_space()):.4f}")
                if chunk.get("_word_match"):
                    lines.append("Found by word search (literal match for '%s'), not by meaning."
                                 % metadata.get("matched_term", ""))
                lines.append(chunk.get("text", ""))
                lines.append("")
            section_text = "\n".join(lines)
            total_chars += len(section_text)
            sections.append(section_text)

        # Section 2: Relevant Entities (with verified facts for citations)
        if entity_results:
            lines = ["=== RELEVANT ENTITIES ===", ""]
            for entity in entity_results:
                name = entity.get("name", "Unknown")
                etype = entity.get("type", "Unknown")
                lines.append(f"[{etype}] {name} (key: {entity.get('key', '')})")
                if entity.get("summary"):
                    lines.append(f"  Summary: {entity['summary']}")

                # Include verified facts with citations (sorted by relevance to question)
                verified_facts = entity.get("verified_facts")
                if verified_facts:
                    # Sort facts by relevance: keyword hits from question, then importance
                    stop_words = {"the", "a", "an", "is", "are", "was", "were", "what", "who",
                                  "where", "when", "how", "why", "do", "does", "did", "in", "of",
                                  "to", "for", "and", "or", "on", "at", "by", "with"}
                    question_words = set(question.lower().split()) - stop_words if question else set()

                    def _fact_relevance(fact):
                        text = fact.get("text", "").lower()
                        keyword_hits = sum(1 for w in question_words if w in text) if question_words else 0
                        importance = fact.get("importance", 0) or 0
                        return (keyword_hits, importance)

                    sorted_facts = sorted(verified_facts, key=_fact_relevance, reverse=True)
                    lines.append("  Verified Facts:")
                    for fact in sorted_facts[:10]:  # Cap per entity to prevent context explosion
                        fact_text = fact.get("text", "")
                        source = fact.get("source_doc", "")
                        quote = fact.get("quote", "")
                        page = fact.get("page", "")
                        citation = []
                        if source:
                            citation.append(source)
                        if page:
                            citation.append(f"p.{page}")
                        citation_str = f" [{', '.join(citation)}]" if citation else ""
                        lines.append(f"    - {fact_text}{citation_str}")
                        if quote:
                            lines.append(f'      Quote: "{quote}"')

                # Include AI insights
                ai_insights = entity.get("ai_insights")
                if ai_insights:
                    lines.append("  AI Insights:")
                    for insight in ai_insights[:3]:  # Cap to prevent context explosion
                        insight_text = insight.get("text", "")
                        confidence = insight.get("confidence", "")
                        conf_str = f" (confidence: {confidence})" if confidence else ""
                        lines.append(f"    - {insight_text}{conf_str}")

                lines.append("")
            section_text = "\n".join(lines)
            total_chars += len(section_text)
            sections.append(section_text)

        # Section 3: Graph Connections (sorted by relevance, budget-capped)
        retrieved_entity_keys = {e.get("key") for e in entity_results if e.get("key")}
        graph_entities = graph_context.get("selected_entities", [])
        if graph_entities and total_chars < MAX_CONTEXT_CHARS:
            lines = ["=== GRAPH CONNECTIONS ===", ""]
            graph_chars = 0
            graph_budget = MAX_CONTEXT_CHARS - total_chars
            truncated = 0
            for entity in graph_entities:
                connections = entity.get("connections", [])
                if connections:
                    connections = sorted(connections, key=lambda c: (
                        c.get("key") in retrieved_entity_keys,
                        bool(c.get("summary")),
                        c.get("name", ""),
                    ), reverse=True)
                    entity_lines = [f"[{entity.get('type', '?')}] {entity.get('name', '?')}:"]
                    for conn in connections[:25]:
                        direction = "->" if conn.get("direction") == "outgoing" else "<-"
                        entity_lines.append(
                            f"  {direction} [{conn.get('relationship', '?')}] "
                            f"{conn.get('name', '?')} ({conn.get('type', '?')})"
                        )
                        if conn.get("summary"):
                            entity_lines.append(f"     Summary: {conn['summary'][:200]}")
                    entity_lines.append("")
                    entity_text = "\n".join(entity_lines)
                    if graph_chars + len(entity_text) > graph_budget:
                        truncated += 1
                        continue
                    lines.extend(entity_lines)
                    graph_chars += len(entity_text)
            if truncated > 0:
                lines.append(f"[{truncated} more entities omitted due to context size limits]")
            section_text = "\n".join(lines)
            total_chars += len(section_text)
            sections.append(section_text)

        # Section 4: Cypher Query Results (if available)
        if cypher_context:
            sections.append(f"=== GRAPH QUERY RESULTS ===\n\n{cypher_context}")

        if not sections:
            return "No relevant context found."

        context = "\n\n".join(sections)

        # Final safety truncation — hard cap to prevent token overflow
        if len(context) > MAX_CONTEXT_CHARS:
            context = context[:MAX_CONTEXT_CHARS] + "\n\n[Context truncated to fit model context window]"
            print(f"[RAG] WARNING: Context truncated from {len(context)} to {MAX_CONTEXT_CHARS} chars")

        return context

    @staticmethod
    def _format_view_context(view_context: Optional[Dict[str, Any]]) -> str:
        """Format compact UI state so answers can respect the user's current view."""
        if not isinstance(view_context, dict) or not view_context:
            return ""

        def clean(value: Any, max_length: int = 500) -> str:
            text = str(value)
            if len(text) > max_length:
                return text[:max_length] + "..."
            return text

        lines = ["=== CURRENT VIEW CONTEXT ==="]

        label = view_context.get("label") or view_context.get("view") or view_context.get("mode")
        if label:
            lines.append(f"View: {clean(label, 160)}")

        description = view_context.get("description") or view_context.get("summary")
        if description:
            lines.append(f"Summary: {clean(description, 1000)}")

        filters = view_context.get("filters")
        if isinstance(filters, dict) and filters:
            lines.append("Active filters:")
            for key, value in list(filters.items())[:20]:
                if value in (None, "", [], {}):
                    continue
                lines.append(f"- {clean(key, 80)}: {clean(value)}")
        elif isinstance(filters, list) and filters:
            lines.append("Active filters:")
            for item in filters[:20]:
                lines.append(f"- {clean(item)}")

        phone = view_context.get("phone")
        if isinstance(phone, dict) and phone:
            # XF-10: what was open in Conversations; the chosen records themselves are read as cited passages
            lines.append("Phone messages the question is about:")
            if phone.get("scope_words"):
                lines.append(f"- Scope: {clean(phone['scope_words'], 400)}")
            if phone.get("thread_title") or phone.get("thread"):
                lines.append(f"- Open conversation: {clean(phone.get('thread_title') or phone.get('thread'), 200)}")
            n = len(phone.get("record_ids") or [])
            total = phone.get("scope_total")
            read = phone.get("_read", n)
            lines.append(f"- {n} selected record{'s' if n != 1 else ''}"
                         + (f" of {total} in the scope" if total is not None else "")
                         + ("; they appear below as passages citing rec:// links." if read == n or (n > 50 and read)
                            else ""))
            if read is None:
                lines.append("- The selected records could not be read just now. Say so, and do not answer as if "
                             "they had been read.")
            elif read < min(n, 50):
                lines.append(f"- Only {read} of them were found in this case and appear below as passages citing "
                             f"rec:// links; the other {min(n, 50) - read} were not found in this case. Say so.")
            if n > 50:  # chat_retrieval.MAX_SELECTED
                lines.append(f"- Only the first 50 selected records are read with this question; {n - 50} were left "
                             "out. Say so in the answer.")

        selections = view_context.get("selections") or view_context.get("selected")
        if isinstance(selections, dict) and selections:
            lines.append("Selected items:")
            for key, value in list(selections.items())[:20]:
                if value in (None, "", [], {}):
                    continue
                lines.append(f"- {clean(key, 80)}: {clean(value)}")
        elif isinstance(selections, list) and selections:
            lines.append("Selected items:")
            for item in selections[:20]:
                lines.append(f"- {clean(item)}")

        metrics = view_context.get("metrics")
        if isinstance(metrics, dict) and metrics:
            lines.append("Visible metrics:")
            for key, value in list(metrics.items())[:20]:
                if value in (None, "", [], {}):
                    continue
                lines.append(f"- {clean(key, 80)}: {clean(value)}")

        visible_items = view_context.get("visible_items") or view_context.get("rows")
        if isinstance(visible_items, list) and visible_items:
            lines.append("Visible items:")
            for item in visible_items[:15]:
                lines.append(f"- {clean(item)}")

        text = "\n".join(lines) if len(lines) > 1 else ""
        return text[:8000] + "\n[View context truncated]" if len(text) > 8000 else text

    # =====================
    # NEW: Re-ranking
    # =====================

    def _rerank_results(
        self,
        question: str,
        chunk_results: List[Dict],
        entity_results: List[Dict],
        debug_log: Optional[Dict] = None,
        graph_evidence: Optional[List[Dict]] = None,
    ) -> tuple:
        """
        Re-rank and filter retrieval results before sending to LLM. The passages behind graph connections
        (``graph_evidence``) are ranked with the searched passages and returned among them.

        Returns:
            Tuple of (filtered_chunks, filtered_entities)
        """
        graph_evidence = list(graph_evidence or [])
        if not RERANK_ENABLED:
            return list(chunk_results) + graph_evidence, entity_results

        if RERANK_METHOD == "llm":
            chunks, entities = self._rerank_by_llm(
                question, chunk_results, entity_results,
                RERANK_TOP_CHUNKS, RERANK_TOP_ENTITIES, debug_log,
            )
            return list(chunks) + graph_evidence, entities
        else:
            # Default: score-based (fast, no LLM call)
            return self._rerank_by_score(
                chunk_results, entity_results,
                RERANK_TOP_CHUNKS, RERANK_TOP_ENTITIES, CONTEXT_TOKEN_BUDGET,
                debug_log, graph_evidence=graph_evidence,
            )

    def _rerank_by_score(
        self,
        chunk_results: List[Dict],
        entity_results: List[Dict],
        top_chunks: int,
        top_entities: int,
        token_budget: int,
        debug_log: Optional[Dict] = None,
        graph_evidence: Optional[List[Dict]] = None,
    ) -> tuple:
        """Fused re-ranking (services/retrieval_fusion.py), then top-k and the character budget.

        Passages the person chose (selected documents and phone records) come first. The rest are ordered by
        reciprocal rank fusion of the meaning search, the word and phone search, the passages behind graph
        connections and the entity search. At most ``top_chunks`` searched passages are kept; the passages behind
        graph connections (at most services/graph_evidence.MAX_PASSAGES, short) take no searched passage's place,
        and everything stays within ``token_budget`` characters. Doc-associated entities get a -0.2 distance boost.
        """
        from services import retrieval_fusion
        pinned, fused, fusion_stats = retrieval_fusion.fuse(chunk_results, list(graph_evidence or []),
                                                            entity_results)
        sorted_chunks = retrieval_fusion.select(pinned, fused, top_chunks, fusion_stats)

        # Sort entities: doc-associated get a distance boost
        def _entity_effective_distance(result):
            d = result.get("distance", float("inf"))
            if result.get("_doc_associated"):
                d = max(0.0, d - 0.2)
            return d

        sorted_entities = sorted(
            entity_results,
            key=_entity_effective_distance
        )[:top_entities]

        # Apply token budget (approximate 1 token ~ 4 chars)
        total_chars = 0
        budget_chunks = []
        left_out = 0
        for chunk in sorted_chunks:
            chunk_len = len(chunk.get("text", ""))
            if total_chars + chunk_len > token_budget:
                left_out += 1
                continue
            budget_chunks.append(chunk)
            total_chars += chunk_len

        # Entities are smaller, include within remaining budget (with 20% overflow allowance)
        budget_entities = []
        for entity in sorted_entities:
            entity_len = len(str(entity.get("summary", ""))) + len(str(entity.get("verified_facts", "")))
            if total_chars + entity_len > token_budget * 1.2:
                break
            budget_entities.append(entity)
            total_chars += entity_len

        if debug_log is not None:
            debug_log["rerank"] = {
                "method": "score",
                "input_chunks": len(chunk_results),
                "input_entities": len(entity_results),
                "output_chunks": len(budget_chunks),
                "output_entities": len(budget_entities),
                "total_chars": total_chars,
                "token_budget": token_budget,
                "fusion": fusion_stats,
                "passages_over_budget": left_out,
                "scores": [{"id": c.get("id"), "rrf": c.get("_rrf"), "distance": c.get("distance"),
                            "graph_evidence": bool(c.get("_graph_evidence")), "about": c.get("_about") or
                            ([c["about"]] if c.get("about") else None)} for c in budget_chunks[:30]],
            }

        print(f"[RAG] Re-rank (score): chunks {len(chunk_results)}->{len(budget_chunks)}, entities {len(entity_results)}->{len(budget_entities)}, chars={total_chars}")
        return budget_chunks, budget_entities

    def _rerank_by_llm(
        self,
        question: str,
        chunk_results: List[Dict],
        entity_results: List[Dict],
        top_chunks: int,
        top_entities: int,
        debug_log: Optional[Dict] = None,
    ) -> tuple:
        """LLM-based re-ranking: score each result for relevance."""
        candidates = []
        for i, chunk in enumerate(chunk_results):
            preview = chunk.get("text", "")[:300]
            candidates.append(f"CHUNK-{i}: {preview}")
        for i, entity in enumerate(entity_results):
            name = entity.get("name", "Unknown")
            summary = (entity.get("summary") or "")[:200]
            candidates.append(f"ENTITY-{i}: {name} - {summary}")

        if not candidates:
            return chunk_results, entity_results

        prompt = f"""Rate each candidate's relevance to the question on a scale of 0-10.

Question: "{question}"

Candidates:
{chr(10).join(candidates)}

Return JSON array of objects: [{{"id": "CHUNK-0", "score": 8}}, ...]
Only include candidates with score >= 5."""

        try:
            response = self._get_llm().call(prompt, temperature=0.1, json_mode=True)
            scores = json.loads(response)
            if not isinstance(scores, list):
                scores = scores.get("results", scores.get("candidates", []))

            score_map = {s["id"]: s["score"] for s in scores if isinstance(s, dict)}

            scored_chunks = [
                (chunk, score_map.get(f"CHUNK-{i}", 0))
                for i, chunk in enumerate(chunk_results)
            ]
            filtered_chunks = [
                c for c, s in sorted(scored_chunks, key=lambda x: -x[1])
                if s >= 5
            ][:top_chunks]

            scored_entities = [
                (entity, score_map.get(f"ENTITY-{i}", 0))
                for i, entity in enumerate(entity_results)
            ]
            filtered_entities = [
                e for e, s in sorted(scored_entities, key=lambda x: -x[1])
                if s >= 5
            ][:top_entities]

            if debug_log is not None:
                debug_log["rerank"] = {
                    "method": "llm",
                    "input_chunks": len(chunk_results),
                    "input_entities": len(entity_results),
                    "output_chunks": len(filtered_chunks),
                    "output_entities": len(filtered_entities),
                    "scores": score_map,
                }

            print(f"[RAG] Re-rank (llm): chunks {len(chunk_results)}->{len(filtered_chunks)}, entities {len(entity_results)}->{len(filtered_entities)}")
            return filtered_chunks, filtered_entities

        except Exception as e:
            print(f"[RAG] LLM re-ranking failed, falling back to score: {e}")
            return self._rerank_by_score(
                chunk_results, entity_results,
                top_chunks, top_entities, CONTEXT_TOKEN_BUDGET,
                debug_log,
            )

    # =====================
    # Result Graph Builder (hybrid: retrieval pool + answer similarity)
    # =====================

    def _build_result_graph(
        self,
        answer_text: str,
        entity_results: List[Dict],
        graph_context: Dict,
        cypher_context: Optional[str] = None,
        selected_keys: Optional[List[str]] = None,
        case_id: Optional[str] = None,
        top_k_entities: int = 50,
        doc_keys: Optional[List[str]] = None,
        doc_entity_keys: Optional[List[str]] = None,
    ) -> Dict[str, List]:
        """
        Build a result graph from retrieval context + answer-weighted scoring.

        Uses entities from stages 1-4 as the primary pool, supplements with
        answer-similarity search (case_id filtered), then scores each entity
        with a composite formula based on mention frequency, retrieval distance,
        graph connectivity, cypher presence, user selection, and doc affinity.
        """
        import re

        nodes = []
        links = []

        try:
            if not answer_text or not answer_text.strip():
                return {"nodes": nodes, "links": links}

            answer_lower = answer_text.lower()
            selected_keys = selected_keys or []
            doc_keys = doc_keys or []
            doc_entity_keys_set = set(doc_entity_keys or [])
            cypher_text_lower = (cypher_context or "").lower()

            # --- Step 1: Collect entity pool from retrieval stages ---
            entity_pool = {}  # key -> {node_data, source, distance}

            # When a document is selected, only seed pool with doc-associated
            # entities — prevents unrelated case entities flooding the graph
            doc_scoped_pool = bool(doc_entity_keys_set)

            # From entity vector search (stage 3)
            for entity in entity_results:
                key = entity.get("key")
                if not key or key in entity_pool:
                    continue
                # If doc-scoped, only include entities from the selected document
                if doc_scoped_pool and key not in doc_entity_keys_set:
                    continue
                entity_pool[key] = {
                    **entity,
                    "_source": "retrieval",
                    "_distance": entity.get("distance", 0.5),
                }

            # From graph traversal connections (stage 4)
            graph_parent_map = {}  # conn_key -> {parent_name, rel_type}
            for graph_entity in graph_context.get("selected_entities", []):
                # The traversed entity itself
                key = graph_entity.get("key")
                if not key:
                    continue
                # If doc-scoped, only traverse from doc-associated entities
                if doc_scoped_pool and key not in doc_entity_keys_set:
                    continue
                if key not in entity_pool:
                    entity_pool[key] = {
                        "key": key,
                        "name": graph_entity.get("name", key),
                        "type": graph_entity.get("type"),
                        "summary": graph_entity.get("summary"),
                        "notes": graph_entity.get("notes"),
                        "_source": "graph",
                        "_distance": None,
                    }
                # Its connections — allow cross-doc entities via graph traversal
                # (these get lower scores but provide investigative context)
                parent_name = graph_entity.get("name", key)
                for conn in graph_entity.get("connections", []):
                    conn_key = conn.get("key")
                    if conn_key and conn_key not in entity_pool:
                        entity_pool[conn_key] = {
                            "key": conn_key,
                            "name": conn.get("name", conn_key),
                            "type": conn.get("type"),
                            "summary": conn.get("summary"),
                            "_source": "graph",
                            "_distance": None,
                        }
                    # Track how this connection was reached (first parent wins)
                    if conn_key and conn_key not in graph_parent_map:
                        graph_parent_map[conn_key] = {
                            "parent_name": parent_name,
                            "rel_type": conn.get("relationship", ""),
                        }

            print(f"[RAG] Result graph pool: {len(entity_pool)} entities from retrieval stages")

            # Cap entity pool to prevent massive graph processing on large cases
            MAX_ENTITY_POOL = 200
            if len(entity_pool) > MAX_ENTITY_POOL:
                # Keep entities with retrieval source (have distance scores) first,
                # then graph-sourced entities, truncate the rest
                sorted_pool = sorted(
                    entity_pool.items(),
                    key=lambda kv: (
                        kv[1].get("_source") == "retrieval",  # retrieval first
                        -(kv[1].get("_distance") or 1.0),     # lower distance = better
                    ),
                    reverse=True,
                )
                entity_pool = dict(sorted_pool[:MAX_ENTITY_POOL])
                print(f"[RAG] Entity pool capped to {MAX_ENTITY_POOL}")

            # --- Step 2: Skipped (answer-similarity entity search removed) ---
            # Previously this step embedded the full answer text and searched for
            # semantically similar entities, but it added noise — entities mentioned
            # in negation ("not involved") or only tangentially related got pulled in.
            # The result graph now only contains entities from grounded sources:
            # retrieval chunks, graph traversal, cypher queries, and user selection.

            # --- Step 3: Enrich pool with Neo4j data (for entities missing full data) ---
            keys_needing_enrichment = [
                k for k, v in entity_pool.items()
                if v.get("_source") == "graph" and not v.get("verified_facts")
            ]
            if keys_needing_enrichment:
                enriched = self._get_entity_nodes_from_neo4j(keys_needing_enrichment, case_id=case_id)
                for node in enriched:
                    nk = node.get("key")
                    if nk and nk in entity_pool:
                        # Preserve _source and _distance, update the rest
                        entity_pool[nk].update({
                            k: v for k, v in node.items()
                            if k not in ("_source", "_distance")
                        })

            # --- Step 4: Compute composite score per entity ---
            # Split answer into sentences for edge weight computation later
            sentences = re.split(r'[.!?]+', answer_text)
            sentences = [s.strip().lower() for s in sentences if s.strip()]

            pool_keys = set(entity_pool.keys())
            scored_entities = []

            for key, entity in entity_pool.items():
                name = entity.get("name", "")
                name_lower = name.lower()

                # mention_score: how often the entity is named in the answer (0-1)
                # Negation-aware: discount mentions in negative contexts
                mention_count = answer_lower.count(name_lower) if name_lower and len(name_lower) > 1 else 0
                if mention_count > 0 and name_lower:
                    negation_patterns = [
                        f"not name {name_lower}", f"not reference {name_lower}",
                        f"does not name {name_lower}", f"does not mention {name_lower}",
                        f"no overlap", f"no direct overlap", f"not involved",
                        f"no evidence", f"not connected", f"no connection",
                        f"are not mentioned", f"is not mentioned",
                    ]
                    neg_sentence_count = 0
                    for sent in sentences:
                        if name_lower in sent:
                            if any(neg in sent for neg in negation_patterns):
                                neg_sentence_count += 1
                    # Reduce effective mentions by negation count
                    mention_count = max(0, mention_count - neg_sentence_count)
                mention_score = min(mention_count / 3.0, 1.0)

                # retrieval_score: based on vector distance (1.0 - distance)
                distance = entity.get("_distance")
                if distance is not None:
                    retrieval_score = max(0.0, min(1.0, 1.0 - distance))
                else:
                    retrieval_score = 0.3  # default for graph-traversal-only

                # graph_score: connections to other entities in the pool (0-1)
                # We'll compute this after getting relationships, approximate with 0 for now
                graph_score = 0.0

                # cypher_bonus: entity appears in cypher results
                cypher_bonus = 1.0 if name_lower and name_lower in cypher_text_lower else 0.0

                # selection_bonus: user explicitly selected this entity
                selection_bonus = 1.0 if key in selected_keys else 0.0

                # doc_affinity: entity is mentioned in the selected document
                doc_affinity = 1.0 if key in doc_entity_keys_set else 0.0

                # mentioned flag for frontend opacity
                mentioned = mention_count > 0

                entity["_mention_score"] = mention_score
                entity["_retrieval_score"] = retrieval_score
                entity["_cypher_bonus"] = cypher_bonus
                entity["_selection_bonus"] = selection_bonus
                entity["_doc_affinity"] = doc_affinity
                entity["_mentioned"] = mentioned

                scored_entities.append(entity)

            # --- Step 5: Get relationships and compute graph_score ---
            all_keys = list(entity_pool.keys())
            all_links = []
            if len(all_keys) > 1:
                all_links = self._get_relationships_between_nodes(all_keys)

            # Build adjacency count for graph_score
            adjacency_count = {}
            for link in all_links:
                src, tgt = link.get("source"), link.get("target")
                if src in pool_keys:
                    adjacency_count[src] = adjacency_count.get(src, 0) + 1
                if tgt in pool_keys:
                    adjacency_count[tgt] = adjacency_count.get(tgt, 0) + 1

            # Final composite scoring
            for entity in scored_entities:
                key = entity.get("key")
                graph_score = min(adjacency_count.get(key, 0) / 5.0, 1.0)

                composite = (
                    0.30 * entity["_mention_score"]
                    + 0.25 * entity["_retrieval_score"]
                    + 0.15 * graph_score
                    + 0.10 * entity["_cypher_bonus"]
                    + 0.10 * entity["_selection_bonus"]
                    + 0.10 * entity["_doc_affinity"]
                )
                entity["_composite"] = composite

            # --- Step 6: Filter by minimum score ---
            qualifying = [e for e in scored_entities if e["_composite"] >= 0.15]
            qualifying_keys = {e["key"] for e in qualifying}

            # --- Step 7: Build nodes ---
            for entity in qualifying:
                node = {
                    "neo4j_id": entity.get("neo4j_id"),
                    "id": entity.get("id") or entity.get("key"),
                    "key": entity.get("key"),
                    "name": entity.get("name") or entity.get("key"),
                    "type": entity.get("type"),
                    "summary": entity.get("summary"),
                    "notes": entity.get("notes"),
                    "verified_facts": entity.get("verified_facts"),
                    "ai_insights": entity.get("ai_insights"),
                    "properties": entity.get("properties", {}),
                    "confidence": max(0.0, min(1.0, entity["_composite"])),
                    "mentioned": entity["_mentioned"],
                    "relevance_reason": self._generate_relevance_reason(
                        entity, doc_entity_keys_set, graph_parent_map
                    ),
                    "relevance_source": entity.get("_source", "unknown"),
                }
                nodes.append(node)

            # --- Step 7b: Include selected Document nodes in result graph ---
            if doc_keys and case_id:
                for dk in doc_keys:
                    if dk not in qualifying_keys:
                        doc_node_data = self._get_document_node_by_key(dk, case_id)
                        if doc_node_data:
                            nodes.append({
                                "neo4j_id": doc_node_data.get("neo4j_id"),
                                "id": dk,
                                "key": dk,
                                "name": doc_node_data.get("name") or dk,
                                "type": "Document",
                                "summary": doc_node_data.get("summary"),
                                "notes": doc_node_data.get("notes"),
                                "properties": doc_node_data.get("properties", {}),
                                "confidence": 1.0,
                                "mentioned": True,
                                "relevance_reason": "You selected this document",
                                "relevance_source": "selection",
                            })
                            qualifying_keys.add(dk)

            # --- Step 8: Build links with edge weights ---
            for link in all_links:
                src, tgt = link.get("source"), link.get("target")
                if src not in qualifying_keys or tgt not in qualifying_keys:
                    continue

                src_name = entity_pool.get(src, {}).get("name", "").lower()
                tgt_name = entity_pool.get(tgt, {}).get("name", "").lower()

                # Edge weight based on co-occurrence in answer
                src_mentioned = src_name and src_name in answer_lower
                tgt_mentioned = tgt_name and tgt_name in answer_lower

                if src_mentioned and tgt_mentioned:
                    # Check same-sentence co-occurrence
                    same_sentence = any(
                        src_name in sent and tgt_name in sent
                        for sent in sentences
                    )
                    weight = 1.0 if same_sentence else 0.6
                else:
                    weight = 0.3

                links.append({
                    "source": src,
                    "target": tgt,
                    "type": link.get("type"),
                    "properties": link.get("properties", {}),
                    "weight": weight,
                })

            print(f"[RAG] Result graph: {len(nodes)} nodes, {len(links)} links "
                  f"(from pool of {len(entity_pool)}, {len(qualifying)} qualified)")

        except Exception as e:
            print(f"[RAG] Error building result graph: {e}")
            import traceback
            traceback.print_exc()

        return {"nodes": nodes, "links": links}

    def _generate_relevance_reason(self, entity, doc_entity_keys_set, graph_parent_map):
        """
        Generate a human-readable explanation of why an entity appeared
        in the result graph, based on its scoring signals.
        """
        key = entity.get("key", "")
        source = entity.get("_source", "unknown")
        mentioned = entity.get("_mentioned", False)
        selection_bonus = entity.get("_selection_bonus", 0)
        doc_affinity = entity.get("_doc_affinity", 0)

        # Priority order: most specific reason first
        if selection_bonus > 0:
            return "You selected this entity"

        if doc_affinity > 0 and mentioned:
            return "Mentioned in the selected document and named in the AI answer"

        if doc_affinity > 0:
            return "Mentioned in the selected document"

        if mentioned and source == "retrieval":
            return "Named in the AI answer and found in retrieved evidence"

        if mentioned:
            return "Named in the AI answer"

        if source == "graph" and key in graph_parent_map:
            parent_info = graph_parent_map[key]
            parent_name = parent_info.get("parent_name", "a related entity")
            rel_type = parent_info.get("rel_type", "").replace("_", " ").title()
            if rel_type:
                return f"Connected to {parent_name} via {rel_type}"
            return f"Connected to {parent_name} in the graph"

        if source == "retrieval":
            return "Semantically similar to the query (found in evidence passages)"

        # Fallback
        return "Related through graph connections"

    # =====================
    # MAIN: answer_question (unified hybrid pipeline)
    # =====================

    def answer_question(
        self,
        question: str,
        selected_keys: Optional[List[str]] = None,
        confidence_threshold: Optional[float] = None,
        case_id: Optional[str] = None,
        conversation_history: Optional[List[Dict[str, str]]] = None,
        llm_context: Any = None,
        view_context: Optional[Dict[str, Any]] = None,
        scope_entity_keys: Optional[List[str]] = None,
        mandate_context_block: str = "",
    ) -> Dict[str, Any]:
        """
        Answer a question using hybrid retrieval:
        1. Classify question type (semantic/structural/hybrid)
        2. Retrieve relevant text chunks via vector search
        3. Retrieve relevant entities via vector search + Neo4j enrichment
        4. Merge user-selected entities (if any)
        5. Traverse graph for connected context
        6. Optionally run Cypher for structural questions
        7. Re-rank results
        8. Build combined context and generate answer

        Args:
            question: User's question
            selected_keys: Optional list of selected node keys for focused context
            confidence_threshold: Optional confidence threshold for vector search
            case_id: Optional case ID for scoping search and graph traversal

        Returns:
            Dict with answer and metadata including debug_log
        """
        from datetime import datetime

        pipeline_start = time.time()
        llm = llm_context or self.llm.create_context()
        llm_token = self._active_llm.set(llm)

        debug_log = {
            "timestamp": datetime.now().isoformat(),
            "question": question,
            "selected_keys": selected_keys,
            "case_id": case_id,
            "view_context": None,
            "strict_entity_scope": scope_entity_keys is not None,
            "question_type": None,
            "chunk_search": None,
            "entity_search": None,
            "graph_traversal": None,
            "cypher_answer_query": None,
            "rerank": None,
            "context_mode": None,
            "context_preview": None,
            "final_prompt": None,
            "stages": [],
        }

        def _add_stage(stage_name, step, t_start, **kwargs):
            """Helper to record a pipeline stage with timing."""
            duration_ms = int((time.time() - t_start) * 1000)
            stage_entry = {
                "stage": stage_name,
                "step": step,
                "started_at": datetime.fromtimestamp(t_start).isoformat(),
                "duration_ms": duration_ms,
            }
            stage_entry.update(kwargs)
            debug_log["stages"].append(stage_entry)
            return duration_ms

        if scope_entity_keys is not None:
            scope_entity_keys = list(dict.fromkeys(scope_entity_keys))
        strict_entity_scope = scope_entity_keys is not None
        context_mode = "significant" if strict_entity_scope else "hybrid"
        context_description = ""
        cypher_context = None
        selected_phone: List[Dict[str, Any]] = []
        if case_id and isinstance(view_context, dict) and isinstance(view_context.get("phone"), dict):
            # XF-10: the records the person chose in Conversations, read here by id (the request holds no text);
            # read before the prompt is written so it states how many were read, or that the read failed
            view_context = dict(view_context)
            view_context["phone"] = dict(view_context["phone"])
            selected_phone, view_context["phone"]["_read"] = self._selected_phone_records(
                case_id, view_context["phone"], debug_log)
        view_context_block = self._format_view_context(view_context)
        debug_log["view_context"] = view_context_block[:2000] if view_context_block else None

        # ── Stage 0: Classify question type ──────────────────────────────
        t0 = time.time()
        question_type = "hybrid"
        stage0_details = {}
        if QUESTION_CLASSIFICATION_ENABLED and case_id:
            try:
                question_type = llm.classify_question(question)
                stage0_details["llm_prompt"] = llm.last_prompt
                stage0_details["llm_response"] = llm.last_raw_response
                print(f"[RAG] Question classified as: {question_type}")
            except Exception as e:
                print(f"[RAG] Question classification failed: {e}")
                question_type = "hybrid"
                stage0_details["error"] = str(e)
        debug_log["question_type"] = question_type
        _add_stage(
            "Question Classification", 0, t0,
            input={"question": question, "enabled": QUESTION_CLASSIFICATION_ENABLED, "case_id": case_id},
            output={"classification": question_type},
            details=stage0_details,
        )

        # ── Stage 0b: Cypher query generation ────────────────────────────
        t0b = time.time()
        graph_summary = None
        stage0b_details = {}
        if question_type in ("structural", "hybrid") and case_id and not strict_entity_scope:
            try:
                graph_summary = self.neo4j.get_graph_summary(case_id)
                if graph_summary:
                    stage0b_details["graph_summary"] = {
                        "total_nodes": graph_summary.get("total_nodes", 0),
                        "total_relationships": graph_summary.get("total_relationships", 0),
                        "entity_types": graph_summary.get("entity_types", []),
                        "relationship_types": graph_summary.get("relationship_types", []),
                        "entities_count": len(graph_summary.get("entities", [])),
                    }
                    schema_info = self._build_schema_info(graph_summary)
                    stage0b_details["schema_info"] = schema_info
                    cypher_context = self._try_cypher_query(question, graph_summary, debug_log, case_id=case_id)
                    stage0b_details["llm_prompt"] = llm.last_prompt
                    stage0b_details["llm_response"] = llm.last_raw_response
                    if cypher_context:
                        print(f"[RAG] Cypher query returned results")
                else:
                    stage0b_details["error"] = "get_graph_summary returned None"
            except Exception as e:
                print(f"[RAG] Cypher query failed: {e}")
                stage0b_details["error"] = str(e)

        cypher_query_info = debug_log.get("cypher_answer_query") or {}
        _add_stage(
            "Cypher Query Generation", "0b", t0b,
            input={"question": question, "question_type": question_type, "case_id": case_id},
            output={
                "cypher_generated": bool(cypher_query_info.get("generated_cypher")),
                "cypher_query": cypher_query_info.get("generated_cypher"),
                "result_rows": cypher_query_info.get("results", {}).get("rows_returned") if isinstance(cypher_query_info.get("results"), dict) else None,
                "results_preview": cypher_query_info.get("results", {}).get("sample_results", [])[:5] if isinstance(cypher_query_info.get("results"), dict) else None,
            },
            details=stage0b_details,
        )

        # ── Stage 0c: Classify selected keys (doc vs entity) ────────────
        t0c = time.time()
        doc_keys = []
        entity_keys = []
        if selected_keys:
            doc_keys, entity_keys = self._classify_selected_keys(selected_keys, case_id)
            print(f"[RAG] Key classification: {len(doc_keys)} doc(s), {len(entity_keys)} entity(ies)")
        if strict_entity_scope and case_id:
            doc_keys = self._get_documents_for_entities(scope_entity_keys or [], case_id)
        _add_stage(
            "Key Classification", "0c", t0c,
            input={"selected_keys": selected_keys or []},
            output={"doc_keys": doc_keys, "entity_keys": entity_keys},
        )

        # ── Stage 1: Retrieve chunks (or documents) ─────────────────────
        print("[RAG] Starting Stage 1: Chunk retrieval..."); sys.stdout.flush()
        t1 = time.time()
        case_search_pending = (self._case_search_start(question, case_id)
                               if case_id and not strict_entity_scope and question_type != "structural" else None)
        chunk_results = []
        if question_type != "structural" or not cypher_context:
            chunk_results = self._retrieve_chunks(
                question, case_id,
                doc_keys=self._chunk_doc_keys(doc_keys, case_id) if doc_keys else None,
                confidence_threshold=confidence_threshold,
                debug_log=debug_log,
                strict_doc_scope=strict_entity_scope,
            )
        if case_id and not strict_entity_scope and (question_type != "structural" or not cypher_context):
            # Phone text is embedded (02 section 9.8, 16 Nov) and the vector search reaches it; the folded word
            # search finds a short message by its own words beside it (a window holds about 30 messages).
            phone_windows = self._phone_windows(question, case_id, debug_log)
            chunk_results = list(chunk_results) + phone_windows
            # the case search's ranked phone and document hits, one more list for the fusion (lx-casesearch)
            chunk_results = chunk_results + self._case_search_passages(question, case_id, chunk_results, debug_log,
                                                                       pending=case_search_pending)
            # Who contacted whom: the calls and messages between the people the question names, counted through the
            # identities Loupe suggests when no person has linked them (lx-agentquick D10, chat).
            chunk_results = self._phone_contact_passages(question, case_id, debug_log) + list(chunk_results)
        if selected_phone:
            chunk_results = selected_phone + list(chunk_results)
        chunk_search_info = debug_log.get("chunk_search") or {}
        doc_scoped_count = sum(1 for c in chunk_results if c.get("_doc_scoped"))
        _add_stage(
            "Chunk/Document Retrieval", 1, t1,
            input={
                "question": question[:200],
                "case_id": case_id,
                "doc_keys": doc_keys if doc_keys else None,
                "confidence_threshold": chunk_search_info.get("confidence_threshold", confidence_threshold),
                "skipped": question_type == "structural" and bool(cypher_context),
            },
            output={
                "source": chunk_search_info.get("source", "skipped"),
                "total_results": chunk_search_info.get("total_results", 0),
                "after_threshold": chunk_search_info.get("filtered_results", 0),
                "doc_scoped_chunks": doc_scoped_count,
                "case_wide_chunks": len(chunk_results) - doc_scoped_count,
            },
            details={
                "top_k": chunk_search_info.get("top_k"),
                "chunks_in_db": chunk_search_info.get("chunks_in_db"),
                "embedding_provider": EMBEDDING_PROVIDER if VECTOR_DB_AVAILABLE else None,
                "embedding_model": EMBEDDING_MODEL if VECTOR_DB_AVAILABLE else None,
                "results": chunk_search_info.get("results", []),
            },
        )

        # ── Stage 2: Retrieve entities ───────────────────────────────────
        print("[RAG] Starting Stage 2: Entity retrieval..."); sys.stdout.flush()
        t2 = time.time()
        entity_results = self._retrieve_entities(
            question,
            case_id,
            debug_log=debug_log,
            allowed_entity_keys=scope_entity_keys,
        )
        entity_search_info = debug_log.get("entity_search") or {}
        _add_stage(
            "Entity Retrieval", 2, t2,
            input={"question": question[:200], "case_id": case_id, "top_k": ENTITY_SEARCH_TOP_K},
            output={
                "vector_results": entity_search_info.get("vector_results", 0),
                "enriched_from_neo4j": entity_search_info.get("enriched_entities", 0),
            },
            details={
                "entity_keys": entity_search_info.get("entity_keys", []),
                "results": [
                    {
                        "key": e.get("key"),
                        "name": e.get("name"),
                        "type": e.get("type"),
                        "distance": e.get("distance"),
                        "has_verified_facts": bool(e.get("verified_facts")),
                        "has_ai_insights": bool(e.get("ai_insights")),
                    }
                    for e in entity_results[:20]
                ],
            },
        )

        # ── Stage 2b: Document-Entity Discovery ─────────────────────────
        t2b = time.time()
        doc_entity_keys = []
        doc_entity_merged_count = 0
        if doc_keys and case_id and not strict_entity_scope:
            try:
                doc_entity_keys = self._get_entities_for_documents(doc_keys, case_id, debug_log=debug_log)
                existing_keys = {e.get("key") for e in entity_results}
                # Fetch full entity data for discovered doc-entities
                new_doc_entity_keys = [k for k in doc_entity_keys if k not in existing_keys]
                if new_doc_entity_keys:
                    doc_entities = self._get_entity_nodes_from_neo4j(new_doc_entity_keys, case_id=case_id)
                    for de in doc_entities:
                        de["distance"] = 0.1  # Low distance = high relevance
                        de["_doc_associated"] = True
                        entity_results.append(de)
                        existing_keys.add(de.get("key"))
                        doc_entity_merged_count += 1
                # Also tag already-retrieved entities that appear in the document
                doc_entity_keys_set = set(doc_entity_keys)
                for e in entity_results:
                    if e.get("key") in doc_entity_keys_set:
                        e["_doc_associated"] = True
                print(f"[RAG] Doc-entity discovery: {len(doc_entity_keys)} entities from docs, "
                      f"{doc_entity_merged_count} newly merged")
            except Exception as e:
                print(f"[RAG] Error in document-entity discovery: {e}")
        _add_stage(
            "Document-Entity Discovery", "2b", t2b,
            input={"doc_keys": doc_keys},
            output={
                "doc_entity_keys_found": len(doc_entity_keys),
                "newly_merged": doc_entity_merged_count,
                "total_entities": len(entity_results),
            },
        )

        # ── Stage 3: Merge selected entities ─────────────────────────────
        # Use entity_keys (not doc_keys) so Document nodes aren't silently dropped
        t3 = time.time()
        merged_count = 0
        merge_keys = entity_keys if entity_keys else (selected_keys or [])
        if merge_keys:
            try:
                selected_entities = self._get_entity_nodes_from_neo4j(merge_keys, case_id=case_id)
                existing_keys = {e.get("key") for e in entity_results}
                for se in selected_entities:
                    if se.get("key") not in existing_keys:
                        se["distance"] = 0.0
                        entity_results.append(se)
                        existing_keys.add(se.get("key"))
                        merged_count += 1
                print(f"[RAG] Merged {len(selected_entities)} selected entities")
            except Exception as e:
                print(f"[RAG] Error getting selected entities: {e}")
        _add_stage(
            "Selected Entity Merge", 3, t3,
            input={"entity_keys": merge_keys},
            output={"merged_count": merged_count, "total_entities": len(entity_results)},
        )

        # ── Stage 4: Graph traversal ─────────────────────────────────────
        # Cap traversal to the most relevant entities to avoid context explosion.
        # Sort by distance (vector search relevance), then take top N.
        all_entity_keys = [e.get("key") for e in entity_results if e.get("key")]
        traversal_keys = self._traversal_keys(entity_results)
        if len(all_entity_keys) > len(traversal_keys):
            print(f"[RAG] Starting Stage 4: Graph traversal (top {len(traversal_keys)} of {len(all_entity_keys)} entities)..."); sys.stdout.flush()
        else:
            print(f"[RAG] Starting Stage 4: Graph traversal ({len(traversal_keys)} entities)..."); sys.stdout.flush()
        t4 = time.time()
        graph_context = self._traverse_graph(
            traversal_keys,
            case_id,
            debug_log=debug_log,
            allowed_entity_keys=scope_entity_keys,
        )
        graph_traversal_info = debug_log.get("graph_traversal") or {}
        total_connections = 0
        connection_list = []
        for ge in graph_context.get("selected_entities", []):
            conns = ge.get("connections", [])
            total_connections += len(conns)
            for conn in conns[:5]:
                connection_list.append({
                    "from": ge.get("name"),
                    "relationship": conn.get("relationship"),
                    "to": conn.get("name"),
                    "to_type": conn.get("type"),
                    "direction": conn.get("direction"),
                })
        _add_stage(
            "Graph Traversal", 4, t4,
            input={"entity_keys": all_entity_keys[:20], "case_id": case_id, "depth": GRAPH_TRAVERSAL_DEPTH},
            output={
                "entities_with_connections": graph_traversal_info.get("entities_returned", 0),
                "total_connections": total_connections,
            },
            details={
                "connections": connection_list[:30],
            },
        )

        # ── Stage 4b: Passages behind the graph ──────────────────────────
        t4b = time.time()
        graph_evidence = self._graph_evidence(question, entity_results, graph_context, case_id, debug_log)
        _add_stage(
            "Graph Evidence", "4b", t4b,
            input={"connections": total_connections, "entities": len(entity_results)},
            output=dict(debug_log.get("graph_evidence") or {}),
            details={"passages": [{"about": p["about"], "cite": p.get("cite"), "quote": p["quote"][:200]}
                                  for p in graph_evidence]},
        )

        # ── Stage 5: Re-ranking ──────────────────────────────────────────
        t5 = time.time()
        chunk_results, entity_results = self._rerank_results(
            question, chunk_results, entity_results, debug_log, graph_evidence=graph_evidence,
        )
        graph_evidence_used = sum(1 for c in chunk_results if c.get("_graph_evidence") or c.get("_about"))
        rerank_info = debug_log.get("rerank") or {}
        stage5_details = {
            "method": rerank_info.get("method", "disabled"),
            "token_budget": rerank_info.get("token_budget"),
        }
        if rerank_info.get("scores"):
            stage5_details["scores"] = rerank_info["scores"]
        if rerank_info.get("method") == "llm":
            stage5_details["llm_prompt"] = llm.last_prompt
        _add_stage(
            "Re-ranking", 5, t5,
            input={
                "method": RERANK_METHOD if RERANK_ENABLED else "disabled",
                "input_chunks": rerank_info.get("input_chunks", len(chunk_results)),
                "input_entities": rerank_info.get("input_entities", len(entity_results)),
            },
            output={
                "output_chunks": rerank_info.get("output_chunks", len(chunk_results)),
                "output_entities": rerank_info.get("output_entities", len(entity_results)),
                "total_chars": rerank_info.get("total_chars"),
            },
            details=stage5_details,
        )

        # ── Stage 6: Context building ────────────────────────────────────
        t6 = time.time()
        # Look up the model's context window so the budget scales appropriately
        from models.llm_models import get_model_by_id
        current_model = get_model_by_id(llm.model_id)
        model_ctx_window = current_model.context_window if current_model else None
        context = self._build_hybrid_context(
            chunk_results, entity_results, graph_context, cypher_context,
            question=question,
            model_context_window=model_ctx_window,
            view_context_block=view_context_block,
        )
        if mandate_context_block:
            # The mandate is an explicit instruction layer. It is deliberately
            # separate from retrieved evidence so it cannot be mistaken for a
            # source and is traceable by its stored version identifier.
            context = f"{mandate_context_block[:12000]}\n\n{context}"
        positions_note = self._positions_not_read_note(question, case_id, debug_log)
        if positions_note:
            context = f"{context}\n\n{positions_note}"

        # Build context description
        parts = []
        if chunk_results:
            source = (debug_log.get("chunk_search") or {}).get("source", "unknown")
            parts.append(f"{len(chunk_results)} text passages ({source})")
        if entity_results:
            parts.append(f"{len(entity_results)} entities")
        graph_entity_count = len(graph_context.get("selected_entities", []))
        if graph_entity_count:
            parts.append(f"{graph_entity_count} graph connections")
        if graph_evidence_used:
            parts.append(f"{graph_evidence_used} source passages behind graph connections")
        if cypher_context:
            parts.append("Cypher query results")
        context_prefix = "Significant layer" if strict_entity_scope else "Hybrid retrieval"
        context_description = context_prefix + ": " + ", ".join(parts) if parts else f"{context_prefix}: no relevant context found"
        if view_context_block:
            context_description += " with current view context"
        if mandate_context_block:
            context_description += " using case mandate"

        debug_log["context_mode"] = context_mode
        debug_log["context_preview"] = context[:1000] + "..." if len(context) > 1000 else context

        context_sections = []
        if chunk_results:
            context_sections.append("TEXT PASSAGES")
        if entity_results:
            context_sections.append("ENTITIES")
        if graph_context.get("selected_entities"):
            context_sections.append("GRAPH CONNECTIONS")
        if cypher_context:
            context_sections.append("CYPHER RESULTS")
        if view_context_block:
            context_sections.insert(0, "CURRENT VIEW CONTEXT")
        if mandate_context_block:
            context_sections.insert(0, "CASE MANDATE")
        if positions_note:
            context_sections.append("PHONE POSITIONS NOT READ")

        _add_stage(
            "Context Building", 6, t6,
            input={
                "chunks": len(chunk_results),
                "entities": len(entity_results),
                "graph_entities": graph_entity_count,
                "has_cypher": cypher_context is not None,
            },
            output={
                "context_length_chars": len(context),
                "sections": context_sections,
            },
            details={
                "full_context": context,
            },
        )

        log_section(
            source_file=__file__,
            source_func="answer_question",
            title="Context: hybrid retrieval",
            content={
                "question_type": question_type,
                "chunks": len(chunk_results),
                "entities": len(entity_results),
                "graph_entities": graph_entity_count,
                "cypher_used": cypher_context is not None,
                "context_length": len(context),
            },
            as_json=True,
        )

        # ── Stage 7: Answer generation ───────────────────────────────────
        t7 = time.time()
        # Enhance the question with document focus when a document is selected
        effective_question = question
        if strict_entity_scope:
            effective_question = (
                f"{question}\n\n"
                "SCOPE REQUIREMENT: Answer only from entities in the case's Significant layer, "
                "relationships whose endpoints are both in that layer, and source passages linked "
                "to those entities. Do not introduce findings from the rest of the case. "
                "State clearly when this scoped evidence is insufficient."
            )
        if doc_keys and case_id:
            doc_names = []
            for dk in doc_keys:
                doc_data = self._get_document_node_by_key(dk, case_id)
                if doc_data and doc_data.get("name"):
                    doc_names.append(doc_data["name"])
            if doc_names:
                doc_list = ", ".join(f'"{n}"' for n in doc_names)
                effective_question = (
                    f'{effective_question}\n\n'
                    f'IMPORTANT: The user has selected the following document(s) as their focus: {doc_list}. '
                    f'Passages from these documents are marked with [SELECTED DOCUMENT] in the context. '
                    f'Prioritize information from these selected documents in your answer. '
                    f'Other documents may be referenced for additional context but should be secondary. '
                    f'When noting that subjects from OTHER documents are NOT connected to the selected document, '
                    f'do NOT list those unrelated names individually — instead refer to them collectively '
                    f'(e.g. "subjects in the other case documents") to keep focus on the selected document.'
                )

        answer, final_prompt = llm.answer_question_with_prompt(
            question=effective_question,
            context=context,
            conversation_history=conversation_history,
        )

        # Post-process: convert plain [docname, p.N] citations to doc:// links
        # (catches cases where the LLM didn't follow the link format)
        import re
        from urllib.parse import quote
        answer = re.sub(
            r'\[([^]]+?),\s*p\.?\s*(\d+)\](?!\()',
            lambda m: f'[{m.group(1)}, p.{m.group(2)}](doc://{quote(m.group(1).strip(), safe="")}/{m.group(2)})',
            answer
        )
        answer, citations_dropped = self._pin_citations(case_id, answer)
        debug_log["citations_dropped"] = citations_dropped

        debug_log["final_prompt"] = final_prompt
        _add_stage(
            "Answer Generation", 7, t7,
            input={"question": question[:200], "context_length": len(context)},
            output={"answer_length": len(answer)},
            details={
                "full_prompt": final_prompt,
                "model": {"provider": llm.provider, "model_id": llm.model_id},
                "temperature": 0.3,
            },
        )

        # Store clean answer text for entity search (before prepending document summary)
        clean_answer_text = answer

        # Build document summary as separate field (not prepended to answer)
        doc_summary_text = ""
        if chunk_results:
            doc_summary_text = self._format_document_summary(chunk_results)

        # ── Stage 8: Result graph building ───────────────────────────────
        t8 = time.time()
        result_graph = {"nodes": [], "links": []}
        if clean_answer_text:
            try:
                result_graph = self._build_result_graph(
                    answer_text=clean_answer_text,
                    entity_results=entity_results,
                    graph_context=graph_context,
                    cypher_context=cypher_context,
                    selected_keys=selected_keys,
                    case_id=case_id,
                    doc_keys=doc_keys,
                    doc_entity_keys=doc_entity_keys,
                )
                if strict_entity_scope:
                    allowed = set(scope_entity_keys or [])
                    result_graph["nodes"] = [
                        node for node in result_graph.get("nodes", [])
                        if node.get("key") in allowed
                    ]
                    result_graph["links"] = [
                        link for link in result_graph.get("links", [])
                        if link.get("source") in allowed and link.get("target") in allowed
                    ]
                print(f"[RAG] Result graph: {len(result_graph['nodes'])} nodes, {len(result_graph['links'])} links")
            except Exception as e:
                print(f"[RAG] Error building result graph: {e}")
                import traceback
                traceback.print_exc()
        _add_stage(
            "Result Graph Building", 8, t8,
            input={"answer_length": len(clean_answer_text)},
            output={"nodes": len(result_graph.get("nodes", [])), "links": len(result_graph.get("links", []))},
        )

        # ── Pipeline summary ─────────────────────────────────────────────
        total_duration_ms = int((time.time() - pipeline_start) * 1000)
        debug_log["total_duration_ms"] = total_duration_ms
        debug_log["pipeline_summary"] = (
            f"{question_type} query → {len(chunk_results)} chunks, {len(entity_results)} entities, "
            f"{graph_entity_count} graph connections"
            f"{', Cypher' if cypher_context else ''}"
            f" → {len(answer)} char answer in {total_duration_ms}ms"
        )

        # Store debug log in system logs
        try:
            from services.system_log_service import system_log_service, LogType, LogOrigin
            system_log_service.log(
                log_type=LogType.AI_ASSISTANT,
                origin=LogOrigin.BACKEND,
                action="AI Assistant Response Generated",
                details={
                    "question": question,
                    "question_type": question_type,
                    "context_mode": context_mode,
                    "context_description": context_description,
                    "cypher_used": cypher_context is not None,
                    "answer_length": len(answer),
                    "chunks_used": len(chunk_results),
                    "entities_used": len(entity_results),
                    "total_duration_ms": total_duration_ms,
                    "pipeline_summary": debug_log["pipeline_summary"],
                },
                success=True,
            )
        except Exception as e:
            print(f"[RAG] Failed to log to system logs: {e}")

        used_node_keys = [e.get("key") for e in entity_results if e.get("key")]

        sources = self._build_sources(chunk_results)
        search_notes = list(dict.fromkeys(debug_log.get("search_notes") or []))
        if search_notes and answer:
            # Which search ran is part of the answer, not only the debug log (lx-docsearch C).
            answer = answer.rstrip() + "\n\n" + "\n".join("_%s_" % n for n in search_notes)
        if citations_dropped and answer:
            answer = answer.rstrip() + "\n\n_%s_" % (
                "1 citation was removed because it names nothing in this case." if citations_dropped == 1 else
                "%d citations were removed because they name nothing in this case." % citations_dropped)

        return {
            "answer": answer,
            "search_notes": search_notes,
            "context_mode": context_mode,
            "context_description": context_description,
            "cypher_used": cypher_context is not None,
            "debug_log": debug_log,
            "used_node_keys": used_node_keys,
            "result_graph": result_graph,
            "document_summary": doc_summary_text or None,
            "sources": sources,
            "citations_dropped": citations_dropped,
        }
        
        
        
        
        
        
        
        
    # =====================
    # Source helpers
    # =====================

    def _pin_citations(self, case_id, answer: str) -> "tuple[str, int]":
        """A document the answer names once in the case is cited by its evidence file id (services.case_citations),
        so a later upload with the same name cannot change what the citation opens. A citation that names nothing in the
        case loses its link and is counted: ``(answer, dropped)``. Left as written on failure."""
        if not case_id or not answer:
            return answer, 0
        try:
            from sqlalchemy.orm import Session

            from postgres.session import _get_engine
            from services.case_citations import canonicalize, drop_unresolved
            with Session(_get_engine()) as session:
                pinned = canonicalize(session, case_id, answer)
                kept, dropped = drop_unresolved(session, case_id, pinned)
            return kept, dropped
        except Exception:  # noqa: BLE001 - the renderer still resolves names, and offers a choice when shared
            import logging
            logging.getLogger(__name__).exception("Chat citations could not be pinned for case %s", case_id)
            return answer, 0

    def _selected_phone_records(self, case_id: str, phone_context: Dict[str, Any],
                                debug_log: Optional[Dict] = None) -> List[Dict[str, Any]]:
        """The phone records chosen with "Ask about these messages" (07 XF-10), read in this case by id:
        ``(passages, records read or None when the read failed)``."""
        try:
            from postgres.session import _get_engine
            from services.phone import chat_retrieval
            with _get_engine().connect() as conn:
                found = chat_retrieval.selected_windows(conn, case_id, phone_context)
        except Exception as exc:
            import logging
            logging.getLogger(__name__).exception("Selected phone records could not be read for case %s", case_id)
            if debug_log is not None:
                debug_log["phone_selected"] = {"error": str(exc)[:300]}
            return [], None
        read = len(found)  # one passage per record read
        if debug_log is not None:
            debug_log["phone_selected"] = {"asked": len(phone_context.get("record_ids") or []), "read": read}
        return found, read

    # Chat reads phone messages, documents, payments and graph entities, never a phone's recorded positions
    # (pol_place_observation). Asked where someone or a phone was, the model read the missing positions as "nothing
    # places the phone there" (24 Dec, showcase copy: 5,654 positions in force, three phones together on three nights).
    _PLACE_QUESTION = re.compile(
        r"\b(where|whereabouts|locat\w*|position\w*|place[ds]?|went|gone|go(?:es|ing)? to|visit\w*|travel\w*|"
        r"mov(?:e|ed|es|ing|ements?)|near\w*|together|met|meet\w*|gps|cell(?: site| tower|s)?|wi-?fi|route|"
        r"trip\w*|journey\w*|drove|driv\w*|been at|was at|were at|at home|home)\b",
        re.IGNORECASE,
    )

    @staticmethod
    def positions_not_read_text(count: int) -> str:
        return (
            "PHONE POSITIONS NOT READ\n"
            f"This case holds {count:,} phone positions (GPS, cell sites and Wi-Fi). Chat does not read them, so the "
            "passages above place a phone or person somewhere only when a message or document says so. Never write "
            "that a phone or person has no location record, or that nothing places them somewhere. When the question "
            "asks where a phone or person was, answer from the passages, then say plainly that Chat did not read the "
            "phone positions, and that Who overlaps with whom on Corroborate, the phone's map or the Agent shows them."
        )

    def _positions_not_read_note(self, question: str, case_id: Optional[str],
                                 debug_log: Optional[Dict] = None) -> str:
        """The note that tells the model Chat did not read this case's phone positions, when the question is about
        place and the case holds positions in force. Empty otherwise."""
        if not case_id or not question or not self._PLACE_QUESTION.search(question):
            return ""
        try:
            from postgres.session import _get_engine
            from sqlalchemy import text as _text
            from services.corroborate.store import ACTIVE_PHONE
            with _get_engine().connect() as conn:
                count = int(conn.execute(
                    _text("SELECT count(*) FROM pol_place_observation WHERE case_id = :c AND " + ACTIVE_PHONE),
                    {"c": str(case_id)}).scalar() or 0)
        except Exception as exc:  # unknown count: the model is still told it did not read positions
            if debug_log is not None:
                debug_log["positions_not_read"] = {"error": str(exc)[:300]}
            return (
                "PHONE POSITIONS NOT READ\n"
                "Chat does not read phone positions (GPS, cell sites and Wi-Fi). Never write that a phone or person "
                "has no location record, or that nothing places them somewhere; say plainly that Chat did not read "
                "the phone positions."
            )
        if debug_log is not None:
            debug_log["positions_not_read"] = {"positions": count}
        return self.positions_not_read_text(count) if count else ""

    def _phone_contact_passages(self, question: str, case_id: str,
                                debug_log: Optional[Dict] = None) -> List[Dict[str, Any]]:
        """One passage per pair of people the question names: their calls, messages and emails, same count as the agent."""
        try:
            from postgres.session import _get_engine
            from services.phone import chat_identity
            with _get_engine().connect() as conn:
                found = chat_identity.passages(conn, case_id, question)
        except Exception as exc:  # the answer goes on without it, and the debug log says why
            if debug_log is not None:
                debug_log["phone_contact"] = {"error": str(exc)[:300]}
            return []
        if debug_log is not None:
            debug_log["phone_contact"] = {"pairs": len(found)}
        return found

    CASE_SEARCH_PASSAGES = 10
    CASE_SEARCH_OTHER_PASSAGES = 6  # payments and graph entities, counted apart from the phone and document ones
    CASE_SEARCH_WAIT_S = 120

    @staticmethod
    def _case_search_start(question: str, case_id: str):
        """The case search started beside chat's own retrieval (a future), or None when switched off. Measured on the
        demo case under load (17 Nov): run after the other searches it added up to 40 s a question."""
        if os.environ.get("LOUPE_CHAT_CASE_SEARCH", "on").strip().lower() == "off":
            return None
        from concurrent.futures import ThreadPoolExecutor

        def search(kinds, areas):
            from postgres.session import _get_engine
            from services import case_search
            with _get_engine().connect() as conn:
                return case_search.search(conn, case_id, question, kinds=kinds, areas=areas, limit=20,
                                          phrase=False, page_chars=24000)

        def run():
            # Phones and documents are searched on their own, exactly as before: one search over all four kinds
            # changed how the documents were graded and pushed 2 of 22 relevant records out of chat's context
            # (measured 17 Nov). Payments and graph entities are a second search of the same service, run beside it.
            with ThreadPoolExecutor(max_workers=1) as side:
                other = side.submit(search, ("ledger", "graph"), ["ledger", "graph"])
                main = search(("phones", "documents"), ["phone_text", "documents", "statement_pages"])
                try:
                    extra = other.result(timeout=RAGService.CASE_SEARCH_WAIT_S)
                except Exception as exc:  # the answer goes on with phones and documents, and the debug log says why
                    main["other_error"] = str(exc)[:300] or type(exc).__name__
                    return main
            return {**main, "total": main["total"] + extra["total"], "hits": list(main["hits"]) + list(extra["hits"]),
                    "other_total": extra["total"]}
        pool = ThreadPoolExecutor(max_workers=1)
        future = pool.submit(run)
        pool.shutdown(wait=False)
        return future

    def _case_search_passages(self, question: str, case_id: str, found: List[Dict[str, Any]],
                              debug_log: Optional[Dict] = None, pending=None) -> List[Dict[str, Any]]:
        """lx-casesearch: the case search's phone, document, payment and graph-entity hits (meaning and words, names
        tied to their numbers, reranked against the question), Strong and Moderate only, as one more ranked list for
        the fusion. Chat cites phone records (rec://), document pages (doc://), payments (txn://) and graph entities
        (entity://); notes and graph connections are not taken here, since none has a citation that opens it
        (lx-chatcite). A hit chat already found is marked on that passage
        (``_case_rank``) instead of being sent twice; the others are added. Returns the added passages."""
        if pending is None:
            pending = self._case_search_start(question, case_id)
        if pending is None:
            return []
        try:
            res = pending.result(timeout=self.CASE_SEARCH_WAIT_S)
        except Exception as exc:  # the answer goes on with chat's own retrieval, and the debug log says why
            if debug_log is not None:
                debug_log["case_search"] = {"error": str(exc)[:300] or type(exc).__name__}
            return []
        txn_facts: Dict[str, Dict[str, Any]] = {}
        wanted = [(h.get("cite") or "")[6:] for h in res["hits"] if (h.get("cite") or "").startswith("txn://")
                  and h["grade"] in ("strong", "moderate") and h.get("unit") != "excerpt"]
        if wanted:
            try:
                from postgres.session import _get_engine
                from services import chat_case_passages
                with _get_engine().connect() as conn:
                    txn_facts = chat_case_passages.payment_facts(conn, case_id, wanted)
            except Exception as exc:  # payments are left out, and the debug log says why
                if debug_log is not None:
                    debug_log["case_search_payments"] = {"error": str(exc)[:300]}
        by_record, by_page = {}, {}
        for c in found:
            m = c.get("metadata") or {}
            if m.get("record_uid"):
                by_record.setdefault(str(m["record_uid"]), c)
            if m.get("evidence_file_id"):
                by_page.setdefault((str(m["evidence_file_id"]), str(m.get("page_start") or "")), c)
        added, merged, rank, other_rank = [], 0, 0, 0
        for h in res["hits"]:
            if h["grade"] not in ("strong", "moderate") or h.get("unit") == "excerpt":
                continue
            cite = h.get("cite") or ""
            meta: Dict[str, Any] = {"case_id": str(case_id), "doc_name": h.get("title") or "",
                                    "filename": h.get("title") or "", "case_search_grade": h["grade"],
                                    "case_search_reason": h.get("reason")}
            if cite.startswith("rec://"):
                uid = cite[6:]
                meta.update({"record_uid": uid, "url": cite, "source_kind": "phone_text",
                             "evidence_file_id": (h.get("key") or "").split(":")[0] or None})
                twin = by_record.get(uid)
            elif cite.startswith("doc://"):
                file_id, _, page = cite[6:].partition("/")
                moment = page[1:] if page.startswith("t") and page[1:].isdigit() else None
                if moment:
                    page = ""
                    meta["start_ms"] = int(moment) * 1000
                meta.update({"evidence_file_id": file_id, "page_start": page or None})
                twin = by_page.get((file_id, page or ""))
            elif cite.startswith(("txn://", "entity://")):
                from services import chat_case_passages
                made = chat_case_passages.passage(h, cite, txn_facts, case_id)
                if made is None:
                    continue
                # their own list in the fusion: counted in the phone and document list they would push every
                # later phone and document down it (measured 17 Nov: 18 -> 16 of 22 relevant in chat context)
                if other_rank >= self.CASE_SEARCH_OTHER_PASSAGES:
                    continue
                other_rank += 1
                made["_case_other_rank"] = other_rank
                added.append(made)
                continue
            else:
                continue
            rank += 1
            if twin is not None:
                twin.setdefault("_case_rank", rank)
                merged += 1
                continue
            if not meta.get("evidence_file_id"):
                meta.pop("evidence_file_id", None)
            added.append({"id": "case:%s" % cite, "text": h.get("text") or "", "metadata": meta,
                          "_case_search": True, "_case_rank": rank})
            if sum(1 for x in added if x.get("_case_rank") is not None) >= self.CASE_SEARCH_PASSAGES:
                break
        if debug_log is not None:
            debug_log["case_search"] = {"total": res["total"], "grades": res["grades"], "added": len(added),
                                        "already_found": merged, "reranked": res["reranked"]}
            if res.get("other_error"):
                debug_log["case_search"]["payments_and_entities_error"] = res["other_error"]
        return added

    def _phone_windows(self, question: str, case_id: str, debug_log: Optional[Dict] = None) -> List[Dict[str, Any]]:
        """Up to 8 phone message windows found lexically for the question's terms (02 section 9.8)."""
        try:
            from postgres.session import _get_engine
            from services.phone import chat_retrieval
            with _get_engine().connect() as conn:
                found = chat_retrieval.windows(conn, case_id, question)
        except Exception as exc:  # the answer goes on without phone text, and the debug log says why
            if debug_log is not None:
                debug_log["phone_text_search"] = {"enabled": True, "error": str(exc)[:300]}
            return []
        if debug_log is not None:
            debug_log["phone_text_search"] = {"enabled": True, "windows": len(found),
                                              "terms": chat_retrieval.terms(question)}
        return found

    def _build_sources(self, chunk_results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """At most 5 sources, one per (file, record): two messages from one thread are two sources (02 9.9)."""
        sources: List[Dict[str, Any]] = []
        seen: set = set()
        for chunk in chunk_results:
            metadata = chunk.get("metadata", {}) or {}
            filename = metadata.get("filename") or metadata.get("doc_name") or chunk.get("id")
            record_uid = metadata.get("record_uid")
            if not filename or (str(filename), record_uid) in seen:
                continue
            seen.add((str(filename), record_uid))
            excerpt = (chunk.get("text") or "").strip()
            if len(excerpt) > 240:
                excerpt = excerpt[:237] + "..."
            source_payload: Dict[str, Any] = {"filename": str(filename)}
            if excerpt:
                source_payload["excerpt"] = excerpt
            if metadata.get("page_start") not in (None, "", -1, "-1"):
                source_payload["page"] = metadata.get("page_start")
            from services.case_citations import chunk_cite
            cite = metadata.get("cite") or chunk_cite({**metadata, "filename": str(filename)})
            if cite and not record_uid and not metadata.get("no_cite"):
                source_payload["cite"] = cite
            if record_uid:
                source_payload.update({
                    "evidence_file_id": metadata.get("evidence_file_id"), "record_uid": record_uid,
                    "url": metadata.get("url") or "rec://%s" % record_uid,
                    "source_anchor": {"kind": "phone_record", "record_uid": record_uid,
                                      "extraction_id": metadata.get("extraction_id"), "field_path": "Body",
                                      "start_char": metadata.get("start_char"), "end_char": metadata.get("end_char")}})
            sources.append(source_payload)
            if len(sources) >= 5:
                break
        return sources

    def get_suggested_questions(
        self,
        case_id: str,
        selected_keys: Optional[List[str]] = None,
    ) -> List[str]:
        """Generate suggested questions based on current context."""
        if selected_keys and len(selected_keys) > 0:
            node_context = self.neo4j.get_context_for_nodes(selected_keys, case_id)
            entities = node_context.get("selected_entities", [])

            if entities:
                entity_names = [e["name"] for e in entities[:3]]
                return [
                    f"What is suspicious about {entity_names[0]}?",
                    f"What transactions involve {entity_names[0]}?",
                    f"Who is connected to {entity_names[0]}?",
                    "Are there any unusual patterns here?",
                    "Summarize the relationships between these entities.",
                ]

        return [
            "Summarize the key findings in this investigation.",
            "Who are the main suspects?",
            "What suspicious transactions have been identified?",
            "Are there any shell companies involved?",
            "What is the timeline of events?",
            "Which accounts show unusual activity?",
        ]


# Singleton instance
rag_service = RAGService()
