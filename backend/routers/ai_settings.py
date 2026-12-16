"""Deployment-wide AI provider connections and workload routing for Loupe."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import requests
from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy.orm import Session

from config import EMBEDDING_PROVIDER
from services import local_models
from models.llm_models import AVAILABLE_MODELS
from postgres.models.enums import GlobalRole
from postgres.models.user import User
from postgres.session import get_db
from routers.users import get_current_db_user, require_admin, require_super_admin
from services.ai_model_policy import (
    PROVIDER_DEFAULTS,
    WORKLOADS,
    get_policy,
    save_policy,
)
from services.ai_provider_credentials import (
    SUPPORTED_PROVIDERS,
    CredentialRevisionConflict,
    ProviderConnection,
    credential_store,
)
from services.system_log_service import LogOrigin, LogType, system_log_service


router = APIRouter(prefix="/api/ai-settings", tags=["ai-settings"])

PROVIDER_METADATA = {
    "openai": {
        "display_name": "OpenAI",
        "description": "Generative models, embeddings, audio transcription, and optional vision.",
    },
    "anthropic": {
        "display_name": "Anthropic",
        "description": "Claude models for chat, investigation agents, and evidence analysis.",
    },
    "gemini": {
        "display_name": "Google Gemini",
        "description": "Gemini models for chat, structured extraction, and analysis.",
    },
    "deepseek": {
        "display_name": "DeepSeek",
        "description": "DeepSeek models for chat, investigation agents, and evidence analysis.",
    },
    "ollama": {
        "display_name": "This machine",
        "description": "Models that run on this machine. Nothing is sent outside.",
    },
}


class ProviderConnectionResponse(BaseModel):
    id: str
    display_name: str
    description: str
    configured: bool
    status: str
    source: str | None = None
    key_last_four: str | None = None
    revision: int
    validated_at: datetime | None = None
    validation_error_code: str | None = None
    in_use_by: list[str] = Field(default_factory=list)


class AISettingsResponse(BaseModel):
    policy_revision: int
    default_provider: str
    providers: list[ProviderConnectionResponse]
    models: list[dict[str, Any]]
    workloads: dict[str, dict[str, str]]
    routing: dict[str, dict[str, Any]]
    recommended_profiles: dict[str, dict[str, dict[str, Any]]]
    supporting_services: list[dict[str, Any]]
    permissions: dict[str, bool]


class CredentialUpdateRequest(BaseModel):
    api_key: SecretStr
    expected_revision: int | None = None


class CredentialTestResponse(BaseModel):
    provider: str
    status: str
    available_models: list[str]
    tested_at: datetime


class PolicyChainEntry(BaseModel):
    provider: str
    model_id: str


class PolicyModelConfig(BaseModel):
    provider: str
    model_id: str
    # Statement page images: the models tried in order (ai_model_policy.CHAIN_WORKLOADS).
    chain: list[PolicyChainEntry] | None = None
    # Statement page images: ON, only DeepSeek reads (OpenAI failover switched off, nothing sent to OpenAI).
    deepseek_only: bool | None = None


class PolicyUpdateRequest(BaseModel):
    revision: int | None = None
    configuration: dict[str, PolicyModelConfig]


class ProviderCredentialInvalid(ValueError):
    pass


class ProviderUnavailable(RuntimeError):
    pass


def _error(code: str, message: str, **details: Any) -> dict[str, Any]:
    return {"code": code, "message": message, "details": details}


def _connection_response(
    connection: ProviderConnection,
    *,
    in_use_by: list[str] | None = None,
) -> ProviderConnectionResponse:
    metadata = PROVIDER_METADATA[connection.provider]
    return ProviderConnectionResponse(
        id=connection.provider,
        display_name=metadata["display_name"],
        description=metadata["description"],
        configured=connection.configured,
        status=connection.status,
        source=connection.source,
        key_last_four=connection.key_last_four,
        revision=connection.revision,
        validated_at=connection.validated_at,
        validation_error_code=connection.validation_error_code,
        in_use_by=in_use_by or [],
    )


def _provider_for_policy(configuration: dict[str, dict[str, Any]]) -> str:
    # A chain workload (page images) runs on several providers in order and does not make the profile a mix.
    providers = {entry["provider"] for entry in configuration.values() if not entry.get("chain")}
    return next(iter(providers)) if len(providers) == 1 else "mixed"


def _provider_usage(configuration: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    usage = {provider: [] for provider in SUPPORTED_PROVIDERS}
    for workload, entry in configuration.items():
        # A chain's every provider is in use (its first is the one the chain starts at).
        providers = [e.get("provider") for e in entry.get("chain") or []] or [entry.get("provider")]
        for provider in dict.fromkeys(providers):
            if provider in usage:
                usage[provider].append(workload)
    return usage


# Refusals that hold for every call on the OpenAI account, not only the call that met them (followups
# m11040644368621): transcription uses the same account as the search embeddings, so it is refused the same way.
OPENAI_ACCOUNT_CODES = {
    "quota": "the OpenAI account has no credits left (429 insufficient quota)",
    "key_rejected": "OpenAI rejected the saved API key",
    "not_configured": "OpenAI is not connected",
}


def _last_transcription(db: Session | None):
    from sqlalchemy import text
    try:
        if db is None:
            from postgres.session import get_background_session
            with get_background_session() as session:
                return session.execute(text(
                    "SELECT max(created_at) FROM cost_records WHERE operation_kind = 'transcription'")).scalar()
        return db.execute(text(
            "SELECT max(created_at) FROM cost_records WHERE operation_kind = 'transcription'")).scalar()
    except Exception:  # noqa: BLE001 - a report; the page still answers
        return None


def _openai_account_down(db: Session | None, meaning: dict[str, Any]) -> dict[str, Any] | None:
    """The transcription row's health when the search embeddings found the OpenAI account refusing every call."""
    reason = OPENAI_ACCOUNT_CODES.get(meaning.get("reason_code") or "")
    if meaning.get("status") != "down" or not reason:
        return None
    last = _last_transcription(db)
    return {
        "status": "down",
        "reason_code": meaning.get("reason_code"),
        "reason": reason + "; found by the search embedding calls, which use the same account",
        "down_since": meaning.get("down_since"),
        "down_since_known": bool(meaning.get("down_since_known")),
        "first_recorded_failure_at": meaning.get("first_recorded_failure_at"),
        # The account's last call that worked (any OpenAI call) bounds when the refusals began.
        "failing_after": meaning.get("last_success_at"),
        "last_failure_at": meaning.get("last_failure_at"),
        "last_success_at": last.isoformat() if hasattr(last, "isoformat") else last,
        "consequence": "Audio uploaded now cannot be transcribed until the account works again.",
    }


