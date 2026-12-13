"""Shared data shapes for TrailScout.

Plain Python fills every numeric field here: windows, distances, durations,
weather figures and training load. The crew's agents read these as inputs and
answer with the three judgment models at the bottom (SessionTarget,
ConditionsReport, TrailPick; a hike plan uses HikeTarget and
HikeConditionsReport, the same answers worded for a hike).

A plan is for a run or a hike. A run is the default, and everything a run plan
sends to the models is exactly as it was before hikes existed: the replay
cassettes were recorded on those bytes. So hike-only fields are left out of
the JSON while they are unused (see RunRecord and TrainingLoad).

Usage:
    from trailscout.models import Trail
    Trail(trail_id="demo:old-mill-path", name="Old Mill Path", length_km=5.0,
          difficulty="Easy", surroundings="shaded")
"""

from __future__ import annotations

from typing import Literal

from crewai.flow.flow import FlowState
from pydantic import BaseModel, Field, SerializationInfo, field_validator, model_serializer

Difficulty = Literal["Easy", "Moderate", "Strenuous"]
Surroundings = Literal["shaded", "exposed", "mixed"]
Effort = Literal["rest", "easy", "moderate", "long"]
LoggedEffort = Literal["easy", "moderate", "long", "hard"]
Preference = Literal["shaded", "exposed", "any"]
Condition = Literal["Sunny", "Shaded", "Cloudy"]
Activity = Literal["run", "hike"]

# Serialization context that shows every activity field: each logged run's "activity": "run"
# and the training load's hike fields. The run log's CSV and a hike plan's coach use it.
SHOW_ACTIVITY = {"show_activity": True}


def _showing_activity(info: SerializationInfo) -> bool:
    return bool((info.context or {}).get("show_activity"))


def _picks_inside(spec, field: str) -> bool:
    """Whether a model_dump include or exclude picks out parts of `field`, not all of it."""
    return isinstance(spec, dict) and isinstance(spec.get(field), (dict, set))


class Trail(BaseModel):
    trail_id: str
    name: str
    length_km: float = Field(description="Distance on foot: the loop, or out and back")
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


# The public site without a calendar or times: someone looking for a trail, not fitting one
# into a morning. Any trail length fits, and the forecast covers the day's usual outing hours.
OPEN_DAY = ("06:00", "20:00")
ANY_TIME = "any time that day: no calendar or times"


def any_time(w: Window | None) -> bool:
    """Whether the window is the open day of a plan with no calendar and no times."""
    return w is not None and w.constraint == ANY_TIME


class RunRequest(BaseModel):
    """What the runner (or hiker) asked for. Anything left unset is decided as usual:
    effort and minutes by the coach (or the rules), the window by the calendar, and any
    nearby trail that fits the window is a candidate. A run is the default, so it is
    stored as activity None: a plain run plan has nothing set."""

    activity: Literal["run", "hike"] | None = Field(
        default=None, description="hike: walking pace and hike-length targets. A run is stored as None")
    effort: Literal["easy", "moderate", "long"] | None = None
    minutes: int | None = Field(default=None, gt=0, description="Time on the trail to aim for")
    km: float | None = Field(default=None, gt=0, description="Trail length, about (within 20%)")
    start: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM")
    end: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="HH:MM")
    # The kind of trail: each one set keeps only the trails that match.
    difficulty: Difficulty | None = None
    shape: Literal["loop", "out-and-back"] | None = None
    surroundings: Literal["shaded", "exposed"] | None = Field(
        default=None, description="shaded keeps shaded and mixed trails; exposed keeps exposed and mixed")

    @field_validator("activity", mode="before")
    @classmethod
    def _run_is_the_default(cls, value):
        return None if value == "run" else value

    def is_set(self) -> bool:
        return any(v is not None for v in self.model_dump().values())

    def describe(self) -> str:
        parts = []
        if self.activity == "hike":
            parts.append("a hike")
        if self.effort:
            parts.append(f"{self.effort} effort")
        if self.minutes:
            parts.append(f"{self.minutes} min")
        if self.km:
            parts.append(f"a trail of about {self.km:g} km")
        if self.difficulty:
            parts.append(f"{self.difficulty.lower()} trails")
        if self.shape:
            parts.append("a loop" if self.shape == "loop" else "an out-and-back trail")
        if self.surroundings:
            parts.append("shade" if self.surroundings == "shaded" else "open views")
        if self.start or self.end:
            verb = "hiking" if self.activity == "hike" else "running"
            parts.append(f"{verb} {self.start or 'from the usual start'} to {self.end or 'the usual end'}")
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
    """A run or a hike someone did. A run leaves "activity" out of its JSON unless asked
    (SHOW_ACTIVITY), so a log of runs serializes exactly as it did before hikes."""

    date: str
    trail_id: str
    trail_name: str
    km: float
    minutes: int
    effort: LoggedEffort
    notes: str = ""
    activity: Activity = "run"

    @field_validator("activity", mode="before")
    @classmethod
    def _blank_is_a_run(cls, value):
        return value or "run"      # older logs have no activity column, or a blank one

    @model_serializer(mode="wrap")
    def _hide_run_tag(self, handler, info):
        data = handler(self)
        if data.get("activity") == "run" and not _showing_activity(info):
            del data["activity"]
        return data


