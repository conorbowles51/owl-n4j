"""The translation models Loupe uses, pinned, and the one-time install of their files (05 section 17.5).

Each language pair is one MarianMT model from the OPUS-MT project, at a pinned revision of its Hugging Face
repository, with the SHA-256 of its weights file. The licence check was made at build: the model cards say
``license: apache-2.0`` and the upstream OPUS-MT weights are released under CC-BY 4.0; both allow commercial use.
Model families published under a non-commercial licence (for example NLLB-200 and M2M-100 variants under
CC-BY-NC) are excluded, because Loupe is used commercially.

Model files are never fetched while evidence is translated. An operator runs this module once on the server:

    cd backend && python -m services.phone.translate_models            # every pair
    cd backend && python -m services.phone.translate_models es         # one pair

It writes each pair to ``$LOUPE_TRANSLATION_MODEL_DIR/<folder>`` (default ``~/.cache/loupe-mt``), checks the
weights against the pinned hash before the folder is put in place, and writes ``loupe-model.json`` beside the
files naming the repository, revision and licences. Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

LICENCE_WORDS = ("Model card licence: %s. Upstream OPUS-MT weights: CC-BY 4.0. Both allow commercial use.")

# iso 639-1 code of the source language -> the pinned model that translates it to English
PAIRS = {
    "es": {"language": "Spanish", "folder": "opus-mt-es-en", "repo": "Helsinki-NLP/opus-mt-es-en",
           "revision": "c96e2c5399ebfae4fc43d9669556b9afa74bb69d",
           "weights_sha256": "586a4e69e0804459ac7c176a5dc76852652100d9af1ee0db796de719899a5deb",
           "card_licence": "apache-2.0"},
    "yo": {"language": "Yoruba", "folder": "opus-mt-yo-en", "repo": "Helsinki-NLP/opus-mt-yo-en",
           "revision": "f3d791bfa5ccd8d0ff7171f177f3e55c5bb3971c",
           "weights_sha256": "40ef20144550eec583ac964c14ad1def638e5766837f4c69d9e7c38a24738ec3",
           "card_licence": "apache-2.0"},
    # 30 Nov 2026 (lx-mediaauto): the starting list chosen as widely spoken in the United States. No OPUS-MT model
    # translates Portuguese or Amharic alone: Portuguese uses the Romance languages model, Amharic the many-languages
    # model (its published Tatoeba score for Amharic to English: BLEU 25.6).
    "fr": {"language": "French", "folder": "opus-mt-fr-en", "repo": "Helsinki-NLP/opus-mt-fr-en",
           "revision": "c4aed37b318c763fd177aa449b44e3b783cc6c02",
           "weights_sha256": "599b819e3488f0fb888fef09511370ce4c0388b6f0f6beeb49a1f4b19043bebc",
           "card_licence": "apache-2.0"},
    "pt": {"language": "Portuguese", "folder": "opus-mt-ROMANCE-en", "repo": "Helsinki-NLP/opus-mt-ROMANCE-en",
           "revision": "e9ca9975e3972afd80732f08ce01d3a1339f47f8",
           "weights_sha256": "9d77bbbd43a214959e027ffc8713fbe31f8609d14827fba645f1361ca20a6f3a",
           "card_licence": "apache-2.0", "note": "the Romance languages model"},
    "ar": {"language": "Arabic", "folder": "opus-mt-ar-en", "repo": "Helsinki-NLP/opus-mt-ar-en",
           "revision": "c5b2a50db78d6be98ae207223f8d4f63bc7a0ff1",
           "weights_sha256": "e937a8dd33fa352c278029f190b1d077deb8c637152ff4039c202b72683935fb",
           "card_licence": "apache-2.0"},
    "zh": {"language": "Chinese", "folder": "opus-mt-zh-en", "repo": "Helsinki-NLP/opus-mt-zh-en",
           "revision": "cf109095479db38d6df799875e34039d4938aaa6",
           "weights_sha256": "9d8ceb91d103ef89400c9d9d62328b4858743cf8924878aee3b8afc594242ce0",
           "card_licence": "cc-by-4.0"},
    "ru": {"language": "Russian", "folder": "opus-mt-ru-en", "repo": "Helsinki-NLP/opus-mt-ru-en",
           "revision": "fbd6dc73284f95536648512cc21d57f19191961a",
           "weights_sha256": "535450eb5613f3cc912f9ca3e54cfef6c14d201b319c24a88faf776a65538b5d",
           "card_licence": "cc-by-4.0"},
    "vi": {"language": "Vietnamese", "folder": "opus-mt-vi-en", "repo": "Helsinki-NLP/opus-mt-vi-en",
           "revision": "c8d2853e77f5fae31124d993e0b35176b1c8914e",
           "weights_sha256": "b824e712e1668a5387d897cdd55f58ef45431bd61b14298d0426650cda4de58d",
           "card_licence": "apache-2.0"},
    "ko": {"language": "Korean", "folder": "opus-mt-ko-en", "repo": "Helsinki-NLP/opus-mt-ko-en",
           "revision": "e42d1f41b66194e6d10512f8a27bebc1f4f5097e",
           "weights_sha256": "4b2209fbd0c58a05e9c4b818b49b6b7e54406cdee93acdccf840752a94fe34f4",
           "card_licence": "apache-2.0"},
    "ht": {"language": "Haitian Creole", "folder": "opus-mt-ht-en", "repo": "Helsinki-NLP/opus-mt-ht-en",
           "revision": "5f25535b33b39d5bc20b79db40f8a5d37542e7a3",
           "weights_sha256": "24d2dd9b8ad36fb19bd1738425a5af65fafdc9bdda55afd345a0cc8be281a51f",
           "card_licence": "apache-2.0"},
    "tl": {"language": "Tagalog", "folder": "opus-mt-tl-en", "repo": "Helsinki-NLP/opus-mt-tl-en",
           "revision": "8d2dee91f8b3fa48dda8ec06ee2af8f24970dcbc",
           "weights_sha256": "a986664da3bf0d7c1640e716163a6a89ae7b7025d43f61de05eae63022b421a6",
           "card_licence": "apache-2.0"},
    "am": {"language": "Amharic", "folder": "opus-mt-mul-en", "repo": "Helsinki-NLP/opus-mt-mul-en",
           "revision": "848eae0c1676cfce9bb791c200e8228e5a6396ff",
           "weights_sha256": "33ff438ec37160a105f0700819a5b78a07918e1913fc2f249184b1f46a248e4e",
           "card_licence": "apache-2.0", "note": "the many-languages model"},
}
WEIGHTS = "pytorch_model.bin"
FILES = ("config.json", "generation_config.json", "source.spm", "target.spm", "tokenizer_config.json", "vocab.json",
         "README.md", WEIGHTS)
MANIFEST = "loupe-model.json"


def model_root() -> Path:
    return Path(os.environ.get("LOUPE_TRANSLATION_MODEL_DIR") or Path.home() / ".cache" / "loupe-mt")


def model_dir(iso: str) -> Path | None:
    pair = PAIRS.get(iso)
    return model_root() / pair["folder"] if pair else None


def installed(iso: str) -> bool:
    d = model_dir(iso)
    return d is not None and all((d / f).is_file() for f in FILES if f != "README.md")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def install(iso: str, root: Path | None = None, opener=urllib.request.urlopen) -> Path:
    """Fetch one pair's files at the pinned revision into ``root`` (the model folder). The folder appears only when
    every file is fetched and the weights match the pinned hash."""
    pair = PAIRS[iso]
    root = Path(root or model_root())
    root.mkdir(parents=True, exist_ok=True)
    final = root / pair["folder"]
    with tempfile.TemporaryDirectory(prefix=".loupe-mt-", dir=root) as tmp:
        part = Path(tmp) / pair["folder"]
        part.mkdir()
        for name in FILES:
            url = "https://huggingface.co/%s/resolve/%s/%s" % (pair["repo"], pair["revision"], name)
            with opener(url) as src, open(part / name, "wb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)
        got = _sha256(part / WEIGHTS)
        if got != pair["weights_sha256"]:
            raise RuntimeError("The %s weights fetched do not match the pinned hash; nothing was installed."
                               % pair["folder"])
        (part / MANIFEST).write_text(json.dumps({
            "repo": pair["repo"], "revision": pair["revision"], "weights_sha256": got, "source_language": iso,
            "target_language": "en", "licence": LICENCE_WORDS % pair.get("card_licence", "apache-2.0")}, indent=2))
        if final.exists():
            shutil.rmtree(final)
        part.rename(final)
    return final


def main(argv=None) -> int:
    wanted = list(argv if argv is not None else sys.argv[1:]) or sorted(PAIRS)
    unknown = [w for w in wanted if w not in PAIRS]
    if unknown:
        print("No pinned translation model for: %s. Known: %s." % (", ".join(unknown), ", ".join(sorted(PAIRS))))
        return 2
    for iso in wanted:
        path = install(iso)
        print("Installed %s to English (%s at %s) in %s" % (PAIRS[iso]["language"], PAIRS[iso]["repo"],
                                                          PAIRS[iso]["revision"], path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