def _local_services(db: Session) -> list[dict[str, Any]]:
    """The same three rows where the models run on this machine."""
    from services import meaning_search
    meaning = meaning_search.health(db=db)
    found = local_models.config()
    return [
        {
            "id": "embeddings", "label": "Search embeddings", "provider": "local",
            "status": "down" if meaning.get("status") == "down" else "ready",
            "description": f"Searches evidence by meaning with {found['embedding']['model']} on this machine. When it "
                           "is down, searches use the words instead and say so.",
            "health": meaning,
        },
        {
            "id": "transcription", "label": "Audio transcription", "provider": "local", "status": "ready",
            "description": f"Transcribes audio with {local_models.speech_label()} on this machine. It gives the words "
                           "and their times, and does not tell speakers apart.",
        },
        {
            "id": "pdf_ocr", "label": "PDF OCR", "provider": "tesseract", "status": "ready",
            "description": "Runs locally for scanned PDF pages.",
        },
    ]


def _supporting_services(db: Session) -> list[dict[str, Any]]:
    if local_models.enabled():
        return _local_services(db)
    openai_ready = credential_store.get_connection(db, "openai").configured
    embedding_provider = "openai" if EMBEDDING_PROVIDER == "openai" else "local"
    from services import meaning_search

    # The last calls decide, not only whether a key is saved: on live the key was saved while every call failed
    # with 429 insufficient quota (lx-docsearch E).
    meaning = meaning_search.health(db=db)
    embeddings_status = "ready" if embedding_provider != "openai" or openai_ready else "needs_key"
    if embeddings_status == "ready" and meaning.get("status") == "down":
        embeddings_status = "down"
    transcription_status = "ready" if openai_ready else "needs_key"
    transcription_health = None
    if transcription_status == "ready" and embedding_provider == "openai":
        transcription_health = _openai_account_down(db, meaning)
        if transcription_health:
            transcription_status = "down"
    return [
        {
            "id": "embeddings",
            "label": "Search embeddings",
            "provider": embedding_provider,
            "status": embeddings_status,
            "description": "Powers semantic evidence and entity search. When it is down, searches use the "
                           "words instead and say so.",
            "health": meaning,
        },
        {
            "id": "transcription",
            "label": "Audio transcription",
            "provider": "openai",
            "status": transcription_status,
            "description": "Transcribes uploaded audio before ingestion.",
            **({"health": transcription_health} if transcription_health else {}),
        },
        {
            "id": "pdf_ocr",
            "label": "PDF OCR",
            "provider": "tesseract",
            "status": "ready",
            "description": "Runs locally for scanned PDF pages.",
        },
    ]


