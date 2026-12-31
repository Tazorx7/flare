"""Twilio Voice webhook: validate signature, return ConversationRelay TwiML."""

from __future__ import annotations

import re
from xml.etree import ElementTree as ET

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from app.config import settings
from app.security import valid_twilio_signature

router = APIRouter()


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
    form = await request.form()
    params = {key: str(value) for key, value in form.multi_items() if isinstance(value, str)}
    url = f"{base_http_url(request)}/twilio/voice"
    if settings.validate_twilio_signature:
        signature = request.headers.get("X-Twilio-Signature", "")
        if not valid_twilio_signature(url, params, signature, settings.twilio_auth_token):
            return JSONResponse({"detail": "Invalid Twilio signature"}, status_code=403)
    ws_url = re.sub(r"^http", "ws", base_http_url(request)) + "/twilio/relay"
    return Response(
        build_twiml(
            ws_url,
            settings.welcome_greeting,
            settings.twilio_tts_provider,
            settings.twilio_tts_voice,
        ),
        media_type="application/xml",
    )
