"""
Vector DB Service for semantic document search.

Handles storage and retrieval of document embeddings using ChromaDB.
"""

import threading
import time
from typing import List, Dict, Optional

from config import CHROMADB_HOST, CHROMADB_PORT
from loupe_licence.points import search as licence_search
from services import local_models

KEPT_COUNT_FROM = 10_000
KEPT_COUNT_S = 60


class VectorDBService:
    """Service for managing entity and chunk embeddings in ChromaDB."""

    def __init__(self):
        try:
            import chromadb
            from chromadb.config import Settings
        except Exception as e:
            error_type = type(e).__name__
            error_msg = str(e)

            if "ConfigError" in error_type or "pydantic" in error_msg.lower() or "infer type" in error_msg.lower():
                raise RuntimeError(
                    f"ChromaDB is not compatible with Python 3.14 due to Pydantic v1 issues. "
                    f"Please use Python 3.13 or earlier, or wait for ChromaDB to support Python 3.14. "
                    f"Original error: {error_type}: {error_msg}"
                ) from e
            else:
                raise ImportError(
                    f"ChromaDB is not available: {error_type}: {error_msg}"
                ) from e

        # Connect to ChromaDB via HTTP (shared with evidence engine). Chroma
        # state lives in Docker volumes; do not create local data/chromadb.
        try:
            self.client = chromadb.HttpClient(
                host=CHROMADB_HOST,
                port=CHROMADB_PORT,
                settings=Settings(anonymized_telemetry=False),
            )
            self.client.heartbeat()
        except Exception as e:
            raise RuntimeError(
                f"ChromaDB HTTP client failed ({CHROMADB_HOST}:{CHROMADB_PORT}): {e}. "
                "Start the chromadb Docker service and retry."
            ) from e

        # Get or create collection for entities
        self.entity_collection = local_models.open_collection(
            self.client, "entities", {"description": "Entity embeddings for semantic search"}
        )

        # Get or create collection for chunks (passage-level embeddings)
        self.chunk_collection = local_models.open_collection(
            self.client, "chunks", {"description": "Chunk embeddings for passage-level semantic search"}
        )

        # Health flags — set by _validate_collection()
        self._chunks_healthy = True
        self._entities_healthy = True

        # Run startup health checks
        self._chunks_healthy = self._validate_collection("chunks", self.chunk_collection)
        self._entities_healthy = self._validate_collection("entities", self.entity_collection)

        # Clean up legacy documents collection if it exists
        self._delete_legacy_documents_collection()

    def _validate_collection(self, name: str, collection) -> bool:
        """
        Validate that a collection's HNSW index is healthy.

        Returns True if healthy, False otherwise.
        """
        try:
            count = collection.count()
            if count == 0:
                return True

            # peek reads from SQLite — should always work
            peeked = collection.peek(1)
            embeddings = peeked.get("embeddings")
            if not peeked or embeddings is None or len(embeddings) == 0:
                print(f"[VectorDB] WARNING: Collection '{name}' has {count} items but peek() returned no embeddings")
                return False

            # Attempt a minimal query to exercise the HNSW index
            sample_embedding = peeked["embeddings"][0]
            collection.query(query_embeddings=[sample_embedding], n_results=1)
            return True
        except Exception as e:
            print(f"[VectorDB] WARNING: Collection '{name}' failed health check: {e}")
            print("[VectorDB] Check the chromadb Docker service and re-ingest if the collection is corrupt.")
            return False

    def _delete_legacy_documents_collection(self):
        """Delete the legacy 'documents' collection if it exists."""
        try:
            existing = [c.name for c in self.client.list_collections()]
            if "documents" in existing:
                self.client.delete_collection("documents")
                print("[VectorDB] Deleted legacy 'documents' collection")
        except Exception as e:
            print(f"[VectorDB] Warning: Could not delete legacy documents collection: {e}")

    def _count(self, collection) -> int:
        """The collection's row count. A large one's is kept for a minute: the store counts every row each time, and
        one agent document search asked for it five times (17 Dec: a third of the search on 378,754 passages). Below
        ``KEPT_COUNT_FROM`` rows it is always asked, so a limit taken from the count never leaves a row out."""
        kept = self.__dict__.setdefault("_counts", {})
        name = getattr(collection, "name", None)
        at, count = kept.get(name, (0.0, 0))
        if count >= KEPT_COUNT_FROM and time.monotonic() - at < KEPT_COUNT_S:
            return count
        count = collection.count()
        if isinstance(name, str):
            kept[name] = (time.monotonic(), count)
        return count

    def _check_dimension(self, collection, collection_name: str, query_embedding: List[float]) -> bool:
        """
        Check that query_embedding dimension matches collection's stored dimension.

        Returns True if dimensions match (or collection is empty), False on mismatch.
        """
        try:
            if self._count(collection) == 0:
                return True
            sample = collection.peek(1)
            if sample and sample.get("embeddings") and len(sample["embeddings"]) > 0:
                expected = len(sample["embeddings"][0])
                actual = len(query_embedding)
                if expected != actual:
                    print(
                        f"[VectorDB] Dimension mismatch in '{collection_name}': "
                        f"collection has {expected}d, query has {actual}d. "
                        "Clear the chromadb Docker volume and re-ingest with a consistent embedding model."
                    )
                    return False
            return True
        except Exception:
            return True  # If we can't check, let the query proceed

    # =====================
    # Entity Methods
    # =====================

    def add_entity(
        self,
        entity_key: str,
        text: str,
        embedding: List[float],
        metadata: Optional[Dict] = None
    ) -> None:
        """
        Add or update an entity embedding.

        Args:
            entity_key: Unique entity key (human-readable identifier like 'john-smith')
            text: Entity text content for retrieval (name + summary + verified_facts)
            embedding: Vector embedding (list of floats)
            metadata: Optional metadata (entity_type, name, etc.)
        """
        # Check dimension consistency with existing embeddings
        if self.entity_collection.count() > 0:
            sample = self.entity_collection.peek(1)
            if sample and sample.get("embeddings") is not None and len(sample["embeddings"]) > 0:
                expected = len(sample["embeddings"][0])
                actual = len(embedding)
                if expected != actual:
                    raise ValueError(
                        f"Embedding dimension mismatch: entity collection has {expected} dims, "
                        f"new embedding has {actual} dims. "
                        "Clear the chromadb Docker volume and re-ingest with a consistent embedding model."
                    )

        metadata = metadata or {}
        metadata["entity_key"] = entity_key

        # Filter out None values - ChromaDB only accepts str, int, float, bool
        cleaned_metadata = {}
        for k, v in metadata.items():
            if v is None:
                cleaned_metadata[k] = ""
            elif isinstance(v, (str, int, float, bool)):
                cleaned_metadata[k] = v
            else:
                cleaned_metadata[k] = str(v)

        # Truncate text to avoid storage issues
        text_truncated = text[:10000] if len(text) > 10000 else text

        self.entity_collection.upsert(
            ids=[entity_key],
            embeddings=[embedding],
            documents=[text_truncated],
            metadatas=[cleaned_metadata]
        )

    def search_entities(
        self,
        query_embedding: List[float],
        top_k: int = 50,
        filter_metadata: Optional[Dict] = None
    ) -> List[Dict]:
        """
        Search for similar entities.

        Args:
            query_embedding: Query vector embedding
            top_k: Number of results to return
            filter_metadata: Optional metadata filters (e.g., {"entity_type": "Person"})

        Returns:
            List of dicts with: id (entity_key), text, metadata, distance
        """
        licence_search.require()
        if not self._entities_healthy:
            print("[VectorDB] Entity collection is unhealthy - skipping search. Check the chromadb Docker service.")
            return []

        if not self._check_dimension(self.entity_collection, "entities", query_embedding):
            return []

        where = filter_metadata if filter_metadata else None

        # Clamp n_results to collection size
        count = self.entity_collection.count()
        if count == 0:
            return []
        n_results = min(top_k, count)

        try:
            results = self.entity_collection.query(
                query_embeddings=[query_embedding],
                n_results=n_results,
                where=where
            )

            formatted = []
            if results["ids"] and len(results["ids"][0]) > 0:
                for i in range(len(results["ids"][0])):
                    formatted.append({
                        "id": results["ids"][0][i],
                        "text": results["documents"][0][i],
                        "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                        "distance": results["distances"][0][i] if "distances" in results and results["distances"] else None
                    })

            return formatted
        except Exception as e:
            print(f"[VectorDB] Entity search error: {e}")
            return []

    def delete_entity(self, entity_key: str) -> None:
        """Delete an entity embedding."""
        try:
            self.entity_collection.delete(ids=[entity_key])
        except Exception as e:
            print(f"[VectorDB] Entity delete error: {e}")

    def get_entity(self, entity_key: str) -> Optional[Dict]:
        """Get an entity by key."""
        try:
            results = self.entity_collection.get(ids=[entity_key])
            if results["ids"]:
                return {
                    "id": results["ids"][0],
                    "text": results["documents"][0] if results["documents"] else "",
                    "metadata": results["metadatas"][0] if results["metadatas"] else {}
                }
            return None
        except Exception as e:
            print(f"[VectorDB] Get entity error: {e}")
            return None

    def count_entities(self) -> int:
        """Get the total number of entities in the collection."""
        try:
            return self._count(self.entity_collection)
        except Exception as e:
            print(f"[VectorDB] Entity count error: {e}")
            return 0

    # =====================
    # Chunk Methods
    # =====================

    def add_chunk(
        self,
        chunk_id: str,
        text: str,
        embedding: List[float],
        metadata: Optional[Dict] = None
    ) -> None:
        """
        Add or update a chunk embedding.

        Args:
            chunk_id: Unique chunk identifier (format: "{doc_id}_chunk_{index}")
            text: Chunk text content
            embedding: Vector embedding (list of floats)
            metadata: Metadata including doc_id, doc_name, case_id, chunk_index, etc.
        """
        # Check dimension consistency with existing embeddings
        if self.chunk_collection.count() > 0:
            sample = self.chunk_collection.peek(1)
            if sample and sample.get("embeddings") is not None and len(sample["embeddings"]) > 0:
                expected = len(sample["embeddings"][0])
                actual = len(embedding)
                if expected != actual:
                    raise ValueError(
                        f"Embedding dimension mismatch: chunk collection has {expected} dims, "
                        f"new embedding has {actual} dims. "
                        "Clear the chromadb Docker volume and re-ingest with a consistent embedding model."
                    )

        from utils.text_sanitize import sanitize_text

        metadata = metadata or {}
        metadata["chunk_id"] = chunk_id

        # Filter out None values - ChromaDB only accepts str, int, float, bool
        cleaned_metadata = {}
        for k, v in metadata.items():
            if v is None:
                cleaned_metadata[k] = ""
            elif isinstance(v, str):
                cleaned_metadata[k] = sanitize_text(v)
            elif isinstance(v, (int, float, bool)):
                cleaned_metadata[k] = v
            else:
                cleaned_metadata[k] = sanitize_text(str(v))

        self.chunk_collection.upsert(
            ids=[chunk_id],
            embeddings=[embedding],
            documents=[sanitize_text(text)],
            metadatas=[cleaned_metadata]
        )

    def search_chunks(
        self,
        query_embedding: List[float],
        top_k: int = 50,
        filter_metadata: Optional[Dict] = None
    ) -> List[Dict]:
        """
        Search for similar chunks.

        Args:
            query_embedding: Query vector embedding
            top_k: Number of results to return
            filter_metadata: Optional metadata filters (e.g., {"case_id": "case_123"})

        Returns:
            List of dicts with: id (chunk_id), text, metadata, distance
        """
        licence_search.require()
        if not self._chunks_healthy:
            print("[VectorDB] Chunks collection is unhealthy - skipping search. Check the chromadb Docker service.")
            return []

        if not self._check_dimension(self.chunk_collection, "chunks", query_embedding):
            return []

        where = filter_metadata if filter_metadata else None

        # Fetch beyond the caller's limit because staged/retired revisions are
        # deliberately filtered client-side. Missing state is accepted for
        # chunks created before revision publication was introduced.
        count = self._count(self.chunk_collection)
        if count == 0 or top_k <= 0:
            return []
        n_results = min(max(top_k * 5, top_k + 20), count)
        rows = self._small_case_rows(where)

        try:
            while True:
                results = None
                if rows is not None:
                    from services.embed_all.search import _local_query
                    try:
                        results = _local_query(rows, query_embedding, n_results, where)
                    except ValueError:  # a filter only the store can apply
                        rows = None
                if results is None:
                    results = self.chunk_collection.query(
                        query_embeddings=[query_embedding],
                        n_results=n_results,
                        where=where
                    )

                formatted = []
                result_ids = results.get("ids") or [[]]
                returned_count = len(result_ids[0]) if result_ids else 0
                if returned_count > 0:
                    for i in range(returned_count):
                        metadata = results["metadatas"][0][i] if results["metadatas"] else {}
                        publication_state = metadata.get("ingestion_state")
                        if publication_state not in (None, "", "active"):
                            continue
                        formatted.append({
                            "id": results["ids"][0][i],
                            "text": results["documents"][0][i],
                            "metadata": metadata,
                            "distance": results["distances"][0][i] if "distances" in results and results["distances"] else None
                        })
                        if len(formatted) == top_k:
                            break

                if (
                    len(formatted) >= top_k
                    or n_results == count
                    or returned_count < n_results
                ):
                    return formatted
                n_results = min(count, max(n_results * 2, n_results + top_k * 5))
        except Exception as e:
            print(f"[VectorDB] Chunk search error: {e}")
            return []

    def _small_case_rows(self, where):
        """The rows of a small case, to score here as the case search does (``embed_all.search``, measured 23 Nov: the
        same hits), or None to ask the store. 17 Dec, demo case of 214 passages among 378,754: the store's filtered
        query took 6 to 81 s, reading the case's rows 1 to 2 s."""
        conds = (where or {}).get("$and") or [where or {}]
        case_id = next((c["case_id"] for c in conds if isinstance(c.get("case_id"), str)), None)
        if case_id is None:
            return None
        try:
            from services.embed_all.search import _case_rows
            return _case_rows(self.chunk_collection, case_id)
        except Exception as e:
            print(f"[VectorDB] Case rows could not be read ({e}); asking the store")
            return None

    def count_chunks(self) -> int:
        """Get the total number of chunks in the collection."""
        try:
            return self._count(self.chunk_collection)
        except Exception as e:
            print(f"[VectorDB] Chunk count error: {e}")
            return 0

    def delete_chunks_by_doc(self, doc_id: str) -> None:
        """Delete all chunks belonging to a document."""
        try:
            results = self.chunk_collection.get(where={"doc_id": doc_id})
            if results and results["ids"]:
                self.chunk_collection.delete(ids=results["ids"])
        except Exception as e:
            print(f"[VectorDB] Delete chunks error: {e}")

    def delete_chunks_for_document(
        self,
        *,
        case_id: str,
        evidence_file_id: str,
        doc_key: str | None = None,
        file_name: str | None = None,
    ) -> int:
        """Delete current and legacy chunks for one case-scoped evidence file."""
        selectors: list[dict] = [
            {"evidence_file_id": evidence_file_id},
            {"doc_id": evidence_file_id},
        ]
        if doc_key:
            selectors.extend(({"doc_key": doc_key}, {"doc_id": doc_key}))
        if file_name:
            selectors.extend(({"doc_id": file_name}, {"file_name": file_name}))

        chunk_ids: set[str] = set()
        for selector in selectors:
            results = self.chunk_collection.get(
                where={"$and": [{"case_id": case_id}, selector]}
            )
            chunk_ids.update(str(chunk_id) for chunk_id in (results.get("ids") or []))
        if chunk_ids:
            self.chunk_collection.delete(ids=sorted(chunk_ids))
        return len(chunk_ids)

    def delete_chunk(self, chunk_id: str) -> None:
        """Delete a single chunk embedding."""
        try:
            self.chunk_collection.delete(ids=[chunk_id])
        except Exception as e:
            print(f"[VectorDB] Chunk delete error: {e}")

    # =====================
    # Case-level Operations
    # =====================

    def delete_chunks_by_case(self, case_id: str) -> int:
        """Delete all chunk embeddings for a case. Returns count deleted."""
        try:
            results = self.chunk_collection.get(where={"case_id": case_id})
            if results and results["ids"]:
                self.chunk_collection.delete(ids=results["ids"])
                return len(results["ids"])
            return 0
        except Exception as e:
            print(f"[VectorDB] Delete chunks by case error: {e}")
            return 0

    def delete_case_items_by_case(self, case_id: str) -> int:
        """Delete the ledger, casework, timeline and other item vectors of a case (services.embed_all)."""
        try:
            coll = local_models.open_collection(self.client, "case_items")
            results = coll.get(where={"case_id": case_id})
            if results and results["ids"]:
                coll.delete(ids=results["ids"])
                return len(results["ids"])
            return 0
        except Exception as e:
            print(f"[VectorDB] Delete case items by case error: {e}")
            return 0

    def delete_entities_by_case(self, case_id: str) -> int:
        """Delete all entity embeddings for a case. Returns count deleted."""
        try:
            results = self.entity_collection.get(where={"case_id": case_id})
            if results and results["ids"]:
                self.entity_collection.delete(ids=results["ids"])
                return len(results["ids"])
            return 0
        except Exception as e:
            print(f"[VectorDB] Delete entities by case error: {e}")
            return 0

    # =====================
    # Audit / Maintenance
    # =====================

    def get_all_metadata(self, collection_name: str) -> list:
        """
        Get all IDs and metadata from a collection (for audit).

        Args:
            collection_name: One of 'entities', 'chunks'

        Returns:
            List of (id, metadata) tuples.
        """
        try:
            col = {
                "entities": self.entity_collection,
                "chunks": self.chunk_collection,
            }[collection_name]
            results = col.get(include=["metadatas"])
            return list(zip(results.get("ids", []), results.get("metadatas", [])))
        except Exception as e:
            print(f"[VectorDB] get_all_metadata error: {e}")
            return []

    def delete_by_ids(self, collection_name: str, ids: list) -> int:
        """
        Delete specific IDs from a named collection.

        Args:
            collection_name: One of 'entities', 'chunks'
            ids: List of IDs to delete

        Returns:
            Count of items deleted.
        """
        if not ids:
            return 0
        try:
            col = {
                "entities": self.entity_collection,
                "chunks": self.chunk_collection,
            }[collection_name]
            col.delete(ids=ids)
            return len(ids)
        except Exception as e:
            print(f"[VectorDB] delete_by_ids error: {e}")
            return 0


