"""Environment-driven settings (single reviewer, one Twilio number, one LLM)."""

from __future__ import annotations

import os
from dataclasses import dataclass

_DEV_REVIEWER_EMAIL = "reviewer@flare.local"
_DEV_REVIEWER_PASSWORD = "flare-dev-password"
_DEV_REVIEWER_TOKEN_SECRET = "dev-secret-change-me"
_DEV_CALLER_HASH_SECRET = "dev-caller-hash-secret-change-me"
_MIN_PROD_SECRET_LEN = 32


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    app_env: str
    database_url: str
    public_base_url: str
    twilio_account_sid: str
    twilio_auth_token: str
    twilio_phone_number: str
    twilio_tts_provider: str
    twilio_tts_voice: str
    validate_twilio_signature: bool
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    llm_timeout_seconds: float
    llm_mode: str
    elevenlabs_api_key: str
    elevenlabs_voice_id: str
    elevenlabs_tts_model: str
    elevenlabs_stt_model: str
    reviewer_email: str
    reviewer_password: str
    reviewer_token_secret: str
    reviewer_token_ttl_seconds: int
    caller_hash_secret: str
    data_retention_days: int
    related_similarity_threshold: float
    related_nearby_km: float
    welcome_greeting: str


def _validate_production(
    *,
    reviewer_email: str,
    reviewer_password: str,
    reviewer_token_secret: str,
    caller_hash_secret: str,
    twilio_auth_token: str,
    public_base_url: str,
) -> None:
    required = {
        "REVIEWER_EMAIL": reviewer_email,
        "REVIEWER_PASSWORD": reviewer_password,
        "REVIEWER_TOKEN_SECRET": reviewer_token_secret,
        "CALLER_HASH_SECRET": caller_hash_secret,
        "TWILIO_AUTH_TOKEN": twilio_auth_token,
        "PUBLIC_BASE_URL": public_base_url,
    }
    missing = [name for name, value in required.items() if not value.strip()]
    if missing:
        raise RuntimeError(
            "Production configuration is incomplete; set: " + ", ".join(sorted(missing))
        )
    weak = []
    if reviewer_password == _DEV_REVIEWER_PASSWORD:
        weak.append("REVIEWER_PASSWORD")
    if reviewer_token_secret == _DEV_REVIEWER_TOKEN_SECRET or len(reviewer_token_secret) < _MIN_PROD_SECRET_LEN:
        weak.append("REVIEWER_TOKEN_SECRET")
    if caller_hash_secret == _DEV_CALLER_HASH_SECRET or len(caller_hash_secret) < _MIN_PROD_SECRET_LEN:
        weak.append("CALLER_HASH_SECRET")
    if reviewer_token_secret == caller_hash_secret:
        weak.append("CALLER_HASH_SECRET (must differ from REVIEWER_TOKEN_SECRET)")
    if not public_base_url.startswith("https://"):
        weak.append("PUBLIC_BASE_URL (must be https://)")
    if weak:
        raise RuntimeError(
            "Production configuration uses insecure values; fix: " + ", ".join(sorted(weak))
        )


def load_settings() -> Settings:
    app_env = os.getenv("APP_ENV", "development").strip().lower() or "development"
    production = app_env != "development"

    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
    public_base_url = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
    reviewer_email = os.getenv("REVIEWER_EMAIL", "" if production else _DEV_REVIEWER_EMAIL)
    reviewer_password = os.getenv("REVIEWER_PASSWORD", "" if production else _DEV_REVIEWER_PASSWORD)
    reviewer_token_secret = os.getenv(
        "REVIEWER_TOKEN_SECRET", "" if production else _DEV_REVIEWER_TOKEN_SECRET
    )
    caller_hash_secret = os.getenv(
        "CALLER_HASH_SECRET", "" if production else _DEV_CALLER_HASH_SECRET
    )

    if production:
        _validate_production(
            reviewer_email=reviewer_email,
            reviewer_password=reviewer_password,
            reviewer_token_secret=reviewer_token_secret,
            caller_hash_secret=caller_hash_secret,
            twilio_auth_token=auth_token,
            public_base_url=public_base_url,
        )

    return Settings(
        app_env=app_env,
        database_url=os.getenv(
            "DATABASE_URL",
            "postgresql+psycopg://flare:flare_dev@127.0.0.1:55432/flare",
        ),
        public_base_url=public_base_url,
        twilio_account_sid=os.getenv("TWILIO_ACCOUNT_SID", ""),
        twilio_auth_token=auth_token,
        twilio_phone_number=os.getenv("TWILIO_PHONE_NUMBER", ""),
        # ElevenLabs "Siren" (natural, calm American voice) on the v4 model.
        twilio_tts_provider=os.getenv("TWILIO_TTS_PROVIDER", "ElevenLabs"),
        twilio_tts_voice=os.getenv("TWILIO_TTS_VOICE", "eXpIbVcVbLo8ZJQDlDnl-v4"),
        # Production always validates Twilio signatures; dev can opt out for the simulator.
        validate_twilio_signature=(
            True if production else _bool("TWILIO_VALIDATE_SIGNATURE", bool(auth_token))
        ),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
        llm_model=os.getenv("LLM_MODEL", "openai/gpt-oss-20b"),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "10")),
        llm_mode=os.getenv("LLM_MODE", "auto").strip().lower(),
        # Optional reviewer-side voice assistant (Scribe STT + Siren TTS). Disabled when empty.
        elevenlabs_api_key=os.getenv("ELEVENLABS_API_KEY", ""),
        elevenlabs_voice_id=os.getenv("ELEVENLABS_VOICE_ID", "eXpIbVcVbLo8ZJQDlDnl"),
        elevenlabs_tts_model=os.getenv("ELEVENLABS_TTS_MODEL", "eleven_flash_v2_5"),
        elevenlabs_stt_model=os.getenv("ELEVENLABS_STT_MODEL", "scribe_v2_realtime"),
        reviewer_email=reviewer_email,
        reviewer_password=reviewer_password,
        reviewer_token_secret=reviewer_token_secret,
        reviewer_token_ttl_seconds=int(os.getenv("REVIEWER_TOKEN_TTL_SECONDS", "7200")),
        caller_hash_secret=caller_hash_secret,
        data_retention_days=int(os.getenv("DATA_RETENTION_DAYS", "90")),
        related_similarity_threshold=float(os.getenv("RELATED_SIMILARITY_THRESHOLD", "0.30")),
        related_nearby_km=float(os.getenv("RELATED_NEARBY_KM", "25")),
        welcome_greeting=os.getenv("WELCOME_GREETING")
        or (
            "Hey there — I'm Flare, your environmental reporting AI assistant. "
            "What did you notice? I'll record it for human review. This isn't an emergency line."
        ),
    )


settings = load_settings()
