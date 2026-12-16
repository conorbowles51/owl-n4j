"""Calls to the local model servers: Ollama and whisper.cpp. Nothing here reaches any other host.

Every call sends temperature 0 and a fixed seed, and returns the model's own name, its Ollama digest and the exact
settings used, so a reading can be repeated.
"""
from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field

RETRIES = 9          # about five minutes: a server that restarts comes back within it


class ModelError(RuntimeError):
    """A model server refused a call or gave an unusable answer. The text is shown to a person."""


class ServerDown(ModelError):
    """The server cannot be reached. The run stops, so it can continue when the server is back."""


@dataclass
class Answer:
    text: str
    data: dict | None
    model: str
    digest: str
    settings: dict
    seconds: float
    tokens_in: int = 0
    tokens_out: int = 0
    clipped: bool = False
    raw: dict = field(default_factory=dict)


def _post(url: str, body: bytes, content_type: str, timeout: float) -> bytes:
    wait = 2.0
    for attempt in range(RETRIES):
        request = urllib.request.Request(url, data=body, headers={"Content-Type": content_type})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as reply:
                return reply.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:500]
            if error.code not in (429, 500, 502, 503) or attempt == RETRIES - 1:
                raise ModelError(f"The model server answered {error.code}: {detail}") from error
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            if attempt == RETRIES - 1:
                raise ServerDown(f"The model server at {url} did not answer: {error}") from error
        time.sleep(wait)
        wait = min(60.0, wait * 2)
    raise ModelError("The model server did not answer.")


class Ollama:
    def __init__(self, url: str, timeout: float = 3600):
        self.url = url.rstrip("/")
        self.timeout = timeout
        self._digests: dict[str, str] | None = None

    def _get(self, path: str) -> dict:
        try:
            with urllib.request.urlopen(self.url + path, timeout=120) as reply:
                return json.load(reply)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            raise ServerDown(f"Ollama at {self.url} did not answer: {error}") from error

    def version(self) -> str:
        return self._get("/api/version")["version"]

    def digests(self) -> dict[str, str]:
        if self._digests is None:
            self._digests = {m["name"]: m["digest"] for m in self._get("/api/tags")["models"]}
        return self._digests

    def digest(self, model: str) -> str:
        names = self.digests()
        found = names.get(model) or names.get(model + ":latest")
        if not found:
            raise ModelError(f"Ollama at {self.url} does not hold the model {model}.")
        return found

    def chat(self, model: str, system: str, user: str, *, options: dict, images: list[bytes] | None = None,
             schema: dict | None = None, think: bool | None = False, odds: bool = False) -> Answer:
        message: dict = {"role": "user", "content": user}
        if images:
            message["images"] = [base64.b64encode(i).decode() for i in images]
        settings = {"options": {"temperature": 0, "seed": 7, "top_k": 1, **options}, "think": think}
        body: dict = {"model": model, "stream": False, "options": settings["options"],
                      "messages": ([{"role": "system", "content": system}] if system else []) + [message]}
        if think is not None:
            body["think"] = think
        if schema is not None:
            body["format"] = schema
        if odds:
            body |= {"logprobs": True, "top_logprobs": 20}
        start = time.monotonic()
        reply = json.loads(_post(self.url + "/api/chat", json.dumps(body).encode(), "application/json", self.timeout))
        text = (reply.get("message") or {}).get("content", "").strip()
        data = None
        clipped = reply.get("done_reason") == "length"
        if schema is not None:
            try:
                data = json.loads(text)
            except ValueError as error:
                why = "ran out of room" if clipped else "is not valid JSON"
                raise ModelError(f"The answer from {model} {why}.") from error
        return Answer(text, data, model, self.digest(model), settings, time.monotonic() - start,
                      reply.get("prompt_eval_count", 0), reply.get("eval_count", 0), clipped, reply)

    def embed(self, model: str, texts: list[str], *, options: dict | None = None) -> list[list[float]]:
        body = {"model": model, "input": texts, "truncate": False, "options": options or {}}
        reply = json.loads(_post(self.url + "/api/embed", json.dumps(body).encode(), "application/json", self.timeout))
        if len(reply["embeddings"]) != len(texts):
            raise ModelError(f"{model} returned {len(reply['embeddings'])} vectors for {len(texts)} texts.")
        return reply["embeddings"]


class Whisper:
    def __init__(self, url: str, timeout: float = 3600):
        self.url = url.rstrip("/")
        self.timeout = timeout

    def alive(self) -> None:
        try:
            urllib.request.urlopen(self.url + "/", timeout=15).read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            raise ServerDown(f"whisper.cpp at {self.url} did not answer: {error}") from error

    def transcribe(self, wav: bytes, settings: dict) -> dict:
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in {"response_format": "verbose_json", **settings}.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
                     f"Content-Type: audio/wav\r\n\r\n".encode() + wav + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        reply = json.loads(_post(self.url + "/inference", b"".join(parts),
                                 f"multipart/form-data; boundary={boundary}", self.timeout))
        if "error" in reply:
            raise ModelError(f"whisper.cpp answered: {reply['error']}")
        return reply
