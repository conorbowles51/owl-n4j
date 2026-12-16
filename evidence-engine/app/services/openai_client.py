from app.services.ingestion_checkpoints import checkpointed
import asyncio
import json
import logging
import subprocess
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import httpx
from openai import APIConnectionError, APITimeoutError, AsyncOpenAI

from app.config import EMBEDDING_MODEL, local_models, settings
from app.services.ai_model_policy import resolve_ai_model, resolve_provider_api_key
from app.services.cost_tracking import CostOperationKind, record_ai_cost, record_openai_cost
from loupe_licence.points import worker as licence_worker

_client: AsyncOpenAI | None = None
_client_key: str | None = None
# A model on this machine answers one request at a time per copy loaded; more only wait in its queue.
_semaphore = asyncio.Semaphore(int(local_models.config().get("parallel") or 1) if local_models.enabled() else 10)
logger = logging.getLogger(__name__)

# Explicit per-request timeouts so a half-open TCP connection can't wedge a call
# indefinitely. Without this, a dropped response read sits forever, only reaped
# by arq's job_timeout (4h) and leaving DB rows in a stuck non-terminal state.
_OPENAI_TIMEOUT = httpx.Timeout(connect=30.0, read=300.0, write=60.0, pool=60.0)
_OVERSIZED_REQUEST_MARKERS = (
    "request_headers_too_large",
    "input_too_large",
    "context_length_exceeded",
    "maximum context length",
    "request too large",
    "too large",
)
_DEEPSEEK_STRUCTURED_MAX_ATTEMPTS = 3
_DEEPSEEK_MAX_OUTPUT_TOKENS = 384_000


@dataclass(frozen=True)
class AudioTranscriptionResult:
    """Normalized transcription output used by the ingestion pipeline."""

    text: str
    segments: list[dict[str, Any]]
    duration_seconds: float | None
    model: str


@dataclass(frozen=True)
class AudioTranscriptionProgress:
    """A durable progress/heartbeat update for an audio transcription."""

    message: str
    completed: float
    total: float


AudioProgressCallback = Callable[[AudioTranscriptionProgress], Awaitable[None]]


class AudioTranscriptionRequestError(RuntimeError):
    """A transport failure annotated with whether streaming had begun."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool,
        stream_started: bool,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.stream_started = stream_started


def get_openai_client() -> AsyncOpenAI:
    global _client, _client_key
    api_key = resolve_provider_api_key("openai")
    if not api_key:
        raise ValueError("OpenAI is not connected. Add its API key in Settings → AI settings.")
    if _client is None or _client_key != api_key:
        _client = AsyncOpenAI(
            api_key=api_key,
            timeout=_OPENAI_TIMEOUT,
            max_retries=3,
        )
        _client_key = api_key
    return _client


def _writing_standard():
    """Loupe's writing standard (docs/writing-standard.md), shared with the backend: /backend is on the image's
    path and the standard's JSON is copied to /shared beside it."""
    try:
        from services import writing_standard  # the backend module (PYTHONPATH=/app:/backend)
    except ImportError:  # a checkout outside the image: the repo's backend folder
        import sys
        from pathlib import Path

        backend = Path(__file__).resolve().parents[3] / "backend"
        if str(backend) not in sys.path:
            sys.path.insert(0, str(backend))
        from services import writing_standard
    return writing_standard


def with_writing_standard(messages: list[dict[str, Any]], response_format: Any = None) -> list[dict[str, Any]]:
    """Every request's system message carries the writing standard: the full block for prose (summaries), the short
    block for JSON answers (their free-text fields). A request with page images is a reading and is left unchanged."""
    if any(isinstance(m.get("content"), list) and any(isinstance(i, dict) and i.get("type") == "image_url"
                                                         for i in m["content"]) for m in messages):
        return messages
    kind = "data" if response_format else "prose"
    standard = _writing_standard()
    out = [dict(m) for m in messages]
    for message in out:
        if message.get("role") == "system" and isinstance(message.get("content"), str):
            message["content"] = standard.system_prompt(message["content"], kind)
            return out
    return [{"role": "system", "content": standard.system_prompt("", kind)}, *out]


@checkpointed("services/openai_client.py:chat_completion:v1")
async def chat_completion(
    messages: list[dict[str, Any]],
    model: str | None = None,
    response_format: Any = None,
    temperature: float | None = None,
    *,
    provider: str | None = None,
    workload: str | None = None,
    max_output_tokens: int | None = None,
) -> str:
    licence_worker.require()
    resolved_provider, resolved_model = resolve_ai_model(
        workload,
        model=model,
        provider=provider,
    )
    messages = with_writing_standard(messages, response_format)
    async with _semaphore:
        try:
            content, usage = await _provider_completion(
                resolved_provider, resolved_model, messages, response_format, temperature, max_output_tokens)
        except Exception as exc:
            billed = getattr(exc, "billed_usage", None)
            if billed:
                try:
                    await record_ai_cost(provider=resolved_provider, model_id=resolved_model,
                                         operation_kind=CostOperationKind.CHAT_COMPLETION, usage=billed,
                                         extra_metadata={"workload": workload, "failed_call": True} if workload
                                         else {"failed_call": True})
                except Exception as cost_exc:
                    logger.warning("Failed to record failed call cost: %s", cost_exc)
            raise
    operation_kind = CostOperationKind.CHAT_COMPLETION
    if any(
        isinstance(message.get("content"), list)
        and any(isinstance(item, dict) and item.get("type") == "image_url" for item in message.get("content", []))
        for message in messages
    ):
        operation_kind = CostOperationKind.VISION
    try:
        await record_ai_cost(
            provider=resolved_provider,
            model_id=resolved_model,
            operation_kind=operation_kind,
            usage=usage,
            # The workload names the step (e.g. ingestion_document_summary), so a step's cost per document can be
            # measured from the cost ledger instead of being lost inside the whole ingestion's total.
            extra_metadata={"workload": workload} if workload else None,
        )
    except Exception as exc:
        logger.warning("Failed to record %s cost: %s", operation_kind, exc)
    return content


