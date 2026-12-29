"""ConversationRelay WebSocket: setup / prompt / interrupt / close handling."""

from __future__ import annotations

import asyncio
import logging
import re

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.agent import get_agent
from app.agent.heuristic import HeuristicAgent
from app.agent.tools import Toolbox
from app.config import settings
from app.db import SessionLocal
from app.security import valid_twilio_signature
from app.services import append_turn, end_session, get_or_create_session

logger = logging.getLogger("flare.relay")
router = APIRouter()


def _ws_public_url(ws: WebSocket) -> str:
    if settings.public_base_url:
        return re.sub(r"^http", "ws", settings.public_base_url) + "/twilio/relay"
    return re.sub(r"^ws://", "wss://", str(ws.url))


def _authorized(ws: WebSocket) -> bool:
    if not settings.validate_twilio_signature:
        return True
    signature = ws.headers.get("x-twilio-signature", "")
    return valid_twilio_signature(_ws_public_url(ws), {}, signature, settings.twilio_auth_token)


async def _process_turn(ws: WebSocket, call_sid: str, text: str) -> None:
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
    except asyncio.CancelledError:
        try:
            if sent:
                session = get_or_create_session(db, call_sid)
                append_turn(db, session, "assistant", "".join(sent), interrupted=True)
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
            pass
    finally:
        db.close()


@router.websocket("/twilio/relay")
async def relay_websocket(ws: WebSocket) -> None:
    if not _authorized(ws):
        await ws.close(code=1008)
        return
    await ws.accept()

    call_sid: str | None = None
    active_task: asyncio.Task | None = None

    async def cancel_active() -> None:
        nonlocal active_task
        if active_task is not None and not active_task.done():
            active_task.cancel()
            try:
                await active_task
            except (asyncio.CancelledError, Exception):
                pass
        active_task = None

    try:
        while True:
            try:
                message = await ws.receive_json()
            except WebSocketDisconnect:
                break
            except Exception:
                logger.warning("ignoring non-JSON relay message")
                continue
            if not isinstance(message, dict):
                continue
            kind = message.get("type")
            if kind == "setup":
                call_sid = message.get("callSid") or message.get("sessionId")
                if call_sid:
                    with SessionLocal() as db:
                        get_or_create_session(
                            db,
                            call_sid,
                            relay_session_id=message.get("sessionId"),
                            from_number=message.get("from"),
                        )
            elif kind == "prompt":
                if message.get("last") is False:
                    continue
                text = (message.get("voicePrompt") or "").strip()
                if not call_sid or not text:
                    continue
                await cancel_active()
                active_task = asyncio.create_task(_process_turn(ws, call_sid, text))
            elif kind == "interrupt":
                await cancel_active()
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
