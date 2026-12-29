#!/usr/bin/env python3
"""Simulate a Twilio ConversationRelay call against a running local server.

Usage:
  uv run --project backend python scripts/simulate_call.py
  uv run --project backend python scripts/simulate_call.py --interactive
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

import websockets

DEFAULT_UTTERANCES = [
    "The water in the river near Dunkwa turned brown yesterday afternoon.",
    "Yes, it is still happening.",
    "People said it might be from mining waste.",
    "Yes, that's accurate.",
]


async def wait_for_turn(ws) -> str:
    parts: list[str] = []
    while True:
        raw = await ws.recv()
        message = json.loads(raw)
        kind = message.get("type")
        if kind == "text":
            chunk = message.get("token", "")
            print(chunk, end="", flush=True)
            parts.append(chunk)
            if message.get("last"):
                print()
                return "".join(parts)
        elif kind in {"error", "info"}:
            print(f"[{kind}] {message}", file=sys.stderr)


async def run(url: str, utterances: list[str], interactive: bool, delay: float) -> None:
    async with websockets.connect(url) as ws:
        await ws.send(
            json.dumps(
                {
                    "type": "setup",
                    "callSid": "CA-local-simulator",
                    "from": "+15005550006",
                    "sessionId": "VX-local-simulator",
                }
            )
        )
        print("Connected. Type a caller utterance or 'quit'.\n" if interactive else "Connected.")
        index = 0
        while True:
            if interactive:
                try:
                    text = input("Caller> ").strip()
                except EOFError:
                    break
                if text.lower() in {"quit", "exit"}:
                    break
                if not text:
                    continue
            else:
                if index >= len(utterances):
                    break
                text = utterances[index]
                index += 1
                print(f"Caller> {text}")

            await ws.send(json.dumps({"type": "prompt", "voicePrompt": text, "last": True}))
            print("Agent> ", end="", flush=True)
            await wait_for_turn(ws)
            if delay:
                await asyncio.sleep(delay)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="ws://127.0.0.1:8000/twilio/relay")
    parser.add_argument("--interactive", action="store_true")
    parser.add_argument("--delay", type=float, default=0.4)
    parser.add_argument("utterance", nargs="*", help="Caller lines for scripted mode")
    args = parser.parse_args()
    utterances = args.utterance or DEFAULT_UTTERANCES
    asyncio.run(run(args.url, utterances, args.interactive, args.delay))


if __name__ == "__main__":
    main()
