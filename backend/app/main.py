from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from app.api import auth, incidents, voice
from app.config import settings
from app.voice import relay, twilio

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

_DOCS_ENABLED = settings.app_env == "development"
app = FastAPI(
    title="Flare",
    version="0.1.0",
    docs_url="/docs" if _DOCS_ENABLED else None,
    redoc_url=None,
    openapi_url="/openapi.json" if _DOCS_ENABLED else None,
)
app.include_router(twilio.router)
app.include_router(relay.router)
app.include_router(auth.router)
app.include_router(incidents.router)
app.include_router(voice.router)


def _content_security_policy() -> str:
    connect_src = "'self'"
    if settings.elevenlabs_api_key.strip():
        connect_src += " https://api.elevenlabs.io wss://api.elevenlabs.io"
    return (
        "default-src 'self'; "
        "script-src 'self'; "
        "worker-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com; "
        "img-src 'self' data:; "
        "media-src 'self' blob:; "
        f"connect-src {connect_src}; "
        "base-uri 'self'; "
        "form-action 'self'; "
        "frame-ancestors 'none'"
    )


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("Content-Security-Policy", _content_security_policy())
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(self), geolocation=()"
    )
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if request.url.scheme == "https" or proto == "https":
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    return response


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# Built reviewer UI is served at /review (HashRouter-style state, no server routing needed).
_frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _frontend_dist.is_dir():
    app.mount("/review", StaticFiles(directory=str(_frontend_dist), html=True), name="review")