async def _provider_completion(resolved_provider, resolved_model, messages, response_format, temperature,
                               max_output_tokens):
    if resolved_provider == "openai":
        content, usage = await _openai_chat_completion(
            messages,
            model=resolved_model,
            response_format=response_format,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )
    elif resolved_provider == "anthropic":
        content, usage = await _anthropic_chat_completion(
            messages,
            model=resolved_model,
            response_format=response_format,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )
    elif resolved_provider == "gemini":
        content, usage = await _gemini_chat_completion(
            messages,
            model=resolved_model,
            response_format=response_format,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )
    elif resolved_provider == "deepseek":
        content, usage = await _deepseek_chat_completion(
            messages,
            model=resolved_model,
            response_format=response_format,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )
    elif resolved_provider == local_models.PROVIDER:
        content, usage = await _local_chat_completion(
            messages,
            model=resolved_model,
            response_format=response_format,
            max_output_tokens=max_output_tokens,
        )
    else:
        raise ValueError(f"Unsupported ingestion AI provider: {resolved_provider}")
    return content, usage


def _json_schema_from_response_format(response_format: Any) -> dict[str, Any] | None:
    if not isinstance(response_format, dict):
        return None
    if response_format.get("type") == "json_schema":
        schema = (response_format.get("json_schema") or {}).get("schema")
        return schema if isinstance(schema, dict) else None
    if response_format.get("type") == "json_object":
        return {"type": "object", "additionalProperties": True}
    return None


