"""TrailScoutFlow: plain-Python data gathering, then the crew or the rules.

  gather  -> free window, weather, nearby trails, training load, starting shortlist
  route   -> "no_fit" (nothing fits) | "crew" (a key is set) | "rules"
  crew    -> TrailScoutCrew; any error falls back to the rules
  rules   -> the same scoring with a fixed target

Every live source has a demo fallback, and each fallback is written to
state.notes so the report says what happened.

Usage:
    from trail_scout.flow import run_plan
    state = run_plan(day=date(2026, 12, 5), near="Boulder, CO", use_llm=False)
    state.pick, state.trace
"""

from __future__ import annotations

import json
import os
from datetime import date

from crewai.flow.flow import Flow, listen, router, start

from . import recommend, runlog, scoring, tools
from .models import ConditionsReport, ScoutState, SessionTarget, TrailPick


def configured_location() -> str | None:
    return os.environ.get("TRAIL_SCOUT_LOCATION") or None


class TrailScoutFlow(Flow[ScoutState]):

    @start()
    def gather(self):
        s = self.state
        day = date.fromisoformat(s.day)
        s.window = tools.get_available_time(day)

        loc = None
        place = s.near or configured_location()
        if s.offline:
            s.notes.append("offline: demo weather and demo trails")
        elif not place:
            s.notes.append("no location set (TRAIL_SCOUT_LOCATION or --near): demo weather and demo trails")
        else:
            from .providers.location import resolve
            try:
                loc = resolve(place)
                s.location_label = loc.label
            except Exception as exc:
                s.notes.append(f"could not resolve the location ({type(exc).__name__}): using demo data")

        s.weather = None
        if loc:
            from .providers.weather import open_meteo_summary
            try:
                s.weather = open_meteo_summary(loc, day, s.window)
            except Exception as exc:
                s.notes.append(f"weather API failed ({type(exc).__name__}): using demo weather")
        if s.weather is None:
            s.weather = tools.get_demo_weather(day)

        trails = []
        if loc:
            from .providers.trails import nearby_trails
            try:
                trails, s.trails_source = nearby_trails(loc, s.radius_km)
                if not trails:
                    s.notes.append(f"no trails found within {s.radius_km:g} km: using demo trails")
            except Exception as exc:
                s.notes.append(f"trail lookup failed ({type(exc).__name__}): using demo trails")
        if not trails:
            from .providers.trails import apply_prefs
            trails, s.trails_source = apply_prefs(tools.get_demo_trails()), "demo trails (data/trails.csv)"
        s.trails = [t for t in trails if scoring.estimate_minutes(t) <= s.window.minutes]

        runs = runlog.read_runs()
        if runs:
            s.load = runlog.training_load(day, runs, source="run log")
        else:
            history = runlog.demo_history(day, tools.get_demo_trails() if not loc else trails)
            s.load = runlog.training_load(day, history, source="synthetic demo history (run log is empty)")

        target = scoring.default_target(s.load, s.window.minutes, day)
        s.shortlist = scoring.score_trails(s.trails, target_minutes=target.target_minutes,
                                           max_minutes=s.window.minutes,
                                           preference=scoring.preference_for(s.weather),
                                           effort=target.effort, load=s.load, top=12)

    @router(gather)
    def route(self):
        if not self.state.trails:
            return "no_fit"
        return "crew" if self.state.use_llm else "rules"

    @listen("crew")
    def run_crew(self):
        try:
            self._run_crew()
            self.state.path = "crew"
        except Exception as exc:
            self.state.notes.append(f"crew failed ({type(exc).__name__}: {str(exc)[:160]}): used the rules instead")
            recommend.apply_rules(self.state)

    @listen("rules")
    def run_rules(self):
        recommend.apply_rules(self.state)

    @listen("no_fit")
    def mark_no_fit(self):
        self.state.path = "no_fit"

    def _run_crew(self) -> None:
        from .crew.crew import TrailScoutCrew

        s = self.state
        day = date.fromisoformat(s.day)
        window = s.window.model_dump(exclude={"events"}) | {"events": [
            f"{e['start']}-{e['end']} {e['title']}" for e in s.window.events]}
        inputs = {
            "day": s.day, "weekday": day.strftime("%A"), "location": s.location_label,
            "window": json.dumps(window), "window_start": s.window.start, "window_end": s.window.end,
            "window_minutes": s.window.minutes,
            "load": s.load.model_dump_json(exclude={"source"}), "load_source": s.load.source,
            "weather": s.weather.model_dump_json(exclude={"source"}, exclude_none=True),
            "weather_source": s.weather.source,
            "trails_source": s.trails_source, "candidate_count": len(s.trails),
        }
        crew = TrailScoutCrew(trails=s.trails, load=s.load, window_minutes=s.window.minutes,
                              verbose=s.verbose)
        result = crew.crew().kickoff(inputs=inputs)
        outputs = {o.name: o for o in result.tasks_output}

        def model(name, cls):
            out = outputs.get(name)
            if out is None:
                raise RuntimeError(f"missing output for {name}")
            return out.pydantic if isinstance(out.pydantic, cls) else cls.model_validate_json(out.raw)

        s.target = model("coach_task", SessionTarget)
        s.conditions = model("conditions_task", ConditionsReport)
        s.pick = model("selection_task", TrailPick)
        s.brief = result.raw.strip()
        usage = result.token_usage
        s.token_usage = usage.model_dump() if hasattr(usage, "model_dump") else dict(usage or {})


def run_plan(*, day: date, near: str | None = None, radius_km: float = 6.0, offline: bool = False,
             use_llm: bool = False, verbose: bool = True) -> ScoutState:
    flow = TrailScoutFlow(suppress_flow_events=not verbose)
    flow.kickoff(inputs={"day": day.isoformat(), "near": near, "radius_km": radius_km,
                         "offline": offline, "use_llm": use_llm, "verbose": verbose})
    return flow.state
