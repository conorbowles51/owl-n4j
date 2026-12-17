"""Looks inside saved images for anything that must not ship. Reads every layer, not only the final files: a file deleted
in a later layer is still in the image.

  check_images.py FILE.tar [FILE.tar ...]        exit code 1 when anything is found

Looked for: our code as source (.py, .ts, .tsx, source maps), version history, tests of ours, notes, environment files,
private keys, and anything in the build's recorded commands or settings that looks like a secret.
"""
from __future__ import annotations

import json
import re
import sys
import tarfile

OURS = re.compile(r"^(srv/loupe/|srv/web/|app/|backend/|shared/|opt/app/)")
OPEN_STUBS = ("loupe_licence/__init__.py", "loupe_licence/__main__.py", "loupe_licence/points/__init__.py")
# The example certificate key Debian puts in the official Postgres image: public, the same for everybody, used by nothing.
KNOWN = {"etc/ssl/private/ssl-cert-snakeoil.key"}
KEY = re.compile(rb"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----\s*[A-Za-z0-9+/=\s]{40}")
SECRET = re.compile(r"(?i)(sk-[a-z0-9]{20,}|AKIA[0-9A-Z]{16}|(?:password|secret|api_key|token)\s*=\s*[^\s$\"']{12,})")


def faults_of(path: str) -> str | None:
    name = path.rsplit("/", 1)[-1]
    if re.search(r"(^|/)\.git(/|$)", path):
        return "version history"
    if name.startswith(".env"):
        return "environment file"
    if not OURS.match(path):
        return None
    if name.endswith(".py") and not path.endswith(OPEN_STUBS):
        return "source"
    if path.startswith("srv/web/docs/") and name.endswith(".md"):
        return None  # the guides the product shows its user
    if re.search(r"\.(ts|tsx|map|c|pyx|md|ipynb|sh)$", name):
        return "source, map or note"
    if re.search(r"(^|/)(tests?|benchmarks|node_modules)/", path):
        return "tests or tooling"
    if re.search(r"\.(pem|key|p12)$", name):
        return "key file"
    return None


def check(file: str) -> tuple[int, int, list[str]]:
    found, count, size = [], 0, 0
    with tarfile.open(file) as image:
        manifest = json.load(image.extractfile("manifest.json"))[0]
        config = json.load(image.extractfile(manifest["Config"]))
        told = json.dumps([config.get("config", {}).get("Env"), config.get("config", {}).get("Labels"),
                           [step.get("created_by") for step in config.get("history", [])]])
        found += [f"build record: {match[0][:30]}..." for match in SECRET.findall(told)]
        for layer in manifest["Layers"]:
            with tarfile.open(fileobj=image.extractfile(layer), mode="r|*") as files:
                for item in files:
                    path = item.name.lstrip("./")
                    if not item.isfile():
                        continue
                    count, size = count + 1, size + item.size
                    if fault := faults_of(path):
                        found.append(f"{fault}: {path}")
                    elif item.size < 200_000:
                        if path not in KNOWN and KEY.search(files.extractfile(item).read()):
                            found.append(f"private key: {path}")
    return count, size, found


def main() -> int:
    bad = 0
    for file in sys.argv[1:]:
        count, size, found = check(file)
        print(f"{file}: {count} files in all layers, {size / 1e9:.2f} GB unpacked, {len(found)} faults")
        for line in found[:40]:
            print("  " + line)
        bad += bool(found)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