def _reads_images(db: Session, model: Any, connections: list[Any]) -> bool:
    """Whether page images may be sent to this model (ai_model_capabilities): the settings page offers only these for
    Statement page images. Unknown, unconnected or text-only: False (the save refuses them too)."""
    from services.ai_model_capabilities import accepts_images
    from services.ai_model_policy import _provider_key
    provider = model.provider.value
    if provider not in ("openai", "deepseek", local_models.PROVIDER):
        return False
    if not any(c.provider == provider and c.configured for c in connections):
        return False
    try:
        api_key = _provider_key(provider, db) if provider == "deepseek" else None
        return accepts_images(provider, model.id, api_key=api_key)[0]
    except Exception:  # noqa: BLE001 - not confirmed: not offered
        return False


def _settings_response(db: Session, user: User) -> AISettingsResponse:
    configuration, revision = get_policy(db)
    usage = _provider_usage(configuration)
    connections = credential_store.list_connections(db)
    return AISettingsResponse(
        policy_revision=revision,
        default_provider=_provider_for_policy(configuration),
        providers=[
            _connection_response(connection, in_use_by=usage[connection.provider])
            for connection in connections
        ],
        models=[
            {
                **model.to_dict(),
                "provider_configured": next(
                    connection.configured
                    for connection in connections
                    if connection.provider == model.provider.value
                ),
                "reads_images": _reads_images(db, model, connections),
            }
            for model in AVAILABLE_MODELS
        ],
        workloads=WORKLOADS,
        routing=configuration,
        recommended_profiles=PROVIDER_DEFAULTS,
        supporting_services=_supporting_services(db),
        permissions={
            "can_edit_routing": user.global_role in (GlobalRole.admin, GlobalRole.super_admin),
            "can_manage_credentials": user.global_role == GlobalRole.super_admin,
        },
    )


def _local_catalog() -> dict[str, Any]:
    """The models this machine's servers hold; an error names every model of the settings that is missing."""
    found = local_models.config()
    wanted = [(m["id"], m["url"]) for m in found["models"]]
    wanted.append((found["embedding"]["model"], found["embedding"]["url"]))
    held = {url: local_models.installed(url) for _, url in wanted}
    if not any(held.values()):
        raise ProviderUnavailable("The model server on this machine could not be reached.")
    missing = [model for model, url in wanted if model not in held[url]]
    if missing:
        raise ProviderUnavailable(f"Not installed on this machine: {', '.join(missing)}.")
    return {"models": [model for model, _ in wanted]}


