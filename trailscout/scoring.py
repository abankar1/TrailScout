"""Deterministic trail scoring, shared by the crew's tool and the rules path.

Each part of the score runs from 0 to 1:
  duration_fit  peaks at the target time, not at the size of the window
  weather_fit   surroundings vs today's preference; mixed trails score 0.5
  freshness     0 if run or hiked in the last 3 days, 0.5 within 7, else 1
  effort_fit    trail difficulty vs today's effort
score = 0.4*duration + 0.25*weather + 0.2*freshness + 0.15*effort (+0.05 favorite)

A run and a hike differ in pace (time on a trail), in how difficulty suits each
effort, and in the usual minutes per effort. Each table has a run version and a
hike version; a plan passes its activity ("run" or "hike") to every function
here, and the run tables are the ones the replay cassettes were recorded with.

Usage:
    from trailscout import scoring
    rows = scoring.score_trails(trails, target_minutes=45, max_minutes=90,
                                preference="shaded", effort="easy")
    rows = scoring.score_trails(trails, target_minutes=90, max_minutes=180,
                                preference="any", effort="moderate", activity="hike")
    rows[0]["trail_id"], rows[0]["parts"]
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Iterable

from .models import RunRequest, SessionTarget, Trail, TrainingLoad, WeatherSummary

PACE_MIN_PER_KM = {"Easy": 6.5, "Moderate": 8.0, "Strenuous": 10.0}             # running
HIKE_PACE_MIN_PER_KM = {"Easy": 12.0, "Moderate": 15.0, "Strenuous": 20.0}      # walking: 5, 4 and 3 km/h
WEIGHTS = {"duration": 0.4, "weather": 0.25, "freshness": 0.2, "effort": 0.15}
FAVORITE_BONUS = 0.05

EFFORT_FIT = {
    "rest": {"Easy": 1.0, "Moderate": 0.3, "Strenuous": 0.0},
    "easy": {"Easy": 1.0, "Moderate": 0.6, "Strenuous": 0.1},
    "moderate": {"Easy": 0.5, "Moderate": 1.0, "Strenuous": 0.6},
    "long": {"Easy": 0.6, "Moderate": 1.0, "Strenuous": 0.8},
}
# A long hike is the big day out, so steep trails suit it best; an easy hike stays on easy ground.
HIKE_EFFORT_FIT = {
    "rest": {"Easy": 1.0, "Moderate": 0.3, "Strenuous": 0.0},
    "easy": {"Easy": 1.0, "Moderate": 0.5, "Strenuous": 0.0},
    "moderate": {"Easy": 0.6, "Moderate": 1.0, "Strenuous": 0.6},
    "long": {"Easy": 0.3, "Moderate": 0.8, "Strenuous": 1.0},
}


def pace_for(activity: str = "run") -> dict[str, float]:
    """Minutes per km by difficulty: walking pace for a hike, running pace otherwise."""
    return HIKE_PACE_MIN_PER_KM if activity == "hike" else PACE_MIN_PER_KM


def estimate_minutes(trail: Trail, activity: str = "run") -> int:
    pace = pace_for(activity)
    return round(trail.length_km * pace.get(trail.difficulty, pace["Moderate"]))


def weather_fit(surroundings: str, preference: str) -> float:
    if preference == "any":
        return 1.0
    if surroundings == "mixed":
        return 0.5
    return 1.0 if surroundings == preference else 0.0


def duration_fit(est_minutes: int, target_minutes: int) -> float:
    if target_minutes <= 0:
        return 0.0
    return 1.0 - min(1.0, abs(est_minutes - target_minutes) / target_minutes)


def freshness(trail_id: str, load: TrainingLoad | None) -> float:
    if load is None or trail_id not in load.trail_days_ago:
        return 1.0
    days = load.trail_days_ago[trail_id]
    if days <= 3:
        return 0.0
    if days <= 7:
        return 0.5
    return 1.0


def preference_for(weather: WeatherSummary) -> str:
    """Default surroundings preference used by the rules path."""
    hot = (weather.feels_like_c_max or 0) >= 26
    windy = (weather.wind_kmh_max or 0) >= 35
    if weather.condition == "Sunny" or hot or windy:
        return "shaded"
    if weather.condition == "Cloudy":
        return "exposed"
    return "any"


def score_trails(
    trails: Iterable[Trail],
    *,
    target_minutes: int,
    max_minutes: int,
    preference: str = "any",
    effort: str = "easy",
    load: TrainingLoad | None = None,
    exclude_ids: Iterable[str] = (),
    top: int | None = 8,
    activity: str = "run",
) -> list[dict]:
    """Rank trails that fit max_minutes at the activity's pace. Each row carries its score breakdown."""
    excluded = set(exclude_ids)
    fit = HIKE_EFFORT_FIT if activity == "hike" else EFFORT_FIT
    rows = []
    for t in trails:
        est = estimate_minutes(t, activity)
        if t.trail_id in excluded or est > max_minutes or est <= 0:
            continue
        parts = {
            "duration": round(duration_fit(est, target_minutes), 3),
            "weather": weather_fit(t.surroundings, preference),
            "freshness": freshness(t.trail_id, load),
            "effort": fit.get(effort, fit["easy"]).get(t.difficulty, 0.5),
        }
        score = sum(WEIGHTS[k] * v for k, v in parts.items()) + (FAVORITE_BONUS if t.favorite else 0)
        rows.append({
            "trail_id": t.trail_id,
            "name": t.name,
            "length_km": t.length_km,
            "difficulty": t.difficulty,
            "surroundings": t.surroundings,
            "surface": t.surface,
            "shape": t.shape,
            "distance_km": t.distance_km,
            "favorite": t.favorite,
            "est_minutes": est,
            "score": round(score, 3),
            "parts": parts,
        })
    rows.sort(key=lambda r: (-r["score"], r["distance_km"] or 0, r["name"]))
    return rows[:top] if top else rows


