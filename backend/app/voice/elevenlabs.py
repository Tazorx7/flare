"""Server-side ElevenLabs helpers for the reviewer voice assistant (Scribe + Siren TTS)."""

from __future__ import annotations

import hashlib
import logging
from collections import OrderedDict
from threading import Lock
from urllib.parse import quote

import httpx

from app.config import settings

logger = logging.getLogger("flare.elevenlabs")

API_BASE = "https://api.elevenlabs.io"
TIMEOUT_SECONDS = 20.0
_AUDIO_CACHE_MAX_ITEMS = 64
_audio_cache: OrderedDict[str, bytes] = OrderedDict()
_audio_cache_lock = Lock()


class ElevenLabsError(RuntimeError):
    """Upstream ElevenLabs failure (message is safe to log, not to show users)."""


def is_configured() -> bool:
    return bool(settings.elevenlabs_api_key.strip())


def _headers() -> dict[str, str]:
    return {"xi-api-key": settings.elevenlabs_api_key.strip()}


async def _post(
    path: str,
    *,
    json_body: dict | None = None,
    params: dict[str, str] | None = None,
    timeout: float = TIMEOUT_SECONDS,
) -> httpx.Response:
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            return await client.post(
                f"{API_BASE}{path}",
                headers=_headers(),
                json=json_body,
                params=params,
            )
    except httpx.HTTPError as exc:
        raise ElevenLabsError(f"elevenlabs request failed: {exc.__class__.__name__}") from exc


async def create_scribe_token() -> str:
    """Create a single-use realtime Scribe token (never expose the API key to browsers)."""
    response = await _post("/v1/single-use-token/realtime_scribe")
    if response.status_code >= 400:
        logger.warning("elevenlabs scribe token failed status=%s", response.status_code)
        raise ElevenLabsError("scribe token request failed")
    try:
        token = response.json().get("token")
    except ValueError as exc:
        raise ElevenLabsError("scribe token response was not JSON") from exc
    if not isinstance(token, str) or not token:
        raise ElevenLabsError("scribe token response missing token")
    return token


def _audio_cache_key(text: str, voice_id: str) -> str:
    raw = f"{voice_id}\x00{settings.elevenlabs_tts_model}\x00{text}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cached_audio(key: str) -> bytes | None:
    with _audio_cache_lock:
        audio = _audio_cache.get(key)
        if audio is not None:
            _audio_cache.move_to_end(key)
        return audio


def _store_audio(key: str, audio: bytes) -> None:
    with _audio_cache_lock:
        _audio_cache[key] = audio
        _audio_cache.move_to_end(key)
        while len(_audio_cache) > _AUDIO_CACHE_MAX_ITEMS:
            _audio_cache.popitem(last=False)


async def synthesize_speech(text: str) -> bytes:
    """Render text with the configured voice (Siren by default) as MP3 audio."""
    # shortcut: in-process LRU cache, cleared on restart; move to shared storage
    # if running multiple API workers or needing audio across deploys.
    voice_id = settings.elevenlabs_voice_id.strip()
    cache_key = _audio_cache_key(text, voice_id)
    cached = _cached_audio(cache_key)
    if cached is not None:
        return cached

    encoded_voice = quote(voice_id, safe="")
    response = await _post(
        f"/v1/text-to-speech/{encoded_voice}",
        json_body={"text": text, "model_id": settings.elevenlabs_tts_model},
        params={"output_format": "mp3_44100_128"},
    )
    if response.status_code >= 400:
        logger.warning("elevenlabs tts failed status=%s", response.status_code)
        raise ElevenLabsError("speech synthesis failed")
    audio = response.content
    if not audio:
        raise ElevenLabsError("speech synthesis returned empty audio")
    _store_audio(cache_key, audio)
    return audio
