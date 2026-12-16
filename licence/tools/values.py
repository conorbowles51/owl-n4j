"""Writes the public values a shipped image is built with: public keys, the server's certificate and its address.

  sudo python3 licence/tools/values.py --url https://ADDRESS:8443 --out values.json
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
from store import load_key  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--url", required=True)
parser.add_argument("--out", type=Path, required=True)
parser.add_argument("--keys", type=Path, default=Path("/root/.config/loupe-licence"))
args = parser.parse_args()
public = {}
for name in ("licence", "release"):
    _, key_id, value = load_key(str(args.keys / f"{name}.key"))
    public[name] = {key_id: value}
args.out.write_text(json.dumps({"LICENCE_KEYS": public["licence"], "RELEASE_KEYS": public["release"], "SERVER_URL": args.url,
                                "SERVER_CERT": (args.keys / "tls.crt").read_text()}, indent=1))