def _plain_text_content(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(item.get("text") or "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        )
    return str(content or "")


def _json_shape_example(schema: dict[str, Any]) -> Any:
    """Build a minimal example that communicates shape, not response content."""
    if "anyOf" in schema:
        options = schema.get("anyOf") or []
        preferred = next(
            (option for option in options if option.get("type") != "null"),
            options[0] if options else {},
        )
        return _json_shape_example(preferred)

    schema_type = schema.get("type")
    if schema_type == "object":
        properties = schema.get("properties") or {}
        return {
            key: _json_shape_example(properties.get(key) or {})
            for key in schema.get("required") or properties.keys()
        }
    if schema_type == "array":
        return []
    if schema_type == "string":
        values = schema.get("enum") or []
        return values[0] if values else ""
    if schema_type in {"integer", "number"}:
        return 0
    if schema_type == "boolean":
        return False
    return None


def _json_schema_error(value: Any, schema: dict[str, Any], path: str = "$") -> str | None:
    """Validate the JSON-schema features used by ingestion without a new dependency."""
    any_of = schema.get("anyOf")
    if isinstance(any_of, list):
        if any(_json_schema_error(value, option, path) is None for option in any_of):
            return None
        return f"{path} does not match any allowed schema"

    schema_type = schema.get("type")
    if schema_type == "null":
        return None if value is None else f"{path} must be null"
    if schema_type == "object":
        if not isinstance(value, dict):
            return f"{path} must be an object"
        for key in schema.get("required") or []:
            if key not in value:
                return f"{path} is missing required property {key!r}"
        properties = schema.get("properties") or {}
        for key, item in value.items():
            item_schema = properties.get(key)
            if item_schema is not None:
                error = _json_schema_error(item, item_schema, f"{path}.{key}")
                if error:
                    return error
            elif schema.get("additionalProperties") is False:
                return f"{path} contains unexpected property {key!r}"
    elif schema_type == "array":
        if not isinstance(value, list):
            return f"{path} must be an array"
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                error = _json_schema_error(item, item_schema, f"{path}[{index}]")
                if error:
                    return error
        max_items = schema.get("maxItems")
        if isinstance(max_items, int) and len(value) > max_items:
            return f"{path} must contain at most {max_items} items"
    elif schema_type == "string" and not isinstance(value, str):
        return f"{path} must be a string"
    elif schema_type == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
        return f"{path} must be an integer"
    elif schema_type == "number" and (
        not isinstance(value, (int, float)) or isinstance(value, bool)
    ):
        return f"{path} must be a number"
    elif schema_type == "boolean" and not isinstance(value, bool):
        return f"{path} must be a boolean"

    allowed = schema.get("enum")
    if isinstance(allowed, list) and value not in allowed:
        return f"{path} must be one of {allowed!r}"
    return None


def _normalize_deepseek_structured_content(
    content: str,
    schema: dict[str, Any],
) -> str:
    parsed = json.loads(content)

    # DeepSeek sometimes follows the visible array task instead of the required
    # single-property object wrapper. This transformation is unambiguous for
    # schemas such as {"entities": [...]} and {"decisions": [...]}.
    properties = schema.get("properties") or {}
    if isinstance(parsed, list) and schema.get("type") == "object" and len(properties) == 1:
        key, property_schema = next(iter(properties.items()))
        if property_schema.get("type") == "array":
            parsed = {key: parsed}

    error = _json_schema_error(parsed, schema)
    if error:
        # An answer whose only fault is a property the schema does not allow loses that property, not the answer
        # (11 Nov, CHAT JARZ EMPRESA.pdf chunk 0: 'location_raw' on a Person rejected 9 entities, and the retry
        # answered none).
        dropped: list[str] = []
        pruned = _without_unexpected_properties(parsed, schema, "$", dropped)
        if not dropped or _json_schema_error(pruned, schema) is not None:
            raise ValueError(error)
        logger.warning("DeepSeek structured response: properties the schema does not allow, moved or dropped: %s",
                       ", ".join(dropped))
        parsed = pruned
    return json.dumps(parsed, ensure_ascii=False, separators=(",", ":"))


def _without_unexpected_properties(value: Any, schema: dict[str, Any], path: str, dropped: list[str]) -> Any:
    """A copy of value without the object properties the schema forbids (additionalProperties false).

    The paths dropped are appended to dropped. Items are never removed; an anyOf takes the first option the value
    matches as it is, else the first that it matches once its forbidden properties are dropped.
    """
    any_of = schema.get("anyOf")
    if isinstance(any_of, list):
        if any(_json_schema_error(value, option, path) is None for option in any_of):
            return value
        for option in any_of:
            trial: list[str] = []
            candidate = _without_unexpected_properties(value, option, path, trial)
            if trial and _json_schema_error(candidate, option, path) is None:
                dropped.extend(trial)
                return candidate
        return value
    schema_type = schema.get("type")
    if schema_type == "object" and isinstance(value, dict):
        properties = schema.get("properties") or {}
        # An entity's attribute written beside its fields instead of inside its open "properties" object moves there.
        bag_schema = properties.get("properties")
        bag = value.get("properties") if isinstance(value.get("properties"), dict) else None
        open_bag = (isinstance(bag_schema, dict) and bag_schema.get("type") == "object"
                    and bag_schema.get("additionalProperties") is not False
                    and not bag_schema.get("properties") and (bag is not None or "properties" not in value))
        out: dict[str, Any] = {}
        moved: dict[str, Any] = {}
        for key, item in value.items():
            if key in properties:
                out[key] = _without_unexpected_properties(item, properties[key], f"{path}.{key}", dropped)
            elif schema.get("additionalProperties") is not False:
                out[key] = item
            elif open_bag and key not in (bag or {}):
                moved[key] = item
                dropped.append(f"{path}.{key} -> {path}.properties.{key}")
            else:
                dropped.append(f"{path}.{key}")
        if moved:
            out["properties"] = {**(out.get("properties") or {}), **moved}
        return out
    if schema_type == "array" and isinstance(value, list) and isinstance(schema.get("items"), dict):
        return [_without_unexpected_properties(item, schema["items"], f"{path}[{index}]", dropped)
                for index, item in enumerate(value)]
    return value


def _top_level_item_count(content: str, schema: dict[str, Any]) -> int:
    """Items in the answer's one top-level array ({"entities": [...]} or a bare array); 0 when there is none."""
    try:
        parsed = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        return 0
    if isinstance(parsed, list):
        return len(parsed)
    properties = schema.get("properties") or {}
    if isinstance(parsed, dict) and len(properties) == 1:
        key = next(iter(properties))
        if isinstance(parsed.get(key), list):
            return len(parsed[key])
    return 0


# A request that never reached DeepSeek (no connection) is sent again after these pauses; it was not billed. The
# OpenAI client retries these itself. 11 Nov 22:34: one ConnectTimeout failed a whole batch after 302 s of work.
_DEEPSEEK_CONNECT_RETRY_DELAYS_S = (2.0, 6.0)
# A connection dropped after the request was sent (ReadError, WriteError, the server closing without an answer) is
# sent again once. DeepSeek may have billed the lost answer; one repeated call costs far less than the batch it
# would fail. 12 Nov 05:19: one ReadError in entity summaries failed 6 PDFs after 25 minutes of work.
_DEEPSEEK_DROPPED_RETRY_DELAYS_S = (6.0,)
_DROPPED = (httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError)


async def _deepseek_post(client: httpx.AsyncClient, **kwargs: Any) -> httpx.Response:
    connect_delays = list(_DEEPSEEK_CONNECT_RETRY_DELAYS_S)
    dropped_delays = list(_DEEPSEEK_DROPPED_RETRY_DELAYS_S)
    while True:
        try:
            return await client.post("https://api.deepseek.com/chat/completions", **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            if not connect_delays:
                raise
            delay = connect_delays.pop(0)
            logger.warning("DeepSeek could not be reached (%s); sending again in %.0f s",
                           type(exc).__name__, delay)
        except _DROPPED as exc:
            if not dropped_delays:
                raise
            delay = dropped_delays.pop(0)
            logger.warning("DeepSeek connection dropped before the answer (%s); sending again in %.0f s",
                           type(exc).__name__, delay)
        await asyncio.sleep(delay)


def _add_token_usage(total: dict[str, Any], usage: Any) -> None:
    if not isinstance(usage, dict):
        return
    # DeepSeek reports how much of the prompt it read from its cache; those tokens are priced apart.
    for key in ("prompt_tokens", "completion_tokens", "total_tokens", "prompt_cache_hit_tokens",
                "prompt_cache_miss_tokens"):
        value = usage.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total[key] = total.get(key, 0) + value


async def _openai_chat_completion(
    messages: list[dict[str, Any]],
    *,
    model: str,
    response_format: Any,
    temperature: float | None,
    max_output_tokens: int | None = None,
) -> tuple[str, Any]:
    client = get_openai_client()
    kwargs: dict[str, Any] = {"model": model, "messages": messages}
    if temperature is not None and not model.startswith(("o1", "o3", "gpt-5")):
        kwargs["temperature"] = temperature
    if response_format is not None:
        kwargs["response_format"] = response_format
    if max_output_tokens is not None:
        kwargs["max_completion_tokens"] = max_output_tokens
    resp = await client.chat.completions.create(**kwargs)
    return resp.choices[0].message.content or "", getattr(resp, "usage", None)


async def _anthropic_chat_completion(
    messages: list[dict[str, Any]],
    *,
    model: str,
    response_format: Any,
    temperature: float | None,
    max_output_tokens: int | None = None,
) -> tuple[str, dict[str, Any]]:
    api_key = resolve_provider_api_key("anthropic")
    if not api_key:
        raise ValueError("Anthropic is not connected. Add its API key in Settings → AI settings.")
    system_parts = [
        _plain_text_content(message.get("content"))
        for message in messages
        if message.get("role") == "system"
    ]
    conversation = [
        {
            "role": "assistant" if message.get("role") == "assistant" else "user",
            "content": _plain_text_content(message.get("content")),
        }
        for message in messages
        if message.get("role") != "system"
    ]
    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": max_output_tokens or 16384,
        "messages": conversation,
    }
    if system_parts:
        payload["system"] = "\n\n".join(system_parts)
    if temperature is not None and not model.startswith(
        ("claude-sonnet-5", "claude-opus-4-8", "claude-fable-5")
    ):
        payload["temperature"] = temperature
    schema = _json_schema_from_response_format(response_format)
    if schema:
        payload["output_config"] = {
            "format": {"type": "json_schema", "schema": schema}
        }
    async with httpx.AsyncClient(timeout=_OPENAI_TIMEOUT) as client:
        response = await client.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
    content = "\n".join(
        str(block.get("text") or "")
        for block in data.get("content", [])
        if block.get("type") == "text"
    ).strip()
    if not content:
        raise ValueError("Anthropic returned an empty response")
    return content, data.get("usage") or {}


async def _gemini_chat_completion(
    messages: list[dict[str, Any]],
    *,
    model: str,
    response_format: Any,
    temperature: float | None,
    max_output_tokens: int | None = None,
) -> tuple[str, dict[str, Any]]:
    api_key = resolve_provider_api_key("gemini")
    if not api_key:
        raise ValueError("Google Gemini is not connected. Add its API key in Settings → AI settings.")
    system_parts = [
        _plain_text_content(message.get("content"))
        for message in messages
        if message.get("role") == "system"
    ]
    contents = [
        {
            "role": "model" if message.get("role") == "assistant" else "user",
            "parts": [{"text": _plain_text_content(message.get("content"))}],
        }
        for message in messages
        if message.get("role") != "system"
    ]
    generation_config: dict[str, Any] = {}
    if max_output_tokens is not None:
        generation_config["maxOutputTokens"] = max_output_tokens
    if temperature is not None and not model.startswith("gemini-3"):
        generation_config["temperature"] = temperature
    schema = _json_schema_from_response_format(response_format)
    if schema:
        generation_config.update(
            {"responseMimeType": "application/json", "responseJsonSchema": schema}
        )
    payload: dict[str, Any] = {"contents": contents}
    if system_parts:
        payload["systemInstruction"] = {
            "parts": [{"text": "\n\n".join(system_parts)}]
        }
    if generation_config:
        payload["generationConfig"] = generation_config
    async with httpx.AsyncClient(timeout=_OPENAI_TIMEOUT) as client:
        response = await client.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={
                "x-goog-api-key": api_key,
                "content-type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
    candidates = data.get("candidates") or []
    parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
    content = "\n".join(str(part.get("text") or "") for part in parts).strip()
    if not content:
        raise ValueError("Gemini returned an empty response")
    usage = data.get("usageMetadata") or {}
    return content, {
        "input_tokens": usage.get("promptTokenCount"),
        "output_tokens": usage.get("candidatesTokenCount"),
        "total_tokens": usage.get("totalTokenCount"),
    }


async def _deepseek_chat_completion(
    messages: list[dict[str, Any]],
    *,
    model: str,
    response_format: Any,
    temperature: float | None,
    max_output_tokens: int | None = None,
) -> tuple[str, dict[str, Any]]:
    api_key = resolve_provider_api_key("deepseek")
    if not api_key:
        raise ValueError("DeepSeek is not connected. Add its API key in Settings → AI settings.")
    normalized_messages = [dict(message) for message in messages]
    schema = _json_schema_from_response_format(response_format)
    attempts = _DEEPSEEK_STRUCTURED_MAX_ATTEMPTS if schema else 1
    total_usage: dict[str, Any] = {}
    last_error = "DeepSeek returned an invalid response"
    retry_max_output_tokens: int | None = None
    invalid_items = 0

    async with httpx.AsyncClient(timeout=_OPENAI_TIMEOUT) as client:
        for attempt in range(attempts):
            payload: dict[str, Any] = {
                "model": model,
                "messages": normalized_messages,
                "thinking": {"type": "disabled"},
            }
            if temperature is not None:
                payload["temperature"] = temperature
            # Match the OpenAI path: only impose an output limit when the caller
            # explicitly requested one. If DeepSeek later reports truncation,
            # retry at the model's full supported output capacity.
            if max_output_tokens is not None:
                payload["max_tokens"] = max_output_tokens
            elif retry_max_output_tokens is not None:
                payload["max_tokens"] = retry_max_output_tokens
            if schema:
                retry_note = (
                    f"\nThe previous attempt was invalid: {last_error}. Correct it on this attempt."
                    if attempt
                    else ""
                )
                payload["response_format"] = {"type": "json_object"}
                payload["messages"] = [
                    {
                        "role": "system",
                        "content": (
                            "Return only compact, valid JSON. The JSON must match the schema below exactly; "
                            "do not use a bare top-level array, markdown, commentary, or extra properties. "
                            "The example communicates shape only; populate it from the user's source data.\n"
                            f"JSON SCHEMA:\n{json.dumps(schema, ensure_ascii=False, separators=(',', ':'))}\n"
                            "JSON SHAPE EXAMPLE:\n"
                            f"{json.dumps(_json_shape_example(schema), ensure_ascii=False, separators=(',', ':'))}"
                            f"{retry_note}"
                        ),
                    },
                    *normalized_messages,
                ]

            response = await _deepseek_post(
                client,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "content-type": "application/json",
                },
                json=payload,
            )
            response.raise_for_status()
            data = response.json()
            _add_token_usage(total_usage, data.get("usage"))
            choices = data.get("choices") or []
            choice = choices[0] if choices else {}
            finish_reason = choice.get("finish_reason")
            content = str(((choice.get("message") or {}).get("content") or "")).strip()

            if finish_reason == "length":
                last_error = "output was truncated (finish_reason=length)"
                if max_output_tokens is None:
                    retry_max_output_tokens = _DEEPSEEK_MAX_OUTPUT_TOKENS
            elif finish_reason in {"content_filter", "insufficient_system_resource"}:
                last_error = f"generation stopped with finish_reason={finish_reason}"
            elif not content:
                last_error = "response content was empty"
            elif schema:
                try:
                    normalized = _normalize_deepseek_structured_content(content, schema)
                except (json.JSONDecodeError, ValueError) as exc:
                    last_error = str(exc)
                    invalid_items = max(invalid_items, _top_level_item_count(content, schema))
                else:
                    # A retry told to correct an answer that held items must not hand back none: that empty answer
                    # passes the schema and the items are lost without a trace (11 Nov, CHAT JARZ EMPRESA.pdf).
                    if invalid_items and not _top_level_item_count(normalized, schema):
                        last_error = (f"the previous answer held {invalid_items} items and this one holds none; "
                                      "return the items the source supports, corrected")
                    else:
                        return normalized, total_usage
            else:
                return content, total_usage

            if attempt + 1 < attempts:
                logger.warning(
                    "DeepSeek structured response invalid; retrying (%d/%d): %s",
                    attempt + 1,
                    attempts,
                    last_error,
                )

    failure = ValueError(
        f"DeepSeek failed to return valid structured JSON after {attempts} attempts: {last_error}"
    )
    failure.billed_usage = total_usage  # every attempt was billed: chat_completion records it
    failure.structured_output_invalid = True  # callers may keep their other work and name what was not answered
    raise failure


async def _local_post(url: str, model: str, **kwargs: Any) -> dict[str, Any]:
    """One request to this machine's model server. ``trust_env=False``: never through a proxy of the environment."""
    pauses, faults = local_models.waits_for_server(), 0
    while True:
        try:
            return await _local_post_once(url, model, **kwargs)
        except local_models.LocalModelUnavailable as exc:
            faults += exc.answered
            if not pauses or faults > 2:
                raise
            logger.warning("%s; trying again in %.0f s", exc, pauses[0])
            await asyncio.sleep(pauses.pop(0))


async def _local_post_once(url: str, model: str, **kwargs: Any) -> dict[str, Any]:
    timeout = httpx.Timeout(connect=10.0, read=local_models.timeout_seconds(), write=300.0, pool=60.0)
    for _name, handle, *_ in (kwargs.get("files") or {}).values():
        handle.seek(0)
    try:
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            response = await client.post(url, **kwargs)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError, httpx.ReadError) as exc:
        raise local_models.LocalModelUnavailable("The model server on this machine could not be reached") from exc
    local_models.refuse_status(response.status_code, response.text, model)
    return response.json()


async def _local_chat_completion(
    messages: list[dict[str, Any]],
    *,
    model: str,
    response_format: Any,
    max_output_tokens: int | None = None,
) -> tuple[str, dict[str, Any]]:
    """A model on this machine (services.local_models). Ollama holds the answer to the schema; it is checked here all
    the same, and an answer that fails is asked for again with the reason."""
    schema = _json_schema_from_response_format(response_format)
    wanted: Any = schema
    if isinstance(response_format, dict) and response_format.get("type") == "json_object":
        wanted = "json"
    attempts = _DEEPSEEK_STRUCTURED_MAX_ATTEMPTS if schema else 1
    total_usage: dict[str, Any] = {}
    last_error = ""
    for attempt in range(attempts):
        sent = list(messages)
        if attempt:
            sent.append({"role": "user", "content": f"The previous answer was not valid: {last_error}. "
                                                    "Answer again with one JSON object that follows the schema."})
        url, payload = local_models.chat_request(model, sent, schema=wanted, max_output_tokens=max_output_tokens)
        answer = local_models.chat_result(await _local_post(url, model, json=payload), payload)
        _add_token_usage(total_usage, answer["usage"])
        if answer["finish_reason"] != "stop":
            last_error = f"the answer was cut off at its length limit ({answer['finish_reason']})"
        elif not answer["text"]:
            last_error = "the answer was empty"
        elif schema is None:
            return answer["text"], total_usage
        else:
            try:
                return _normalize_deepseek_structured_content(answer["text"], schema), total_usage
            except (json.JSONDecodeError, ValueError) as exc:
                last_error = str(exc)
    failure = ValueError(f"The model on this machine gave no usable answer after {attempts} "
                         f"{'try' if attempts == 1 else 'tries'}: {last_error}")
    failure.billed_usage = total_usage
    failure.structured_output_invalid = bool(schema)
    raise failure


@checkpointed("services/openai_client.py:_local_embedding_batch:v1")
async def _local_embedding_batch(model: str, batch: list[str]) -> list[list[float]]:
    url, payload = local_models.embed_request(batch)
    async with _semaphore:
        vectors, usage = local_models.embed_result(await _local_post(url, model, json=payload), batch)
    try:
        await record_openai_cost(model_id=model, operation_kind=CostOperationKind.EMBEDDING, usage=usage,
                                 extra_metadata={"batch_size": len(batch)})
    except Exception as exc:
        logger.warning("Failed to record embedding cost: %s", exc)
    return vectors


def _embedding_batch_limits() -> tuple[int, int]:
    max_items = max(1, settings.openai_embedding_batch_size)
    max_chars = max(1, settings.openai_embedding_max_batch_chars)
    return max_items, max_chars


def _embedding_batch_char_count(batch: list[str]) -> int:
    return sum(len(text or "") for text in batch)


def _iter_embedding_batches(
    texts: list[str],
    *,
    max_items: int,
    max_chars: int,
) -> list[list[str]]:
    batches: list[list[str]] = []
    batch: list[str] = []
    batch_chars = 0

    for text in texts:
        text_chars = len(text or "")
        if batch and (
            len(batch) >= max_items or batch_chars + text_chars > max_chars
        ):
            batches.append(batch)
            batch = []
            batch_chars = 0

        batch.append(text)
        batch_chars += text_chars

    if batch:
        batches.append(batch)

    return batches


def _openai_error_text(exc: Exception) -> str:
    parts = [str(exc)]
    for attr in ("code", "type", "param", "message"):
        value = getattr(exc, attr, None)
        if value:
            parts.append(str(value))
    response = getattr(exc, "response", None)
    if response is not None:
        try:
            parts.append(json.dumps(response.json()))
        except Exception:
            parts.append(str(response))
    return " ".join(parts)


def _is_oversized_openai_request(exc: Exception) -> bool:
    error_text = _openai_error_text(exc).lower()
    return any(marker in error_text for marker in _OVERSIZED_REQUEST_MARKERS)


@checkpointed("services/openai_client.py:_request_embedding_batch:v1", ignore=("client",))
async def _request_embedding_batch(
    client: AsyncOpenAI,
    *,
    model: str,
    batch: list[str],
    max_chars: int,
) -> list[list[float]]:
    batch_chars = _embedding_batch_char_count(batch)
    try:
        async with _semaphore:
            resp = await client.embeddings.create(
                model=model,
                input=batch,
            )
    except Exception as exc:
        if _is_oversized_openai_request(exc):
            if len(batch) == 1:
                raise RuntimeError(
                    "OpenAI embedding request is too large for a single text "
                    f"item ({batch_chars} chars) using {model}: {exc}"
                ) from exc

            midpoint = max(1, len(batch) // 2)
            logger.warning(
                "OpenAI embedding batch rejected as oversized; retrying as "
                "%d and %d item batches (%d chars total, limit %d): %s",
                midpoint,
                len(batch) - midpoint,
                batch_chars,
                max_chars,
                exc,
            )
            left = await _request_embedding_batch(
                client,
                model=model,
                batch=batch[:midpoint],
                max_chars=max_chars,
            )
            right = await _request_embedding_batch(
                client,
                model=model,
                batch=batch[midpoint:],
                max_chars=max_chars,
            )
            return left + right
        raise

    try:
        await record_openai_cost(
            model_id=model,
            operation_kind=CostOperationKind.EMBEDDING,
            usage=getattr(resp, "usage", None),
            extra_metadata={
                "batch_size": len(batch),
                "batch_char_count": batch_chars,
                "batch_char_limit": max_chars,
            },
        )
    except Exception as exc:
        logger.warning("Failed to record embedding cost: %s", exc)

    return [item.embedding for item in resp.data]


async def embed_texts(texts: list[str], *, max_retries: int | None = None) -> list[list[float]]:
    """``max_retries=0`` is one request per batch (the pending-chunk sweep's probe); default is the client's."""
    licence_worker.require()
    if local_models.enabled():
        out: list[list[float]] = []
        items, chars = _embedding_batch_limits()
        for batch in _iter_embedding_batches(texts, max_items=items, max_chars=chars):
            out.extend(await _local_embedding_batch(EMBEDDING_MODEL, batch))
        return out
    client = get_openai_client()
    if max_retries is not None:
        client = client.with_options(max_retries=max_retries)
    results: list[list[float]] = []
    max_items, max_chars = _embedding_batch_limits()

    for batch in _iter_embedding_batches(
        texts,
        max_items=max_items,
        max_chars=max_chars,
    ):
        results.extend(
            await _request_embedding_batch(
                client,
                model=EMBEDDING_MODEL,
                batch=batch,
                max_chars=max_chars,
            )
        )

    return results


def _response_payload(response: Any) -> dict[str, Any]:
    if isinstance(response, dict):
        return response
    model_dump = getattr(response, "model_dump", None)
    if callable(model_dump):
        payload = model_dump()
        if isinstance(payload, dict):
            return payload
    return {}


def _normalize_transcript_segments(
    response: Any,
    *,
    time_offset_seconds: float,
    segment_id_prefix: str,
    speaker_id_prefix: str,
) -> list[dict[str, Any]]:
    payload = _response_payload(response)
    raw_segments = payload.get("segments")
    if not isinstance(raw_segments, list):
        return []

    segments: list[dict[str, Any]] = []
    for index, raw_segment in enumerate(raw_segments):
        if not isinstance(raw_segment, dict):
            continue
        text = str(raw_segment.get("text") or "").strip()
        speaker = str(raw_segment.get("speaker") or "").strip()
        try:
            start = max(0.0, float(raw_segment.get("start") or 0.0))
            end = max(start, float(raw_segment.get("end") or start))
        except (TypeError, ValueError):
            continue
        if not text:
            continue
        raw_id = str(raw_segment.get("id") or index)
        segments.append(
            {
                "id": f"{segment_id_prefix}{raw_id}",
                "start": round(start + time_offset_seconds, 3),
                "end": round(end + time_offset_seconds, 3),
                "text": text,
                "speaker": f"{speaker_id_prefix}{speaker or 'unknown'}",
            }
        )
    return segments


def _audio_transcription_timeout() -> httpx.Timeout:
    return httpx.Timeout(
        connect=30.0,
        read=float(getattr(settings, "audio_transcription_read_timeout_seconds", 900)),
        write=120.0,
        pool=60.0,
    )


async def _report_audio_progress(
    callback: AudioProgressCallback | None,
    *,
    message: str,
    completed: float,
    total: float,
) -> None:
    if callback is None:
        return
    await callback(
        AudioTranscriptionProgress(
            message=message,
            completed=max(0.0, min(completed, total)) if total > 0 else max(0.0, completed),
            total=max(0.0, total),
        )
    )


def _speech_wav(file_path: str, out_path: str) -> None:
    """16 kHz mono WAV, the one form whisper.cpp's server always reads (a copy; the evidence file is only read)."""
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", file_path, "-vn", "-acodec", "pcm_s16le",
                    "-ar", "16000", "-ac", "1", out_path], check=True, capture_output=True, timeout=3600)


