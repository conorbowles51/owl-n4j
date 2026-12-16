import os

from pydantic_settings import BaseSettings


def _local_models():
    """The backend's local-model module (services/local_models.py): /backend is on the image's path."""
    try:
        from services import local_models as module
    except ImportError:  # a checkout outside the image: the repo's backend folder
        import sys
        from pathlib import Path

        backend = Path(__file__).resolve().parents[2] / "backend"
        if str(backend) not in sys.path:
            sys.path.insert(0, str(backend))
        from services import local_models as module
    return module


local_models = _local_models()


EMBEDDING_PROVIDER = "openai"
EMBEDDING_MODEL = "text-embedding-3-small"

for _env_name in ("EMBEDDING_PROVIDER",):
    _requested = os.getenv(_env_name)
    if _requested and _requested.strip().lower() != EMBEDDING_PROVIDER:
        raise RuntimeError(
            f"{_env_name} is fixed to {EMBEDDING_PROVIDER!r}; "
            "embedding providers are not configurable"
        )

for _env_name in ("EMBEDDING_MODEL", "OPENAI_EMBEDDING_MODEL"):
    _requested = os.getenv(_env_name)
    if _requested and _requested.strip() != EMBEDDING_MODEL:
        raise RuntimeError(
            f"{_env_name} is fixed to {EMBEDDING_MODEL!r}; "
            "embedding models are not configurable"
        )

# The one exception: an installation that runs its own models embeds with the model of its models file, and every
# collection records the model that made it (services/local_models.py check_collection).
if local_models.enabled():
    EMBEDDING_PROVIDER = local_models.PROVIDER
    EMBEDDING_MODEL = local_models.embedding_space()["model"]


