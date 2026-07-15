"""Claude-powered trail agent.

Exposes the data sources in `tools.py` as Claude tools and lets the model
reason across calendar, free time, weather, and the approved-trails list to
pick this morning's run. Requires an Anthropic API key (env ANTHROPIC_API_KEY
or an `ant auth login` profile); without one, use the rule-based fallback in
`recommend.py`.
"""

from __future__ import annotations

import json
from datetime import date

from anthropic import Anthropic, beta_tool

from . import tools

MODEL = "claude-opus-4-8"

SYSTEM_PROMPT = """\
You are trail-scout, a morning-run planning assistant.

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
- Keep the final answer short: the pick, why it fits the time and weather,
  and the alternatives on one line each.
"""


def _run_date(day: date) -> date:
    return day


def build_runner(client: Anthropic, day: date):
    """Create a tool runner wired to today's data sources."""

    @beta_tool
    def get_morning_schedule() -> str:
        """Get today's calendar events before noon (start, end, title)."""
        return json.dumps(tools.get_morning_schedule(day))

    @beta_tool
    def get_available_time() -> str:
        """Get the free running window this morning: start, end, and available minutes after the get-ready buffer."""
        return json.dumps(tools.get_available_time(day))

    @beta_tool
    def get_weather() -> str:
        """Get this morning's weather condition: Sunny, Shaded, or Cloudy."""
        return json.dumps(tools.get_weather(day))

    @beta_tool
    def get_approved_trails() -> str:
        """Get the approved trails list: name, length in km, strenuous level, and surrounding type."""
        return json.dumps([t.as_dict() for t in tools.get_approved_trails()])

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
    """Run the agent loop and return the final suggestion text."""
    client = Anthropic()
    runner = build_runner(client, day)
    final = runner.until_done()
    parts = [block.text for block in final.content if block.type == "text"]
    return "\n".join(parts).strip()