async def _local_transcription(
    file_path: str,
    *,
    time_offset_seconds: float,
    segment_id_prefix: str,
    duration_seconds: float | None,
    progress_total_seconds: float | None,
    progress_callback: AudioProgressCallback | None,
) -> AudioTranscriptionResult:
    """whisper.cpp on this machine: the words with their times. It does not tell speakers apart, so no segment names
    one and the transcript says "Speaker not identified"."""
    import tempfile

    total = progress_total_seconds or (time_offset_seconds + (duration_seconds or 0.0))
    await _report_audio_progress(progress_callback, message="Transcribing audio on this machine...",
                                 completed=time_offset_seconds, total=total)
    url, fields = local_models.speech_request()
    model = local_models.speech_label()
    with tempfile.TemporaryDirectory() as folder:
        wav = f"{folder}/audio.wav"
        await asyncio.to_thread(_speech_wav, file_path, wav)
        with open(wav, "rb") as handle:
            async with _semaphore:
                data = await _local_post(url, model, data=fields, files={"file": ("audio.wav", handle, "audio/wav")})
    heard = local_models.speech_result(data)
    segments = [{"id": f"{segment_id_prefix}{s['id']}", "start": round(s["start"] + time_offset_seconds, 3),
                 "end": round(s["end"] + time_offset_seconds, 3), "text": s["text"], "speaker": local_models.NO_SPEAKER}
                for s in heard["segments"]]
    await _report_audio_progress(progress_callback, message="Audio transcription complete",
                                 completed=time_offset_seconds + (duration_seconds or 0.0), total=total)
    try:
        await record_openai_cost(model_id=model, operation_kind=CostOperationKind.TRANSCRIPTION, usage=None,
                                 duration_seconds=duration_seconds, extra_metadata={"local_model": True, "model_digest": local_models.config()["speech"].get("sha256")})
    except Exception as exc:
        logger.warning("Failed to record transcription cost: %s", exc)
    return AudioTranscriptionResult(text=heard["text"], segments=segments, duration_seconds=duration_seconds,
                                    model=model)


