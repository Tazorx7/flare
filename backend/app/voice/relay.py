"""ConversationRelay WebSocket: setup / prompt / interrupt / close handling."""

from __future__ import annotations

import asyncio
import json
import logging
import re

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.agent import get_agent
from app.agent.heuristic import HeuristicAgent
from app.agent.tools import Toolbox
from app.config import settings
from app.db import SessionLocal
from app.ratelimit import limiter
from app.security import valid_call_sid, valid_twilio_signature, verify_relay_token
from app.services import append_turn, end_session, get_or_create_session

logger = logging.getLogger("flare.relay")
router = APIRouter()

MAX_TURNS_PER_CALL = 30
MAX_PROMPT_CHARS = 1000
MAX_WS_MESSAGE_CHARS = 32_768
MAX_INTERRUPT_CHARS = 4000
RELAY_IP_LIMIT = 20
RELAY_IP_WINDOW_SECONDS = 60


def _ws_base_url(ws: WebSocket) -> str:
    if settings.public_base_url:
        base = re.sub(r"^http", "ws", settings.public_base_url.rstrip("/"))
        return base + ws.url.path
    return re.sub(r"^ws://", "wss://", str(ws.url).split("?", 1)[0])


def _ws_public_url(ws: WebSocket) -> str:
    query = f"?{ws.url.query}" if ws.url.query else ""
    return _ws_base_url(ws) + query


def _authorize(ws: WebSocket) -> tuple[bool, str | None]:
    if not settings.validate_twilio_signature:
        return True, None
    signature = ws.headers.get("x-twilio-signature", "")
    signature_ok = valid_twilio_signature(
        _ws_public_url(ws), {}, signature, settings.twilio_auth_token
    ) or valid_twilio_signature(
        _ws_base_url(ws), {}, signature, settings.twilio_auth_token
    )
    if not signature_ok:
        logger.warning("rejected relay socket: invalid Twilio signature")
        return False, None
    token = ws.query_params.get("t", "")
    call_sid = verify_relay_token(token, settings.twilio_auth_token)
    if call_sid is None:
        logger.warning("rejected relay socket: missing or invalid per-call token")
        return False, None
    return True, call_sid


def _mark_last_assistant_interrupted(db, call_sid: str, heard: str) -> None:
    """Twilio can interrupt TTS after the server finished streaming a reply."""
    session = get_or_create_session(db, call_sid)
    transcript = list(session.transcript or [])
    if not transcript or transcript[-1].get("role") != "assistant":
        return
    if heard:
        transcript[-1] = {**transcript[-1], "text": heard, "interrupted": True}
    else:
        transcript.pop()
    session.transcript = transcript
    db.commit()


async def _process_turn(
    ws: WebSocket, call_sid: str, text: str, ctx: dict[str, object]
) -> None:
    db = SessionLocal()
    sent: list[str] = []
    try:
        session = get_or_create_session(db, call_sid)
        append_turn(db, session, "user", text)
        toolbox = Toolbox(db, session, settings)
        agent = get_agent(settings)
        if isinstance(agent, HeuristicAgent):
            stream = agent.respond(toolbox, text)
        else:
            stream = agent.stream(toolbox, list(session.transcript or []))

        pending: str | None = None
        async for chunk in stream:
            if not chunk:
                continue
            if pending is not None:
                await ws.send_json({"type": "text", "token": pending, "last": False})
                sent.append(pending)
            pending = chunk
        if pending is None:
            pending = "Sorry, could you say that again?"
        await ws.send_json({"type": "text", "token": pending, "last": True})
        sent.append(pending)
        append_turn(db, session, "assistant", "".join(sent))
        ctx["completed"] = True
    except asyncio.CancelledError:
        try:
            heard = ctx.get("heard")
            partial = heard if isinstance(heard, str) else "".join(sent)
            if partial:
                session = get_or_create_session(db, call_sid)
                append_turn(db, session, "assistant", partial, interrupted=True)
                ctx["interrupted_recorded"] = True
        except Exception:
            logger.exception("failed to persist interrupted turn")
        raise
    except Exception:
        logger.exception("turn processing failed")
        try:
            await ws.send_json(
                {
                    "type": "text",
                    "token": "I'm sorry, I had trouble with that. Could you please repeat it?",
                    "last": True,
                }
            )
        except Exception:
            pass
        try:
            session = get_or_create_session(db, call_sid)
            append_turn(db, session, "assistant", "I'm sorry, I had trouble processing that.")
        except Exception:
            logger.exception("failed to persist turn failure")
    finally:
        db.close()