def validate_provider_credential(provider: str, api_key: str) -> dict[str, Any]:
    """Validate authentication through each provider's non-generating model catalog."""
    if provider == local_models.PROVIDER:
        return _local_catalog()
    try:
        if provider == "openai":
            response = requests.get(
                "https://api.openai.com/v1/models",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=(10, 30),
            )
        elif provider == "anthropic":
            response = requests.get(
                "https://api.anthropic.com/v1/models",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                },
                timeout=(10, 30),
            )
        elif provider == "gemini":
            response = requests.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                headers={"x-goog-api-key": api_key},
                timeout=(10, 30),
            )
        elif provider == "deepseek":
            response = requests.get(
                "https://api.deepseek.com/models",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=(10, 30),
            )
        else:
            raise ProviderCredentialInvalid(f"Unsupported AI provider: {provider}")
    except requests.RequestException as exc:
        response = getattr(exc, "response", None)
        if response is not None and response.status_code in (401, 403):
            raise ProviderCredentialInvalid(
                f"{PROVIDER_METADATA[provider]['display_name']} rejected this API key."
            ) from exc
        raise ProviderUnavailable(
            f"{PROVIDER_METADATA[provider]['display_name']} could not be reached."
        ) from exc
    if response.status_code in (401, 403):
        raise ProviderCredentialInvalid(
            f"{PROVIDER_METADATA[provider]['display_name']} rejected this API key."
        )
    try:
        response.raise_for_status()
    except requests.RequestException as exc:
        raise ProviderUnavailable(
            f"{PROVIDER_METADATA[provider]['display_name']} could not validate this key."
        ) from exc
    payload = response.json()
    raw_models = payload.get("data") or payload.get("models") or []
    models = [str(item.get("id") or item.get("name") or "") for item in raw_models if isinstance(item, dict)]
    return {"models": [model for model in models if model]}


@router.get("", response_model=AISettingsResponse)
def get_ai_settings(
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_db_user),
):
    response.headers["Cache-Control"] = "no-store"
    return _settings_response(db, current_user)


@router.put(
    "/providers/{provider}/credential",
    response_model=ProviderConnectionResponse,
)
def save_provider_credential(
    provider: str,
    request: CredentialUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_super_admin),
):
    normalized = provider.strip().lower()
    if normalized not in SUPPORTED_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=_error("provider_not_found", "Unknown AI provider.", provider=provider),
        )
    api_key = request.api_key.get_secret_value().strip()
    try:
        validate_provider_credential(normalized, api_key)
        connection = credential_store.save(
            db,
            provider=normalized,
            api_key=api_key,
            expected_revision=request.expected_revision,
            updated_by=current_user.email,
        )
    except CredentialRevisionConflict as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=_error("credential_revision_conflict", str(exc), provider=normalized),
        ) from exc
    except (ProviderCredentialInvalid, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=_error("provider_credential_invalid", str(exc), provider=normalized),
        ) from exc
    except ProviderUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_error("provider_unavailable", str(exc), provider=normalized),
            headers={"Retry-After": "30"},
        ) from exc
    system_log_service.log(
        log_type=LogType.SYSTEM,
        origin=LogOrigin.BACKEND,
        action="AI provider credential saved",
        details={"provider": normalized, "revision": connection.revision},
        user=current_user.email,
        db=db,
    )
    db.commit()
    return _connection_response(connection)