# Lazy singleton instance - only create when accessed
_vector_db_service = None
_vector_db_last_error = None
# Route handlers run in the thread pool: two first calls at once must not each build a service.
_vector_db_lock = threading.Lock()

def get_vector_db_service():
    """Get or create the vector DB service singleton (lazy initialization)."""
    if _vector_db_service is not None:
        return _vector_db_service
    with _vector_db_lock:
        return _create_vector_db_service_locked()


def _create_vector_db_service_locked():
    global _vector_db_service, _vector_db_last_error
    if _vector_db_service is None:
        try:
            _vector_db_service = VectorDBService()
            _vector_db_last_error = None
        except ImportError as e:
            # If ChromaDB can't be imported (e.g., Python 3.14 compatibility), return None
            _vector_db_last_error = str(e)
            print(f"Warning: VectorDBService unavailable: {e}")
            return None
        except Exception as e:
            _vector_db_last_error = f"{type(e).__name__}: {e}"
            print(f"Warning: VectorDBService unavailable: {_vector_db_last_error}")
            return None
    return _vector_db_service


def get_vector_db_health() -> dict:
    """Return explicit vector-search health for Agent tools and admin surfaces."""
    service = get_vector_db_service()
    if service is None:
        return {
            "available": False,
            "reason": _vector_db_last_error or "VectorDBService is not initialized.",
            "chunks_healthy": False,
            "entities_healthy": False,
            "chunk_count": 0,
            "entity_count": 0,
        }
    return {
        "available": True,
        "reason": None,
        "chunks_healthy": bool(getattr(service, "_chunks_healthy", False)),
        "entities_healthy": bool(getattr(service, "_entities_healthy", False)),
        "chunk_count": service.count_chunks(),
        "entity_count": service.count_entities(),
    }

# For backwards compatibility, try to create instance but handle errors gracefully
# This will fail on Python 3.14 due to ChromaDB's Pydantic v1 incompatibility
# but we catch it so the app can still start
vector_db_service = None
try:
    vector_db_service = VectorDBService()
except Exception as e:
    # Catch any exception - ImportError, RuntimeError, ConfigError, or any other error
    error_type = type(e).__name__
    error_msg = str(e)

    # Check if it's a Python 3.14 / ChromaDB compatibility issue
    if "ConfigError" in error_type or "pydantic" in error_msg.lower() or "infer type" in error_msg.lower() or "Python 3.14" in error_msg:
        print(f"Warning: VectorDBService unavailable due to Python 3.14 / ChromaDB compatibility issue.")
        print(f"   Error: {error_type}")
        print(f"   Vector search will be disabled. Consider using Python 3.13 or earlier.")
    else:
        print(f"Warning: Could not initialize VectorDBService: {error_type}: {error_msg}")
        print("   Vector search will be disabled.")
    _vector_db_last_error = f"{error_type}: {error_msg}"
    vector_db_service = None
