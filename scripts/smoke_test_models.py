"""Smoke-test the crew's models through CrewAI before relying on them.

Checks the two things CrewAI 1.15 might not handle for the newest models:
  1. the judgment model inside a tool loop (two tool calls) with a structured
     (output_pydantic) answer
  2. the writer model on a plain-text task
Costs well under a cent on the default models (claude-haiku-5-5). Needs ANTHROPIC_API_KEY.

Decision rule: if check 1 fails with a 400 about thinking blocks or
output_format, set TRAIL_SCOUT_MODEL=claude-opus-5-5 (it passed on 2026-11-27),
and lower TRAIL_SCOUT_AGENT_DAILY_CAP on the public site to match its price.

Usage:
    python scripts/smoke_test_models.py
    TRAIL_SCOUT_MODEL=claude-opus-5-5 python scripts/smoke_test_models.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trailscout import config  # noqa: E402

config.load()

from crewai import Agent, Crew, Process, Task  # noqa: E402
from crewai.tools import tool  # noqa: E402
from pydantic import BaseModel  # noqa: E402

from trailscout.crew.llms import judgment_llm, model_names, writer_llm  # noqa: E402


class Sum(BaseModel):
    total: int
    calls: int


@tool("Add numbers")
def add_numbers(a: int, b: int) -> int:
    """Add two integers and return the sum."""
    return a + b


def check(label: str, crew: Crew, verify) -> bool:
    try:
        result = crew.kickoff()
        ok = verify(result)
        print(f"[{'PASS' if ok else 'FAIL'}] {label}: {result.raw[:160]!r}")
        print(f"       tokens: {result.token_usage}")
        return ok
    except Exception as exc:
        print(f"[FAIL] {label}: {type(exc).__name__}: {str(exc)[:400]}")
        return False


def main() -> int:
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        print("Set ANTHROPIC_API_KEY first.")
        return 2
    judge, writer = model_names()
    print(f"judgment model: {judge}   writer model: {writer}")

    a = Agent(role="Calculator", goal="Add numbers with the tool", backstory="You always use the tool.",
              llm=judgment_llm(), tools=[add_numbers], max_iter=5, verbose=False)
    t = Task(description="Use the Add numbers tool to compute 17 + 25, then use it again to add 8 to that "
                         "result. Report the final total and how many tool calls you made.",
             expected_output="total and calls", output_pydantic=Sum, agent=a)
    ok1 = check("judgment model: tool loop + structured output",
                Crew(agents=[a], tasks=[t], process=Process.sequential),
                lambda r: isinstance(r.pydantic, Sum) and r.pydantic.total == 50)

    w = Agent(role="Writer", goal="Write one line", backstory="Brief.", llm=writer_llm(), verbose=False)
    t2 = Task(description="Write one sentence encouraging a morning trail run.", expected_output="One sentence.", agent=w)
    ok2 = check("writer model: plain text", Crew(agents=[w], tasks=[t2]), lambda r: len(r.raw.strip()) > 10)

    if not ok1:
        print("\nDecision rule: set TRAIL_SCOUT_MODEL=claude-opus-5-5 and re-run this script.")
    return 0 if ok1 and ok2 else 1


if __name__ == "__main__":
    raise SystemExit(main())
