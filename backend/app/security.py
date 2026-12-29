"""Twilio signature validation (webhook + WebSocket) and reviewer tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time


def twilio_signature(url: str, params: dict[str, str] | None, auth_token: str) -> str:
    """Twilio's X-Twilio-Signature: HMAC-SHA1 over URL + sorted form params."""
    payload = url
    for key in sorted(params or {}):
        payload += key + params[key]
    digest = hmac.new(auth_token.encode(), payload.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def valid_twilio_signature(
    url: str, params: dict[str, str] | None, signature: str, auth_token: str
) -> bool:
    if not signature or not auth_token:
        return False
    expected = twilio_signature(url, params, auth_token)
    return hmac.compare_digest(expected, signature)


def create_reviewer_token(email: str, secret: str, ttl_seconds: int) -> str:
    expires = int(time.time()) + ttl_seconds
    payload = base64.urlsafe_b64encode(f"{email}|{expires}".encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_reviewer_token(token: str, secret: str) -> str | None:
    try:
        payload, sig = token.split(".", 1)
    except ValueError:
        return None
    expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        padded = payload + "=" * (-len(payload) % 4)
        email, expires = base64.urlsafe_b64decode(padded).decode().rsplit("|", 1)
        if int(expires) < int(time.time()):
            return None
        return email
    except Exception:
        return None


def hash_caller(phone: str | None, secret: str) -> str | None:
    """Pseudonymous caller id; never store the raw number."""
    if not phone:
        return None
    return hmac.new(secret.encode(), phone.encode(), hashlib.sha256).hexdigest()[:24]
