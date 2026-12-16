"""models.yaml: which model fills each role, on which server, pinned by digest."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

import yaml

from .client import ModelError, Ollama, Whisper

ROLES = ("judge", "summary", "image", "page", "embed", "speech")


@dataclass
class Config:
    profile: str
    servers: dict
    roles: dict
    limits: dict
    threads: int | None
    side_by_side: bool
    path: str

    def role(self, name: str) -> dict:
        return self.roles[name]

    def url(self, server: str) -> str:
        return os.environ.get(f"LOUPE_{server.upper()}_URL") or self.servers[server]["url"]

    def client(self, role: str) -> Ollama | Whisper:
        server = self.roles[role]["server"]
        kind = self.servers[server]["kind"]
        return (Whisper if kind == "whisper" else Ollama)(self.url(server))

    def options(self, role: str) -> dict:
        """What is sent to the server. Threads change the speed, not the reading, so they are no part of its version."""
        return {**self.roles[role]["options"], **({"num_thread": self.threads} if self.threads else {})}

    def stage_version(self, base: str, *parts) -> str:
        """``base`` plus a hash of the settings that shape the output, so a changed setting is a new reading."""
        raw = json.dumps(parts, sort_keys=True, default=str).encode()
        return f"{base}+{hashlib.sha256(raw).hexdigest()[:8]}"


def load(path: str | Path) -> Config:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    missing = [r for r in ROLES if r not in (data.get("roles") or {})]
    if missing:
        raise SystemExit(f"{path} names no model for: {', '.join(missing)}.")
    for name, role in data["roles"].items():
        if role["server"] not in data["servers"]:
            raise SystemExit(f"{path}: the role {name} uses the server {role['server']}, which is not listed.")
    return Config(data["profile"], data["servers"], data["roles"], data["limits"], data.get("threads"),
                  bool(data.get("side_by_side")), str(path))


def _sha256(file: Path) -> str:
    with open(file, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check(config: Config, speech_files: str | None = None) -> list[dict]:
    """One line per role: is the server up, is the model there, is it the pinned one."""
    out = []
    for name in ROLES:
        role = config.role(name)
        line = {"role": name, "model": role["model"], "url": config.url(role["server"]), "ok": False, "why": ""}
        client = config.client(name)
        try:
            if isinstance(client, Ollama):
                held = client.digest(role["model"])
                line["ok"] = held == role["digest"]
                line["why"] = "" if line["ok"] else f"The server holds {held[:12]}; the settings pin {role['digest'][:12]}."
            else:
                client.alive()
                line["ok"] = True
                if speech_files:
                    wrong = [n for n, d in ((role["file"], role["digest"]), (role["voice_file"], role["voice_digest"]))
                             if _sha256(Path(speech_files) / n) != d]
                    line["ok"], line["why"] = not wrong, f"Not the pinned file: {', '.join(wrong)}" if wrong else ""
                else:
                    line["why"] = "Server up. Its model file was not checked."
        except (ModelError, OSError) as error:
            line["ok"], line["why"] = False, str(error)
        out.append(line)
    return out


def require_pinned(config: Config, roles) -> None:
    bad = [line for line in check(config) if line["role"] in roles and not line["ok"]]
    if bad:
        raise SystemExit("\n".join(f"{b['role']}: {b['model']} at {b['url']}. {b['why']}" for b in bad))
