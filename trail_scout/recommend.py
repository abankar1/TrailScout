"""Rule-based trail recommender — the no-API-key fallback path.

Mirrors the reasoning the Claude agent does: fit the run into the free
morning window, then prefer trails whose surroundings suit the weather.
The full decision trace (every step, every trail evaluated) is part of the
result so the report shows *how* the answer was reached before the answer.
"""

from __future__ import annotations

from datetime import date

from . import tools


def _weather_fit(surrounding: str, condition: str) -> tuple[int, str]:
    """Score how well a surrounding type suits the weather (0-2, higher better)."""
    s = surrounding.lower()
    shaded = any(k in s for k in ("shaded", "canyon", "forest", "creek"))
    exposed = any(k in s for k in ("exposed", "open", "ridge"))
    if condition == "Sunny":
        if shaded:
            return 2, "shaded cover is ideal in direct sun"
        return 0, "exposed under direct sun"
    if condition == "Cloudy":
        if exposed:
            return 2, "open views shine on a cool cloudy morning"
        return 1, "fine, though shade matters less today"
    # "Shaded" conditions — everything works
    return 1, "any surroundings work in shaded conditions"


def recommend(day: date) -> dict:
    trace: list[str] = []

    # Step 1 — calendar
    schedule = tools.get_morning_schedule(day)
    trace.append(f"Step 1/4  Read calendar for {day.isoformat()}: "
                 f"{len(schedule)} morning event(s) before 12:00.")
    for e in schedule:
        trace.append(f"          - {e['start']}-{e['end']}  {e['title']}")

    # Step 2 — available time
    window = tools.get_available_time(day)
    trace.append(
        f"Step 2/4  Compute free window: wake-up {window['window_start']} -> "
        f"{window['window_end']} ({window['constraint']}; includes a "
        f"{tools.PRE_MEETING_BUFFER_MIN}-min get-ready buffer) = "
        f"{window['available_minutes']} min for a run."
    )

    # Step 3 — weather
    weather = tools.get_weather(day)
    trace.append(f"Step 3/4  Check weather: {weather['condition']} [{weather['source']}].")

    # Step 4 — evaluate every approved trail
    trails = tools.get_approved_trails()
    trace.append(f"Step 4/4  Evaluate {len(trails)} approved trails from data/trails.xlsx "
                 f"(assumed pace, min/km: {tools.PACE_MIN_PER_KM}):")

    scored = []
    for trail in trails:
        duration = tools.estimated_duration_min(trail)
        if duration > window["available_minutes"]:
            trace.append(
                f"          x {trail.name}: {trail.length_km} km {trail.strenuous_level} "
                f"~{duration} min — does NOT fit the {window['available_minutes']}-min window."
            )
            continue
        fit, why = _weather_fit(trail.surrounding_type, weather["condition"])
        time_use = duration / max(window["available_minutes"], 1)
        score = fit + time_use
        scored.append((score, trail, duration))
        trace.append(
            f"          + {trail.name}: ~{duration} min fits; weather-fit {fit}/2 "
            f"({why}); window-use {time_use:.2f} -> score {score:.2f}."
        )

    scored.sort(key=lambda t: t[0], reverse=True)
    if scored:
        ranking = ", ".join(f"{t.name} ({s:.2f})" for s, t, _ in scored[:3])
        trace.append(f"Decision  Rank by score (weather fit + share of window used): {ranking}.")

    result = {
        "date": day.isoformat(),
        "weather": weather,
        "window": window,
        "morning_events": schedule,
        "trace": trace,
    }
    if not scored:
        result["suggestion"] = None
        result["reason"] = (
            f"No approved trail fits the {window['available_minutes']} free minutes "
            f"this morning. Consider a short street run instead."
        )
        return result

    _, best, duration = scored[0]
    result["suggestion"] = best.as_dict()
    result["estimated_duration_min"] = duration
    result["reason"] = (
        f"{best.name} ({best.length_km} km, {best.strenuous_level.lower()}, "
        f"{best.surrounding_type.lower()}) takes about {duration} min, which fits your "
        f"{window['available_minutes']}-minute window ({window['window_start']}-"
        f"{window['window_end']}) and suits {weather['condition'].lower()} conditions."
    )
    result["alternatives"] = [t.as_dict() | {"estimated_duration_min": d} for _, t, d in scored[1:3]]
    return result


def format_report(result: dict, verbose: bool = True) -> str:
    lines = [
        f"Trail-Scout — morning run plan for {result['date']}",
        "=" * 52,
    ]
    if verbose:
        lines.append("How this suggestion was made:")
        lines.extend(result["trace"])
        lines.append("-" * 52)
    lines += [
        f"Weather:   {result['weather']['condition']} ({result['weather']['source']})",
        f"Free time: {result['window']['available_minutes']} min "
        f"({result['window']['window_start']}-{result['window']['window_end']})",
        "",
    ]
    if result["suggestion"]:
        s = result["suggestion"]
        lines.append(
            f">> {s['name']} — {s['length_km']} km, {s['strenuous_level']}, "
            f"{s['surrounding_type']} (~{result['estimated_duration_min']} min)"
        )
        lines.append(result["reason"])
        if result.get("alternatives"):
            lines.append("")
            lines.append("Alternatives:")
            for a in result["alternatives"]:
                lines.append(
                    f"  - {a['name']} ({a['length_km']} km, ~{a['estimated_duration_min']} min)"
                )
    else:
        lines.append(result["reason"])
    return "\n".join(lines)
