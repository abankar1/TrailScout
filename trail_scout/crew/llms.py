"""LLM settings for the crew.

Two tiers: a judgment model for the coach, conditions analyst and trail
selector, and a writer model for the brief. Override either with env vars.

Settings that matter for these models through CrewAI 1.15:
  - no temperature / top_p: the newest models reject sampling parameters
  - no thinking config: CrewAI only accepts enabled/disabled, which the newest
    Opus rejects; left unset, the model uses adaptive thinking
  - max_tokens 16000: calls are non-streaming, so keep the ceiling moderate

Usage:
    TRAIL_SCOUT_MODEL=claude-opus-4-8 python main.py        # swap the judgment model
    TRAIL_SCOUT_WRITER_MODEL=claude-opus-5-5 python main.py # swap the writer model
"""

from __future__ import annotations

import os

from crewai import LLM

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_WRITER_MODEL = "claude-haiku-5-5"
MAX_TOKENS = 16000


def model_names() -> tuple[str, str]:
    return (os.environ.get("TRAIL_SCOUT_MODEL", DEFAULT_MODEL),
            os.environ.get("TRAIL_SCOUT_WRITER_MODEL", DEFAULT_WRITER_MODEL))


def judgment_llm() -> LLM:
    return LLM(model=f"anthropic/{model_names()[0]}", max_tokens=MAX_TOKENS)


def writer_llm() -> LLM:
    return LLM(model=f"anthropic/{model_names()[1]}", max_tokens=MAX_TOKENS)
