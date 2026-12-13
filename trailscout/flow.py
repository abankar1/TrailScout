"""TrailScoutFlow: plain-Python data gathering, then the crew or the rules.

  gather  -> free window, weather, nearby trails, training load, starting shortlist
  route   -> "no_fit" (no trails nearby, or none fits) | "crew" (a model backend) | "rules"
  crew    -> TrailScoutCrew on a replay cassette, local Qwen or the hosted models; any error falls back to the rules
  rules   -> the same scoring with a fixed target

A plan is for a run (the default) or a hike (RunRequest.activity). A hike uses
walking pace for every time on a trail, hike-length targets, and the crew's hike
prompts; replay cassettes are recorded run plans, so a hike can't replay.

Every live source has a demo fallback, and each fallback is written to
state.notes so the report says what happened.

Usage:
    from trailscout.flow import run_plan
    state = run_plan(day=date(2026, 12, 5), near="Boulder, CO", backend="rules")
    state = run_plan(day=date(2026, 12, 7), backend="replay")   # recorded crew, demo data
    state = run_plan(day=date(2026, 12, 5), offline=True, asked=RunRequest(activity="hike"))
    state.pick, state.trace
"""

from __future__ import annotations

import json
import os
from datetime import date

from crewai.flow.flow import Flow, listen, router, start

from . import progress, recommend, runlog, scoring, tools
from .models import (ANY_TIME, OPEN_DAY, SHOW_ACTIVITY, ConditionsReport, RunRecord, RunRequest, ScoutState,
                     SessionTarget, TrailPick, Window, any_time)


def configured_location() -> str | None:
    return os.environ.get("TRAIL_SCOUT_LOCATION") or None


