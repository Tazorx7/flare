"""Twilio Voice webhook: validate signature, return ConversationRelay TwiML."""

from __future__ import annotations

import logging
import re
from urllib.parse import parse_qsl, quote
from xml.etree import ElementTree as ET

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.config import settings
from app.ratelimit import limiter
from app.security import issue_relay_token, valid_call_sid, valid_twilio_signature

router = APIRouter()
logger = logging.getLogger("flare.twilio")

MAX_WEBHOOK_BODY_BYTES = 16_384
RELAY_TOKEN_TTL_SECONDS = 3600


def base_http_url(request: Request) -> str:
    return (settings.public_base_url or str(request.base_url)).rstrip("/")


def build_twiml(ws_url: str, greeting: str, tts_provider: str, tts_voice: str) -> str:
    response = ET.Element("Response")
    connect = ET.SubElement(response, "Connect")
    ET.SubElement(
        connect,
        "ConversationRelay",
        {
            "url": ws_url,
            "welcomeGreeting": greeting,
            "language": "en-US",
            "ttsProvider": tts_provider,
            "voice": tts_voice,
            "interruptible": "any",
            "welcomeGreetingInterruptible": "speech",
            "applicationReconnect": "true",
            "dtmfDetection": "false",
            "hints": "Flare,Galamsey,Pra River,Odaw River",
        },
    )
    return '<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(response, encoding="unicode")


@router.post("/twilio/voice")
async def voice_webhook(request: Request):
    ip = request.client.host if request.client else "unknown"
    if not limiter.allow(f"voice:{ip}", 60, 60):
        logger.warning("voice webhook rate limited ip=%s", ip)
        return JSONResponse({"detail": "Too many requests"}, status_code=429)

    signature = request.headers.get("X-Twilio-Signature", "")
    if settings.validate_twilio_signature and not signature:
        logger.warning("voice webhook missing signature ip=%s", ip)
        return JSONResponse({"detail": "Invalid Twilio signature"}, status_code=403)

    content_length = request.headers.get("content-length", "")
    if content_length.isdigit() and int(content_length) > MAX_WEBHOOK_BODY_BYTES:
        logger.warning("voice webhook payload too large ip=%s", ip)
        return JSONResponse({"detail": "Payload too large"}, status_code=413)
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_WEBHOOK_BODY_BYTES:
            logger.warning("voice webhook payload too large ip=%s", ip)
            return JSONResponse({"detail": "Payload too large"}, status_code=413)
        body.extend(chunk)
    try:
        pairs = parse_qsl(body.decode("utf-8"), keep_blank_values=True)
    except UnicodeDecodeError:
        return JSONResponse({"detail": "Invalid form body"}, status_code=400)
    params = {key: value for key, value in pairs}

    url = f"{base_http_url(request)}/twilio/voice"
    if settings.validate_twilio_signature and not valid_twilio_signature(
        url, params, signature, settings.twilio_auth_token
    ):
        logger.warning("voice webhook invalid signature ip=%s", ip)
        return JSONResponse({"detail": "Invalid Twilio signature"}, status_code=403)

    ws_url = re.sub(r"^http", "ws", base_http_url(request)) + "/twilio/relay"
    call_sid = params.get("CallSid", "")
    if call_sid and not valid_call_sid(call_sid):
        return JSONResponse({"detail": "Invalid CallSid"}, status_code=400)
    if call_sid and settings.twilio_auth_token:
        token = issue_relay_token(
            call_sid, settings.twilio_auth_token, RELAY_TOKEN_TTL_SECONDS
        )
        ws_url = f"{ws_url}?t={quote(token, safe='')}"
    return Response(
        build_twiml(
            ws_url,
            settings.welcome_greeting,
            settings.twilio_tts_provider,
            settings.twilio_tts_voice,
        ),
        media_type="application/xml",
    )