async def transcribe_audio(
    file_path: str,
    prompt: str | None = None,
    *,
    time_offset_seconds: float = 0.0,
    segment_id_prefix: str = "",
    speaker_id_prefix: str = "",
    duration_seconds: float | None = None,
    progress_total_seconds: float | None = None,
    progress_callback: AudioProgressCallback | None = None,
    known_speaker_references: dict[str, str] | None = None,
) -> AudioTranscriptionResult:
    licence_worker.require()
    if local_models.enabled():
        return await _local_transcription(
            file_path, time_offset_seconds=time_offset_seconds, segment_id_prefix=segment_id_prefix,
            duration_seconds=duration_seconds, progress_total_seconds=progress_total_seconds,
            progress_callback=progress_callback)
    client = get_openai_client()
    model = settings.openai_transcription_model
    diarization_enabled = model == "gpt-4o-transcribe-diarize"
    if duration_seconds is None:
        try:
            probe = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "quiet",
                    "-print_format",
                    "json",
                    "-show_format",
                    file_path,
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if probe.returncode == 0 and probe.stdout:
                info = json.loads(probe.stdout)
                duration = (info.get("format") or {}).get("duration")
                if duration:
                    duration_seconds = float(duration)
        except Exception:
            duration_seconds = None

    total_seconds = progress_total_seconds or (
        time_offset_seconds + (duration_seconds or 0.0)
    )
    await _report_audio_progress(
        progress_callback,
        message="Uploading audio for transcription...",
        completed=time_offset_seconds,
        total=total_seconds,
    )

    # Audio uploads are non-idempotent work. Do not let the SDK silently submit
    # the same recording again after a read timeout.
    transcription_client = client.with_options(max_retries=0)
    response: Any = None
    usage: Any = None
    streamed_text = ""
    streamed_segments: list[dict[str, Any]] = []
    stream_started = False
    transcription_started_reported = False
    with open(file_path, "rb") as f:
        async with _semaphore:
            kwargs: dict[str, Any] = {
                "model": model,
                "file": f,
                "timeout": _audio_transcription_timeout(),
            }
            if diarization_enabled:
                # Speaker annotations are only returned in diarized_json. Server
                # VAD is required for recordings longer than 30 seconds and also
                # gives cleaner conversational turn boundaries for short files.
                kwargs["response_format"] = "diarized_json"
                kwargs["chunking_strategy"] = "auto"
                kwargs["stream"] = True
                known_speakers = [
                    (name.strip(), reference)
                    for name, reference in (known_speaker_references or {}).items()
                    if name.strip() and reference
                ][:4]
                if known_speakers:
                    kwargs["known_speaker_names"] = [
                        name for name, _reference in known_speakers
                    ]
                    kwargs["known_speaker_references"] = [
                        reference for _name, reference in known_speakers
                    ]
            elif prompt:
                kwargs["prompt"] = prompt
            try:
                response = await transcription_client.audio.transcriptions.create(**kwargs)
            except Exception as exc:
                if not diarization_enabled:
                    raise
                raise AudioTranscriptionRequestError(
                    str(exc),
                    retryable=isinstance(
                        exc,
                        (APITimeoutError, APIConnectionError, httpx.TimeoutException),
                    ),
                    stream_started=False,
                ) from exc

            if diarization_enabled:
                try:
                    async for event in response:
                        stream_started = True
                        payload = _response_payload(event)
                        event_type = payload.get("type")
                        if (
                            event_type == "transcript.text.delta"
                            and not transcription_started_reported
                        ):
                            await _report_audio_progress(
                                progress_callback,
                                message="Audio transcription started",
                                completed=time_offset_seconds,
                                total=total_seconds,
                            )
                            transcription_started_reported = True
                        elif event_type == "transcript.text.segment":
                            streamed_segments.extend(
                                _normalize_transcript_segments(
                                    {"segments": [payload]},
                                    time_offset_seconds=time_offset_seconds,
                                    segment_id_prefix=segment_id_prefix,
                                    speaker_id_prefix=speaker_id_prefix,
                                )
                            )
                            segment_end = float(payload.get("end") or 0.0)
                            await _report_audio_progress(
                                progress_callback,
                                message="Transcribing audio...",
                                completed=time_offset_seconds + segment_end,
                                total=total_seconds,
                            )
                        elif event_type == "transcript.text.done":
                            streamed_text = str(payload.get("text") or "").strip()
                            usage = payload.get("usage")
                except Exception as exc:
                    if isinstance(exc, AudioTranscriptionRequestError):
                        raise
                    raise AudioTranscriptionRequestError(
                        str(exc),
                        retryable=isinstance(
                            exc,
                            (APITimeoutError, APIConnectionError, httpx.TimeoutException),
                        ),
                        stream_started=stream_started,
                    ) from exc
            else:
                usage = getattr(response, "usage", None)

    completed_seconds = time_offset_seconds + (duration_seconds or 0.0)
    await _report_audio_progress(
        progress_callback,
        message="Audio transcription complete",
        completed=completed_seconds,
        total=total_seconds,
    )
    try:
        await record_openai_cost(
            model_id=model,
            operation_kind=CostOperationKind.TRANSCRIPTION,
            usage=usage,
            duration_seconds=duration_seconds,
        )
    except Exception as exc:
        logger.warning("Failed to record transcription cost: %s", exc)

    payload = _response_payload(response)
    text = (
        streamed_text
        if diarization_enabled
        else str(payload.get("text") or getattr(response, "text", "") or "").strip()
    )
    return AudioTranscriptionResult(
        text=text,
        segments=streamed_segments
        if diarization_enabled
        else _normalize_transcript_segments(
            response,
            time_offset_seconds=time_offset_seconds,
            segment_id_prefix=segment_id_prefix,
            speaker_id_prefix=speaker_id_prefix,
        ),
        duration_seconds=duration_seconds,
        model=model,
    )