@router.post(
    "/providers/{provider}:test",
    response_model=CredentialTestResponse,
)
def test_provider_credential(
    provider: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_super_admin),
):
    normalized = provider.strip().lower()
    if normalized not in SUPPORTED_PROVIDERS:
        raise HTTPException(status_code=404, detail=_error("provider_not_found", "Unknown AI provider."))
    api_key = credential_store.get_api_key(db, normalized)
    if not api_key:
        raise HTTPException(
            status_code=409,
            detail=_error("provider_not_configured", "Add an API key before testing this provider."),
        )
    try:
        result = validate_provider_credential(normalized, api_key)
    except ProviderCredentialInvalid as exc:
        credential_store.mark_validation(
            db,
            provider=normalized,
            status="invalid",
            error_code="provider_credential_invalid",
        )
        raise HTTPException(status_code=422, detail=_error("provider_credential_invalid", str(exc))) from exc
    except ProviderUnavailable as exc:
        credential_store.mark_validation(
            db,
            provider=normalized,
            status="unavailable",
            error_code="provider_unavailable",
        )
        raise HTTPException(
            status_code=503,
            detail=_error("provider_unavailable", str(exc)),
            headers={"Retry-After": "30"},
        ) from exc
    connection = credential_store.mark_validation(
        db,
        provider=normalized,
        status="connected",
        error_code=None,
    )
    tested_at = datetime.now().astimezone()
    system_log_service.log(
        log_type=LogType.SYSTEM,
        origin=LogOrigin.BACKEND,
        action="AI provider credential tested",
        details={"provider": normalized, "revision": connection.revision},
        user=current_user.email,
        db=db,
    )
    db.commit()
    return CredentialTestResponse(
        provider=normalized,
        status="connected",
        available_models=result.get("models") or [],
        tested_at=tested_at,
    )


@router.delete("/providers/{provider}/credential", status_code=204)
def disconnect_provider_credential(
    provider: str,
    expected_revision: int | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_super_admin),
):
    normalized = provider.strip().lower()
    configuration, _ = get_policy(db)
    in_use_by = _provider_usage(configuration).get(normalized, [])
    if in_use_by:
        raise HTTPException(
            status_code=409,
            detail=_error(
                "provider_in_use",
                "Route these workloads to another connected provider before disconnecting.",
                provider=normalized,
                workloads=in_use_by,
            ),
        )
    try:
        connection = credential_store.disconnect(
            db,
            provider=normalized,
            expected_revision=expected_revision,
            updated_by=current_user.email,
        )
    except CredentialRevisionConflict as exc:
        raise HTTPException(status_code=409, detail=_error("credential_revision_conflict", str(exc))) from exc
    system_log_service.log(
        log_type=LogType.SYSTEM,
        origin=LogOrigin.BACKEND,
        action="AI provider credential disconnected",
        details={"provider": normalized, "revision": connection.revision},
        user=current_user.email,
        db=db,
    )
    db.commit()
    return Response(status_code=204)


@router.put("/policy", response_model=AISettingsResponse)
def update_ai_policy(
    request: PolicyUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    from services.ai_model_policy import CHAIN_WORKLOADS
    before, _ = get_policy(db)
    try:
        record = save_policy(
            db,
            configuration={key: value.model_dump(exclude_none=True) for key, value in request.configuration.items()},
            expected_revision=request.revision,
            updated_by=current_user.email,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=_error("policy_revision_conflict", str(exc))) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=_error("policy_invalid", str(exc))) from exc
    system_log_service.log(
        log_type=LogType.SYSTEM,
        origin=LogOrigin.BACKEND,
        action="AI model routing saved",
        details={"revision": record.revision},
        user=current_user.email,
        db=db,
    )
    for workload in sorted(CHAIN_WORKLOADS):
        switched = record.configuration.get(workload, {}).get("deepseek_only")
        if switched != before[workload].get("deepseek_only"):
            system_log_service.log(
                log_type=LogType.SYSTEM,
                origin=LogOrigin.BACKEND,
                action=f"{WORKLOADS[workload]['label']}: DeepSeek only switched {'ON' if switched else 'OFF'}",
                details={"workload": workload, "deepseek_only": switched, "revision": record.revision},
                user=current_user.email,
                db=db,
            )
    db.commit()
    return _settings_response(db, current_user)
