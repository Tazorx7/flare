"""Environment-driven settings (single reviewer, one Twilio number, one LLM)."""

from __future__ import annotations

import os
from dataclasses import dataclass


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
    reviewer_email: str
    reviewer_password: str
    reviewer_token_secret: str
    reviewer_token_ttl_seconds: int
    related_similarity_threshold: float
    related_nearby_km: float
    welcome_greeting: str


def load_settings() -> Settings:
    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
    return Settings(
        app_env=os.getenv("APP_ENV", "development"),
        database_url=os.getenv(
            "DATABASE_URL",
            "postgresql+psycopg://flare:flare_dev@127.0.0.1:55432/flare",
        ),
        public_base_url=os.getenv("PUBLIC_BASE_URL", "").rstrip("/"),
        twilio_account_sid=os.getenv("TWILIO_ACCOUNT_SID", ""),
        twilio_auth_token=auth_token,
        twilio_phone_number=os.getenv("TWILIO_PHONE_NUMBER", ""),
        # ElevenLabs "Siren" (natural, calm American voice) on the v4 model.
        twilio_tts_provider=os.getenv("TWILIO_TTS_PROVIDER", "ElevenLabs"),
        twilio_tts_voice=os.getenv("TWILIO_TTS_VOICE", "eXpIbVcVbLo8ZJQDlDnl-v4"),
        validate_twilio_signature=_bool("TWILIO_VALIDATE_SIGNATURE", bool(auth_token)),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_base_url=os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
        llm_model=os.getenv("LLM_MODEL", "openai/gpt-oss-20b"),
        llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "25")),
        llm_mode=os.getenv("LLM_MODE", "auto").strip().lower(),
        reviewer_email=os.getenv("REVIEWER_EMAIL", "reviewer@flare.local"),
        reviewer_password=os.getenv("REVIEWER_PASSWORD", "flare-dev-password"),
        reviewer_token_secret=os.getenv("REVIEWER_TOKEN_SECRET", "dev-secret-change-me"),
        reviewer_token_ttl_seconds=int(os.getenv("REVIEWER_TOKEN_TTL_SECONDS", "43200")),
        related_similarity_threshold=float(os.getenv("RELATED_SIMILARITY_THRESHOLD", "0.30")),
        related_nearby_km=float(os.getenv("RELATED_NEARBY_KM", "25")),
        welcome_greeting=os.getenv(
            "WELCOME_GREETING",
            "Hello, you've reached Flare. I'm an AI assistant that records environmental "
            "concerns for human review. This is not an emergency line. What have you observed?",
        ),
    )


settings = load_settings()
