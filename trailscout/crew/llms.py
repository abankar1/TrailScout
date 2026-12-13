"""Model backends for the crew.

  replay  recorded answers from a cassette (data/cassettes/); no model, free (default)
  qwen    a local Qwen model through Ollama; free, needs Ollama installed and the model pulled.
          If Ollama isn't running, TrailScout starts `ollama serve` for the run and stops it
          when the process exits (a server you started yourself is left alone).
  hosted  the hosted model API (claude-haiku-5-5 for every agent by default); needs ANTHROPIC_API_KEY
  rules   no crew at all: the deterministic rules path (handled by the Flow)

Each live backend has two tiers: a judgment model for the coach, conditions
analyst and trail selector, and a writer model for the brief. On the hosted API
both default to claude-haiku-5-5: under a cent a plan, and the guardrails check
every number it returns. Set TRAIL_SCOUT_MODEL for a stronger judge.

Settings that matter for the hosted models through CrewAI 1.15:
  - no temperature / top_p: the newest models reject sampling parameters
  - thinking off for Haiku: its agents make short, structured choices that the
    guardrails check, and thinking first made every call slower. Haiku allows it
    off at its default effort. Other models (Opus rejects "disabled") keep their
    adaptive thinking. The setting is a plain dict: CrewAI's own config class
    would also send "budget_tokens": null.
  - max_tokens 16000: calls are non-streaming, so keep the ceiling moderate

Usage:
    TRAIL_SCOUT_MODEL=claude-opus-5-5 python main.py --llm hosted   # a stronger hosted judgment model
    TRAIL_SCOUT_QWEN_MODEL=qwen3.8:27b python main.py --llm qwen    # pick the Ollama model
    OLLAMA_HOST=http://gpu-box:11434 python main.py --llm qwen      # a remote Ollama
    TRAIL_SCOUT_QWEN_CONTEXT=65536 python main.py --llm qwen         # if Ollama serves a larger context
"""

from __future__ import annotations

import atexit
import logging
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import httpx
from crewai import LLM


class _QuietTokenEstimate(logging.Filter):
    """CrewAI warns on every call to a model it can't count tokens for (local models, replays)."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "approximate input token count" not in record.getMessage()


logging.getLogger("crewai.llms.base_llm").addFilter(_QuietTokenEstimate())

BACKENDS = ("replay", "qwen", "hosted", "rules")
DEFAULT_BACKEND = "qwen"   # on your machine; the public website defaults to agent mode (hosted)

DEFAULT_MODEL = "claude-haiku-5-5"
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


def _tags() -> dict | None:
    """Ollama's model list, or None when no server answers."""
    try:
        return httpx.get(f"{ollama_host()}/api/tags", timeout=2).json()
    except Exception:
        return None


def ollama_up() -> bool:
    return _tags() is not None


def _is_local(host: str) -> bool:
    return (urlparse(host).hostname or "") in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def ollama_binary() -> str | None:
    return shutil.which("ollama")


def _model_on_disk(name: str) -> bool:
    """Is the model pulled? Checked from Ollama's manifest files, so no server is needed."""
    root = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")
    model, _, tag = name.partition(":")
    path = model if "/" in model else f"library/{model}"
    return (root / "manifests" / "registry.ollama.ai" / path / (tag or "latest")).is_file()


def qwen_status() -> tuple[bool, str]:
    """(available, reason): can a Qwen plan run, starting Ollama if it isn't up?"""
    host, model = ollama_host(), qwen_model()
    tags = _tags()
    if tags is not None:
        names = {m.get("name") for m in tags.get("models", [])}
        if model not in names and f"{model}:latest" not in names:
            return False, f"{model} is not pulled (run `ollama pull {model}`)"
        return True, f"{model} on {host}"
    if not _is_local(host):
        return False, f"Ollama is not running at {host}"
    if not ollama_binary():
        return False, "Ollama is not installed (https://ollama.com/download)"
    if not _model_on_disk(model):
        return False, f"{model} is not pulled (run `ollama pull {model}`)"
    return True, f"{model}; Ollama starts when needed"


