"""Platform-owned OpenAI embedding generation service."""

from typing import List
from loupe_licence.points import models as licence_models

# Try to import OpenAI (optional)
try:
    from openai import OpenAI
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False

from config import EMBEDDING_PROVIDER, EMBEDDING_MODEL, OPENAI_API_KEY
from services.ai_costs_service import CostOperationKind, get_current_ai_cost_context
from services import local_models
from services.cost_tracking_service import record_cost


def _report_health(ok: bool, exc: Exception | None = None) -> None:
    """Meaning-search health (services.meaning_search): whether the call worked, and since when it has not."""
    try:
        from services import meaning_search

        meaning_search.report(ok, exc)
    except Exception as health_error:  # a health record never changes the call's own outcome
        print(f"[Embedding] Warning: could not record meaning-search health: {health_error}")


class _LocalEmbeddings:
    """This machine's embedding model behind the two attributes of the OpenAI client this service uses."""

    class _Answer:
        def __init__(self, vectors, usage):
            from types import SimpleNamespace
            self.data = [SimpleNamespace(embedding=vector) for vector in vectors]
            self.usage = SimpleNamespace(**usage)

    @property
    def embeddings(self):
        return self

    def create(self, *, model, input):  # noqa: A002 - the OpenAI client's name
        vectors, usage = local_models.embed([input] if isinstance(input, str) else list(input))
        return self._Answer(vectors, usage)


class EmbeddingService:
    """Service for generating text embeddings."""
    
    def __init__(self):
        """Initialize the one supported embedding implementation."""
        self.provider = EMBEDDING_PROVIDER
        self.model = EMBEDDING_MODEL
        if not OPENAI_AVAILABLE:
            raise ImportError("OpenAI package not installed. Install with: pip install openai")
        self.client = None
        self._client_key = None
        self._validate_openai_model()
    
    def _validate_openai_model(self) -> None:
        """Validate that the OpenAI model is available."""
        # Models are validated on first use, so we'll just log
        print(f"[Embedding] Using {'OpenAI' if self.provider == 'openai' else 'this machine'} model: {self.model}")

    def _get_openai_client(self):
        if self.provider == local_models.PROVIDER:
            if self.client is None:
                self.client = _LocalEmbeddings()
            return self.client
        api_key = None
        try:
            from postgres.session import get_background_session
            from services.ai_provider_credentials import get_provider_api_key

            with get_background_session() as db:
                api_key = get_provider_api_key(db, "openai")
        except Exception:
            api_key = OPENAI_API_KEY
        if not api_key:
            raise ValueError(
                "OpenAI is not connected. Add its API key in Settings → AI settings."
            )
        if self.client is None or self._client_key != api_key:
            self.client = OpenAI(api_key=api_key)
            self._client_key = api_key
        return self.client
    
    def generate_embedding(self, text: str) -> List[float]:
        """
        Generate embedding for a single text.
        
        Args:
            text: Text to embed
            
        Returns:
            List of floats (embedding vector)
        """
        licence_models.require()
        if not text or not text.strip():
            raise ValueError("Text cannot be empty")
        
        try:
            response = self._get_openai_client().embeddings.create(
                model=self.model,
                input=text
            )
            context = get_current_ai_cost_context()
            if context:
                usage = getattr(response, "usage", None)
                prompt_tokens = None
                total_tokens = None
                if usage is not None:
                    prompt_tokens = getattr(usage, "prompt_tokens", None) or getattr(usage, "input_tokens", None)
                    total_tokens = getattr(usage, "total_tokens", None)
                try:
                    from postgres.session import get_background_session

                    with get_background_session() as db:
                        record_cost(
                            db=db,
                            job_type=context.job_type,
                            provider=self.provider,
                            model_id=self.model,
                            operation_kind=CostOperationKind.EMBEDDING,
                            prompt_tokens=prompt_tokens,
                            completion_tokens=0,
                            total_tokens=total_tokens or prompt_tokens,
                            case_id=context.case_id,
                            user_id=context.user_id,
                            engine_job_id=context.engine_job_id,
                            evidence_file_id=context.evidence_file_id,
                            description=context.description or "Embedding generation",
                            extra_metadata=context.extra_metadata,
                        )
                except Exception as tracking_error:
                    print(f"[Embedding] Warning: failed to record cost: {tracking_error}")
            _report_health(True)
            return response.data[0].embedding
        
        except Exception as e:
            print(f"[Embedding] Error generating embedding: {e}")
            _report_health(False, e)
            raise
    
    def generate_embeddings_batch(
        self,
        texts: List[str],
        batch_size: int = 100
    ) -> List[List[float]]:
        """
        Generate embeddings for multiple texts in batches.
        
        Args:
            texts: List of texts to embed
            batch_size: Number of texts per batch (OpenAI supports up to 2048)
            
        Returns:
            List of embedding vectors
        """
        licence_models.require()
        if not texts:
            return []
        
        embeddings = []
        
        # Filter out empty texts
        valid_texts = [t for t in texts if t and t.strip()]
        if len(valid_texts) < len(texts):
            print(f"[Embedding] Warning: {len(texts) - len(valid_texts)} empty texts filtered out")
        
        for i in range(0, len(valid_texts), batch_size):
            batch = valid_texts[i:i + batch_size]
            
            try:
                response = self._get_openai_client().embeddings.create(
                    model=self.model,
                    input=batch
                )
                context = get_current_ai_cost_context()
                if context:
                    usage = getattr(response, "usage", None)
                    prompt_tokens = None
                    total_tokens = None
                    if usage is not None:
                        prompt_tokens = getattr(usage, "prompt_tokens", None) or getattr(usage, "input_tokens", None)
                        total_tokens = getattr(usage, "total_tokens", None)
                    try:
                        from postgres.session import get_background_session

                        with get_background_session() as db:
                            record_cost(
                                db=db,
                                job_type=context.job_type,
                                provider=self.provider,
                                model_id=self.model,
                                operation_kind=CostOperationKind.EMBEDDING,
                                prompt_tokens=prompt_tokens,
                                completion_tokens=0,
                                total_tokens=total_tokens or prompt_tokens,
                                case_id=context.case_id,
                                user_id=context.user_id,
                                engine_job_id=context.engine_job_id,
                                evidence_file_id=context.evidence_file_id,
                                description=context.description or "Embedding generation",
                                extra_metadata={
                                    **(context.extra_metadata or {}),
                                    "batch_size": len(batch),
                                },
                            )
                    except Exception as tracking_error:
                        print(f"[Embedding] Warning: failed to record batch cost: {tracking_error}")
                batch_embeddings = [item.embedding for item in response.data]
                
                embeddings.extend(batch_embeddings)
            
            except Exception as e:
                print(f"[Embedding] Error in batch {i//batch_size + 1}: {e}")
                # Continue with remaining batches
                continue
        
        return embeddings
    
    def get_embedding_dimension(self) -> int:
        """
        Get the dimension of embeddings produced by this service.
        
        Returns:
            Dimension size (e.g., 1536 for text-embedding-3-small)
        """
        return local_models.embedding_space()["dimension"]


# Singleton instance (will be created on first import).
try:
    embedding_service = EmbeddingService()
except Exception as e:
    print(f"[Embedding] Warning: Could not initialize embedding service: {e}")
    print("[Embedding] Vector search will be disabled until configuration is fixed")
    embedding_service = None

