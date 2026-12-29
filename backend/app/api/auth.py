"""Minimal single-reviewer login (email + password -> signed bearer token)."""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Header, HTTPException

from app.config import settings
from app.schemas import LoginRequest
from app.security import create_reviewer_token, verify_reviewer_token

router = APIRouter(prefix="/api")


@router.post("/auth/login")
def login(body: LoginRequest) -> dict:
    email_ok = hmac.compare_digest(
        body.email.strip().lower(), settings.reviewer_email.strip().lower()
    )
    password_ok = hmac.compare_digest(body.password, settings.reviewer_password)
    if not (email_ok and password_ok):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = create_reviewer_token(
        body.email.strip().lower(), settings.reviewer_token_secret, settings.reviewer_token_ttl_seconds
    )
    return {"token": token, "email": body.email.strip().lower()}


def require_reviewer(authorization: str = Header(default="")) -> str:
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    email = verify_reviewer_token(
        authorization.removeprefix("Bearer ").strip(), settings.reviewer_token_secret
    )
    if email is None:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    return email
