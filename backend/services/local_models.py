"""Every model role answered on this machine, by Ollama and whisper.cpp, with nothing sent outside.

Off unless ``LOUPE_LOCAL_MODELS_FILE`` names a file (the local install sets it; the live site does not, and there
every function here reports "not local" and nothing changes). The file is JSON, one per hardware profile
(deploy/local/models.cpu.json, models.rocm.json), and is the only difference between the profiles:

    {"profile": "cpu", "seed": 7, "timeout_seconds": 3600, "parallel": 1,
     "models": [{"id": "qwen3:4b", "name": "Qwen3 4B", "url": "http://ollama:11434", "context": 16384,
                 "output": 4096, "images": false, "tools": true, "thinking": true, "digest": ""}],
     "roles": {"text": "qwen3:4b", "careful": "qwen3:4b", "agent": "qwen3:4b", "vision": "qwen2.5vl:3b"},
     "embedding": {"model": "bge-m3", "url": "http://ollama:11434", "dimension": 1024, "context": 8192},
     "speech": {"url": "http://whisper:8080", "model": "ggml-small", "speakers": false}}

Decisions, each with what reverses it:
* Local is all or nothing: while it is on, every workload runs on a model of the file and the cloud providers are not
  offered, so no setting can send case material out. Reverse: a deployment that wants a mix.
* Ollama's own chat endpoint, not its OpenAI-compatible one: only the former takes the context length per request, and
  Ollama cuts a longer prompt without saying so. ``truncate`` and ``shift`` are sent false and the reported prompt
  length is checked, so a prompt that does not fit is refused, never answered from part of it. Reverse: the
  compatible endpoint takes the context length.
* Temperature 0 and a fixed seed on every request, so a reading can be run again and give the same text.

Only the standard library and ``requests`` are used: the evidence engine imports this module from /backend too.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import tempfile
import threading
import time
from typing import Any

PROVIDER = "ollama"
# The "key" of a provider that has none: callers that ask "is there a key?" get an answer that says yes.
LOCAL_KEY = "local"
OPENAI_EMBEDDING = {"model": "text-embedding-3-small", "dimension": 1536}

# Which role answers each workload (services.ai_model_policy.WORKLOADS).
WORKLOAD_ROLES = {
    "chat": "careful",
    "agent": "agent",
    "workspace_analysis": "careful",
    "ingestion_extraction": "text",
    "ingestion_resolution": "text",
    "ingestion_entity_summary": "text",
    "ingestion_document_summary": "careful",
    "ingestion_quality": "text",
    "statement_claim_drafting": "careful",
    "phone_mapping_draft": "careful",
    "search_ranking": "text",
    "document_dates": "text",
    "financial_vision": "vision",
    "scanned_page_reading": "vision",
}

_lock = threading.Lock()
_loaded: dict[str, Any] = {}
_digests: dict[str, tuple[float, dict[str, str]]] = {}
DIGEST_SECONDS = 600


class LocalModelError(ValueError):
    """The local model server refused or gave no usable answer. The message is written for the person reading it."""


class PromptTooLong(LocalModelError):
    """The prompt does not fit the model's context. Nothing was answered; nothing was cut."""

    code = "context_length_exceeded"


class LocalModelUnavailable(ConnectionError):
    """The local model server could not be reached, is busy or failed. ``answered``: it did answer, with a fault that
    waiting is not likely to mend."""

    def __init__(self, message: str, *, answered: bool = False):
        super().__init__(message)
        self.answered = answered


class EmbeddingModelMismatch(RuntimeError):
    """A vector collection was made by another embedding model; its vectors cannot be compared with this one's."""


def _licensed() -> None:
    """The licence check on every model request (loupe_licence, PLAN section 7). The package is compiled into the
    images we ship; a checkout without it runs unchecked."""
    try:
        from loupe_licence.points.models import require
    except ImportError:
        return
    require()


def _path() -> str:
    return (os.environ.get("LOUPE_LOCAL_MODELS_FILE") or "").strip()


def enabled() -> bool:
    return bool(_path())


def config() -> dict[str, Any]:
    """The models file, read once per path and checked. A bad file stops the start: never a quiet fall back to a
    cloud service."""
    path = _path()
    if not path:
        raise RuntimeError("Local models are not switched on (LOUPE_LOCAL_MODELS_FILE is not set)")
    with _lock:
        if _loaded.get("path") == path:
            return _loaded["config"]
    with open(path, encoding="utf-8") as handle:
        found = json.load(handle)
    _check(found, path)
    with _lock:
        _loaded.update(path=path, config=found)
    return found


