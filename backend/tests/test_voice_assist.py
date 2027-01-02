import asyncio

import httpx

from app.config import settings
from app.reviewer_assist import MAX_CONTEXT_CHARS, build_context
from app.voice import elevenlabs


def _incident_payload(**overrides):
    payload = {
        "category": "water_pollution",
        "description": "River water turned brown near the bridge",
        "location_text": "Dunkwa",
        "ongoing_status": "ongoing",
    }
    payload.update(overrides)
    return payload


def _create_incident(client, auth_headers, **overrides):
    response = client.post(
        "/api/incidents", json=_incident_payload(**overrides), headers=auth_headers
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_voice_status_is_gated_and_never_leaks_key(client, auth_headers, monkeypatch):
    assert client.get("/api/voice/status").status_code == 401

    monkeypatch.setattr(settings, "elevenlabs_api_key", "")
    disabled = client.get("/api/voice/status", headers=auth_headers)
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False
    assert disabled.json()["voice"] == "Siren"

    monkeypatch.setattr(settings, "elevenlabs_api_key", "xi-super-secret-key")
    enabled = client.get("/api/voice/status", headers=auth_headers)
    assert enabled.status_code == 200
    assert enabled.json()["enabled"] is True
    assert "xi-super-secret-key" not in enabled.text


def test_security_headers_allow_mic_and_conditionally_elevenlabs(client, monkeypatch):
    monkeypatch.setattr(settings, "elevenlabs_api_key", "")
    plain = client.get("/health")
    assert "microphone=(self)" in plain.headers["permissions-policy"]
    assert "elevenlabs" not in plain.headers["content-security-policy"]
    assert "media-src 'self' blob:" in plain.headers["content-security-policy"]

    monkeypatch.setattr(settings, "elevenlabs_api_key", "xi-key")
    voice = client.get("/health")
    csp = voice.headers["content-security-policy"]
    assert "https://api.elevenlabs.io" in csp
    assert "wss://api.elevenlabs.io" in csp


def test_scribe_token_endpoint(client, auth_headers, monkeypatch):
    assert client.post("/api/voice/scribe-token").status_code == 401

    monkeypatch.setattr(settings, "elevenlabs_api_key", "")
    assert client.post("/api/voice/scribe-token", headers=auth_headers).status_code == 503

    monkeypatch.setattr(settings, "elevenlabs_api_key", "xi-key")

    async def fake_token():
        return "single-use-token"

    monkeypatch.setattr(elevenlabs, "create_scribe_token", fake_token)
    ok = client.post("/api/voice/scribe-token", headers=auth_headers)
    assert ok.status_code == 200
    assert ok.json() == {"token": "single-use-token"}
    assert ok.headers["cache-control"] == "no-store"

    async def failing_token():
        raise elevenlabs.ElevenLabsError("boom")

    monkeypatch.setattr(elevenlabs, "create_scribe_token", failing_token)
    assert client.post("/api/voice/scribe-token", headers=auth_headers).status_code == 502


def test_scribe_token_rate_limited(client, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "elevenlabs_api_key", "xi-key")

    async def fake_token():
        return "tok"

    monkeypatch.setattr(elevenlabs, "create_scribe_token", fake_token)
    for _ in range(20):
        assert client.post("/api/voice/scribe-token", headers=auth_headers).status_code == 200
    blocked = client.post("/api/voice/scribe-token", headers=auth_headers)
    assert blocked.status_code == 429
    assert "retry-after" in blocked.headers


def test_speak_endpoint(client, auth_headers, monkeypatch):
    assert client.post("/api/voice/speak", json={"text": "hello"}).status_code == 401

    monkeypatch.setattr(settings, "elevenlabs_api_key", "")
    assert (
        client.post("/api/voice/speak", json={"text": "hello"}, headers=auth_headers).status_code
        == 503
    )

    monkeypatch.setattr(settings, "elevenlabs_api_key", "xi-key")
    assert (
        client.post("/api/voice/speak", json={"text": ""}, headers=auth_headers).status_code
        == 422
    )
    assert (
        client.post("/api/voice/speak", json={"text": "   "}, headers=auth_headers).status_code
        == 422
    )
    assert (
        client.post("/api/voice/speak", json={"text": "x" * 1201}, headers=auth_headers).status_code
        == 422
    )

    async def fake_speech(text):
        return b"ID3fake-mp3"

    monkeypatch.setattr(elevenlabs, "synthesize_speech", fake_speech)
    ok = client.post("/api/voice/speak", json={"text": "Summary text"}, headers=auth_headers)
    assert ok.status_code == 200
    assert ok.content == b"ID3fake-mp3"
    assert ok.headers["content-type"] == "audio/mpeg"
    assert ok.headers["cache-control"] == "no-store"

    async def failing_speech(text):
        raise elevenlabs.ElevenLabsError("boom")

    monkeypatch.setattr(elevenlabs, "synthesize_speech", failing_speech)
    assert (
        client.post("/api/voice/speak", json={"text": "hi"}, headers=auth_headers).status_code
        == 502
    )


def test_synthesize_speech_caches_audio_and_respects_voice(monkeypatch):
    calls: list[str] = []

    async def fake_post(path, **kwargs):
        text = kwargs["json_body"]["text"]
        calls.append(text)
        return httpx.Response(200, content=("mp3-" + text).encode())

    monkeypatch.setattr(elevenlabs, "_post", fake_post)
    monkeypatch.setattr(settings, "elevenlabs_voice_id", "voice-a")
    monkeypatch.setattr(settings, "elevenlabs_tts_model", "test-model")
    elevenlabs._audio_cache.clear()
    try:
        first = asyncio.run(elevenlabs.synthesize_speech("hello"))
        second = asyncio.run(elevenlabs.synthesize_speech("hello"))
        other = asyncio.run(elevenlabs.synthesize_speech("other"))
        assert first == second == b"mp3-hello"
        assert other == b"mp3-other"
        assert calls == ["hello", "other"]

        monkeypatch.setattr(settings, "elevenlabs_voice_id", "voice-b")
        other_voice = asyncio.run(elevenlabs.synthesize_speech("hello"))
        assert other_voice == b"mp3-hello"
        assert calls == ["hello", "other", "hello"]
    finally:
        elevenlabs._audio_cache.clear()


def test_assist_summary_and_correlate_are_read_only(client, auth_headers):
    assert (
        client.post(
            "/api/incidents/00000000-0000-0000-0000-000000000000/assist",
            json={"mode": "summary"},
        ).status_code
        == 401
    )

    first = _create_incident(client, auth_headers)
    first_id = first["id"]
    summary = client.post(
        f"/api/incidents/{first_id}/assist", json={"mode": "summary"}, headers=auth_headers
    )
    assert summary.status_code == 200
    assert summary.json()["mode"] == "summary"
    text = summary.json()["answer"]
    assert first["reference"] in text
    assert "brown near the bridge" in text
    assert "Transcript has 0 turns." in text

    no_related = client.post(
        f"/api/incidents/{first_id}/assist", json={"mode": "correlate"}, headers=auth_headers
    )
    assert no_related.status_code == 200
    assert "No related reports" in no_related.json()["answer"]
    assert "never merged" in no_related.json()["answer"]

    second = _create_incident(
        client,
        auth_headers,
        description="Brown river water near the bridge again",
        location_text="Dunkwa",
    )
    related = client.post(
        f"/api/incidents/{second['id']}/assist", json={"mode": "correlate"}, headers=auth_headers
    ).json()["answer"]
    assert first["reference"] in related
    assert "never merged" in related

    detail = client.get(f"/api/incidents/{first_id}", headers=auth_headers).json()
    assert detail["status"] == "PENDING_REVIEW"
    assert detail["review_actions"] == []
    assert detail["review_note"] is None

    assert (
        client.post(
            "/api/incidents/00000000-0000-0000-0000-000000000000/assist",
            json={"mode": "summary"},
            headers=auth_headers,
        ).status_code
        == 404
    )


def test_assist_summary_uses_llm_and_falls_back(client, auth_headers, monkeypatch):
    incident = _create_incident(client, auth_headers)
    incident_id = incident["id"]
    monkeypatch.setattr(settings, "llm_api_key", "test-llm-key")
    monkeypatch.setattr(settings, "llm_mode", "auto")
    captured: dict = {}

    async def fake_complete(messages):
        captured["messages"] = messages
        return "Siren summary from Groq."

    monkeypatch.setattr("app.reviewer_assist._complete", fake_complete)
    summary = client.post(
        f"/api/incidents/{incident_id}/assist", json={"mode": "summary"}, headers=auth_headers
    )
    assert summary.status_code == 200
    assert summary.json()["answer"] == "Siren summary from Groq."
    assert incident["reference"] in captured["messages"][1]["content"]
    assert "Summarize this report" in captured["messages"][1]["content"]
    assert "Never verify, reject" in captured["messages"][0]["content"]

    async def failing_complete(messages):
        raise RuntimeError("llm down")

    monkeypatch.setattr("app.reviewer_assist._complete", failing_complete)
    fallback = client.post(
        f"/api/incidents/{incident_id}/assist", json={"mode": "summary"}, headers=auth_headers
    )
    assert fallback.status_code == 200
    answer = fallback.json()["answer"]
    assert incident["reference"] in answer
    assert "brown near the bridge" in answer

    detail = client.get(f"/api/incidents/{incident_id}", headers=auth_headers).json()
    assert detail["status"] == "PENDING_REVIEW"
    assert detail["review_actions"] == []


def test_assist_question_validation_and_llm_path(client, auth_headers, monkeypatch):
    incident = _create_incident(client, auth_headers)
    incident_id = incident["id"]

    # Question mode requires a question.
    missing = client.post(
        f"/api/incidents/{incident_id}/assist", json={"mode": "question"}, headers=auth_headers
    )
    assert missing.status_code == 422
    too_long = client.post(
        f"/api/incidents/{incident_id}/assist",
        json={"mode": "question", "question": "x" * 501},
        headers=auth_headers,
    )
    assert too_long.status_code == 422

    # Without an LLM key the assistant answers with guidance instead of failing.
    monkeypatch.setattr(settings, "llm_api_key", "")
    monkeypatch.setattr(settings, "llm_mode", "auto")
    guidance = client.post(
        f"/api/incidents/{incident_id}/assist",
        json={"mode": "question", "question": "What happened?"},
        headers=auth_headers,
    )
    assert guidance.status_code == 200
    assert "not configured" in guidance.json()["answer"]

    # With an LLM key, answer_question grounds the prompt in the report context.
    monkeypatch.setattr(settings, "llm_api_key", "test-llm-key")
    captured: dict = {}

    async def fake_complete(messages):
        captured["messages"] = messages
        return "The caller reported brown river water near the bridge."

    monkeypatch.setattr("app.reviewer_assist._complete", fake_complete)
    answered = client.post(
        f"/api/incidents/{incident_id}/assist",
        json={"mode": "question", "question": "What colour was the water?"},
        headers=auth_headers,
    )
    assert answered.status_code == 200
    assert "brown river water" in answered.json()["answer"]
    system = captured["messages"][0]["content"]
    assert "Never verify, reject" in system
    user = captured["messages"][1]["content"]
    assert "What colour was the water?" in user
    assert incident["reference"] in user

    async def failing_complete(messages):
        raise RuntimeError("llm down")

    monkeypatch.setattr("app.reviewer_assist._complete", failing_complete)
    fallback = client.post(
        f"/api/incidents/{incident_id}/assist",
        json={"mode": "question", "question": "Anything else?"},
        headers=auth_headers,
    )
    assert fallback.status_code == 200
    assert "couldn't reach the AI model" in fallback.json()["answer"]

    detail = client.get(f"/api/incidents/{incident_id}", headers=auth_headers).json()
    assert detail["status"] == "PENDING_REVIEW"
    assert detail["review_actions"] == []


def test_build_context_is_bounded():
    detail = {
        "reference": "FL-2026-0001",
        "description": "Desc",
        "transcript": [
            {"role": "user", "text": "x" * 1000, "at": "2026-01-01T00:00:00+00:00"}
            for _ in range(100)
        ],
    }
    encoded = build_context(detail, [])
    assert len(encoded) <= MAX_CONTEXT_CHARS
    assert "FL-2026-0001" in encoded
