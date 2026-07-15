"""Claude-powered Trail-Scout agent.

Exposes the data sources in `tools.py` as Claude tools and lets the model
reason across calendar, free time, weather, and the approved-trails list to
pick this morning's run. Requires an Anthropic API key (env ANTHROPIC_API_KEY
or an `ant auth login` profile); without one, use the rule-based fallback in
`recommend.py`.

The full working is shown before the answer: every tool call and its result
is printed live as the agent loop runs, so the final suggestion arrives with
its evidence trail already on screen.
"""

from __future__ import annotations

import json
from datetime import date

from anthropic import Anthropic, beta_tool

from . import tools

MODEL = "claude-opus-4-8"

SYSTEM_PROMPT = """\
You are Trail-Scout, a morning-run planning assistant.

Every morning you:
1. Check the user's morning calendar.
2. Work out how much free time they have for a run (the window already
   includes a get-ready buffer before their first meeting).
3. Check the weather (one of: Sunny, Shaded, Cloudy).
4. Read the approved-trails list.
5. Suggest exactly one trail, with one or two alternatives.

Rules:
- Only suggest trails from the approved list — never invent one.
- The estimated run time must fit inside the available window. Assume roughly
  6.5 min/km on easy trails, 8 min/km on moderate, 10 min/km on strenuous.
- Match surroundings to weather: prefer shaded trails when Sunny; open or
  exposed trails are great when Cloudy; anything goes for Shaded conditions.
- Before giving the final pick, show your working: the free window you
  computed, the weather, and which trails you ruled in or out and why.
  Then finish with the pick and one or two alternatives on one line each.
"""


def _log_tool(name: str, payload: str) -> str:
    """Print a tool call + result line so the user sees the agent working."""
    pretty = payload if len(payload) <= 400 else payload[:400] + " …"
    print(f"  [tool] {name}() -> {pretty}")
    return payload


def build_runner(client: Anthropic, day: date):
    """Create a tool runner wired to today's data sources."""

    @beta_tool
    def get_morning_schedule() -> str:
        """Get today's calendar events before noon (start, end, title)."""
        return _log_tool("get_morning_schedule", json.dumps(tools.get_morning_schedule(day)))

    @beta_tool
    def get_available_time() -> str:
        """Get the free running window this morning: start, end, and available minutes after the get-ready buffer."""
        return _log_tool("get_available_time", json.dumps(tools.get_available_time(day)))

    @beta_tool
    def get_weather() -> str:
        """Get this morning's weather condition: Sunny, Shaded, or Cloudy."""
        return _log_tool("get_weather", json.dumps(tools.get_weather(day)))

    @beta_tool
    def get_approved_trails() -> str:
        """Get the approved trails list: name, length in km, strenuous level, and surrounding type."""
        return _log_tool(
            "get_approved_trails",
            json.dumps([t.as_dict() for t in tools.get_approved_trails()]),
        )

    return client.beta.messages.tool_runner(
        model=MODEL,
        max_tokens=4096,
        thinking={"type": "adaptive"},
        system=SYSTEM_PROMPT,
        tools=[get_morning_schedule, get_available_time, get_weather, get_approved_trails],
        messages=[
            {
                "role": "user",
                "content": f"It's the morning of {day.isoformat()}. What trail should I run today?",
            }
        ],
    )


def suggest(day: date) -> str:
    """Run the agent loop, printing tool activity live; return the final text."""
    client = Anthropic()
    runner = build_runner(client, day)

    print(f"Trail-Scout agent ({MODEL}) planning {day.isoformat()} — tool activity:")
    final = None
    for message in runner:
        final = message
        for block in message.content:
            if block.type == "tool_use":
                print(f"  [call] {block.name}({json.dumps(block.input)})")
    print("-" * 52)

    parts = [block.text for block in final.content if block.type == "text"]
    return "\n".join(parts).strip()
