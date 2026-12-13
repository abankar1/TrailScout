"""The rules path and the report.

apply_rules() is the no-key, no-cost decision: the fixed default target, the
default weather preference, and the same scoring the crew's tool uses, at the
plan's pace (a run's, or a hike's walking pace).
format_report() prints the trace first and the answer last, for either path.

Usage:
    from trailscout.flow import run_plan
    from trailscout.recommend import format_report
    print(format_report(run_plan(day=date.today(), offline=True)))
"""

from __future__ import annotations

from datetime import date

from . import scoring
from .models import OPEN_DAY, ScoutState, TrailPick, any_time

RULE = "=" * 60
THIN = "-" * 60


def apply_rules(s: ScoutState) -> None:
    day = date.fromisoformat(s.day)
    activity = s.activity
    target = scoring.with_request(scoring.default_target(s.load, s.window.minutes, day, activity),
                                  s.asked.effort, s.asked.minutes, s.window.minutes, activity)
    preference = scoring.preference_for(s.weather)
    rows = scoring.score_trails(s.trails, target_minutes=target.target_minutes,
                                max_minutes=s.window.minutes, preference=preference,
                                effort=target.effort, load=s.load, top=3, activity=activity)
    s.target = target
    s.path = "rules"
    s.trace.append(f"Rules     effort {target.effort}, target {target.target_minutes} min "
                   f"({target.rationale}); surroundings preference '{preference}'.")
    if not rows:
        s.path = "no_fit"
        return
    best = rows[0]
    s.pick = TrailPick(trail_id=best["trail_id"], trail_name=best["name"], est_minutes=best["est_minutes"],
                       alternatives=[r["trail_id"] for r in rows[1:3]],
                       reasons=[f"score {best['score']:.2f}: " + ", ".join(f"{k} {v:.2f}" for k, v in best["parts"].items())])


def _fmt_weather(s: ScoutState) -> str:
    w = s.weather
    bits = [w.condition]
    if w.temp_c_min is not None:
        bits.append(f"{w.temp_c_min:.0f} to {w.temp_c_max:.0f} °C (feels {w.feels_like_c_min:.0f} to {w.feels_like_c_max:.0f})")
    if w.precip_prob_max is not None:
        bits.append(f"rain chance {w.precip_prob_max}%")
    if w.rain_last_48h_mm is not None:
        bits.append(f"{w.rain_last_48h_mm} mm rain in last 48 h")
    if w.wind_kmh_max is not None:
        bits.append(f"wind up to {w.wind_kmh_max:.0f} km/h")
    if w.us_aqi_max is not None:
        bits.append(f"AQI {w.us_aqi_max}")
    if w.sunrise:
        bits.append(f"sunrise {w.sunrise}")
    return ", ".join(bits) + f" [{w.source}]"


def _trail_line(s: ScoutState, trail_id: str) -> str:
    t = next((t for t in s.trails if t.trail_id == trail_id), None)
    if t is None:
        return trail_id
    extra = f", {t.distance_km} km away" if t.distance_km is not None else ""
    shape = f" {t.shape}" if t.shape else ""
    return (f"{t.name}: {t.length_km} km{shape}, {t.difficulty}, {t.surroundings}"
            f"{', ' + t.surface if t.surface and t.source == 'osm' else ''}{extra} "
            f"(~{scoring.estimate_minutes(t, s.activity)} min)")


def planner_label(s: ScoutState, plain: bool = False) -> str:
    """Who made the plan, in words: the crew and its models, or the rules. plain leaves the
    models out, for the web page."""
    if s.path == "crew":
        if plain:
            return "the agents, replayed from a recording" if s.backend == "replay" else "the agents"
        return f"the crew, from {s.model_label}" if s.backend == "replay" else f"the crew on {s.model_label}"
    if s.path == "no_fit":
        return "nobody: no suitable trail" if s.no_trails else "nobody: no trail fits the window"
    return "the rules"


def load_text(s: ScoutState) -> str:
    """The training load in a sentence, without a final period: the runs as before, then any hikes."""
    load = s.load
    if load.nothing_logged and s.activity == "hike":
        return "no runs or hikes logged"
    count = f"{load.runs_7d} run{'' if load.runs_7d == 1 else 's'}"
    runs = "no runs logged" if load.empty else f"{count}, {load.km_7d} km in 7 days; {load.recency()}"
    hikes = load.hike_summary()
    return f"{runs}; {hikes}" if hikes else runs