EFFORT_MINUTES = {"easy": 45, "moderate": 60, "long": 100}
HIKE_EFFORT_MINUTES = {"easy": 60, "moderate": 90, "long": 150}
KM_TOLERANCE = 0.2   # "about 8 km" means 6.4 to 9.6 km


def effort_minutes(activity: str = "run") -> dict[str, int]:
    """The usual minutes for each effort: a run's, or a hike's."""
    return HIKE_EFFORT_MINUTES if activity == "hike" else EFFORT_MINUTES


def km_range(km: float) -> tuple[float, float]:
    return round(km * (1 - KM_TOLERANCE), 1), round(km * (1 + KM_TOLERANCE), 1)


def trail_filters(asked: RunRequest) -> list[tuple[str, Callable[[Trail], bool]]]:
    """The runner's trail choices (length, difficulty, shape, shade) as (label, keep) pairs.
    Each label finishes "trails that are ...", e.g. "about 8 km (6.4 to 9.6 km)"."""
    out: list[tuple[str, Callable[[Trail], bool]]] = []
    if asked.km:
        lo, hi = km_range(asked.km)
        out.append((f"about {asked.km:g} km ({lo:g} to {hi:g} km)", lambda t: lo <= t.length_km <= hi))
    if asked.difficulty:
        level = asked.difficulty
        out.append((f"rated {level.lower()}", lambda t: t.difficulty == level))
    if asked.shape:
        shape = asked.shape
        out.append(("a loop" if shape == "loop" else "out and back", lambda t: t.shape == shape))
    if asked.surroundings:
        kind = asked.surroundings
        out.append((f"{kind} or mixed", lambda t: t.surroundings in (kind, "mixed")))
    return out


def join_and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def with_request(target: SessionTarget, effort: str | None, minutes: int | None,
                 window_minutes: int, activity: str = "run") -> SessionTarget:
    """The runner's own effort and minutes win over a computed target; what they left
    unset keeps the target's value (or, for minutes, the usual length of their effort,
    a run's or a hike's)."""
    if not (effort or minutes):
        return target
    usual = effort_minutes(activity)
    asked = " and ".join(p for p in (f"{effort} effort" if effort else "", f"{minutes} min" if minutes else "") if p)
    new_effort = effort or (target.effort if target.effort != "rest" else "easy")
    new_minutes = minutes or (usual[new_effort] if effort and effort != target.effort
                              else target.target_minutes) or usual[new_effort]
    return SessionTarget(effort=new_effort, target_minutes=min(new_minutes, window_minutes),
                         rationale=f"you asked for {asked}")


