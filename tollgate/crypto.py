"""Signed lease tokens and hash-chained receipt utilities."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
from typing import Any, Dict, Tuple


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sign_lease_token(payload: Dict[str, Any], secret: str) -> str:
    """Mint a compact signed lease token: tg1.<base64url_payload>.<base64url_hmac>."""
    body = _b64u_encode(canonical_json(payload).encode("utf-8"))
    sig = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    return f"tg1.{body}.{_b64u_encode(sig)}"


def verify_lease_token(token: str, secret: str) -> Tuple[bool, Dict[str, Any], str]:
    """Verify token structure and HMAC signature without trusting unparsed fields."""
    if not token or not isinstance(token, str):
        return False, {}, "missing_token"
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != "tg1":
        return False, {}, "malformed_token"
    _, body, sig_b64 = parts
    expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
    try:
        provided = _b64u_decode(sig_b64)
    except Exception:
        return False, {}, "malformed_signature"
    if not hmac.compare_digest(expected, provided):
        return False, {}, "invalid_signature"
    try:
        payload = json.loads(_b64u_decode(body).decode("utf-8"))
    except Exception:
        return False, {}, "malformed_payload"
    if not isinstance(payload, dict) or "lease_id" not in payload:
        return False, {}, "invalid_claims"
    return True, payload, ""


def compute_receipt_hash(prev_hash: str, entry: Dict[str, Any]) -> str:
    """Link each audit record to the preceding entry hash."""
    material = f"{prev_hash}|{canonical_json(entry)}"
    return sha256_hex(material)


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"