HIKE_LOAD_FIELDS = ("hikes_7d", "hike_km_7d", "hike_minutes_7d", "days_since_last_hike",
                    "days_since_long_hike", "days_since_hard_hike")


class TrainingLoad(BaseModel):
    """What the logged runs and hikes add up to before the plan day. The run fields count
    runs only; the hike fields (at the end) count hikes and appear in the JSON only when
    hikes were logged, or on request (SHOW_ACTIVITY). Freshness (trail_days_ago) and
    last_runs cover both, and when any hike was logged every last_runs entry says which
    it was."""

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
    hikes_7d: int = 0
    hike_km_7d: float = 0.0
    hike_minutes_7d: int = 0
    days_since_last_hike: int | None = None
    days_since_long_hike: int | None = None
    days_since_hard_hike: int | None = None

    @model_serializer(mode="wrap")
    def _hide_unused_hike_fields(self, handler, info):
        data = handler(self)
        if self.hiked or _showing_activity(info):
            if not (_picks_inside(info.include, "last_runs") or _picks_inside(info.exclude, "last_runs")):
                for entry, record in zip(data.get("last_runs", []), self.last_runs):
                    entry.setdefault("activity", record.activity)
        else:
            for name in HIKE_LOAD_FIELDS:
                data.pop(name, None)
        return data

    @property
    def empty(self) -> bool:
        """No runs before the plan day (a first-time visitor on the public site)."""
        return self.days_since_last_run is None

    @property
    def hiked(self) -> bool:
        """At least one hike logged before the plan day."""
        return self.days_since_last_hike is not None

    @property
    def nothing_logged(self) -> bool:
        """No runs and no hikes before the plan day."""
        return self.empty and not self.hiked

    def recency(self) -> str:
        """'last run 1 day ago, last long run 6 days ago, no hard or long run logged'"""
        def ago(days: int | None, what: str) -> str:
            if days is None:
                return f"no {what} logged"
            return f"last {what} {days} day{'' if days == 1 else 's'} ago"
        return ", ".join([ago(self.days_since_last_run, "run"), ago(self.days_since_long, "long run"),
                          ago(self.days_since_hard, "hard or long run")])

    def hike_summary(self) -> str | None:
        """'2 hikes, 9.5 km in 7 days; last hike 1 day ago, ...', or None when no hike was logged."""
        if not self.hiked:
            return None
        def ago(days: int | None, what: str) -> str:
            if days is None:
                return f"no {what} logged"
            return f"last {what} {days} day{'' if days == 1 else 's'} ago"
        recency = ", ".join([ago(self.days_since_last_hike, "hike"), ago(self.days_since_long_hike, "long hike"),
                             ago(self.days_since_hard_hike, "hard or long hike")])
        return (f"{self.hikes_7d} hike{'' if self.hikes_7d == 1 else 's'}, {self.hike_km_7d} km in 7 days; "
                f"{recency}")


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


# A hike plan's crew answers with these. They are the same answers, worded for a hike: CrewAI
# shows the answer's JSON schema (docstring and field descriptions included) to the model,
# and the run ones above must stay exactly as they are for the replay cassettes.

class HikeTarget(SessionTarget):
    """The coach's call for today's hike."""

    target_minutes: int = Field(ge=0, description="Hiking time to aim for, at walking pace, within the free window")


class HikeConditionsReport(ConditionsReport):
    """The conditions analyst's read of the weather for the hiking window."""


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
    asked: RunRequest = RunRequest()  # the runner's own choices, if any (a hike, too)
    public: bool = False              # the public website: no calendar, saved location or server run log
    visitor_runs: list[RunRecord] = []  # public site: the runs this visitor logged in their browser
    busy: list[dict] | None = None    # the plan day's busy times from a calendar the runner imported
                                      # (start, end; no titles). None: no imported calendar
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

    @property
    def activity(self) -> str:
        """"hike" or "run": what this plan is for. Every pace-dependent step uses this one value."""
        return self.asked.activity or "run"
