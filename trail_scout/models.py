"""Shared data shapes for Trail-Scout.

Plain Python fills every numeric field here: windows, distances, durations,
weather figures and training load. The crew's agents read these as inputs and
answer with the three judgment models at the bottom (SessionTarget,
ConditionsReport, TrailPick).

Usage:
    from trail_scout.models import Trail
    Trail(trail_id="demo:old-mill-path", name="Old Mill Path", length_km=5.0,
          difficulty="Easy", surroundings="shaded")
"""

from __future__ import annotations

from typing import Literal

from crewai.flow.flow import FlowState
from pydantic import BaseModel, Field

Difficulty = Literal["Easy", "Moderate", "Strenuous"]
Surroundings = Literal["shaded", "exposed", "mixed"]
Effort = Literal["rest", "easy", "moderate", "long"]
LoggedEffort = Literal["easy", "moderate", "long", "hard"]
Preference = Literal["shaded", "exposed", "any"]
Condition = Literal["Sunny", "Shaded", "Cloudy"]


class Trail(BaseModel):
    trail_id: str
    name: str
    length_km: float = Field(description="Distance of the run: the loop, or out and back")
    difficulty: Difficulty
    surroundings: Surroundings
    source: Literal["demo", "osm"] = "demo"
    distance_km: float | None = Field(default=None, description="From home to the nearest point")
    surface: str | None = None
    shape: Literal["loop", "out-and-back"] | None = None
    favorite: bool = False


class Window(BaseModel):
    start: str
    end: str
    minutes: int
    constraint: str
    events: list[dict] = []


class RunRequest(BaseModel):
    """What the runner asked for. Anything left unset is decided as usual: effort and
    minutes by the coach (or the rules), the run window by the calendar."""

    effort: Literal["easy", "moderate", "long"] | None = None
    minutes: int | None = Field(default=None, gt=0, description="Running time to aim for")
    km: float | None = Field(default=None, gt=0, description="Trail length, about (within 20%)")
    start: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM")
    end: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM")

    def is_set(self) -> bool:
        return any(v is not None for v in self.model_dump().values())

    def describe(self) -> str:
        parts = []
        if self.effort:
            parts.append(f"{self.effort} effort")
        if self.minutes:
            parts.append(f"{self.minutes} min")
        if self.km:
            parts.append(f"a trail of about {self.km:g} km")
        if self.start or self.end:
            parts.append(f"running {self.start or 'from the usual start'} to {self.end or 'the usual end'}")
        return ", ".join(parts)


class WeatherSummary(BaseModel):
    condition: Condition
    source: str
    temp_c_min: float | None = None
    temp_c_max: float | None = None
    feels_like_c_min: float | None = None
    feels_like_c_max: float | None = None
    precip_prob_max: int | None = None
    precip_mm_window: float | None = None
    rain_last_48h_mm: float | None = None
    wind_kmh_max: float | None = None
    uv_max: float | None = None
    cloud_cover_avg: float | None = None
    us_aqi_max: int | None = None
    sunrise: str | None = None
    sunset: str | None = None


class RunRecord(BaseModel):
    date: str
    trail_id: str
    trail_name: str
    km: float
    minutes: int
    effort: LoggedEffort
    notes: str = ""


class TrainingLoad(BaseModel):
    source: str
    runs_7d: int = 0
    km_7d: float = 0.0
    minutes_7d: int = 0
    km_14d: float = 0.0
    days_since_last_run: int | None = None
    days_since_long: int | None = None
    days_since_hard: int | None = None
    trail_days_ago: dict[str, int] = Field(
        default_factory=dict, description="trail_id -> days since last run on it (last 14 days)"
    )
    last_runs: list[RunRecord] = []


class SessionTarget(BaseModel):
    """The coach's call for today."""

    effort: Effort
    target_minutes: int = Field(ge=0, description="Running time to aim for, within the free window")
    rationale: str


class ConditionsReport(BaseModel):
    """The conditions analyst's read of the weather for the run window."""

    preference: Preference = Field(description="Which surroundings suit today")
    avoid_unpaved: bool = Field(default=False, description="True when recent rain makes dirt trails muddy")
    start_after: str | None = Field(default=None, description="HH:MM, e.g. sunrise, or null")
    hazards: list[str] = []
    gear: list[str] = []
    rationale: str


class TrailPick(BaseModel):
    """The trail selector's choice. trail_id must come from the candidate list."""

    trail_id: str
    trail_name: str
    est_minutes: int
    alternatives: list[str] = Field(default_factory=list, description="Up to two other trail_ids")
    reasons: list[str] = []


class ScoutState(FlowState):
    """State carried through TrailScoutFlow."""

    day: str = ""
    near: str | None = None
    radius_km: float = 6.0
    offline: bool = False
    backend: str = "rules"            # replay | qwen | hosted | rules (see crew/llms.py)
    record: bool = False              # record the crew's model calls into a cassette
    verbose: bool = True
    location_label: str = "demo data"
    window: Window | None = None
    weather: WeatherSummary | None = None
    load: TrainingLoad | None = None
    trails: list[Trail] = []
    trails_source: str = ""
    asked: RunRequest = RunRequest()  # the runner's own choices, if any
    no_trails: str | None = None      # why there are no real trails for a real place (no demo stand-ins)
    shortlist: list[dict] = []
    target: SessionTarget | None = None
    conditions: ConditionsReport | None = None
    pick: TrailPick | None = None
    brief: str = ""
    path: str = ""
    trace: list[str] = []
    notes: list[str] = []
    token_usage: dict | None = None
    model_label: str = ""
