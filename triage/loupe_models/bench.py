"""Time each role on sample files, so the preflight can say how long the real drives will take."""
from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path

from . import media, prompts
from .client import ModelError, Ollama
from .config import Config, check

PICTURES, PAGES = {".jpg", ".jpeg", ".png", ".heic", ".webp"}, {".pdf"}
SOUND, VIDEO, TEXT = {".wav", ".opus", ".m4a", ".mp3", ".ogg"}, {".mp4", ".mov", ".avi", ".mkv"}, {".txt", ".eml", ".md"}
UNITS = {"image": "pictures an hour", "page": "pages an hour", "summary": "files an hour", "judge": "files an hour",
         "embed": "texts an hour", "speech": "minutes of sound a minute"}


def from_run(run: Path, config: Config) -> dict[str, list]:
    """Files of a finished triage run, by what reads them. Pictures too small to describe are left out."""
    from loupe_triage import db

    from .read import extracted, stored, too_small
    con = db.connect(run / "run.db")
    found: dict[str, list] = {"pictures": [], "pages": [], "sound": [], "texts": []}
    for r in con.execute("SELECT * FROM model_queue ORDER BY priority, record_id").fetchall():
        text = extracted(con, r["sha256"])
        if r["route"] == "image" and not too_small(r, config):
            found["pictures"].append(stored(run, r["sha256"]))
        elif r["route"] == "scan" and r["true_type"] == "application/pdf":
            found["pages"].append(stored(run, r["sha256"]))
        elif r["route"] == "audio":
            found["sound"].append(stored(run, r["sha256"]))
        elif text:
            found["texts"].append(text["text"][: config.limits["chunk_chars"]])
    con.close()
    return found


def from_folder(folder: Path, config: Config) -> dict[str, list]:
    files = sorted(f for f in folder.rglob("*") if f.is_file())

    def of(kinds) -> list[Path]:
        return [f for f in files if f.suffix.lower() in kinds]
    texts = [f.read_text("utf-8", "replace")[: config.limits["chunk_chars"]] for f in of(TEXT)]
    return {"pictures": of(PICTURES), "pages": of(PAGES), "sound": of(SOUND) + of(VIDEO), "texts": [t for t in texts if t.strip()]}


def bench(config: Config, samples: Path, seconds: int = 120, say=print) -> dict:
    """``samples`` is a triage run folder or a folder of files."""
    have = from_run(samples, config) if (samples / "run.db").exists() else from_folder(samples, config)
    texts = have["texts"]
    state = {line["role"]: line for line in check(config)}
    failed = [{"role": r, "why": line["why"]} for r, line in state.items() if not line["ok"]]

    def chat(role: str, system: str, user: str, schema=None, images=None) -> None:
        spec = config.role(role)
        config.client(role).chat(spec["model"], system, user, options=config.options(role), schema=schema, images=images)

    def image(f: Path) -> float:
        chat("image", prompts.IMAGE, "Describe this picture.", prompts.IMAGE_SCHEMA, [media.picture(f, config.role("image")["side"])])
        return 1

    def page(f: Path) -> float:
        side = config.role("page")["side"]
        chat("page", "", prompts.PAGE, images=[media.page(f, 1, side) if f in have["pages"] else media.picture(f, side)])
        return 1

    def summary(t: str) -> float:
        chat("summary", prompts.SUMMARY, f"NAME\nsample\n\nFILE\n{t}", prompts.SUMMARY_SCHEMA)
        return 1

    def judge(t: str) -> float:
        chat("judge", prompts.GLANCE, "BRIEF\nA person says they were at a party in another town on Saturday night, when a shop "
             f"was broken into.\n\nABOUT THE FILE\nKind: document\n\nFILE\n{t}", prompts.GLANCE_SCHEMA)
        return 1

    def embed(t: str) -> float:
        spec = config.role("embed")
        config.client("embed").embed(spec["model"], [t[:1500]], options=config.options("embed"))
        return 1

    def speech(f: Path) -> float:
        sound = media.wav(f)
        config.client("speech").transcribe(sound, config.role("speech")["options"])
        return len(sound) / 32000 / 60

    jobs = {"image": (image, have["pictures"]), "page": (page, have["pages"] or have["pictures"]), "summary": (summary, texts),
            "judge": (judge, texts), "embed": (embed, texts), "speech": (speech, have["sound"])}
    roles = {}
    for role, (run, items) in jobs.items():
        if not state[role]["ok"]:
            continue
        if not items:
            failed.append({"role": role, "why": "The sample folder holds nothing for this role."})
            continue
        try:
            run(items[0])                      # the first call loads the model and is not counted
            start, done, calls = time.monotonic(), 0.0, 0
            while calls < 3 or (time.monotonic() - start < seconds and calls < len(items)):
                done += run(items[calls % len(items)])
                calls += 1
                if time.monotonic() - start > seconds * 3:
                    break
            took = time.monotonic() - start
        except (ModelError, media.MediaError) as error:
            failed.append({"role": role, "why": str(error)})
            continue
        rate = done / took * (60 if role == "speech" else 3600)
        card = _placement(config, role)
        roles[role] = {"model": config.role(role)["model"], "rate": round(rate, 2), "unit": UNITS[role], "calls": calls,
                       "seconds": round(took, 1), **card}
        where = f", {card['on_card']:.0%} on the card" if "on_card" in card else ""
        say(f"{role:8} {config.role(role)['model']:32} {rate:10,.1f} {UNITS[role]}{where}")
    readers = _readers(seconds, say, failed)
    for f in failed:
        say(f"FAIL {f['role']}: {f['why']}")
    return {"profile": config.profile, "roles": roles, "readers": readers, "failed": failed}


def _readers(seconds: int, say, failed: list) -> dict:
    """The picture and sound readers (triage/vision) time themselves. LOUPE_READERS_URL says where they are."""
    url = os.environ.get("LOUPE_READERS_URL", "").rstrip("/")
    if not url:
        return {}
    try:
        with urllib.request.urlopen(url + "/health", timeout=60) as reply:
            health = json.load(reply)
        each = max(5, min(20, seconds // 6))
        with urllib.request.urlopen(urllib.request.Request(f"{url}/bench?seconds={each}", data=b"", method="POST"), timeout=3600) as reply:
            speed = json.load(reply)
    except (OSError, ValueError) as error:
        failed.append({"role": "readers", "why": f"The picture and sound readers at {url} did not answer: {error}"})
        return {}
    say(f"The picture and sound readers run on: {'the card' if health.get('device') == 'cuda' else 'the processors'}")
    for name, about in (health.get("readers") or {}).items():
        if not about.get("ready"):
            failed.append({"role": name, "why": f"{about.get('model')} is not ready."})
    say(json.dumps(speed))
    return {"device": health.get("device"), "speed": speed, "readers": health.get("readers")}


def _placement(config: Config, role: str) -> dict:
    """The share of the model Ollama holds in card memory. Below 1 on a card, part of it runs on the processor."""
    client = config.client(role)
    if not isinstance(client, Ollama):
        return {}
    for m in client._get("/api/ps").get("models", []):
        if m["name"] == config.role(role)["model"]:
            return {"on_card": round(m.get("size_vram", 0) / max(1, m["size"]), 3)}
    return {}
