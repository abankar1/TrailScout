"""Replay cassettes: recorded crew runs that play back with no model.

A cassette holds every model call the crew made while planning one demo
scenario (demo calendar, demo weather, demo trails and the synthetic run
history), recorded once with a real model. Replaying it runs the real Flow,
crew, tools and guardrail; only the model answers come from the file. That
makes the full multi-agent path free, fast and deterministic.

Calls are replayed per agent, in the order they were recorded. Each call also
stores a digest of its request: if the inputs have changed since recording
(an edited schedule, a WEATHER override), the replay still runs and the report
notes the drift.

Usage:
    from trail_scout import cassettes
    cassettes.list_scenarios()                    # [Scenario(day="2026-12-07", ...), ...]
    tape = cassettes.Cassette.load("2026-12-07")  # replay
    tape = cassettes.Cassette.new("2026-12-07", title="...", recorder="ollama/qwen3.8:27b")
    llm = cassettes.CassetteLLM.replaying(tape)
    llm = cassettes.CassetteLLM.recording(tape, inner=some_crewai_llm)
    tape.save()

Record or refresh the cassettes with scripts/record_cassettes.py.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from crewai.llms.base_llm import BaseLLM
from pydantic import BaseModel, ConfigDict, PrivateAttr

ROOT = Path(__file__).resolve().parent.parent


def cassette_dir() -> Path:
    return Path(os.environ.get("TRAIL_SCOUT_CASSETTES", ROOT / "data" / "cassettes"))


class CassetteError(RuntimeError):
    """The cassette is missing, or has no recorded answer for this call."""


@dataclass
class Scenario:
    day: str
    title: str
    recorder: str
    pick: str


def list_scenarios() -> list[Scenario]:
    out = []
    for path in sorted(cassette_dir().glob("*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        out.append(Scenario(day=data.get("day", path.stem), title=data.get("title", ""),
                            recorder=data.get("recorder", "?"), pick=data.get("pick", "")))
    return out


def default_day() -> str | None:
    scenarios = list_scenarios()
    return scenarios[0].day if scenarios else None


def _digest(messages: Any, tools: Any, response_model: Any) -> str:
    payload = {
        "messages": messages,
        "tools": [t.get("function", t).get("name", "") if isinstance(t, dict) else str(t) for t in tools or []],
        "response_model": getattr(response_model, "__name__", None),
    }
    blob = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def _encode(answer: Any) -> dict:
    """Turn a model answer (text, a pydantic model, or native tool calls) into JSON."""
    if isinstance(answer, BaseModel):
        return {"type": "model", "json": answer.model_dump_json()}
    if isinstance(answer, list):
        from crewai.utilities.agent_utils import extract_tool_call_info, is_tool_call_list

        if answer and is_tool_call_list(answer):
            calls = []
            for call in answer:
                info = extract_tool_call_info(call)
                if info is None:
                    raise CassetteError(f"cannot record tool call {call!r}")
                call_id, name, args = info
                calls.append({"id": call_id, "name": name,
                              "arguments": args if isinstance(args, str) else json.dumps(args)})
            return {"type": "tool_calls", "calls": calls}
    return {"type": "text", "text": answer if isinstance(answer, str) else str(answer)}


def _decode(entry: dict, response_model: Any) -> Any:
    kind = entry["type"]
    if kind == "model":
        if response_model is not None:
            return response_model.model_validate_json(entry["json"])
        return entry["json"]
    if kind == "tool_calls":
        return [{"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                for c in entry["calls"]]
    return entry["text"]


class Cassette:
    """One recorded scenario: metadata plus the model calls of each agent."""

    def __init__(self, path: Path, data: dict) -> None:
        self.path = path
        self.data = data
        self._cursor: dict[str, int] = {}
        self.drift: list[str] = []

    @classmethod
    def path_for(cls, day: str) -> Path:
        return cassette_dir() / f"{day}.json"

    @classmethod
    def load(cls, day: str) -> "Cassette":
        path = cls.path_for(day)
        if not path.exists():
            days = ", ".join(s.day for s in list_scenarios()) or "none recorded"
            raise CassetteError(f"no cassette for {day} (available: {days})")
        return cls(path, json.loads(path.read_text()))

    @classmethod
    def new(cls, day: str, *, title: str, recorder: str) -> "Cassette":
        data = {"day": day, "title": title, "recorder": recorder,
                "recorded_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "data": "demo calendar, demo weather, demo trails, synthetic run history",
                "pick": "", "native_tools": {}, "calls": {}}
        return cls(cls.path_for(day), data)

    @property
    def recorder(self) -> str:
        return self.data.get("recorder", "?")

    def record(self, role: str, digest: str, answer: Any) -> None:
        self.data["calls"].setdefault(role, []).append({"request": digest, **_encode(answer)})

    def replay(self, role: str, digest: str, response_model: Any) -> Any:
        calls = self.data["calls"].get(role, [])
        index = self._cursor.get(role, 0)
        if index >= len(calls):
            raise CassetteError(f"cassette {self.data['day']} has no call {index + 1} for {role!r}")
        self._cursor[role] = index + 1
        entry = calls[index]
        if entry.get("request") != digest and role not in self.drift:
            self.drift.append(role)
        return _decode(entry, response_model)

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False) + "\n")
        return self.path


class CassetteLLM(BaseLLM):
    """A CrewAI LLM that records another LLM's answers, or replays them."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    model: str = "replay"
    llm_type: str = "cassette"
    mode: str = "replay"
    _tape: Cassette | None = PrivateAttr(default=None)
    _inner: Any = PrivateAttr(default=None)

    @classmethod
    def replaying(cls, tape: Cassette) -> "CassetteLLM":
        llm = cls(model=f"replay of {tape.recorder}", mode="replay")
        llm._tape = tape
        return llm

    @classmethod
    def recording(cls, tape: Cassette, inner: BaseLLM) -> "CassetteLLM":
        llm = cls(model=inner.model, mode="record")
        llm._tape, llm._inner = tape, inner
        return llm

    def call(self, messages, tools=None, callbacks=None, available_functions=None,
             from_task=None, from_agent=None, response_model=None):
        role = (getattr(from_agent, "role", None) or "unknown").strip()
        digest = _digest(messages, tools, response_model)
        if self.mode == "record":
            self._inner.stop = list(self.stop)
            answer = self._inner.call(messages, tools=tools, callbacks=callbacks,
                                      available_functions=available_functions, from_task=from_task,
                                      from_agent=from_agent, response_model=response_model)
            self._tape.record(role, digest, answer)
            self._tape.data["native_tools"][role] = bool(self._inner.supports_function_calling())
            return answer
        return self._tape.replay(role, digest, response_model)

    async def acall(self, messages, tools=None, callbacks=None, available_functions=None,
                    from_task=None, from_agent=None, response_model=None):
        return self.call(messages, tools, callbacks, available_functions, from_task, from_agent, response_model)

    def supports_function_calling(self) -> bool:
        if self.mode == "record":
            return bool(self._inner.supports_function_calling())
        # Replay the same path (native tool calls or text) the recording used.
        return any(self._tape.data.get("native_tools", {}).values())

    def supports_stop_words(self) -> bool:
        return self._inner.supports_stop_words() if self.mode == "record" else True

    def get_context_window_size(self) -> int:
        return self._inner.get_context_window_size() if self.mode == "record" else 131072

    def get_token_usage_summary(self):
        if self.mode == "record":
            return self._inner.get_token_usage_summary()
        return super().get_token_usage_summary()
