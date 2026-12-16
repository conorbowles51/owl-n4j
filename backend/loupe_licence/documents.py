"""Signed documents: canonical JSON under an Ed25519 signature that also covers the document's type."""
import base64
import json


def canonical(kind: str, body: dict) -> bytes:
    return (kind + "\n" + json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)).encode()


def sign(kind: str, body: dict, private_key, key_id: str) -> dict:
    return {"body": body, "key_id": key_id,
            "signature": base64.b64encode(private_key.sign(canonical(kind, body))).decode()}
