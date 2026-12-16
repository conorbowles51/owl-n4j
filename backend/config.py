"""
Configuration for the Investigation Console backend.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables
BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"

if ENV_PATH.exists():
    load_dotenv(ENV_PATH)
else:
    # The nearest .env above this file, as load_dotenv() finds it. Named here because its own search reads the source
    # path of the running code, which an image of compiled code does not have.
    load_dotenv(next((str(folder / ".env") for folder in Path(__file__).resolve().parents
                      if (folder / ".env").is_file()), ""))

# The checkout holding this host's .env and data. A backend runs from a tree of code only (deploy/backend-tree.sh) whose
# .env is a link back here, so paths stored or compared against the data folders stay what they always were.
DATA_HOME = ENV_PATH.resolve().parent

# Postgres config
DATABASE_URL = os.getenv("DATABASE_URL")

# Neo4j Configuration
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7688")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
# No default: no server uses one (live, local dev and test containers each set theirs), and a guessed password
# sent to the live server counts as a failed login there and locks the neo4j user out for everyone, the live
# app included (lx-datastores, 31 Oct). Unset, services.neo4j.driver.open_driver refuses without connecting.
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD") or None

# LLM / Ollama / OpenAI Configuration
OPENAI_MODEL = os.getenv("OPENAI_MODEL")
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL") or "qwen2.5:7b"

# Legacy startup fallback. Deployment-wide generative routing is managed in Loupe.
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai").lower()
if LLM_PROVIDER not in {"openai", "anthropic", "gemini", "deepseek"}:
    LLM_PROVIDER = "openai"
# An installation that runs its own models (services/local_models.py) uses them for everything.
LOCAL_MODELS = bool((os.getenv("LOUPE_LOCAL_MODELS_FILE") or "").strip())
if LOCAL_MODELS:
    LLM_PROVIDER = "ollama"
LLM_MODEL = os.getenv("LLM_MODEL")  # If not set, uses default for provider

# Embeddings are a platform-owned invariant. They must never follow the
# selectable generative provider: mixing embedding vector spaces can silently
# invalidate semantic search even when two models happen to share a dimension.
EMBEDDING_PROVIDER = "openai"
EMBEDDING_MODEL = "text-embedding-3-small"

# Accept the old variables only when they restate the invariant, so existing
# deployments keep starting while an attempted override fails loudly.
_requested_embedding_provider = os.getenv("EMBEDDING_PROVIDER")
if (
    _requested_embedding_provider
    and _requested_embedding_provider.strip().lower() != EMBEDDING_PROVIDER
):
    raise RuntimeError(
        f"EMBEDDING_PROVIDER is fixed to {EMBEDDING_PROVIDER!r}; "
        "embedding providers are not configurable"
    )

_requested_embedding_model = os.getenv("EMBEDDING_MODEL")
if _requested_embedding_model and _requested_embedding_model.strip() != EMBEDDING_MODEL:
    raise RuntimeError(
        f"EMBEDDING_MODEL is fixed to {EMBEDDING_MODEL!r}; "
        "embedding models are not configurable"
    )

# The one exception: an installation that runs its own models embeds with the model of its models file. Its vectors
# never meet OpenAI's: each collection records the model that made it, and a mismatch is refused
# (services/local_models.py check_collection).
if LOCAL_MODELS:
    try:
        from services.local_models import embedding_space as _embedding_space
    except ModuleNotFoundError:  # imported as backend.config, from the repository root
        from backend.services.local_models import embedding_space as _embedding_space
    EMBEDDING_PROVIDER = "ollama"
    EMBEDDING_MODEL = _embedding_space()["model"]

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")  # Required if using OpenAI
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")

# Vector DB Configuration
CHROMADB_HOST = os.getenv("CHROMADB_HOST", "localhost")
CHROMADB_PORT = int(os.getenv("CHROMADB_PORT", "8101"))  # 8101 = host-mapped port from docker-compose

# RAG Configuration
VECTOR_SEARCH_ENABLED = os.getenv("VECTOR_SEARCH_ENABLED", "true").lower() == "true"
VECTOR_SEARCH_TOP_K = int(os.getenv("VECTOR_SEARCH_TOP_K", "50"))  # Raised from 10→50 for full case analysis. For Ollama <32K context, reduce to 15.
VECTOR_SEARCH_CONFIDENCE_THRESHOLD = float(os.getenv("VECTOR_SEARCH_CONFIDENCE_THRESHOLD", "2.0"))  # Maximum squared-L2 distance between unit vectors (the live collections' space, 0.0-4.0 = 2 - 2 cos); 2.0 keeps cosine similarity >= 0. Applied as that cosine floor in any space (services/retrieval_fusion.py)
HYBRID_FILTERING_ENABLED = os.getenv("HYBRID_FILTERING_ENABLED", "true").lower() == "true"

# Chunk-level search configuration
CHUNK_SEARCH_ENABLED = os.getenv("CHUNK_SEARCH_ENABLED", "true").lower() == "true"
CHUNK_SEARCH_TOP_K = int(os.getenv("CHUNK_SEARCH_TOP_K", "50"))  # Raised from 15→50 for full case analysis. For Ollama <32K context, reduce to 15.

# Hybrid retrieval configuration
ENTITY_SEARCH_ENABLED = os.getenv("ENTITY_SEARCH_ENABLED", "true").lower() == "true"
ENTITY_SEARCH_TOP_K = int(os.getenv("ENTITY_SEARCH_TOP_K", "50"))  # Raised from 10→50 for full case analysis. For Ollama <32K context, reduce to 15.
GRAPH_TRAVERSAL_DEPTH = int(os.getenv("GRAPH_TRAVERSAL_DEPTH", "1"))

# Question classification
QUESTION_CLASSIFICATION_ENABLED = os.getenv("QUESTION_CLASSIFICATION_ENABLED", "true").lower() == "true"

# Re-ranking configuration
RERANK_ENABLED = os.getenv("RERANK_ENABLED", "true").lower() == "true"
RERANK_METHOD = os.getenv("RERANK_METHOD", "score")  # "score" (fast) or "llm" (accurate)
RERANK_TOP_CHUNKS = int(os.getenv("RERANK_TOP_CHUNKS", "15"))
RERANK_TOP_ENTITIES = int(os.getenv("RERANK_TOP_ENTITIES", "10"))
CONTEXT_TOKEN_BUDGET = int(os.getenv("CONTEXT_TOKEN_BUDGET", "80000"))  # Raised from 12K→80K for GPT-4 128K context. For Ollama <32K context, reduce to 15000.

# Text chunking configuration used by backend backfill utilities.
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "8000"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "1600"))

# Parallel Processing Configuration
MAX_INGESTION_WORKERS = int(os.getenv("MAX_INGESTION_WORKERS", "4"))

# Financial ingestion run reaper.
# A run marked "running" forever reads as ingestion still in progress when the
# process that started it died hours ago, so a background pass closes the
# abandoned ones as failed.  The threshold is deliberately generous: a run that
# is still alive when it is reaped has its row say "failed" while it is working,
# and the only run shape that exists today is one file handled inline in one
# request, where the longest single call anywhere waits EVIDENCE_ENGINE_TIMEOUT
# (300s).  Six hours is far above that and still closes an abandoned run inside
# a working day.  The sweep is every five minutes rather than every minute,
# because it touches the database and the threshold it applies is in hours.
FINANCIAL_RUN_STALE_AFTER_HOURS = int(os.getenv("FINANCIAL_RUN_STALE_AFTER_HOURS", "6"))
FINANCIAL_RUN_REAP_INTERVAL_SECONDS = int(
    os.getenv("FINANCIAL_RUN_REAP_INTERVAL_SECONDS", "300")
)

# Triage Configuration
TRIAGE_SCAN_BATCH_SIZE = int(os.getenv("TRIAGE_SCAN_BATCH_SIZE", "500"))
TRIAGE_SCAN_WORKERS = int(os.getenv("TRIAGE_SCAN_WORKERS", "4"))
TRIAGE_ALLOWED_ROOTS = [
    root.strip()
    for root in os.getenv("TRIAGE_ALLOWED_ROOTS", "").split(os.pathsep)
    if root.strip()
]
NSRL_RATE_LIMIT = int(os.getenv("NSRL_RATE_LIMIT", "5"))
VIRUSTOTAL_API_KEY = os.getenv("VIRUSTOTAL_API_KEY")
VIRUSTOTAL_RATE_LIMIT = int(os.getenv("VIRUSTOTAL_RATE_LIMIT", "4"))

# Image Processing Configuration
IMAGE_PROVIDER = os.getenv("IMAGE_PROVIDER", "tesseract")
TESSERACT_LANG = os.getenv("TESSERACT_LANG", "eng")
OPENAI_VISION_MODEL = os.getenv("OPENAI_VISION_MODEL", "gpt-4o")

# Video Processing Configuration
FFMPEG_CMD = os.getenv("FFMPEG_CMD", "ffmpeg")
FFPROBE_CMD = os.getenv("FFPROBE_CMD", "ffprobe")
VIDEO_FRAME_INTERVAL = int(os.getenv("VIDEO_FRAME_INTERVAL", "30"))
VIDEO_MAX_FRAMES = int(os.getenv("VIDEO_MAX_FRAMES", "50"))

# Audio Processing Configuration
WHISPER_MODEL_SIZE = os.getenv("WHISPER_MODEL_SIZE", "base")
AUDIO_LANGUAGE = os.getenv("AUDIO_LANGUAGE", None)

# Authentication configuration
AUTH_USERNAME = os.getenv("AUTH_USERNAME", "admin")
AUTH_PASSWORD = os.getenv("AUTH_PASSWORD", "owlinvestigates")
AUTH_SECRET_KEY = os.getenv("AUTH_SECRET_KEY", "supersecretchange")
AI_CREDENTIAL_ENCRYPTION_KEY = os.getenv(
    "AI_CREDENTIAL_ENCRYPTION_KEY",
    "loupe-development-ai-credentials-change-me",
)
# The two defaults above are for development and test only: a server with LOUPE_ENV=production refuses them
# (secret_check, called at the end of this file).
# Still read, never written with, while stored credentials move to a new key (deploy/rotate-secrets.sh).
AI_CREDENTIAL_ENCRYPTION_KEY_PREVIOUS = os.getenv("AI_CREDENTIAL_ENCRYPTION_KEY_PREVIOUS", "")
# Encrypts authenticator secrets at rest. No default on purpose: while unset, nobody can enrol (services.two_step says so).
MFA_ENCRYPTION_KEY = os.getenv("MFA_ENCRYPTION_KEY", "")
# Still read, never written with, while stored secrets move to a new key (services.account_recovery rekey).
MFA_ENCRYPTION_KEY_PREVIOUS = os.getenv("MFA_ENCRYPTION_KEY_PREVIOUS", "")
AUTH_ALGORITHM = os.getenv("AUTH_ALGORITHM", "HS256")
AUTH_TOKEN_EXPIRE_MINUTES = int(os.getenv("AUTH_TOKEN_EXPIRE_MINUTES", "1440"))  # 24 hours default
# On only when the site is served over HTTPS: sets the Secure cookie flag and HSTS. On a plain http address a Secure
# cookie is never sent back, so every sign-in would fail.
LOUPE_HTTPS = os.getenv("LOUPE_HTTPS", "").strip().lower() in {"1", "true", "yes", "on"}

# Evidence Engine Configuration
EVIDENCE_ENGINE_URL = os.getenv("EVIDENCE_ENGINE_URL", "http://localhost:8003")
EVIDENCE_ENGINE_TIMEOUT = int(os.getenv("EVIDENCE_ENGINE_TIMEOUT", "300"))  # seconds
EVIDENCE_ENGINE_API_KEY = os.getenv("EVIDENCE_ENGINE_API_KEY", "")
USE_EVIDENCE_ENGINE = os.getenv("USE_EVIDENCE_ENGINE", "true").lower() == "true"

_EVIDENCE_DATA_ROOT = Path(os.getenv("EVIDENCE_DATA_ROOT", "evidence-data"))
EVIDENCE_DATA_ROOT = (
    _EVIDENCE_DATA_ROOT
    if _EVIDENCE_DATA_ROOT.is_absolute()
    else DATA_HOME / _EVIDENCE_DATA_ROOT
)

# Redis Configuration (shared with evidence-engine for job progress pub/sub)
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6380")

# API Configuration
API_HOST = os.getenv("API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("API_PORT", "8002"))
CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:5174,http://localhost:3000").split(",")

# Platform self-update configuration. Disabled by default so local/dev
# environments do not try to call systemd.
PLATFORM_UPDATE_ENABLED = os.getenv("PLATFORM_UPDATE_ENABLED", "false").lower() in {
    "1",
    "true",
    "yes",
    "on",
}
PLATFORM_UPDATE_REMOTE = os.getenv("PLATFORM_UPDATE_REMOTE", "origin")
PLATFORM_UPDATE_BRANCH = os.getenv("PLATFORM_UPDATE_BRANCH") or os.getenv("DEPLOY_BRANCH") or None
PLATFORM_UPDATE_POLL_SECONDS = int(os.getenv("PLATFORM_UPDATE_POLL_SECONDS", "60"))
PLATFORM_UPDATE_SERVICE = os.getenv("PLATFORM_UPDATE_SERVICE", "owl-self-update.service")
_PLATFORM_UPDATE_REPO_DIR = Path(os.getenv("PLATFORM_UPDATE_REPO_DIR", str(DATA_HOME)))
PLATFORM_UPDATE_REPO_DIR = (
    _PLATFORM_UPDATE_REPO_DIR
    if _PLATFORM_UPDATE_REPO_DIR.is_absolute()
    else DATA_HOME / _PLATFORM_UPDATE_REPO_DIR
)

# Deleted items (lx-casebin, lx-deletebin): on, deleting a case, an evidence file or folder or other work moves it to
# Deleted items for 30 days, restorable by the case owner or an admin, then purged. On by default (Neil 2026-11-08:
# "yes create deleted items bin so any deleted work can be undone"). DELETED_ITEMS_ENABLED=false gives immediate
# deletes through the delete code used before; restore or wait out what is in Deleted items first (off, it shows
# again).
DELETED_ITEMS_ENABLED = os.getenv("DELETED_ITEMS_ENABLED", "true").lower() in {"1", "true", "yes", "on"}


try:  # noqa: E402
    from secret_check import refuse_unsafe_start
except ModuleNotFoundError:  # imported as backend.config, from the repository root
    from backend.secret_check import refuse_unsafe_start

refuse_unsafe_start(os.environ)