def local_default() -> tuple[str, str | None]:
    """Who plans when nobody chose: local Qwen, or the rules when Qwen can't run here,
    with a note saying why."""
    ok, why = qwen_status()
    if ok:
        return "qwen", None
    return "rules", f"Local Qwen can't run here ({why}), so the rules planned this. Choose with --llm."


_started: subprocess.Popen | None = None
_start_lock = threading.Lock()


def _exit_on_signal(signum, _frame) -> None:
    raise SystemExit(128 + signum)


def exit_cleanly_on_signals() -> None:
    """Turn SIGTERM and SIGHUP into a normal exit, so atexit hooks (stopping Ollama) still run.

    Python's default for these signals kills the process outright. uvicorn also re-raises
    them after its graceful shutdown, so the UI needs this too. Main thread only.
    """
    if threading.current_thread() is not threading.main_thread():
        return
    for sig in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(sig) is signal.SIG_DFL:
            signal.signal(sig, _exit_on_signal)


def ensure_ollama(timeout: float = 90) -> bool:
    """Make sure Ollama answers; start `ollama serve` if it doesn't.

    Returns True when this process started it. A server started here is stopped when
    the process exits (see stop_started_ollama); one that was already running is left alone.
    """
    global _started
    with _start_lock:
        if _started is not None and _started.poll() is None and ollama_up():
            return True
        if ollama_up():
            return False
        host = ollama_host()
        if not _is_local(host):
            raise RuntimeError(f"Ollama is not running at {host}")
        binary = ollama_binary()
        if not binary:
            raise RuntimeError("Ollama is not installed (https://ollama.com/download)")
        from ..providers.trails import cache_dir

        log_path = cache_dir() / "ollama.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        parsed = urlparse(host)
        env = os.environ | {"OLLAMA_HOST": f"{parsed.hostname}:{parsed.port or 11434}"}
        with open(log_path, "ab") as log:
            proc = subprocess.Popen([binary, "serve"], stdout=log, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, env=env)
        _started = proc
        atexit.register(stop_started_ollama)
        exit_cleanly_on_signals()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                _started = None
                tail = log_path.read_text(errors="replace").strip().splitlines()[-5:]
                raise RuntimeError("`ollama serve` exited at once: " + " | ".join(tail))
            if ollama_up():
                return True
            time.sleep(0.25)
        stop_started_ollama()
        raise RuntimeError(f"`ollama serve` did not answer within {timeout:.0f}s (log: {log_path})")


def started_ollama() -> bool:
    return _started is not None and _started.poll() is None


def stop_started_ollama() -> None:
    """Stop the Ollama server this process started, if any. Never touches one started elsewhere."""
    global _started
    proc, _started = _started, None
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def backend_label(backend: str) -> str:
    if backend == "hosted":
        judge, writer = model_names()
        return f"hosted models ({judge})" if judge == writer else f"hosted models ({judge} + {writer})"
    if backend == "qwen":
        return f"local Qwen ({qwen_model()} via Ollama)"
    return {"replay": "replay cassette", "rules": "rules"}.get(backend, backend)


def hosted_llm(model: str) -> LLM:
    llm = LLM(model=f"anthropic/{model}", max_tokens=MAX_TOKENS)
    if model.startswith("claude-haiku-5"):
        llm.thinking = {"type": "disabled"}
    return llm


def judgment_llm() -> LLM:
    return hosted_llm(model_names()[0])


def writer_llm() -> LLM:
    return hosted_llm(model_names()[1])


def qwen_llm() -> LLM:
    # CrewAI's Ollama provider talks to Ollama's OpenAI-compatible endpoint. CrewAI's model
    # catalog doesn't know local models, so give it the context Ollama serves (32k by default).
    return LLM(model=f"ollama/{qwen_model()}", base_url=f"{ollama_host()}/v1", max_tokens=MAX_TOKENS,
               context_window_size=int(os.environ.get("TRAIL_SCOUT_QWEN_CONTEXT", 32768)))


def live_llms(backend: str) -> tuple[Callable[[], LLM], Callable[[], LLM]]:
    """Factories for the (judgment, writer) models of a live backend."""
    if backend == "qwen":
        ensure_ollama()
        return qwen_llm, qwen_llm
    if backend == "hosted":
        return judgment_llm, writer_llm
    raise ValueError(f"{backend!r} is not a live model backend")