class Settings(BaseSettings):
    # PostgreSQL (shared with backend — owl_db)
    database_url: str = "postgresql+asyncpg://owl_us:owl_pw@localhost:5432/owl_db"

    # Neo4j
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "password"

    # ChromaDB
    chroma_host: str = "localhost"
    chroma_port: int = 8000

    # Redis
    redis_url: str = "redis://localhost:6379"
    service_api_key: str = ""

    # OpenAI
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    gemini_api_key: str = ""
    deepseek_api_key: str = ""
    ai_credential_encryption_key: str = "loupe-development-ai-credentials-change-me"
    ai_credential_encryption_key_previous: str = ""
    openai_model: str = "gpt-5.6-terra"
    openai_extraction_model: str = "gpt-5.6-terra"
    openai_resolution_model: str = "gpt-5.6-terra"
    openai_summary_model: str = "gpt-5.6-terra"
    openai_document_summary_model: str = "gpt-5.6-sol"
    openai_quality_model: str = "gpt-5.6-terra"
    openai_embedding_batch_size: int = 16
    openai_embedding_max_batch_chars: int = 80000
    extraction_max_concurrency: int = 6
    document_summary_max_concurrency: int = 3
    claim_verification_enabled: bool = True
    claim_verification_max_claims: int = 0  # 0: every claim of a file, bounded by the case's AI spending limit
    claim_verification_batch_size: int = 20
    claim_verification_max_concurrency: int = 2

    # Quality thresholds
    entity_confidence_threshold: float = 0.4
    relationship_confidence_threshold: float = 0.3
    merge_confidence_threshold: float = 0.8

    # Storage
    storage_path: str = "/data/files"
    cellebrite_data_root: str = "evidence-data"
    # The backend accepts one evidence file up to 64 GiB (backend/services/evidence_archive.py MAX_EXPANDED_BYTES),
    # so the engine processes the same: a file Loupe accepts is never refused here for its size. One request may
    # hold one file of that size; the backend groups its sends to stay under it.
    max_upload_file_bytes: int = 68_719_476_736
    max_upload_batch_bytes: int = 68_719_476_736
    upload_read_chunk_bytes: int = 1_048_576
    batch_file_max_concurrency: int = 4
    max_extracted_characters: int = 50_000_000
    max_pdf_pages: int = 2_000
    # Refusal guard against decompression bombs. Ordinary camera photos reach 26 MP (Fujifilm X-T4,
    # 6240x4160), 61 MP (Sony A7R) and 102 MP (Fujifilm GFX100); the guard sits above them and below
    # Pillow's own refusal (2 x Image.MAX_IMAGE_PIXELS = 178,956,970).
    max_image_pixels: int = 120_000_000
    # Images above this are scaled down to it before OCR, which bounds Tesseract time and memory.
    image_ocr_max_pixels: int = 50_000_000
    # A picture whose OCR times out is tried once more after this pause (a timeout means a busy server).
    image_ocr_retry_wait_seconds: int = 30
    max_image_file_bytes: int = 50_000_000
    max_text_input_bytes: int = 100_000_000
    max_office_uncompressed_bytes: int = 500_000_000
    max_office_archive_entries: int = 10_000

    # Image processing
    image_provider: str = "tesseract"  # "tesseract" or "openai"
    tesseract_lang: str = "eng"
    # Second, non-Tesseract reader for recognised statement money cells the
    # crop check disputes (app.pipeline.statement_glyph_reader). Off = those
    # cells stay held for a person, exactly as before it existed.
    statement_glyph_second_reader: bool = True
    # Straighten, resample and contrast-stretch full-page scans that measure
    # tilted, coarse or pale before they are read
    # (app.pipeline.scan_preprocessing). Off = every page is read as scanned.
    pdf_scan_preprocessing: bool = True
    pdf_ocr_dpi: int = 300
    pdf_ocr_max_pixels: int = 25_000_000
    pdf_ocr_page_timeout_seconds: int = 300
    # The longest one queued job (a file, or a batch of them) may run. Longer where every model runs on the machine.
    job_timeout_seconds: int = 14400
    pdf_ocr_max_concurrency: int = 2
    openai_vision_model: str = "gpt-4o"
    # Scanned PDF pages where OCR finds no words (handwriting) are read by the picture-reading model of the
    # scanned_page_reading workload (app.pipeline.page_image_reading). Off = they stay empty, as before.
    scanned_page_reading_enabled: bool = True
    scanned_page_reading_max_pages: int = 25
    scanned_page_reading_long_side_px: int = 2000
    openai_transcription_model: str = "gpt-4o-transcribe-diarize"
    audio_transcription_segment_seconds: int = 240
    audio_transcription_max_single_seconds: int = 240
    audio_transcription_read_timeout_seconds: int = 900

    # The layers of a picture, recording or video kept beside its text (app.pipeline.reading_layers), each item with its
    # place in the file. Off = the text alone, exactly as before they existed.
    reading_layers_enabled: bool = True
    # The picture and sound readers on this machine (triage/vision). Empty = not set up; each of their layers says so.
    loupe_readers_url: str = ""
    loupe_readers_timeout: float = 900.0
    # Stills of a video for the layers: one at each change of scene and one every few seconds, thinned evenly past the most.
    reading_still_every_seconds: int = 5
    reading_most_stills: int = 1440
    reading_most_descriptions: int = 120
    # Frames looked at to follow people through a video. Fewer than about 2 a second follow them badly.
    reading_people_frames_per_second: float = 5.0
    reading_people_frames_per_second_without_card: float = 2.0
    reading_people_most_frames: int = 36_000

    # Video processing
    video_frame_interval: int = 30  # seconds between extracted frames
    video_max_frames: int = 50

    # Geocoding
    geocoding_provider: str = "nominatim"
    # Addresses from evidence are never sent off this server: only a Nominatim held on this server or its private
    # network is asked (app/services/geocoding.py held_on_this_server). Unset: nothing is sent, addresses not placed.
    geocoding_nominatim_url: str = ""
    geocoding_user_agent: str = "InvestigationConsole/1.0"
    geocoding_timeout_seconds: float = 10.0

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


settings = Settings()

if local_models.enabled():
    # Every model role on this machine. The field names keep the cloud provider's; the values name the local models,
    # so what is stored with a file says which model read it.
    settings.openai_model = settings.openai_quality_model = local_models.role_model("text")
    settings.openai_extraction_model = settings.openai_resolution_model = local_models.role_model("text")
    settings.openai_summary_model = local_models.role_model("text")
    settings.openai_document_summary_model = local_models.role_model("careful")
    settings.openai_vision_model = local_models.role_model("vision")
    settings.openai_transcription_model = local_models.speech_label()
    settings.image_provider = local_models.PROVIDER
    # whisper.cpp reads a recording of any length in one request and keeps its own times.
    settings.audio_transcription_max_single_seconds = 7 * 24 * 3600
