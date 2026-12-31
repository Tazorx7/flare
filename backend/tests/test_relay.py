import asyncio
import time

import pytest
from conftest import read_turn
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import settings
from app.main import app
from app.models import CallSession, Incident
from app.security import issue_relay_token, twilio_signature


def _wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.05)
    return False


def test_relay_conversation_saves_once_and_closes(db):
    with TestClient(app) as client, client.websocket_connect("/twilio/relay") as ws:
        ws.send_json(
            {
                "type": "setup",
                "callSid": "CA-flow-1",
                "from": "+15005550006",
                "sessionId": "VX-1",
            }
        )
        ws.send_json(
            {
                "type": "prompt",
                "voicePrompt": "The river water near Dunkwa turned brown yesterday.",
                "last": True,
            }
        )
        assert "still happening" in read_turn(ws)

        ws.send_json({"type": "prompt", "voicePrompt": "Yes, it is still going on.", "last": True})
        summary = read_turn(ws)
        assert "Dunkwa" in summary
        assert "accurate" in summary

        ws.send_json({"type": "prompt", "voicePrompt": "Yes, that's accurate.", "last": True})
        saved = read_turn(ws)
        assert "reference is FL-" in saved
        assert "has been recorded for human review" in saved
        assert "does not yet mean" in saved

    db.expire_all()
    session = db.query(CallSession).filter(CallSession.twilio_call_sid == "CA-flow-1").one()
    incident = db.get(Incident, session.incident_id)
    assert incident is not None
    assert incident.status == "PENDING_REVIEW"
    assert incident.category == "water_pollution"
    assert incident.location_text == "Dunkwa"
    assert session.ended_at is not None
    assert session.caller_hash and session.caller_hash != "+15005550006"
    assert [turn["role"] for turn in session.transcript] == ["user", "assistant"] * 3
    assert session.transcript[0]["text"].startswith("The river water")


def test_relay_ignores_partial_prompts_and_wrong_signature(monkeypatch):
    monkeypatch.setattr(settings, "validate_twilio_signature", True)
    monkeypatch.setattr(settings, "twilio_auth_token", "test-auth-token")
    monkeypatch.setattr(settings, "public_base_url", "https://flare.example.com")

    with (
        TestClient(app) as client,
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect("/twilio/relay"),
    ):
        pass

    monkeypatch.setattr(settings, "validate_twilio_signature", True)
    monkeypatch.setattr(settings, "public_base_url", "https://flare.example.com/")
    token = issue_relay_token("CA-signed-1", "test-auth-token", 60)
    relay_path = f"/twilio/relay?t={token}"
    signature = twilio_signature(
        f"wss://flare.example.com{relay_path}", {}, "test-auth-token"
    )
    with (
        TestClient(app) as client,
        client.websocket_connect(relay_path, headers={"X-Twilio-Signature": signature}) as ws,
    ):
        ws.send_json({"type": "setup", "callSid": "CA-signed-1"})

    monkeypatch.setattr(settings, "validate_twilio_signature", False)
    with TestClient(app) as client, client.websocket_connect("/twilio/relay") as ws:
        ws.send_json({"type": "setup", "callSid": "CA-partial-1"})
        ws.send_json({"type": "prompt", "voicePrompt": "", "last": True})
        ws.send_json({"type": "prompt", "voicePrompt": "partial", "last": False})
        ws.send_json({"type": "dtmf", "digit": "1"})
        ws.send_json({"type": "prompt", "voicePrompt": "The stream is brown.", "last": True})
        assert "What community" in read_turn(ws)


class _SlowAgent:
    def __init__(self):
        self.started = asyncio.Event()

    async def stream(self, toolbox, transcript):
        self.started.set()
        yield "One "
        await asyncio.sleep(0.05)
        yield "moment "
        await asyncio.sleep(30)
        yield "never sent"


def test_interrupt_cancels_turn_and_preserves_partial_text(db, monkeypatch):
    slow = _SlowAgent()
    monkeypatch.setattr("app.voice.relay.get_agent", lambda settings: slow)

    with TestClient(app) as client, client.websocket_connect("/twilio/relay") as ws:
        ws.send_json({"type": "setup", "callSid": "CA-interrupt-1"})
        ws.send_json({"type": "prompt", "voicePrompt": "Slow question", "last": True})
        first = ws.receive_json()
        assert first == {"type": "text", "token": "One ", "last": False}
        # Twilio's heard-text wins over what the server merely sent.
        ws.send_json({"type": "interrupt", "utteranceUntilInterrupt": "One"})

        def interrupted_saved():
            db.expire_all()
            session = (
                db.query(CallSession)
                .filter(CallSession.twilio_call_sid == "CA-interrupt-1")
                .one_or_none()
            )
            if session is None:
                return False
            return any(
                turn["role"] == "assistant" and turn.get("interrupted")
                for turn in session.transcript
            )

        assert _wait_for(interrupted_saved)
        session = (
            db.query(CallSession).filter(CallSession.twilio_call_sid == "CA-interrupt-1").one()
        )
        interrupted = [turn for turn in session.transcript if turn.get("interrupted")]
        assert len(interrupted) == 1
        assert interrupted[0]["text"] == "One"

        # The socket is still usable after interruption.
        ws.send_json({"type": "prompt", "voicePrompt": "Again", "last": True})
        second = ws.receive_json()
        assert second["type"] == "text"


