"""Check a built set with The Sleuth Kit, without using anything the build believed.

  python3 verify.py --set DIR [--e01]

Every placed file must be listed at its path, be deleted or not as planned, and give back its exact bytes. The raw
images must match SHA256SUMS and, with --e01, the E01s must verify and hold the same media.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

START = "2048"


def out(*cmd):
    return subprocess.run([str(c) for c in cmd], capture_output=True, check=True).stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", required=True)
    ap.add_argument("--e01", action="store_true")
    a = ap.parse_args()
    root = pathlib.Path(a.set)
    key = json.loads((root / "answer-key.json").read_text())
    files = [json.loads(l) for l in open(root / "files.jsonl")]
    bad = []
    for drive, image in key["images"].items():
        raw = root / image["file"]
        with open(raw, "rb") as fh:
            if hashlib.file_digest(fh, "sha256").hexdigest() != image["sha256"]:
                bad.append(f"{raw.name}: hash differs from the key")
        if a.e01:
            text = out("ewfverify", "-d", "sha256", root / image["e01"]).decode()
            if image["sha256"] not in text or "SUCCESS" not in text:
                bad.append(f"{image['e01']}: does not verify")
        listed = {}
        for line in out("fls", "-r", "-p", "-o", START, raw).decode(errors="replace").splitlines():
            m = re.match(r"\S+ (\* )?([\d-]+)(\(realloc\))?:\t(.*)", line)
            if m:
                listed.setdefault(m[4], []).append((bool(m[1]), m[2]))
        mine = [f for f in files if f["drive"] == drive]
        work = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR", root))
        out("tsk_recover", "-a", "-o", START, raw, work.name)         # every file still there, in one pass
        def same(path):
            with open(path, "rb") as fh:
                return hashlib.file_digest(fh, "sha256").hexdigest()
        for f in mine:
            hits = [addr for gone, addr in listed.get(f["path"], []) if gone == bool(f["deleted"])]
            if not hits:
                bad.append(f"{drive}: not listed: {f['path']}")
            elif not f["deleted"]:
                if same(pathlib.Path(work.name) / f["path"]) != f["sha256"]:
                    bad.append(f"{drive}: other bytes: {f['path']}")
            elif not any(hashlib.sha256(out("icat", "-r", "-o", START, raw, h)).hexdigest() == f["sha256"] for h in hits):
                bad.append(f"{drive}: other bytes: {f['path']}")
        print(f"{drive}: {len(mine)} files placed, {sum(bool(f['deleted']) for f in mine)} of them deleted; checked each by path and SHA-256", flush=True)
    items = {f["item"] for f in files if f["item"]}
    print(f"{len(bad)} problems" + "".join("\n  " + b for b in bad[:40]))
    print(f"items with a file of their own: {len(items)}; the others lie inside a mailbox, chat, history or archive")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
