from __future__ import annotations

from functools import lru_cache

from app.agent.heuristic import HeuristicAgent
from app.agent.llm import OpenAICompatibleAgent
from app.config import Settings


@lru_cache(maxsize=4)
def _llm_agent(
    api_key: str, base_url: str, model: str, timeout_seconds: float
) -> OpenAICompatibleAgent:
    return OpenAICompatibleAgent(api_key, base_url, model, timeout_seconds)


def get_agent(settings: Settings):
    """LLM agent when configured, deterministic local agent otherwise."""
    if settings.llm_mode != "heuristic" and settings.llm_api_key:
        return _llm_agent(
            settings.llm_api_key,
            settings.llm_base_url,
            settings.llm_model,
            settings.llm_timeout_seconds,
        )
    return HeuristicAgent()
