"""Twilio signature validation (webhook + WebSocket) and reviewer tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import time

_CALL_SID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")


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


def valid_call_sid(value: str | None) -> bool:
    return isinstance(value, str) and bool(_CALL_SID_RE.fullmatch(value))


def issue_relay_token(call_sid: str, secret: str, ttl_seconds: int = 300) -> str:
    """Short-lived per-call token embedded in the ConversationRelay WebSocket URL."""
    expires = int(time.time()) + ttl_seconds
    payload = base64.urlsafe_b64encode(f"{call_sid}|{expires}".encode()).decode().rstrip("=")
    sig = hmac.new(secret.encode(), b"relay:" + payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_relay_token(token: str, secret: str) -> str | None:
    if not token or not secret:
        return None
    try:
        payload, sig = token.split(".", 1)
    except ValueError:
        return None
    expected = hmac.new(secret.encode(), b"relay:" + payload.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        padded = payload + "=" * (-len(payload) % 4)
        call_sid, expires = base64.urlsafe_b64decode(padded).decode().rsplit("|", 1)
        if int(expires) < int(time.time()):
            return None
        return call_sid if valid_call_sid(call_sid) else None
    except Exception:
        return None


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


def reviewer_token_expiry(token: str, secret: str) -> int | None:
    """Return the expiry timestamp of a valid reviewer token, else None."""
    if verify_reviewer_token(token, secret) is None:
        return None
    try:
        payload = token.split(".", 1)[0]
        padded = payload + "=" * (-len(payload) % 4)
        _, expires = base64.urlsafe_b64decode(padded).decode().rsplit("|", 1)
        return int(expires)
    except Exception:
        return None


def hash_caller(phone: str | None, secret: str) -> str | None:
    """Pseudonymous caller id; never store the raw number."""
    if not phone:
        return None
    return hmac.new(secret.encode(), phone.encode(), hashlib.sha256).hexdigest()[:24]