class TrailScoutFlow(Flow[ScoutState]):

    @start()
    def gather(self):
        s = self.state
        day = date.fromisoformat(s.day)
        demo = self._demo_scenario()
        if demo:                       # replays are recorded on the demo calendar
            s.window = custom_window(tools.get_available_time(day), s.asked)
        else:
            s.window = plan_window(day, s.asked, public=s.public, busy=s.busy)

        loc = None
        place = s.near or (None if s.public else configured_location())
        if demo:
            s.offline = True
            s.notes.append("replay cassettes cover demo scenarios: demo weather, demo trails and the synthetic run history")
        elif s.offline:
            s.notes.append("offline: demo weather and demo trails")
        elif not place:
            s.notes.append("no location set (TRAIL_SCOUT_LOCATION or --near): demo weather and demo trails")
        else:
            from .providers.location import resolve
            progress.step(f"Finding {place}")
            try:
                loc = resolve(place)
                s.location_label = loc.label
            except Exception as exc:
                s.notes.append(f"could not resolve the location ({type(exc).__name__}): using demo data")

        s.weather = None
        if loc:
            from .providers.weather import open_meteo_summary
            progress.step("Checking the forecast for your window")
            try:
                s.weather = open_meteo_summary(loc, day, s.window)
            except Exception as exc:
                s.notes.append(f"weather API failed ({type(exc).__name__}): using demo weather")
        if s.weather is None:
            s.weather = tools.get_demo_weather(day)

        # A real place gets real trails or none: fictional demo trails under a real place
        # name would read like a real suggestion.
        trails = []
        if loc:
            from .providers.trails import trails_near
            try:
                trails, s.trails_source, used_km = trails_near(loc, s.radius_km, prefs=not s.public)
                if trails and used_km > s.radius_km:
                    s.notes.append(f"no trails mapped within {s.radius_km:g} km, so the search widened to {used_km:g} km")
                elif not trails:
                    s.no_trails = f"OpenStreetMap has no mapped trails within {used_km:g} km of {loc.label}"
            except Exception as exc:
                s.trails_source = "OpenStreetMap"
                s.no_trails = (f"the OpenStreetMap trail service (Overpass) could not be reached "
                               f"({type(exc).__name__}); try again in a few minutes")
        else:
            from .providers.trails import apply_prefs
            trails = tools.get_demo_trails() if s.public else apply_prefs(tools.get_demo_trails())
            s.trails_source = "demo trails (data/trails.csv)"
        activity = s.activity
        s.trails = [t for t in trails if scoring.estimate_minutes(t, activity) <= s.window.minutes]
        progress.step()

        if demo:
            runs, source = [], ""
        elif s.public:                 # what this visitor logged in their own browser, if anything
            runs, source = s.visitor_runs, f"{logged_kinds(s.visitor_runs)} logged in this browser"
        else:
            runs, source = runlog.read_runs(), "run log"
        if runs:
            s.load = runlog.training_load(day, runs, source=source)
        elif s.public and not demo:    # a stranger gets no made-up history
            nothing = "nothing logged" if activity == "hike" else "no runs logged"
            s.load = runlog.training_load(day, [], source=f"{nothing} in this browser yet")
        else:
            history = runlog.demo_history(day, tools.get_demo_trails() if not loc else trails)
            s.load = runlog.training_load(day, history, source="synthetic demo history (run log is empty)")

        filters = scoring.trail_filters(s.asked)
        if filters and s.trails:
            fitting = s.trails
            s.trails = [t for t in fitting if all(keep(t) for _, keep in filters)]
            if not s.trails:
                which = "nearby" if any_time(s.window) else "that fit the window"
                s.no_trails = (f"none of the {len(fitting)} trails {which} is "
                               + scoring.join_and([label for label, _ in filters]))
                if s.asked.shape and not any(t.shape for t in fitting):
                    s.no_trails += " (these trails don't record whether they loop)"
        if s.asked.is_set():
            s.notes.append(f"you asked for {s.asked.describe()}")

        target = scoring.with_request(scoring.default_target(s.load, s.window.minutes, day, activity),
                                      s.asked.effort, s.asked.minutes, s.window.minutes, activity)
        s.shortlist = scoring.score_trails(s.trails, target_minutes=target.target_minutes,
                                           max_minutes=s.window.minutes,
                                           preference=scoring.preference_for(s.weather),
                                           effort=target.effort, load=s.load, top=12, activity=activity)

    @router(gather)
    def route(self):
        if not self.state.trails:
            return "no_fit"
        return "rules" if self.state.backend == "rules" else "crew"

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
        progress.step("Scoring the trails")
        recommend.apply_rules(self.state)

    @listen("no_fit")
    def mark_no_fit(self):
        self.state.path = "no_fit"

    def _demo_scenario(self) -> bool:
        """Replaying or recording a cassette: the inputs must be the fixed demo ones."""
        return self.state.backend == "replay" or self.state.record

    def _llm_factories(self):
        from .cassettes import Cassette, CassetteLLM
        from .crew.llms import backend_label, live_llms

        s = self.state
        if s.backend == "replay":
            tape = Cassette.load(s.day)
            s.model_label = f"a replay of {tape.recorder}, recorded {tape.data.get('recorded_at', '?')[:10]}"
            make = lambda: CassetteLLM.replaying(tape)  # noqa: E731
            return tape, make, make
        judgment, writer = live_llms(s.backend)
        s.model_label = backend_label(s.backend)
        if not s.record:
            return None, judgment, writer
        tape = Cassette.new(s.day, title=f"{date.fromisoformat(s.day):%A %d %B %Y}, demo data",
                            recorder=s.model_label)
        return (tape, lambda: CassetteLLM.recording(tape, judgment()),
                lambda: CassetteLLM.recording(tape, writer()))

    def _run_crew(self) -> None:
        from .crew.crew import TrailScoutCrew

        s = self.state
        tape, judgment, writer = self._llm_factories()
        day = date.fromisoformat(s.day)
        hike = s.activity == "hike"
        window = s.window.model_dump(exclude={"events"}) | {"events": [
            f"{e['start']}-{e['end']} {e['title']}" for e in s.window.events]}
        # A run plan's inputs are exactly what the replay cassettes were recorded with; a hike
        # plan's coach also sees every activity tag and the usual hike lengths.
        inputs = {
            "day": s.day, "weekday": day.strftime("%A"), "location": s.location_label,
            "window": json.dumps(window), "window_start": s.window.start, "window_end": s.window.end,
            "window_minutes": s.window.minutes,
            "load": s.load.model_dump_json(exclude={"source"}, context=SHOW_ACTIVITY if hike else None),
            "load_source": s.load.source,
            "weather": s.weather.model_dump_json(exclude={"source"}, exclude_none=True),
            "weather_source": s.weather.source,
            "trails_source": s.trails_source, "candidate_count": len(s.trails),
        }
        inputs["requests"] = requests_text(s.asked)
        if hike:
            inputs["hike_minutes"] = ", ".join(f"{effort} about {minutes}"
                                               for effort, minutes in scoring.HIKE_EFFORT_MINUTES.items())
        crew = TrailScoutCrew(trails=s.trails, load=s.load, window_minutes=s.window.minutes,
                              verbose=s.verbose, judgment=judgment, writer=writer, facts=inputs,
                              effort=s.asked.effort, minutes=s.asked.minutes, activity=s.activity)
        team = crew.crew()
        # The page shows which agent is working, and Stop takes effect after the agent's
        # current step. Callbacks don't reach the model, so recordings still replay.
        later = iter(progress.AGENT_STAGES[1:])
        for task in team.tasks:
            task.callback = lambda _output: progress.step(next(later, None))
        for agent in team.agents:
            agent.step_callback = lambda _step: progress.step()
        progress.step(progress.AGENT_STAGES[0])
        result = team.kickoff(inputs=inputs)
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
        if crew.brief_check.gave_up:
            s.notes.append("the brief kept citing numbers that aren't in the plan ("
                           + ", ".join(crew.brief_check.unknown) + "), so it is left out")
            s.brief = ""
        usage = result.token_usage
        s.token_usage = usage.model_dump() if hasattr(usage, "model_dump") else dict(usage or {})
        if tape is not None and s.record:
            tape.data["pick"] = s.pick.trail_name
            tape.data["token_usage"] = s.token_usage
            s.notes.append(f"recorded the crew's model calls to {tape.save()}")
        elif tape is not None:
            s.token_usage = None
            if tape.drift:
                s.notes.append("inputs differ from the recording for "
                               + ", ".join(tape.drift) + "; replayed the recorded answers anyway")


