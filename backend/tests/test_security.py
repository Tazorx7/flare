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
