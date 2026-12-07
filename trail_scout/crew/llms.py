"""Model backends for the crew.

  replay  recorded answers from a cassette (data/cassettes/); no model, free (default)
  qwen    a local Qwen model through Ollama; free, needs `ollama serve` and the model pulled
  hosted  the hosted model API (claude-opus-5-5 + claude-haiku-5-5); needs ANTHROPIC_API_KEY
  rules   no crew at all: the deterministic rules path (handled by the Flow)

Each live backend has two tiers: a judgment model for the coach, conditions
analyst and trail selector, and a writer model for the brief.

Settings that matter for the hosted models through CrewAI 1.15:
  - no temperature / top_p: the newest models reject sampling parameters
  - no thinking config: CrewAI only accepts enabled/disabled, which the newest
    Opus rejects; left unset, the model uses adaptive thinking
  - max_tokens 16000: calls are non-streaming, so keep the ceiling moderate

Usage:
    TRAIL_SCOUT_MODEL=claude-opus-4-8 python main.py --llm hosted   # swap the hosted judgment model
    TRAIL_SCOUT_QWEN_MODEL=qwen3.8:27b python main.py --llm qwen    # pick the Ollama model
    OLLAMA_HOST=http://gpu-box:11434 python main.py --llm qwen      # a remote Ollama
    TRAIL_SCOUT_QWEN_CONTEXT=65536 python main.py --llm qwen         # if Ollama serves a larger context
"""

from __future__ import annotations

import logging
import os
from typing import Callable

import httpx
from crewai import LLM


class _QuietTokenEstimate(logging.Filter):
    """CrewAI warns on every call to a model it can't count tokens for (local models, replays)."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "approximate input token count" not in record.getMessage()


logging.getLogger("crewai.llms.base_llm").addFilter(_QuietTokenEstimate())

BACKENDS = ("replay", "qwen", "hosted", "rules")
DEFAULT_BACKEND = "replay"

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_WRITER_MODEL = "claude-haiku-5-5"
DEFAULT_QWEN_MODEL = "qwen3.8:27b"
MAX_TOKENS = 16000


def model_names() -> tuple[str, str]:
    return (os.environ.get("TRAIL_SCOUT_MODEL", DEFAULT_MODEL),
            os.environ.get("TRAIL_SCOUT_WRITER_MODEL", DEFAULT_WRITER_MODEL))


def qwen_model() -> str:
    return os.environ.get("TRAIL_SCOUT_QWEN_MODEL", DEFAULT_QWEN_MODEL)


def ollama_host() -> str:
    host = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
    return host if host.startswith("http") else f"http://{host}"


def has_api_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def qwen_status() -> tuple[bool, str]:
    """(available, reason): is Ollama up, with the Qwen model pulled?"""
    try:
        tags = httpx.get(f"{ollama_host()}/api/tags", timeout=2).json()
    except Exception:
        return False, f"Ollama is not running at {ollama_host()} (start it with `ollama serve`)"
    names = {m.get("name") for m in tags.get("models", [])}
    if qwen_model() not in names and f"{qwen_model()}:latest" not in names:
        return False, f"{qwen_model()} is not pulled (run `ollama pull {qwen_model()}`)"
    return True, f"{qwen_model()} on {ollama_host()}"


def backend_label(backend: str) -> str:
    if backend == "hosted":
        judge, writer = model_names()
        return f"hosted models ({judge} + {writer})"
    if backend == "qwen":
        return f"local Qwen ({qwen_model()} via Ollama)"
    return {"replay": "replay cassette", "rules": "rules"}.get(backend, backend)


def judgment_llm() -> LLM:
    return LLM(model=f"anthropic/{model_names()[0]}", max_tokens=MAX_TOKENS)


def writer_llm() -> LLM:
    return LLM(model=f"anthropic/{model_names()[1]}", max_tokens=MAX_TOKENS)


def qwen_llm() -> LLM:
    # CrewAI's Ollama provider talks to Ollama's OpenAI-compatible endpoint. CrewAI's model
    # catalog doesn't know local models, so give it the context Ollama serves (32k by default).
    return LLM(model=f"ollama/{qwen_model()}", base_url=f"{ollama_host()}/v1", max_tokens=MAX_TOKENS,
               context_window_size=int(os.environ.get("TRAIL_SCOUT_QWEN_CONTEXT", 32768)))


def live_llms(backend: str) -> tuple[Callable[[], LLM], Callable[[], LLM]]:
    """Factories for the (judgment, writer) models of a live backend."""
    if backend == "qwen":
        return qwen_llm, qwen_llm
    if backend == "hosted":
        return judgment_llm, writer_llm
    raise ValueError(f"{backend!r} is not a live model backend")
