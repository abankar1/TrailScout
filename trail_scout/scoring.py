"""Deterministic trail scoring, shared by the crew's tool and the rules path.

Each part of the score runs from 0 to 1:
  duration_fit  peaks at the target time, not at the size of the window
  weather_fit   surroundings vs today's preference; mixed trails score 0.5
  freshness     0 if run in the last 3 days, 0.5 within 7, else 1
  effort_fit    trail difficulty vs today's effort
score = 0.4*duration + 0.25*weather + 0.2*freshness + 0.15*effort (+0.05 favorite)

Usage:
    from trail_scout import scoring
    rows = scoring.score_trails(trails, target_minutes=45, max_minutes=90,
                                preference="shaded", effort="easy")
    rows[0]["trail_id"], rows[0]["parts"]
"""

from __future__ import annotations

from datetime import date
from typing import Iterable

from .models import SessionTarget, Trail, TrainingLoad, WeatherSummary

PACE_MIN_PER_KM = {"Easy": 6.5, "Moderate": 8.0, "Strenuous": 10.0}
WEIGHTS = {"duration": 0.4, "weather": 0.25, "freshness": 0.2, "effort": 0.15}
FAVORITE_BONUS = 0.05

EFFORT_FIT = {
    "rest": {"Easy": 1.0, "Moderate": 0.3, "Strenuous": 0.0},
    "easy": {"Easy": 1.0, "Moderate": 0.6, "Strenuous": 0.1},
    "moderate": {"Easy": 0.5, "Moderate": 1.0, "Strenuous": 0.6},
    "long": {"Easy": 0.6, "Moderate": 1.0, "Strenuous": 0.8},
}


def estimate_minutes(trail: Trail) -> int:
    return round(trail.length_km * PACE_MIN_PER_KM.get(trail.difficulty, 8.0))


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
) -> list[dict]:
    """Rank trails that fit max_minutes. Each row carries its score breakdown."""
    excluded = set(exclude_ids)
    rows = []
    for t in trails:
        est = estimate_minutes(t)
        if t.trail_id in excluded or est > max_minutes or est <= 0:
            continue
        parts = {
            "duration": round(duration_fit(est, target_minutes), 3),
            "weather": weather_fit(t.surroundings, preference),
            "freshness": freshness(t.trail_id, load),
            "effort": EFFORT_FIT.get(effort, EFFORT_FIT["easy"]).get(t.difficulty, 0.5),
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
KM_TOLERANCE = 0.2   # "about 8 km" means 6.4 to 9.6 km


def km_range(km: float) -> tuple[float, float]:
    return round(km * (1 - KM_TOLERANCE), 1), round(km * (1 + KM_TOLERANCE), 1)


def with_request(target: SessionTarget, effort: str | None, minutes: int | None,
                 window_minutes: int) -> SessionTarget:
    """The runner's own effort and minutes win over a computed target; what they left
    unset keeps the target's value (or, for minutes, the usual length of their effort)."""
    if not (effort or minutes):
        return target
    asked = " and ".join(p for p in (f"{effort} effort" if effort else "", f"{minutes} min" if minutes else "") if p)
    new_effort = effort or (target.effort if target.effort != "rest" else "easy")
    new_minutes = minutes or (EFFORT_MINUTES[new_effort] if effort and effort != target.effort
                              else target.target_minutes) or EFFORT_MINUTES[new_effort]
    return SessionTarget(effort=new_effort, target_minutes=min(new_minutes, window_minutes),
                         rationale=f"you asked for {asked}")


def default_target(load: TrainingLoad | None, window_minutes: int, day: date) -> SessionTarget:
    """The rules path's stand-in for the coach."""
    weekend = day.weekday() >= 5
    since_long = load.days_since_long if load else None
    since_hard = load.days_since_hard if load else None
    if load and load.days_since_last_run == 1 and load.runs_7d >= 6:
        effort, minutes, why = "easy", 30, "six runs in the last week, so keep it short and easy"
    elif weekend and (since_long is None or since_long >= 6):
        effort, minutes, why = "long", 100, "weekend with no long run in the last 6 days"
    elif since_hard is None or since_hard >= 2:
        effort, minutes, why = "moderate", 60, "at least 2 days since the last hard or long run"
    else:
        effort, minutes, why = "easy", 45, "a hard or long run was in the last 2 days"
    minutes = min(minutes, window_minutes)
    return SessionTarget(effort=effort, target_minutes=minutes, rationale=why)