@router.websocket("/twilio/relay")
async def relay_websocket(ws: WebSocket) -> None:
    ip = ws.client.host if ws.client else "unknown"
    if not limiter.allow(f"relay-ip:{ip}", RELAY_IP_LIMIT, RELAY_IP_WINDOW_SECONDS):
        logger.warning("relay connection rate limited ip=%s", ip)
        await ws.close(code=1008)
        return
    authorized, expected_call_sid = _authorize(ws)
    if not authorized:
        await ws.close(code=1008)
        return
    await ws.accept()

    call_sid: str | None = None
    prompt_turns = 0
    active_task: asyncio.Task | None = None
    active_ctx: dict[str, object] | None = None

    async def cancel_active() -> None:
        nonlocal active_task
        task = active_task
        active_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    try:
        while True:
            try:
                raw = await ws.receive()
            except WebSocketDisconnect:
                break
            except Exception:
                logger.warning("ignoring unreadable relay message")
                continue
            if raw.get("type") == "websocket.disconnect":
                break
            text_message = raw.get("text")
            if text_message is None:
                continue
            if len(text_message) > MAX_WS_MESSAGE_CHARS:
                logger.warning("closing relay socket: message too large")
                await ws.close(code=1009)
                break
            try:
                message = json.loads(text_message)
            except json.JSONDecodeError:
                logger.warning("ignoring non-JSON relay message")
                continue
            if not isinstance(message, dict):
                continue
            kind = message.get("type")
            if kind == "setup":
                candidate = message.get("callSid") or message.get("sessionId")
                if not valid_call_sid(candidate):
                    logger.warning("rejected relay setup: invalid callSid")
                    await ws.close(code=1008)
                    return
                if expected_call_sid is not None and candidate != expected_call_sid:
                    logger.warning("rejected relay setup: callSid mismatch")
                    await ws.close(code=1008)
                    return
                call_sid = candidate
                session_id = message.get("sessionId")
                relay_session_id = (
                    session_id
                    if isinstance(session_id, str) and len(session_id) <= 64
                    else None
                )
                from_raw = message.get("from")
                from_number = (
                    from_raw if isinstance(from_raw, str) and len(from_raw) <= 32 else None
                )
                with SessionLocal() as db:
                    get_or_create_session(
                        db,
                        call_sid,
                        relay_session_id=relay_session_id,
                        from_number=from_number,
                    )
            elif kind == "prompt":
                if message.get("last") is False:
                    continue
                raw_text = message.get("voicePrompt")
                text = raw_text.strip() if isinstance(raw_text, str) else ""
                if not call_sid or not text:
                    continue
                if len(text) > MAX_PROMPT_CHARS:
                    await ws.send_json(
                        {
                            "type": "text",
                            "token": "I'm sorry, that was too long for me to take in. Could you say it more briefly?",
                            "last": True,
                        }
                    )
                    continue
                prompt_turns += 1
                if prompt_turns > MAX_TURNS_PER_CALL:
                    await ws.send_json(
                        {
                            "type": "text",
                            "token": "We've reached the limit for this call. Please call back if you need to add more.",
                            "last": True,
                        }
                    )
                    await ws.close(code=1000)
                    break
                await cancel_active()
                active_ctx = {"heard": None, "completed": False}
                active_task = asyncio.create_task(_process_turn(ws, call_sid, text, active_ctx))
            elif kind == "interrupt":
                ctx = active_ctx
                active_ctx = None
                heard = message.get("utteranceUntilInterrupt")
                heard = heard[:MAX_INTERRUPT_CHARS] if isinstance(heard, str) else ""
                if ctx is not None:
                    ctx["heard"] = heard
                await cancel_active()
                if call_sid and ctx is not None and ctx.get("completed"):
                    try:
                        with SessionLocal() as db:
                            _mark_last_assistant_interrupted(db, call_sid, heard)
                    except Exception:
                        logger.exception("failed to record completed-turn interrupt")
            elif kind in {"dtmf", "error", "info"}:
                logger.info("relay message %s", kind)
    except Exception:
        logger.exception("relay loop error")
    finally:
        await cancel_active()
        if call_sid:
            try:
                with SessionLocal() as db:
                    end_session(db, call_sid)
            except Exception:
                logger.exception("failed to close session")
