"""Minimal single-reviewer login (email + password -> signed bearer token)."""

from __future__ import annotations

import hashlib
import hmac
import logging
import threading
import time

from fastapi import APIRouter, Header, HTTPException, Request, Response

from app.config import settings
from app.ratelimit import limiter
from app.schemas import LoginRequest
from app.security import (
    create_reviewer_token,
    reviewer_token_expiry,
    verify_reviewer_token,
)

router = APIRouter(prefix="/api")
logger = logging.getLogger("flare.auth")

LOGIN_MAX_FAILURES = 5
LOGIN_FAILURE_WINDOW_SECONDS = 300
LOGIN_ATTEMPTS_PER_IP = 30
LOGIN_ATTEMPT_WINDOW_SECONDS = 300

_revoked_lock = threading.Lock()
_revoked_tokens: dict[str, float] = {}


def _token_key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _revoke_token(token: str, expires_at: float) -> None:
    now = time.time()
    with _revoked_lock:
        for key, expiry in list(_revoked_tokens.items()):
            if expiry < now:
                _revoked_tokens.pop(key, None)
        _revoked_tokens[_token_key(token)] = expires_at


def _is_revoked(token: str) -> bool:
    now = time.time()
    key = _token_key(token)
    with _revoked_lock:
        expiry = _revoked_tokens.get(key)
        if expiry is None:
            return False
        if expiry < now:
            _revoked_tokens.pop(key, None)
            return False
        return True


@router.post("/auth/login")
def login(body: LoginRequest, request: Request) -> dict:
    ip = request.client.host if request.client else "unknown"
    email = body.email.strip().lower()
    failure_keys = (f"login-fail-ip:{ip}", f"login-fail-email:{email}")
    blocked = any(
        limiter.too_many(key, LOGIN_MAX_FAILURES, LOGIN_FAILURE_WINDOW_SECONDS)
        for key in failure_keys
    )
    if blocked or not limiter.allow(
        f"login-attempt:{ip}", LOGIN_ATTEMPTS_PER_IP, LOGIN_ATTEMPT_WINDOW_SECONDS
    ):
        logger.warning("login blocked by rate limit ip=%s", ip)
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Please try again later.",
            headers={"Retry-After": str(LOGIN_FAILURE_WINDOW_SECONDS)},
        )

    email_ok = hmac.compare_digest(email, settings.reviewer_email.strip().lower())
    password_ok = hmac.compare_digest(body.password, settings.reviewer_password)
    if not (email_ok and password_ok):
        for key in failure_keys:
            limiter.record(key)
        logger.warning("failed reviewer login ip=%s", ip)
        raise HTTPException(status_code=401, detail="Invalid email or password")
    for key in failure_keys:
        limiter.clear(key)
    logger.info("reviewer login ok ip=%s", ip)
    token = create_reviewer_token(
        email, settings.reviewer_token_secret, settings.reviewer_token_ttl_seconds
    )
    return {"token": token, "email": email}


@router.post("/auth/logout", status_code=204)
def logout(authorization: str = Header(default="")) -> Response:
    if authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
        if verify_reviewer_token(token, settings.reviewer_token_secret) is not None:
            expires = reviewer_token_expiry(token, settings.reviewer_token_secret)
            _revoke_token(
                token,
                float(expires if expires is not None else time.time() + settings.reviewer_token_ttl_seconds),
            )
    return Response(status_code=204)


def require_reviewer(authorization: str = Header(default="")) -> str:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    token = authorization.removeprefix("Bearer ").strip()
    email = verify_reviewer_token(token, settings.reviewer_token_secret)
    if email is None or _is_revoked(token):
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return email
