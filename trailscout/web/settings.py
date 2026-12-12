"""Web server settings, read from the environment each time they're needed.

Local use needs none of these. The public website (trailscout.fyi, see
docs/hosting.md) sets:

    TRAIL_SCOUT_PUBLIC=1                         run as a public website (below)
    ANTHROPIC_API_KEY=...                        turns on agent mode (a secret)
    TRAIL_SCOUT_AGENT_DAILY_CAP=100              agent-mode plans allowed per UTC day, for everyone
    TRAIL_SCOUT_PASSPHRASE=...                   optional: agent mode only for people who know it (a secret)
    TRAIL_SCOUT_CLIENT_IP_HEADER=Fly-Client-IP   the header the host's proxy puts the visitor's IP in

Public mode:
- never reads TRAIL_SCOUT_LOCATION, the server's run log or the trail preferences
- asks each visitor when they can run, or reads the busy times of a calendar they
  import (titles never leave their browser)
- uses only the runs a visitor logged in their own browser, sent with each plan
- agent mode: the four agents on the hosted model, for each visitor a few an hour
  and for everyone the daily cap; off, the rules plan at once. Never local Qwen
- rate-limits each visitor, caps request sizes and logs requests without place names

Usage:
    from trailscout.web import settings
    if settings.load().public: ...
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_WINDOW = ("06:30", "08:00")   # what the public page suggests for "When can you run?"
DEFAULT_HIKE_WINDOW = ("06:30", "09:30")   # and for "When can you hike?": hikes take longer
MAX_DAYS_AHEAD = 7                    # the forecast is only useful about a week out
RUN_HISTORY_DAYS = 60                 # a visitor's browser sends at most this much history
MAX_VISITOR_RUNS = 200
MAX_BODY_BYTES = 64 * 1024
CALENDAR_DAYS = 14                    # an imported calendar covers today and the next 13 days
MAX_CALENDAR_BYTES = 1024 * 1024      # a calendar file after the page strips it to times
AGENT_DAILY_CAP = 100                 # about a third of a cent each on claude-haiku-5-5


@dataclass(frozen=True)
class Settings:
    public: bool = False
    passphrase: str | None = None
    agent_daily_cap: int = AGENT_DAILY_CAP
    client_ip_header: str | None = None


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def load() -> Settings:
    cap = os.environ.get("TRAIL_SCOUT_AGENT_DAILY_CAP", "").strip()
    return Settings(
        public=_flag("TRAIL_SCOUT_PUBLIC"),
        passphrase=os.environ.get("TRAIL_SCOUT_PASSPHRASE") or None,
        agent_daily_cap=int(cap) if cap.isdigit() else AGENT_DAILY_CAP,
        client_ip_header=os.environ.get("TRAIL_SCOUT_CLIENT_IP_HEADER", "").strip() or None,
    )
