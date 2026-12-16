"""Says whether the models of this installation are there and answer (deploy/local/loupe health).

  python -m services.local_check [--ask]     --ask also sends each model one short request

Exit 0 when everything is there. Each model is named with its digest, so a person can see exactly which one runs.
"""
from __future__ import annotations

import sys


def check(ask: bool = False) -> list[tuple[bool, str]]:
    import requests

    from services import local_models

    if not local_models.enabled():
        return [(False, "This installation is not set up to run its own models.")]
    found = local_models.config()
    wanted = [(entry["id"], entry["url"]) for entry in found["models"]]
    wanted.append((found["embedding"]["model"], found["embedding"]["url"]))
    out, held = [], {}
    for model_id, url in wanted:
        if url not in held:
            held[url] = local_models.installed(url)
        digest = held[url].get(model_id) or held[url].get(f"{model_id}:latest")
        if not held[url]:
            out.append((False, f"{model_id}: the model server {url} does not answer"))
        elif not digest:
            out.append((False, f"{model_id}: not installed on {url}"))
        else:
            out.append((True, f"{model_id}: installed ({digest[:12]})"))
    speech = found["speech"]["url"]
    try:
        session = requests.Session()
        session.trust_env = False
        answered = session.get(speech, timeout=10).status_code < 500
    except requests.RequestException:
        answered = False
    out.append((answered, f"speech ({local_models.speech_label()}): {'answers' if answered else 'does not answer'}"))
    if ask and all(ok for ok, _ in out):
        for entry in found["models"]:
            try:
                text = local_models.chat(entry["id"], [{"role": "user", "content": "Answer with the word ready."}],
                                         max_output_tokens=20)["text"]
                out.append((bool(text), f"{entry['id']}: answered"))
            except Exception as exc:  # noqa: BLE001 - said, not raised
                out.append((False, f"{entry['id']}: {exc}"))
        try:
            vectors, _ = local_models.embed(["ready"])
            out.append((True, f"{found['embedding']['model']}: {len(vectors[0])} numbers a text"))
        except Exception as exc:  # noqa: BLE001
            out.append((False, f"{found['embedding']['model']}: {exc}"))
    return out


def main(argv: list[str]) -> int:
    found = check("--ask" in argv)
    for ok, words in found:
        print(("  " if ok else "  NOT READY  ") + words)
    return 0 if all(ok for ok, _ in found) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
