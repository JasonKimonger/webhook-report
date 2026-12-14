"""HMAC-SHA256 webhook signatures with replay protection.

The sender signs f"{timestamp}.{raw_body}" with the shared secret and sends:
    X-Timestamp: <unix seconds>
    X-Signature: sha256=<hex digest>
"""

from __future__ import annotations

import hashlib
import hmac
import time


class SignatureError(Exception):
    pass


def sign(secret: str, timestamp: int | str, body: bytes) -> str:
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def verify(
    secret: str,
    timestamp: str | None,
    signature: str | None,
    body: bytes,
    max_skew: int = 300,
    now: float | None = None,
) -> None:
    if not timestamp or not signature:
        raise SignatureError("missing signature headers")
    try:
        ts = int(timestamp)
    except ValueError as e:
        raise SignatureError("bad timestamp") from e
    if abs((now if now is not None else time.time()) - ts) > max_skew:
        raise SignatureError("stale timestamp")
    if not hmac.compare_digest(sign(secret, ts, body), signature):
        raise SignatureError("bad signature")