def _check(found: Any, path: str) -> None:
    def bad(why: str):
        raise RuntimeError(f"The local models file {path} cannot be used: {why}")

    if not isinstance(found, dict) or not isinstance(found.get("models"), list) or not found["models"]:
        bad("it lists no models")
    ids = set()
    for entry in found["models"]:
        for field in ("id", "url", "context"):
            if not entry.get(field):
                bad(f"a model has no {field}")
        if entry["id"] in ids:
            bad(f"{entry['id']} is listed twice")
        ids.add(entry["id"])
    roles = found.get("roles") or {}
    for role in sorted(set(WORKLOAD_ROLES.values())):
        if roles.get(role) not in ids:
            bad(f"role {role} names no model of the list")
    if not model(roles["vision"], found).get("images"):
        bad("the vision model is not marked as reading images")
    if not model(roles["agent"], found).get("tools"):
        bad("the agent model is not marked as using tools")
    embedding = found.get("embedding") or {}
    for field in ("model", "url", "dimension"):
        if not embedding.get(field):
            bad(f"embedding has no {field}")
    if not (found.get("speech") or {}).get("url"):
        bad("speech has no url")


def reset() -> None:
    """Forget the file and the digests read (tests)."""
    with _lock:
        _loaded.clear()
        _digests.clear()


def model(model_id: str, found: dict[str, Any] | None = None) -> dict[str, Any]:
    for entry in (found or config())["models"]:
        if entry["id"] == model_id:
            return entry
    raise LocalModelError(f"The model {model_id} is not set up on this machine")


def role_model(role: str) -> str:
    return config()["roles"][role]


def default_policy() -> dict[str, dict[str, str]]:
    return {workload: {"provider": PROVIDER, "model_id": role_model(role)}
            for workload, role in WORKLOAD_ROLES.items()}


def embedding_space() -> dict[str, Any]:
    """The embedding model and dimension in use: what a vector collection must have been made with."""
    if not enabled():
        return dict(OPENAI_EMBEDDING)
    embedding = config()["embedding"]
    return {"model": embedding["model"], "dimension": int(embedding["dimension"])}


