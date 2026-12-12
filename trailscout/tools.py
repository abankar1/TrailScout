"""Demo data sources and the free-window rule.

The calendar is a weekday template (data/schedule.json) with optional dated
overrides, so it never runs out. The demo weather and the demo trail list are
used offline, in tests and in CI.

Usage:
    from datetime import date
    from trailscout import tools
    tools.get_morning_schedule(date(2026, 12, 4))   # events before 12:00
    tools.get_available_time(date(2026, 12, 4))     # Window(start, end, minutes, ...)
    tools.get_demo_trails()                         # 32 Trail objects from data/trails.csv
    WEATHER=Cloudy python main.py --offline         # override the demo weather
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from .models import Trail, WeatherSummary, Window

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

# The run window opens at wake-up and ends early enough to get ready for the
# first meeting, and never later than LATEST_FINISH.
RUN_WINDOW_START = "06:30"
PRE_MEETING_BUFFER_MIN = 45
LATEST_FINISH = "10:00"

WEATHER_CONDITIONS = ["Sunny", "Shaded", "Cloudy"]
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _schedule_path() -> Path:
    return Path(os.environ.get("TRAIL_SCOUT_SCHEDULE", DATA / "schedule.json"))


def get_morning_schedule(day: date) -> list[dict]:
    """Events before 12:00 on the given day, sorted by start time."""
    schedule = json.loads(_schedule_path().read_text())
    iso = day.isoformat()
    events = schedule.get("dated", {}).get(iso)
    if events is None:
        events = schedule.get("weekly", {}).get(WEEKDAYS[day.weekday()], [])
    morning = [dict(e, date=iso) for e in events if e["start"] < "12:00"]
    return sorted(morning, key=lambda e: e["start"])


def _at(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, datetime.strptime(hhmm, "%H:%M").time())


def get_available_time(day: date) -> Window:
    """Minutes for a run between wake-up and min(first event - buffer, LATEST_FINISH)."""
    schedule = get_morning_schedule(day)
    start = _at(day, RUN_WINDOW_START)
    cap = _at(day, LATEST_FINISH)
    if schedule:
        before_meeting = _at(day, schedule[0]["start"]) - timedelta(minutes=PRE_MEETING_BUFFER_MIN)
        end = min(before_meeting, cap)
        if before_meeting <= cap:
            constraint = (f"first event '{schedule[0]['title']}' at {schedule[0]['start']}, "
                          f"less a {PRE_MEETING_BUFFER_MIN}-min get-ready buffer")
        else:
            constraint = f"first event at {schedule[0]['start']} is late, so capped at {LATEST_FINISH}"
    else:
        end = cap
        constraint = f"no morning events, so capped at {LATEST_FINISH}"
    minutes = max(0, int((end - start).total_seconds() // 60))
    return Window(start=start.strftime("%H:%M"), end=end.strftime("%H:%M"), minutes=minutes,
                  constraint=constraint, events=schedule)


def window_from_busy(day: date, busy: list[dict], start: str | None = None) -> Window:
    """The same rule as get_available_time, on the runner's own calendar: busy times only
    ({"start": "08:30", "end": "09:15"}), never titles. From `start` if the runner set one;
    otherwise from the usual start, moved past any busy time under way then."""
    events = sorted(({"start": b["start"], "end": b["end"], "title": "busy", "date": day.isoformat()}
                     for b in busy if b["start"] < "12:00"), key=lambda e: (e["start"], e["end"]))
    begin = _at(day, start or RUN_WINDOW_START)
    cap = _at(day, LATEST_FINISH)
    moved = ""
    for e in events if start is None else []:
        if _at(day, e["start"]) <= begin < _at(day, e["end"]):
            begin = _at(day, e["end"])
            moved = f"busy until {e['end']}, then "
    start = begin
    upcoming = [e for e in events if _at(day, e["start"]) >= start]
    if upcoming:
        first = upcoming[0]["start"]
        before = _at(day, first) - timedelta(minutes=PRE_MEETING_BUFFER_MIN)
        end = min(before, cap)
        constraint = (f"{moved}your calendar is busy from {first}, less a {PRE_MEETING_BUFFER_MIN}-min "
                      "get-ready buffer" if before <= cap else
                      f"{moved}your calendar is busy from {first}, so capped at {LATEST_FINISH}")
    else:
        end = cap
        nothing = "nothing else" if events else "nothing"
        constraint = f"{moved}{nothing} in your calendar this morning, so capped at {LATEST_FINISH}"
    minutes = max(0, int((end - start).total_seconds() // 60))
    return Window(start=start.strftime("%H:%M"), end=max(end, start).strftime("%H:%M"), minutes=minutes,
                  constraint=constraint, events=events)


def get_demo_weather(day: date) -> WeatherSummary:
    """Mock weather, deterministic per date. WEATHER=Sunny|Shaded|Cloudy overrides it."""
    override = os.environ.get("WEATHER", "").strip().capitalize()
    if override in WEATHER_CONDITIONS:
        return WeatherSummary(condition=override, source="demo (WEATHER override)")
    digest = hashlib.sha256(day.isoformat().encode()).digest()
    condition = WEATHER_CONDITIONS[digest[0] % len(WEATHER_CONDITIONS)]
    return WeatherSummary(condition=condition, source="demo (deterministic by date)")


def surroundings_from_text(text: str) -> str:
    s = text.lower()
    if "mixed" in s:
        return "mixed"
    if any(k in s for k in ("shaded", "canyon", "forest", "creek", "glen", "hollow")):
        return "shaded"
    return "exposed"


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def custom_trail_id(name: str) -> str:
    """The id for a trail TrailScout doesn't know. Capped so it stays within the public
    site's 120-character limit on a logged entry's trail_id."""
    return "custom:" + slug(name)[:100].strip("-")


def get_demo_trails() -> list[Trail]:
    """The 32 fictional trails in data/trails.csv; the header row is the contract."""
    trails = []
    with (DATA / "trails.csv").open(newline="") as f:
        for row in csv.DictReader(f):
            if not row.get("Hike Name"):
                continue
            name = row["Hike Name"].strip()
            surroundings = surroundings_from_text(row["Surrounding Type"])
            trails.append(Trail(
                trail_id=f"demo:{slug(name)}",
                name=name,
                length_km=float(row["Length (km)"]),
                difficulty=row["Strenuous Level"].strip(),
                surroundings=surroundings,
                source="demo",
                surface=row["Surrounding Type"].strip(),
                shape="loop" if "loop" in name.lower() else None,
            ))
    return trails
