"""Streaming LLM agent over an OpenAI-compatible chat completions API with tool calls."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime

from openai import AsyncOpenAI

from app.agent.prompts import system_prompt
from app.agent.tools import TOOL_SCHEMAS, Toolbox

logger = logging.getLogger("flare.llm")

MAX_TOOL_ROUNDS = 4


class OpenAICompatibleAgent:
    def __init__(self, api_key: str, base_url: str, model: str, timeout_seconds: float):
        self.model = model
        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout_seconds,
            max_retries=1,
        )

    def _messages(self, transcript: list[dict], state: dict | None = None) -> list[dict]:
        messages: list[dict] = [
            {"role": "system", "content": system_prompt(datetime.now(UTC), state)}
        ]
        for turn in transcript[-40:]:
            role = "assistant" if turn.get("role") == "assistant" else "user"
            content = turn.get("text", "")
            if role == "assistant" and turn.get("interrupted"):
                heard = content.strip()
                content = (
                    f'[Your reply was interrupted by the caller. The caller heard only: "{heard}"]'
                    if heard
                    else "[Your reply was interrupted by the caller before they heard anything.]"
                )
            messages.append({"role": role, "content": content})
        return messages

    async def stream(self, toolbox: Toolbox, transcript: list[dict]) -> AsyncIterator[str]:
        messages = self._messages(transcript, toolbox.state)
        for _ in range(MAX_TOOL_ROUNDS):
            stream = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=TOOL_SCHEMAS,
                stream=True,
                temperature=0.2,
                max_tokens=350,
            )
            pending_calls: dict[int, dict] = {}
            async for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta.content:
                    yield delta.content
                for call in delta.tool_calls or []:
                    entry = pending_calls.setdefault(
                        call.index, {"id": "", "name": "", "arguments": ""}
                    )
                    if call.id:
                        entry["id"] = call.id
                    if call.function is not None:
                        if call.function.name:
                            entry["name"] += call.function.name
                        if call.function.arguments:
                            entry["arguments"] += call.function.arguments
            if not pending_calls:
                return

            ordered = [pending_calls[index] for index in sorted(pending_calls)]
            for index, call in enumerate(ordered):
                if not call["id"]:
                    call["id"] = f"call_{index}"
            messages.append(
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": call["arguments"] or "{}",
                            },
                        }
                        for call in ordered
                    ],
                }
            )
            for call in ordered:
                arguments: dict = {}
                try:
                    parsed = json.loads(call["arguments"] or "{}")
                    if isinstance(parsed, dict):
                        arguments = parsed
                except json.JSONDecodeError:
                    logger.warning("invalid tool arguments for %s", call["name"])
                result = toolbox.execute(call["name"], arguments)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps(result),
                    }
                )
        yield " "