def _clock(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def custom_window(w: Window, asked: RunRequest) -> Window:
    """The calendar's free window, unless the runner set their own start or end."""
    if not (asked.start or asked.end):
        return w
    start, end = asked.start or w.start, asked.end or w.end
    return Window(start=start, end=end, minutes=max(0, _clock(end) - _clock(start)),
                  constraint=f"set by you (the calendar allowed {w.start}-{w.end})", events=w.events)


def plan_window(day: date, asked: RunRequest, public: bool = False, busy: list[dict] | None = None) -> Window:
    """The run window: from the runner's imported calendar (busy), else on the public site
    the times they set (or the open day when they set none), else the demo calendar. Their
    own start or end always wins."""
    if busy is not None:
        return custom_window(tools.window_from_busy(day, busy, start=asked.start), asked)
    if public:
        return visitor_window(asked)
    return custom_window(tools.get_available_time(day), asked)


def visitor_window(asked: RunRequest) -> Window:
    """The public site's window without a calendar: the visitor's start and end, or with
    neither, the open day."""
    if not (asked.start or asked.end):
        start, end = OPEN_DAY
        return Window(start=start, end=end, minutes=_clock(end) - _clock(start), constraint=ANY_TIME, events=[])
    start, end = asked.start or OPEN_DAY[0], asked.end or OPEN_DAY[1]
    return Window(start=start, end=end, minutes=max(0, _clock(end) - _clock(start)),
                  constraint="set by you", events=[])


def article(word: str) -> str:
    """'an easy', 'a moderate', 'a long'."""
    return f"{'an' if word[:1].lower() in 'aeiou' else 'a'} {word}"


def logged_kinds(runs: list[RunRecord]) -> str:
    """'runs', 'hikes' or 'runs and hikes': what a visitor's log holds (a log of runs reads as before)."""
    kinds = {r.activity for r in runs}
    return "runs and hikes" if kinds == {"run", "hike"} else "hikes" if kinds == {"hike"} else "runs"


def requests_text(asked: RunRequest) -> str:
    """What the coach is told about the runner's (or hiker's) own choices. Empty when there
    are none, so the coach's prompt (and the replay cassettes recorded with it) stays unchanged."""
    who, what = ("hiker", "hike") if asked.activity == "hike" else ("runner", "run")
    parts = []
    if asked.effort and asked.minutes:
        parts.append(f"The {who} asked for {article(asked.effort)} {what} of {asked.minutes} minutes. "
                     "Use exactly that effort and target")
    elif asked.effort:
        parts.append(f"The {who} asked for {article(asked.effort)} {what}. Use that effort and choose the target minutes")
    elif asked.minutes:
        parts.append(f"The {who} asked for {asked.minutes} minutes. Use that target and choose the effort "
                     "(not rest)")
    if asked.km:
        lo, hi = scoring.km_range(asked.km)
        parts.append(f"They want a trail of about {asked.km:g} km ({lo:g} to {hi:g} km), so pick a target that suits it")
    if not parts:
        return ""
    return " " + ". ".join(parts) + ". In the rationale, say how this sits with the training load."


def check_backend(backend: str, day: date | None, near: str | None,
                  asked: RunRequest | None = None, public: bool = False,
                  busy: list[dict] | None = None) -> tuple[date, str | None]:
    """The day to plan, or an error message when the backend can't run as asked.
    public: the public site, where the visitor's start and end (or with none, the open day)
    are the window unless they imported a calendar. busy: that day's busy times from their
    imported calendar."""
    from . import cassettes
    from .crew import llms

    asked = asked or RunRequest()
    hike = asked.activity == "hike"
    if backend == "replay" and hike:
        return day or date.today(), ("Replay cassettes are recorded run plans, so they can't plan a hike. "
                                     "Use --llm qwen, hosted or rules.")
    if backend == "replay" and (asked.is_set() or busy is not None):
        return day or date.today(), ("Replay cassettes are recorded runs on fixed demo inputs, so they can't take "
                                     "your own choices, times or calendar. Use --llm qwen, hosted or rules.")
    if backend == "replay":
        days = [s.day for s in cassettes.list_scenarios()]
        if not days:
            return date.today(), "No replay cassettes in data/cassettes/. Record them with scripts/record_cassettes.py."
        if near:
            return date.today(), ("Replay cassettes cover demo data only. For live data near a place use "
                                  "--llm qwen, --llm hosted or --llm rules.")
        if day is None:
            return date.fromisoformat(days[0]), None
        if day.isoformat() not in days:
            return day, (f"No replay cassette for {day}. Recorded demo days: {', '.join(days)}. "
                         "Use one of those, or --llm qwen / hosted / rules for any day.")
        return day, None
    if backend == "qwen":
        ok, why = llms.qwen_status()
        if not ok:
            return day or date.today(), f"Local Qwen is unavailable: {why}."
    if backend == "hosted" and not llms.has_api_key():
        return day or date.today(), "The hosted models need ANTHROPIC_API_KEY (in config.json or the environment)."
    day = day or date.today()
    verb = "hike" if hike else "run"
    w = plan_window(day, asked, public=public, busy=busy)
    if busy is not None and not (asked.start and asked.end) and w.minutes < 10:
        return day, (f"Your calendar leaves {w.minutes} min to {verb} that morning ({w.constraint}). "
                     "Pick another day, or set your own times.")
    if (asked.start or asked.end) and w.minutes < 10:
        return day, (f"The {verb} window {w.start}-{w.end} is too short: the end must be at least 10 minutes "
                     "after the start.")
    if asked.minutes and asked.minutes > w.minutes:
        return day, (f"{asked.minutes} min doesn't fit the {w.minutes}-minute window ({w.start}-{w.end}). "
                     "Ask for fewer minutes, or set your own start and end.")
    return day, None


def run_plan(*, day: date, near: str | None = None, radius_km: float = 6.0, offline: bool = False,
             backend: str | None = None, use_llm: bool = False, record: bool = False,
             verbose: bool = True, asked: RunRequest | None = None, public: bool = False,
             runs: list[RunRecord] | None = None, busy: list[dict] | None = None) -> ScoutState:
    """Plan one morning. backend: replay | qwen | hosted | rules (use_llm=True means hosted).
    asked: the runner's own effort, minutes, run window and kind of trail, and whether it's a hike;
    the rest is decided as usual.
    public: plan for a visitor to the public site, from their window and their `runs` only (never the
    saved location, the server's run log or trail preferences).
    busy: the plan day's busy times from a calendar the runner imported, used instead of the demo one."""
    backend = backend or ("hosted" if use_llm else "rules")
    asked = asked or RunRequest()
    if asked.activity == "hike" and (backend == "replay" or record):
        # A hike crew asks for "Hiking Coach" calls no cassette has, and recording one would
        # replace that day's run cassette.
        raise ValueError("Cassettes hold recorded run plans, so a hike can't be replayed or recorded.")
    flow = TrailScoutFlow(suppress_flow_events=not verbose)
    flow.kickoff(inputs={"day": day.isoformat(), "near": near, "radius_km": radius_km,
                         "offline": offline, "backend": backend, "record": record, "verbose": verbose,
                         "asked": asked.model_dump(), "public": public,
                         "visitor_runs": [r.model_dump() for r in (runs or [])], "busy": busy})
    return flow.state