def collection_metadata(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """Metadata for a new vector collection: the caller's own plus the embedding model and dimension."""
    space = embedding_space()
    return {**(extra or {}), "embedding_model": space["model"], "embedding_dimension": space["dimension"]}


def open_collection(client: Any, name: str, metadata: dict[str, Any] | None = None) -> Any:
    """The collection, made if absent, checked. Every opener goes through here: a collection first made without its
    model recorded would read as one of OpenAI's and be refused afterwards."""
    return check_collection(client.get_or_create_collection(name=name, metadata=collection_metadata(metadata)))


def check_collection(collection: Any) -> Any:
    """``collection``, or EmbeddingModelMismatch when another model made its vectors. A collection made before the
    model was recorded holds text-embedding-3-small vectors: no other model was ever used until then."""
    space = embedding_space()
    recorded = getattr(collection, "metadata", None)
    recorded = recorded if isinstance(recorded, dict) else {}
    made_by = recorded.get("embedding_model") or OPENAI_EMBEDDING["model"]
    dimension = recorded.get("embedding_dimension") or OPENAI_EMBEDDING["dimension"]
    if made_by != space["model"] or int(dimension) != space["dimension"]:
        raise EmbeddingModelMismatch(
            f"The search index '{getattr(collection, 'name', '')}' was made with {made_by} ({dimension} numbers a text) "
            f"and this installation uses {space['model']} ({space['dimension']}). The two cannot be compared, so "
            "nothing was searched or added. Rebuild the index with the model in use.")
    return collection


# Requests to Ollama. The payload and the answer's reading are shared; the engine sends them with its own async client.

def _without_data_url(value: str) -> str:
    return value.split(",", 1)[1] if value.startswith("data:") else value


def to_ollama_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """OpenAI-style messages (text parts, data-URL images, tool calls) in Ollama's own form."""
    out = []
    for message in messages:
        content = message.get("content")
        item: dict[str, Any] = {"role": message.get("role") or "user"}
        if isinstance(content, list):
            item["content"] = "\n".join(str(p.get("text") or "") for p in content
                                        if isinstance(p, dict) and p.get("type") == "text")
            images = [_without_data_url(str((p.get("image_url") or {}).get("url") or "")) for p in content
                      if isinstance(p, dict) and p.get("type") == "image_url"]
            if images:
                item["images"] = images
        else:
            item["content"] = str(content or "")
        for field in ("images", "tool_calls", "tool_name"):
            if message.get(field):
                item[field] = message[field]
        out.append(item)
    return out


def room_for_prompt(model_id: str) -> int:
    """Tokens left for a prompt once the model's answer, and its thinking where it always thinks, have their room."""
    entry = model(model_id)
    output = int(entry.get("output") or max(1024, int(entry["context"]) // 4))
    thinking = int(entry.get("thinking_tokens") or 2048) if entry.get("thinking") == "always" else 0
    return max(1024, int(entry["context"]) - output - thinking)


def chat_request(model_id: str, messages: list[dict[str, Any]], *, schema: Any = None,
                 max_output_tokens: int | None = None, tools: list[dict[str, Any]] | None = None,
                 thinking: bool = False) -> tuple[str, dict[str, Any]]:
    """(url, payload) of one chat request. ``schema``: a JSON schema the answer must follow, or "json"."""
    _licensed()
    found = config()
    entry = model(model_id, found)
    context = int(entry["context"])
    output = int(entry.get("output") or max(1024, context // 4))
    if max_output_tokens:
        output = min(output, int(max_output_tokens))
    payload: dict[str, Any] = {
        "model": model_id,
        "messages": to_ollama_messages(messages),
        "stream": False,
        "truncate": False,
        "shift": False,
        "keep_alive": found.get("keep_alive") or "30m",
        "options": {"temperature": 0, "seed": int(found.get("seed") or 7), "num_ctx": context, "num_predict": output},
    }
    if entry.get("threads"):
        # Without a graphics card: on a machine that is busy with other work, fewer threads write faster, because every
        # word waits for the slowest of them.
        payload["options"]["num_thread"] = int(entry["threads"])
    if entry.get("thinking") == "always":
        # Some builds (the 2507 "thinking" ones) think before every answer whatever is asked. The thinking comes back
        # apart from the answer, and gets room of its own so that it cannot use up the answer's.
        payload["think"] = True
        payload["options"]["num_predict"] = output + int(entry.get("thinking_tokens") or 2048)
    elif entry.get("thinking"):
        payload["think"] = bool(thinking)
    if schema is not None:
        payload["format"] = schema
    if tools:
        payload["tools"] = tools
    return entry["url"].rstrip("/") + "/api/chat", payload


def refuse_status(status: int, body: str, model_id: str) -> None:
    """Raise the plain-language error for an Ollama answer that is not 200."""
    if status == 200:
        return
    try:
        text = str(json.loads(body).get("error") or body)
    except (ValueError, AttributeError):
        text = body
    low = text.lower()
    if status == 400 and ("context length" in low or "context size" in low or "exceed" in low):
        embedding = config()["embedding"]
        context = embedding.get("context") if model_id == embedding["model"] else model(model_id)["context"]
        raise PromptTooLong(f"The text is longer than {model_id} can read at once on this machine "
                            f"({context} tokens). Nothing was read and nothing was cut.")
    if status == 404:
        raise LocalModelError(f"The model {model_id} is not installed on this machine's model server")
    if status >= 500 or status in (408, 429):
        raise LocalModelUnavailable(f"The model server on this machine could not answer ({status}): {text[:300]}",
                                    answered=status not in (408, 429, 503))
    raise LocalModelError(f"The model server on this machine refused the request ({status}): {text[:300]}")


def chat_result(data: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """{text, finish_reason, tool_calls, usage} from Ollama's answer. Raises when the prompt filled the context (the
    sign that an older Ollama, which ignores ``truncate``, cut it)."""
    prompt = int(data.get("prompt_eval_count") or 0)
    answer = int(data.get("eval_count") or 0)
    context = int(payload["options"]["num_ctx"])
    if prompt >= context - 1:
        raise PromptTooLong(f"The text filled everything {payload['model']} can read at once ({context} tokens), so "
                            "part of it may have been left out. The answer was not used.")
    message = data.get("message") or {}
    text = str(message.get("content") or "")
    if "</think>" in text:  # thinking the server did not set apart is never part of an answer
        text = text.rsplit("</think>", 1)[1]
    return {
        "text": text.strip(),
        "finish_reason": str(data.get("done_reason") or "stop"),
        "tool_calls": message.get("tool_calls") or [],
        "usage": {"prompt_tokens": prompt, "completion_tokens": answer, "total_tokens": prompt + answer},
    }


def timeout_seconds() -> float:
    return float(config().get("timeout_seconds") or 3600)


def waits_for_server(seconds: float | None = None) -> list[float]:
    """The pauses between tries while the model server is away (a restart, a model being loaded again): background
    work waits ``server_wait_seconds`` of the models file (30 minutes unless set) before a file is said to have failed."""
    left = float(config().get("server_wait_seconds", 1800) if seconds is None else seconds)
    pauses, pause = [], 2.0
    while left > 0:
        pauses.append(min(pause, left))
        left -= pauses[-1]
        pause = min(pause * 2, 60.0)
    return pauses


def _post(url: str, model_id: str, *, timeout: float | None = None, **kwargs: Any) -> dict[str, Any]:
    import requests
    try:
        session = requests.Session()
        session.trust_env = False  # never through a proxy named in the environment
        response = session.post(url, timeout=(10, timeout or timeout_seconds()), **kwargs)
    except requests.exceptions.ReadTimeout:
        raise
    except requests.exceptions.ConnectionError as exc:
        raise LocalModelUnavailable("The model server on this machine could not be reached") from exc
    refuse_status(response.status_code, response.text, model_id)
    return response.json()


def chat(model_id: str, messages: list[dict[str, Any]], *, timeout: float | None = None, **kwargs: Any
         ) -> dict[str, Any]:
    """One chat request, waited for. The caller's timeout is raised to the file's: a local model is slower than the
    cloud service the caller's figure was chosen for."""
    url, payload = chat_request(model_id, messages, **kwargs)
    return chat_result(_post(url, model_id, json=payload, timeout=max(timeout or 0, timeout_seconds())), payload)


def embed_request(texts: list[str]) -> tuple[str, dict[str, Any]]:
    _licensed()
    embedding = config()["embedding"]
    options = {"num_ctx": int(embedding["context"])} if embedding.get("context") else {}
    if embedding.get("threads"):
        options["num_thread"] = int(embedding["threads"])
    return embedding["url"].rstrip("/") + "/api/embed", {
        "model": embedding["model"], "input": list(texts), "truncate": False, "options": options,
        "keep_alive": config().get("keep_alive") or "30m"}


def embed_result(data: dict[str, Any], texts: list[str]) -> tuple[list[list[float]], dict[str, int]]:
    embedding = config()["embedding"]
    vectors = data.get("embeddings") or []
    if len(vectors) != len(texts):
        raise LocalModelError(f"The model server returned {len(vectors)} search vectors for {len(texts)} texts")
    for vector in vectors:
        if len(vector) != int(embedding["dimension"]):
            raise EmbeddingModelMismatch(f"{embedding['model']} returned {len(vector)} numbers a text; the settings say "
                                         f"{embedding['dimension']}")
    tokens = int(data.get("prompt_eval_count") or 0)
    return vectors, {"prompt_tokens": tokens, "total_tokens": tokens}


def embed(texts: list[str], *, timeout: float | None = None) -> tuple[list[list[float]], dict[str, int]]:
    url, payload = embed_request(texts)
    return embed_result(_post(url, payload["model"], json=payload, timeout=timeout), texts)


def loaded(url: str, *, timeout: float = 10) -> dict[str, dict[str, Any]]:
    """{model name: what the server says of it} for the models in memory now: size, size_vram, context_length."""
    import requests
    session = requests.Session()
    session.trust_env = False
    response = session.get(url.rstrip("/") + "/api/ps", timeout=timeout)
    response.raise_for_status()
    return {str(entry.get("name") or ""): entry for entry in response.json().get("models") or []}


def installed(url: str, *, timeout: float = 5) -> dict[str, str]:
    """{model name: digest} on one Ollama server, kept for ten minutes; {} when it cannot be asked."""
    import requests
    now = time.time()
    with _lock:
        cached = _digests.get(url)
    if cached and now - cached[0] < DIGEST_SECONDS:
        return cached[1]
    try:
        session = requests.Session()
        session.trust_env = False
        response = session.get(url.rstrip("/") + "/api/tags", timeout=timeout)
        response.raise_for_status()
        found = {}
        for entry in response.json().get("models") or []:
            name = str(entry.get("name") or "")
            found[name] = str(entry.get("digest") or "")
            if name.endswith(":latest"):
                found[name[:-len(":latest")]] = found[name]
    except Exception:  # noqa: BLE001 - a label; the request itself reports a server that is down
        return cached[1] if cached else {}
    with _lock:
        _digests[url] = (now, found)
    return found


def digest(model_id: str) -> str | None:
    """The digest Ollama reports for the model, so a reading names the exact model that made it."""
    if not enabled():
        return None
    embedding = config()["embedding"]
    url = embedding["url"] if model_id == embedding["model"] else model(model_id)["url"]
    return installed(url).get(model_id) or None


def run_record(model_id: str) -> dict[str, Any]:
    """What a person needs to run a reading again: kept with its cost record."""
    return {"local_model": True, "model_digest": digest(model_id), "temperature": 0,
            "seed": int(config().get("seed") or 7)}


# Speech: whisper.cpp's server.

# The speaker of every turn it writes: whisper.cpp does not tell voices apart, so no turn may look as if it did.
NO_SPEAKER = "not_identified"
NO_SPEAKER_NAME = "Speaker not identified"

def speech_label() -> str:
    """The speech model's name as stored with a transcript."""
    speech = config()["speech"]
    return f"whisper.cpp/{speech.get('model') or 'unnamed'}"


def speech_request() -> tuple[str, dict[str, str]]:
    _licensed()
    speech = config()["speech"]
    fields = {"response_format": "verbose_json", "temperature": "0.0", "temperature_inc": "0.2",
              "language": str(speech.get("language") or "auto")}
    if speech.get("voice_detection", True):  # without it music and silence come back as invented words (measured)
        fields.update(vad="true", vad_threshold=str(speech.get("voice_threshold") or 0.35))
    return speech["url"].rstrip("/") + "/inference", fields


def _speech_seconds(segment: dict[str, Any], name: str) -> float:
    if segment.get(name) is not None:
        return float(segment[name])
    offsets = segment.get("offsets") or {}
    return float(offsets.get("from" if name == "start" else "to") or 0) / 1000


def speech_result(data: dict[str, Any]) -> dict[str, Any]:
    """{text, segments: [{id, start, end, text}], language, duration} from whisper.cpp. Who spoke is not known."""
    segments = []
    for index, raw in enumerate(data.get("segments") or data.get("transcription") or []):
        text = str(raw.get("text") or "").strip()
        if text:
            segments.append({"id": str(raw.get("id", index)), "start": _speech_seconds(raw, "start"),
                             "end": _speech_seconds(raw, "end"), "text": text})
    text = str(data.get("text") or "").strip() or " ".join(s["text"] for s in segments)
    return {"text": text, "segments": segments, "language": data.get("language"), "duration": data.get("duration")}


def transcribe(path: str, *, timeout: float | None = None) -> dict[str, Any]:
    """``speech_result`` for one audio or video file. whisper.cpp gets a 16 kHz mono copy; the file is only read."""
    with tempfile.TemporaryDirectory() as folder:
        wav = os.path.join(folder, "audio.wav")
        made = subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(path), "-vn", "-acodec",
                               "pcm_s16le", "-ar", "16000", "-ac", "1", wav], capture_output=True, timeout=3600)
        if made.returncode != 0:
            raise LocalModelError("The sound in this file could not be read.")
        url, fields = speech_request()
        with open(wav, "rb") as handle:
            return speech_result(_post(url, speech_label(), timeout=timeout, data=fields,
                                       files={"file": ("audio.wav", handle, "audio/wav")}))


def image_message(prompt: str, images_png: list[bytes], labels: list[str] | None = None) -> dict[str, Any]:
    """One user message with images. Ollama takes the images as a list beside the text, so their labels go in order
    in the text."""
    text = prompt
    if labels:
        text += "\n\nThe images, in order: " + "; ".join(f"{n}. {label}" for n, label in enumerate(labels, 1))
    return {"role": "user", "content": text, "images": [base64.b64encode(i).decode("ascii") for i in images_png]}
