"""Reviewer voice-assist endpoints: status, single-use Scribe token and Siren TTS."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.auth import require_reviewer
from app.config import settings
from app.ratelimit import limiter
from app.schemas import SpeakRequest
from app.voice import elevenlabs

router = APIRouter(prefix="/api/voice", dependencies=[Depends(require_reviewer)])

SCRIBE_TOKEN_LIMIT = 20
SCRIBE_TOKEN_WINDOW_SECONDS = 60
SPEAK_LIMIT = 15
SPEAK_WINDOW_SECONDS = 60


def _require_voice() -> None:
    if not elevenlabs.is_configured():
        raise HTTPException(
            status_code=503,
            detail="Voice service is not configured on this server.",
        )


def _rate_limit(key: str, limit: int, window_seconds: int) -> None:
    if not limiter.allow(key, limit, window_seconds):
        raise HTTPException(
            status_code=429,
            detail="Too many voice requests. Please wait a moment.",
            headers={"Retry-After": str(window_seconds)},
        )


@router.get("/status")
def status_route() -> dict:
    return {
        "enabled": elevenlabs.is_configured(),
        "voice": "Siren",
        "tts_model": settings.elevenlabs_tts_model,
        "stt_model": settings.elevenlabs_stt_model,
    }


@router.post("/scribe-token")
async def scribe_token_route(
    response: Response, reviewer: str = Depends(require_reviewer)
) -> dict:
    _require_voice()
    _rate_limit(f"voice-scribe:{reviewer}", SCRIBE_TOKEN_LIMIT, SCRIBE_TOKEN_WINDOW_SECONDS)
    try:
        token = await elevenlabs.create_scribe_token()
    except elevenlabs.ElevenLabsError as exc:
        raise HTTPException(
            status_code=502, detail="Voice transcription is temporarily unavailable."
        ) from exc
    response.headers["Cache-Control"] = "no-store"
    return {"token": token}


@router.post("/speak")
async def speak_route(
    payload: SpeakRequest, reviewer: str = Depends(require_reviewer)
) -> Response:
    _require_voice()
    _rate_limit(f"voice-speak:{reviewer}", SPEAK_LIMIT, SPEAK_WINDOW_SECONDS)
    text = " ".join(payload.text.split())
    if not text:
        raise HTTPException(status_code=422, detail="Text is required")
    try:
        audio = await elevenlabs.synthesize_speech(text)
    except elevenlabs.ElevenLabsError as exc:
        raise HTTPException(
            status_code=502, detail="Voice playback is temporarily unavailable."
        ) from exc
    return Response(
        content=audio,
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-store"},
    )