class _QuickAgent:
    async def stream(self, toolbox, transcript):
        yield "All done now."


def test_interrupt_during_tts_after_server_finished_truncates_transcript(db, monkeypatch):
    quick = _QuickAgent()
    monkeypatch.setattr("app.voice.relay.get_agent", lambda settings: quick)

    with TestClient(app) as client, client.websocket_connect("/twilio/relay") as ws:
        ws.send_json({"type": "setup", "callSid": "CA-interrupt-2"})
        ws.send_json({"type": "prompt", "voicePrompt": "Quick question", "last": True})
        assert read_turn(ws) == "All done now."

        def last_assistant():
            db.expire_all()
            session = (
                db.query(CallSession)
                .filter(CallSession.twilio_call_sid == "CA-interrupt-2")
                .one_or_none()
            )
            if session is None:
                return {}
            assistants = [turn for turn in session.transcript if turn["role"] == "assistant"]
            return assistants[-1] if assistants else {}

        assert _wait_for(lambda: last_assistant().get("text") == "All done now.")
        time.sleep(0.1)  # let the task mark itself completed
        ws.send_json({"type": "interrupt", "utteranceUntilInterrupt": "All done"})
        assert _wait_for(lambda: last_assistant().get("interrupted") is True)
        assert last_assistant()["text"] == "All done"
        session = (
            db.query(CallSession).filter(CallSession.twilio_call_sid == "CA-interrupt-2").one()
        )
        assert [turn["role"] for turn in session.transcript] == ["user", "assistant"]

        ws.send_json({"type": "prompt", "voicePrompt": "One more", "last": True})
        assert read_turn(ws) == "All done now."


def test_relay_rejects_signed_connection_without_per_call_token(monkeypatch):
    monkeypatch.setattr(settings, "validate_twilio_signature", True)
    monkeypatch.setattr(settings, "twilio_auth_token", "test-auth-token")
    monkeypatch.setattr(settings, "public_base_url", "https://flare.example.com")
    signature = twilio_signature(
        "wss://flare.example.com/twilio/relay", {}, "test-auth-token"
    )
    with (
        TestClient(app) as client,
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            "/twilio/relay", headers={"X-Twilio-Signature": signature}
        ),
    ):
        pass


def test_relay_rejects_setup_call_sid_that_does_not_match_token(monkeypatch):
    monkeypatch.setattr(settings, "validate_twilio_signature", True)
    monkeypatch.setattr(settings, "twilio_auth_token", "test-auth-token")
    monkeypatch.setattr(settings, "public_base_url", "https://flare.example.com")
    token = issue_relay_token("CA-token-1", "test-auth-token", 60)
    relay_path = f"/twilio/relay?t={token}"
    signature = twilio_signature(
        f"wss://flare.example.com{relay_path}", {}, "test-auth-token"
    )
    with (
        TestClient(app) as client,
        client.websocket_connect(relay_path, headers={"X-Twilio-Signature": signature}) as ws,
    ):
        ws.send_json({"type": "setup", "callSid": "CA-someone-else"})
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_relay_rejects_expired_token(monkeypatch):
    monkeypatch.setattr(settings, "validate_twilio_signature", True)
    monkeypatch.setattr(settings, "twilio_auth_token", "test-auth-token")
    monkeypatch.setattr(settings, "public_base_url", "https://flare.example.com")
    token = issue_relay_token("CA-token-1", "test-auth-token", -5)
    relay_path = f"/twilio/relay?t={token}"
    signature = twilio_signature(
        f"wss://flare.example.com{relay_path}", {}, "test-auth-token"
    )
    with (
        TestClient(app) as client,
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(relay_path, headers={"X-Twilio-Signature": signature}),
    ):
        pass


def test_relay_prompt_length_and_turn_limits(db, monkeypatch):
    monkeypatch.setattr("app.voice.relay.MAX_PROMPT_CHARS", 20)
    monkeypatch.setattr("app.voice.relay.MAX_TURNS_PER_CALL", 1)
    with TestClient(app) as client, client.websocket_connect("/twilio/relay") as ws:
        ws.send_json({"type": "setup", "callSid": "CA-limits-1"})
        ws.send_json(
            {"type": "prompt", "voicePrompt": "This utterance is longer than twenty chars", "last": True}
        )
        assert "too long" in read_turn(ws)
        ws.send_json({"type": "prompt", "voicePrompt": "The river is brown.", "last": True})
        assert read_turn(ws)  # first accepted turn passes the limit check
        ws.send_json({"type": "prompt", "voicePrompt": "Another turn.", "last": True})
        assert "reached the limit" in read_turn(ws)