def default_target(load: TrainingLoad | None, window_minutes: int, day: date,
                   activity: str = "run") -> SessionTarget:
    """The rules path's stand-in for the coach. Logged hikes count too, because the same legs
    do both: a hike is an outing, and a long or hard hike a long or hard day. A log of runs
    only gets exactly the targets (and rationales) it always did."""
    if activity == "hike":
        return hike_target(load, window_minutes, day)
    weekend = day.weekday() >= 5
    one, many = ("run or hike", "runs or hikes") if load is not None and load.hiked else ("run", "runs")
    out_7d = (load.runs_7d + load.hikes_7d) if load else 0
    last_out = _soonest(load.days_since_last_run, load.days_since_last_hike) if load else None
    since_long = _soonest(load.days_since_long, load.days_since_long_hike) if load else None
    since_hard = _soonest(load.days_since_hard, load.days_since_hard_hike) if load else None
    if load is not None and load.nothing_logged:
        effort, minutes, why = "moderate", 60, "no runs logged yet, so a steady moderate run"
    elif last_out == 1 and out_7d >= 6:
        effort, minutes, why = "easy", 30, f"six {many} in the last week, so keep it short and easy"
    elif weekend and (since_long is None or since_long >= 6):
        effort, minutes, why = "long", 100, f"weekend with no long {one} in the last 6 days"
    elif since_hard is None or since_hard >= 2:
        effort, minutes, why = "moderate", 60, f"at least 2 days since the last hard or long {one}"
    else:
        effort, minutes, why = "easy", 45, f"a hard or long {one} was in the last 2 days"
    minutes = min(minutes, window_minutes)
    return SessionTarget(effort=effort, target_minutes=minutes, rationale=why)


def _soonest(*days: int | None) -> int | None:
    known = [d for d in days if d is not None]
    return min(known) if known else None


def hike_target(load: TrainingLoad | None, window_minutes: int, day: date) -> SessionTarget:
    """The rules path's stand-in for the coach, for a hike. Runs count too: the same legs do
    both. Unlike a run, recovery comes before the weekend's long outing, because a long hike
    the day after a hard or long one is exactly what to avoid."""
    usual = HIKE_EFFORT_MINUTES
    weekend = day.weekday() >= 5
    out_7d = (load.runs_7d + load.hikes_7d) if load else 0
    last_out = _soonest(load.days_since_last_run, load.days_since_last_hike) if load else None
    last_hard = _soonest(load.days_since_hard, load.days_since_hard_hike) if load else None
    since_long_hike = load.days_since_long_hike if load else None
    if load is not None and load.nothing_logged:
        effort, minutes, why = "moderate", usual["moderate"], "nothing logged yet, so a steady moderate hike"
    elif last_out == 1 and out_7d >= 6:
        effort, minutes, why = "easy", 45, "six runs or hikes in the last week, so keep it short and easy"
    elif last_hard is not None and last_hard <= 1:
        effort, minutes, why = "easy", usual["easy"], "a hard or long run or hike yesterday, so an easy hike"
    elif weekend and (since_long_hike is None or since_long_hike >= 6):
        if window_minutes >= usual["long"]:
            effort, minutes, why = "long", usual["long"], "weekend with no long hike in the last 6 days"
        else:
            effort, minutes, why = ("moderate", usual["moderate"],
                                    f"weekend, but {window_minutes} min is too short for a long hike")
    else:
        effort, minutes, why = "moderate", usual["moderate"], "no hard or long outing yesterday, so a steady moderate hike"
    minutes = min(minutes, window_minutes)
    return SessionTarget(effort=effort, target_minutes=minutes, rationale=why)
