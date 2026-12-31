from app.security import (
    create_reviewer_token,
    twilio_signature,
    valid_twilio_signature,
    verify_reviewer_token,
)


def test_twilio_signature_roundtrip_and_tamper():
    url = "https://flare.example.com/twilio/voice"
    params = {"CallSid": "CA123", "From": "+15005550006", "To": "+15005550001"}
    signature = twilio_signature(url, params, "auth-token")
    assert valid_twilio_signature(url, params, signature, "auth-token")
    assert not valid_twilio_signature(url, params, signature, "wrong-token")
    assert not valid_twilio_signature(url, {**params, "From": "+15005550007"}, signature, "auth-token")
    assert not valid_twilio_signature(url, params, "", "auth-token")


def test_reviewer_token_roundtrip_tamper_expiry():
    token = create_reviewer_token("fl@example.com", "secret", 60)
    assert verify_reviewer_token(token, "secret") == "fl@example.com"
    assert verify_reviewer_token(token, "other-secret") is None
    assert verify_reviewer_token(token + "x", "secret") is None
    expired = create_reviewer_token("fl@example.com", "secret", -5)
    assert verify_reviewer_token(expired, "secret") is None
    assert verify_reviewer_token("garbage", "secret") is None


def test_relay_token_roundtrip_tamper_expiry_and_call_sid():
    from app.security import issue_relay_token, verify_relay_token

    token = issue_relay_token("CA-abc_123", "secret", 60)
    assert verify_relay_token(token, "secret") == "CA-abc_123"
    assert verify_relay_token(token, "other-secret") is None
    assert verify_relay_token(token + "x", "secret") is None
    assert verify_relay_token(issue_relay_token("CA-abc", "secret", -5), "secret") is None
    assert verify_relay_token(issue_relay_token("bad sid!", "secret", 60), "secret") is None


def test_production_config_fails_closed(monkeypatch):
    import pytest

    from app.config import load_settings

    monkeypatch.setenv("APP_ENV", "production")
    for name in (
        "REVIEWER_EMAIL",
        "REVIEWER_PASSWORD",
        "REVIEWER_TOKEN_SECRET",
        "CALLER_HASH_SECRET",
        "TWILIO_AUTH_TOKEN",
        "PUBLIC_BASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError):
        load_settings()

    monkeypatch.setenv("REVIEWER_EMAIL", "reviewer@example.com")
    monkeypatch.setenv("REVIEWER_PASSWORD", "a-strong-password")
    monkeypatch.setenv("REVIEWER_TOKEN_SECRET", "a" * 32)
    monkeypatch.setenv("CALLER_HASH_SECRET", "b" * 32)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "c" * 32)
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://flare.example.com")
    monkeypatch.setenv("TWILIO_VALIDATE_SIGNATURE", "false")
    production = load_settings()
    assert production.validate_twilio_signature is True

    monkeypatch.setenv("REVIEWER_PASSWORD", "flare-dev-password")
    with pytest.raises(RuntimeError):
        load_settings()
    monkeypatch.setenv("REVIEWER_PASSWORD", "a-strong-password")
    monkeypatch.setenv("CALLER_HASH_SECRET", "a" * 32)  # same as token secret
    with pytest.raises(RuntimeError):
        load_settings()
