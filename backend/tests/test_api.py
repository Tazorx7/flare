from app.config import settings
from app.security import twilio_signature


def _incident_payload(**overrides):
    payload = {
        "category": "water_pollution",
        "description": "River water turned brown near the bridge",
        "location_text": "Dunkwa",
        "ongoing_status": "ongoing",
    }
    payload.update(overrides)
    return payload


def test_login_and_auth_required(client, auth_headers):
    assert client.get("/api/incidents").status_code == 401
    assert client.get("/api/incidents", headers={"Authorization": "Bearer junk"}).status_code == 401

    bad = client.post("/api/auth/login", json={"email": "reviewer@test.local", "password": "nope"})
    assert bad.status_code == 401

    good = client.post(
        "/api/auth/login", json={"email": "Reviewer@Test.local", "password": "test-password"}
    )
    assert good.status_code == 200
    assert good.json()["token"]
    assert client.get("/api/incidents", headers=auth_headers).status_code == 200


def test_review_workflow_and_related_suggestions(client, auth_headers):
    first = client.post("/api/incidents", json=_incident_payload(), headers=auth_headers)
    assert first.status_code == 201, first.text
    first_body = first.json()
    assert first_body["status"] == "PENDING_REVIEW"
    assert first_body["reference"].startswith("FL-")

    second = client.post(
        "/api/incidents",
        json=_incident_payload(
            description="Brown river water near the bridge again", location_text="Dunkwa"
        ),
        headers=auth_headers,
    )
    assert second.status_code == 201
    second_id = second.json()["id"]

    listed = client.get("/api/incidents?status=PENDING_REVIEW", headers=auth_headers)
    assert listed.status_code == 200
    assert len(listed.json()["incidents"]) == 2

    detail = client.get(f"/api/incidents/{second_id}", headers=auth_headers).json()
    assert detail["location_text"] == "Dunkwa"
    assert detail["transcript"] == []

    related = client.get(f"/api/incidents/{second_id}/related", headers=auth_headers).json()
    assert any(item["id"] == first_body["id"] for item in related["related"])

    patched = client.patch(
        f"/api/incidents/{second_id}/review",
        json={"decision": "verified", "note": "Confirmed with field officer"},
        headers=auth_headers,
    )
    assert patched.status_code == 200
    body = patched.json()
    assert body["status"] == "VERIFIED"
    assert body["reviewed_by"] == "reviewer@test.local"
    assert body["review_note"] == "Confirmed with field officer"
    assert len(body["review_actions"]) == 1

    assert client.patch(
        f"/api/incidents/{second_id}/review", json={"decision": "bogus"}, headers=auth_headers
    ).status_code == 422
    assert client.get("/api/incidents/nope", headers=auth_headers).status_code == 422
    assert client.get(
        "/api/incidents/00000000-0000-0000-0000-000000000000", headers=auth_headers
    ).status_code == 404


def test_twilio_voice_webhook_validates_signature_and_returns_twiml(client, monkeypatch):
    monkeypatch.setattr(settings, "validate_twilio_signature", True)
    monkeypatch.setattr(settings, "twilio_auth_token", "test-auth-token")
    monkeypatch.setattr(settings, "public_base_url", "https://flare.example.com")

    form = {"CallSid": "CA123", "From": "+15005550006", "To": "+15005550001"}
    url = "https://flare.example.com/twilio/voice"
    valid_sig = twilio_signature(url, form, "test-auth-token")

    denied = client.post("/twilio/voice", data=form, headers={"X-Twilio-Signature": "bad"})
    assert denied.status_code == 403

    accepted = client.post("/twilio/voice", data=form, headers={"X-Twilio-Signature": valid_sig})
    assert accepted.status_code == 200
    assert accepted.headers["content-type"].startswith("application/xml")
    xml = accepted.text
    assert "<ConversationRelay" in xml
    assert 'url="wss://flare.example.com/twilio/relay"' in xml
    assert 'interruptible="any"' in xml
    assert 'welcomeGreeting="' in xml
    assert "What did you notice?" in xml
    assert 'ttsProvider="ElevenLabs"' in xml
    assert 'voice="eXpIbVcVbLo8ZJQDlDnl-v4"' in xml
    assert 'applicationReconnect="true"' in xml
