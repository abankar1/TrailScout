"""Data-access tools for Trail-Scout.

Each function here is a plain, deterministic data source. The agent layer
(`agent.py`) wraps them as Claude tools; the fallback recommender
(`recommend.py`) calls them directly.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

# The morning run window opens at wake-up and must end with enough buffer to
# shower and get to the first meeting.
RUN_WINDOW_START = "06:30"
PRE_MEETING_BUFFER_MIN = 45

WEATHER_CONDITIONS = ["Sunny", "Shaded", "Cloudy"]


@dataclass
class Trail:
    name: str
    length_km: float
    strenuous_level: str
    surrounding_type: str

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "length_km": self.length_km,
            "strenuous_level": self.strenuous_level,
            "surrounding_type": self.surrounding_type,
        }


def get_morning_schedule(day: date) -> list[dict]:
    """Events before 12:00 on the given day, sorted by start time."""
    calendar = json.loads((DATA / "calendar.json").read_text())
    morning = [
        e for e in calendar["events"]
        if e["date"] == day.isoformat() and e["start"] < "12:00"
    ]
    return sorted(morning, key=lambda e: e["start"])


def get_available_time(day: date) -> dict:
    """Minutes available for a run between wake-up and the first morning event.

    Returns the window start/end and the free minutes after subtracting a
    get-ready buffer before the first meeting.
    """
    schedule = get_morning_schedule(day)
    window_start = datetime.combine(day, datetime.strptime(RUN_WINDOW_START, "%H:%M").time())
    if schedule:
        first_start = datetime.combine(day, datetime.strptime(schedule[0]["start"], "%H:%M").time())
        window_end = first_start - timedelta(minutes=PRE_MEETING_BUFFER_MIN)
        constraint = f"first event '{schedule[0]['title']}' at {schedule[0]['start']}"
    else:
        window_end = datetime.combine(day, datetime.strptime("10:00", "%H:%M").time())
        constraint = "no morning events; capped at a 10:00 finish"
    minutes = max(0, int((window_end - window_start).total_seconds() // 60))
    return {
        "window_start": window_start.strftime("%H:%M"),
        "window_end": window_end.strftime("%H:%M"),
        "available_minutes": minutes,
        "constraint": constraint,
    }


def get_weather(day: date) -> dict:
    """Mock weather: Sunny, Shaded, or Cloudy.

    Deterministic per date so repeated runs agree. Override with the
    WEATHER env var (e.g. WEATHER=Cloudy) for testing.
    """
    override = os.environ.get("WEATHER", "").strip().capitalize()
    if override in WEATHER_CONDITIONS:
        return {"condition": override, "source": "env override"}
    digest = hashlib.sha256(day.isoformat().encode()).digest()
    condition = WEATHER_CONDITIONS[digest[0] % len(WEATHER_CONDITIONS)]
    return {"condition": condition, "source": "mock (deterministic by date)"}


def get_approved_trails() -> list[Trail]:
    """Read the approved-trails list from data/trails.csv."""
    trails = []
    with (DATA / "trails.csv").open(newline="") as f:
        for row in csv.DictReader(f):
            if not row.get("Hike Name"):
                continue
            trails.append(Trail(
                row["Hike Name"].strip(),
                float(row["Length (km)"]),
                row["Strenuous Level"].strip(),
                row["Surrounding Type"].strip(),
            ))
    return trails


# Rough running pace per strenuous level, minutes per km.
PACE_MIN_PER_KM = {"Easy": 6.5, "Moderate": 8.0, "Strenuous": 10.0}


def estimated_duration_min(trail: Trail) -> int:
    return int(trail.length_km * PACE_MIN_PER_KM.get(trail.strenuous_level, 8.0))