def format_report(s: ScoutState, verbose: bool = True, plain: bool = False) -> str:
    hike = s.activity == "hike"
    lines = [f"TrailScout: morning {'hike' if hike else 'run'} plan for {s.day} ({s.location_label})", RULE]
    if verbose:
        w, load = s.window, s.load
        lines.append(f"Planned by {planner_label(s, plain)}.")
        lines.append("How this suggestion was made:")
        if s.busy is not None:
            lines.append(f"Step 1/5  Your calendar: {len(w.events)} busy time(s) before 12:00.")
        elif any_time(w):
            lines.append("Step 1/5  Calendar: none imported and no times set, so any time that day.")
        elif s.public and s.backend != "replay":
            lines.append("Step 1/5  Calendar: none imported, so the window is the one you set.")
        else:
            lines.append(f"Step 1/5  Calendar: {len(w.events)} morning event(s) before 12:00.")
        lines += [f"          - {e['start']}-{e['end']}  {e['title']}" for e in w.events]
        if any_time(w):
            lines.append(f"Step 2/5  No time limit: any trail length fits; the forecast covers {OPEN_DAY[0]}-{OPEN_DAY[1]}.")
        else:
            lines.append(f"Step 2/5  Free window {w.start}-{w.end} = {w.minutes} min ({w.constraint}).")
        lines.append(f"Step 3/5  Weather: {_fmt_weather(s)}.")
        if load.empty and not load.hiked:
            nothing = "no runs or hikes logged" if hike else "no runs logged"
            lines.append(f"Step 4/5  Training load [{load.source}]: {nothing} before this day.")
        else:
            lines.append(f"Step 4/5  Training load [{load.source}]: {load_text(s)}.")
        if s.no_trails:
            lines.append(f"Step 5/5  Trails: none, because {s.no_trails}.")
        else:
            pace = " at walking pace" if hike else ""
            fit = "nearby" if any_time(w) else f"fit the window{pace}"
            lines.append(f"Step 5/5  Trails: {len(s.trails)} {fit}, from {s.trails_source}. "
                         f"Starting shortlist (default target):")
        for r in s.shortlist[:6]:
            parts = ", ".join(f"{k} {v:.2f}" for k, v in r["parts"].items())
            lines.append(f"          {r['score']:.2f}  {r['name']} (~{r['est_minutes']} min; {parts})")
        if s.path == "crew":
            lines.append(f"Coach     {s.target.effort}, {s.target.target_minutes} min: {s.target.rationale}")
            c = s.conditions
            lines.append(f"Analyst   prefer {c.preference}; avoid unpaved: {c.avoid_unpaved}; "
                         f"start after: {c.start_after or 'any time'}; hazards: {', '.join(c.hazards) or 'none'}.")
            lines.append(f"          {c.rationale}")
            lines.append(f"Selector  {s.pick.trail_name}: " + "; ".join(s.pick.reasons))
        else:
            lines += s.trace
        for n in s.notes:
            lines.append(f"Note      {n}")
        lines.append(THIN)

    from_home = "a walk from home" if hike else "a run from home"
    if s.no_trails:
        longer = "" if any_time(s.window) else " a longer window,"
        hint = (f"Try fewer trail choices,{longer} or a bigger --radius-km (up to 50)."
                if scoring.trail_filters(s.asked)
                else f"Try a bigger --radius-km (up to 50), a nearby town, or {from_home}.")
        lines.append(f"No trail to suggest: {s.no_trails}. {hint}")
        return "\n".join(lines)
    if s.path == "no_fit" or s.pick is None:
        lines.append(f"No trail fits the {s.window.minutes} free minutes this morning. "
                     f"Consider a short {'walk' if hike else 'run'} from home instead.")
        return "\n".join(lines)

    lines.append(f">> {_trail_line(s, s.pick.trail_id)}")
    if s.path == "crew" and s.brief:
        lines += ["", s.brief]
    else:
        what = "A hike at" if hike else "Effort:"
        fits = ("Any time that day." if any_time(s.window)
                else f"Fits your {s.window.minutes}-minute window ({s.window.start}-{s.window.end}).")
        lines.append(f"{fits} {what} {s.target.effort}{' effort' if hike else ''}, aiming for about "
                     f"{s.target.target_minutes} min{' at walking pace' if hike else ''}.")
    if s.pick.alternatives:
        lines += ["", "Alternatives:"] + [f"  - {_trail_line(s, a)}" for a in s.pick.alternatives]
    if s.token_usage:
        u = s.token_usage
        lines += ["", f"Tokens: {u.get('total_tokens', '?')} total "
                      f"({u.get('prompt_tokens', '?')} in, {u.get('completion_tokens', '?')} out) "
                      f"over {u.get('successful_requests', '?')} requests."]
    return "\n".join(lines)
