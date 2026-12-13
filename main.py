"""TrailScout CLI: suggest a trail for this morning's run or hike.

Usage:
    python main.py                          # the crew on local Qwen through Ollama (the default; free)
    python main.py --llm replay             # replay a recorded crew run on demo data (no model, instant)
    python main.py --llm replay --date 2026-12-13   # replay another recorded demo day
    python main.py --list-replays           # the recorded demo days you can replay
    python main.py --llm hosted             # the crew on the hosted models (needs ANTHROPIC_API_KEY)
    python main.py --llm rules              # no crew: the deterministic rules (same as --no-llm)
    python main.py --llm qwen --near "Boulder, CO"   # live weather and OpenStreetMap trails
    python main.py --llm rules --offline    # demo weather and demo trails, no network
    python main.py --llm qwen --effort long --minutes 75      # your own effort and time; the coach explains
    python main.py --llm rules --km 8 --start 06:00 --end 07:30   # a trail of about 8 km, your own window
    python main.py --llm rules --near "Boulder, CO" --difficulty easy --shape loop --shade shaded
    python main.py --llm rules --calendar ~/Downloads/work.ics      # your own calendar, not the demo one
    python main.py --llm rules --calendar data/sample-calendar.ics  # a made-up year of meetings
    python main.py --llm rules --hike --offline   # a hike: walking pace and hike-length targets
    python main.py --quiet                  # answer only, without the trace and decision tree
    python main.py --show-agents            # also print CrewAI's live agent log
    WEATHER=Cloudy python main.py --llm rules --offline   # override the demo weather
    python main.py ui                       # the web UI on http://127.0.0.1:8000
    python main.py ui --open                # the same, and open it in your browser once it's ready
    python main.py ui --public              # preview the public website (trailscout.fyi) locally
                                            # (or the local page's Live preview link)

    python main.py log --trail "Mesa Trail" --minutes 52 --effort easy
    python main.py log --trail demo:old-mill-path --minutes 35 --effort easy --date 2026-12-03
    python main.py log --trail "Mesa Trail" --minutes 95 --effort moderate --hike

By default the coach picks the effort and minutes, and the calendar sets the run window. Any of
--effort, --minutes, --km (trail length, within 20%), --start and --end overrides that part only;
--difficulty, --shape and --shade keep only the trails of that kind. Replay cassettes can't take
them, because they were recorded on fixed inputs.

--hike plans a hike instead of a run: every trail time is at walking pace (about 3 to 5 km an
hour, slower on steep trails), and the coach aims for hike lengths (easy about 60 min, moderate
90, long 150). Replay cassettes are recorded run plans, so a hike needs --llm qwen, hosted or
rules. log --hike records a hike; runs and hikes are counted apart, and both count as recent
outings.

--calendar reads the busy times from a calendar file (.ics, e.g. exported from Google or Apple
Calendar) in this machine's time zone (TZ, else the system's) instead of the demo calendar.

Without --llm, local Qwen plans; when Ollama or the model isn't installed, the rules plan
instead and say why. In a terminal, a replay without --date asks which recorded day to use
(Enter takes the first).

Settings (API key, location, models) live in config.json (gitignored; copy config.example.json).
Set TRAIL_SCOUT_LOCATION there ("lat,lon" or a place name) so --near is not needed.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from datetime import date
from pathlib import Path

# Privacy defaults, set before CrewAI is imported.
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

from trailscout import config  # noqa: E402

config.load()   # config.json (gitignored): keys, location and the rest; the environment wins


def list_replays() -> int:
    from trailscout.cassettes import list_scenarios

    scenarios = list_scenarios()
    if not scenarios:
        print("No replay cassettes yet. Record them with: python scripts/record_cassettes.py", file=sys.stderr)
        return 1
    for sc in scenarios:
        print(f"{sc.day}  {sc.title}  (picked {sc.pick or '?'}; recorded with {sc.recorder})")
    return 0


def choose_replay_day(scenarios, ask=input, out=sys.stderr) -> date | None:
    """Ask which recorded day to replay. Enter takes the first; None if the user gives up."""
    print("Recorded replay days:", file=out)
    for i, sc in enumerate(scenarios, 1):
        print(f"  {i}) {sc.day}  {sc.title}", file=out)
    days = [sc.day for sc in scenarios]
    while True:
        try:
            answer = ask(f"Which day? [1-{len(days)}, default 1]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print(file=out)
            return None
        if not answer:
            return date.fromisoformat(days[0])
        if answer.isdigit() and 1 <= int(answer) <= len(days):
            return date.fromisoformat(days[int(answer) - 1])
        if answer in days:
            return date.fromisoformat(answer)
        print(f"  Enter a number from 1 to {len(days)}, or one of the dates above.", file=out)


def cmd_plan(args: argparse.Namespace) -> int:
    from trailscout.cassettes import list_scenarios
    from trailscout.decision_tree import build_tree, render_text
    from trailscout.flow import check_backend, run_plan
    from trailscout.recommend import format_report

    from trailscout.models import RunRequest

    if args.list_replays:
        return list_replays()
    backend = "rules" if args.no_llm else args.llm
    if backend is None:   # nobody chose: local Qwen, or the rules when it can't run here
        from trailscout.crew import llms

        backend, why = llms.local_default()
        if why:
            print(why, file=sys.stderr)
    asked = RunRequest(activity="hike" if args.hike else None, effort=args.effort, minutes=args.minutes,
                       km=args.km, start=args.start, end=args.end,
                       difficulty=args.difficulty.capitalize() if args.difficulty else None,
                       shape=args.shape, surroundings=args.shade)
    scenarios = list_scenarios() if backend == "replay" else []
    if (backend == "replay" and args.date is None and not args.near and not asked.is_set() and len(scenarios) > 1
            and not args.calendar and sys.stdin.isatty() and sys.stdout.isatty()):
        args.date = choose_replay_day(scenarios)
        if args.date is None:
            return 130
    busy = None
    if args.calendar:
        from trailscout.providers.ics import CalendarError, busy_mornings, local_zone_name

        when = args.date or date.today()
        try:
            busy = busy_mornings(Path(args.calendar).expanduser().read_text(errors="replace"),
                                 local_zone_name(), when, days=1).get(when.isoformat(), [])
        except (OSError, CalendarError) as exc:
            print(f"Could not read the calendar {args.calendar}: {exc}", file=sys.stderr)
            return 2
    day, error = check_backend(backend, args.date, args.near, asked, busy=busy)
    if error:
        print(error, file=sys.stderr)
        return 2
    state = run_plan(day=day, near=args.near, radius_km=args.radius_km, offline=args.offline,
                     backend=backend, verbose=args.show_agents, asked=asked, busy=busy)
    print(format_report(state, verbose=not args.quiet))
    if not args.quiet and state.window is not None:
        print("\nDecision tree:")
        print(render_text(build_tree(state)))
    return 0


def open_when_ready(url: str, timeout: float = 30) -> None:
    """Open url in the default browser once the server answers its health check."""
    import threading
    import urllib.request
    import webbrowser

    def wait_then_open():
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                with urllib.request.urlopen(f"{url}/healthz", timeout=1):
                    webbrowser.open(url)
                    return
            except OSError:
                time.sleep(0.3)
        print(f"The UI didn't answer within {timeout:g} s, so no browser was opened. Try {url} yourself.")

    threading.Thread(target=wait_then_open, daemon=True).start()


def cmd_ui(args: argparse.Namespace) -> int:
    import uvicorn

    from trailscout.crew.llms import exit_cleanly_on_signals

    exit_cleanly_on_signals()   # so an Ollama server a Qwen plan started stops with the UI
    if args.public:
        os.environ["TRAIL_SCOUT_PUBLIC"] = "1"
    url = f"http://{args.host}:{args.port}"
    if args.stop_with:   # started by the local page's Live preview link
        from trailscout.web.preview import exit_with_parent

        exit_with_parent(args.stop_with)
        print(f"Live preview of the public website on {url}  (it stops with the local UI)")
    else:
        print(f"TrailScout UI on {url}  (Ctrl+C to stop)")
    if args.open:
        open_when_ready(url)
    uvicorn.run("trailscout.web.app:app", host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_log(args: argparse.Namespace) -> int:
    from trailscout import runlog, scoring, tools
    from trailscout.models import RunRecord
    from trailscout.providers.trails import cached_trails

    wanted = args.trail.strip().lower()
    known = tools.get_demo_trails() + cached_trails()
    trail = next((t for t in known if wanted in (t.trail_id.lower(), t.name.lower())), None)
    trail_id = trail.trail_id if trail else tools.custom_trail_id(args.trail)
    name = trail.name if trail else args.trail.strip()
    activity = "hike" if args.hike else "run"
    # Unless given, the distance is the trail's share for that time at the activity's own pace.
    km = args.km if args.km is not None else (
        round(trail.length_km * args.minutes / max(scoring.estimate_minutes(trail, activity), 1), 1)
        if trail else 0.0)
    run = RunRecord(date=(args.date or date.today()).isoformat(), trail_id=trail_id, trail_name=name, km=km,
                    minutes=args.minutes, effort=args.effort, notes=args.notes, activity=activity)
    try:
        path = runlog.append_run(run)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    what = f"{args.effort} hike" if args.hike else args.effort
    print(f"Logged {name} ({trail_id}), {args.minutes} min, {km} km, {what} on {run.date} -> {path}")
    if trail is None:
        print("  (not a known trail id or name, so it was stored as a custom trail)", file=sys.stderr)
    return 0


def _clock(text: str) -> str:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text.strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise argparse.ArgumentTypeError(f"{text!r} is not a time like 06:30")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _positive(kind):
    def parse(text: str):
        value = kind(text)
        if value <= 0:
            raise argparse.ArgumentTypeError("must be more than 0")
        return value
    return parse


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="TrailScout", description="Morning trail planner for runs and hikes")
    sub = parser.add_subparsers(dest="command")

    parser.add_argument("--date", type=date.fromisoformat, default=None,
                        help="Day to plan (YYYY-MM-DD); default today. For replay, a recorded day: "
                             "in a terminal you're asked which, otherwise the first")
    parser.add_argument("--near", help='Place name or "lat,lon"; overrides TRAIL_SCOUT_LOCATION')
    parser.add_argument("--radius-km", type=float, default=float(os.environ.get("TRAIL_SCOUT_RADIUS_KM", 6)),
                        help="Search radius for trails in km (default 6)")
    parser.add_argument("--offline", action="store_true", help="Demo weather and trails, no network")
    parser.add_argument("--llm", choices=["replay", "qwen", "hosted", "rules"], default=None,
                        help="Who plans: local Qwen (the default; the rules when Ollama or the model is missing), "
                             "a replay cassette, the hosted models, or the rules")
    parser.add_argument("--no-llm", action="store_true", help="Same as --llm rules")
    parser.add_argument("--list-replays", action="store_true", help="List the recorded demo days you can replay")
    parser.add_argument("--quiet", action="store_true", help="Print only the suggestion")
    own = parser.add_argument_group("your own choices (default: the coach and the calendar decide)")
    own.add_argument("--hike", action="store_true",
                     help="Plan a hike: walking pace and hike-length targets (not with replay)")
    own.add_argument("--effort", choices=["easy", "moderate", "long"], help="How hard today's run or hike should be")
    own.add_argument("--minutes", type=_positive(int), help="How long to be out, in minutes")
    own.add_argument("--km", type=_positive(float), help="Trail length in km; trails within 20%% are kept")
    own.add_argument("--start", type=_clock, help="Earliest start, HH:MM (instead of the calendar's)")
    own.add_argument("--end", type=_clock, help="Latest finish, HH:MM (instead of the calendar's)")
    own.add_argument("--difficulty", choices=["easy", "moderate", "strenuous"], help="Only trails of this difficulty")
    own.add_argument("--shape", choices=["loop", "out-and-back"], help="Only loops, or only out-and-back trails")
    own.add_argument("--shade", choices=["shaded", "exposed"],
                     help="Only shaded (or mixed) trails, or only open (or mixed) ones")
    own.add_argument("--calendar", metavar="FILE.ics", help="Your calendar's busy times instead of the demo calendar")
    parser.add_argument("--show-agents", action="store_true", help="Print CrewAI's live agent log")

    log = sub.add_parser("log", help="Record a run or hike you did")
    log.add_argument("--trail", required=True, help="Trail name or trail_id")
    log.add_argument("--minutes", type=int, required=True)
    log.add_argument("--effort", choices=["easy", "moderate", "long", "hard"], required=True)
    # SUPPRESS: these names exist before `log` too, and a subcommand's default would
    # replace a value given there (`--hike log ...` would log a run).
    log.add_argument("--hike", action="store_true", default=argparse.SUPPRESS,
                     help="It was a hike (a distance is estimated at walking pace)")
    log.add_argument("--km", type=float, default=argparse.SUPPRESS, help="Distance; estimated from the trail if omitted")
    log.add_argument("--date", type=date.fromisoformat, default=argparse.SUPPRESS, help="The day (YYYY-MM-DD); default today")
    log.add_argument("--notes", default="")

    ui = sub.add_parser("ui", help="Start the web UI")
    ui.add_argument("--host", default="127.0.0.1")
    ui.add_argument("--port", type=int, default=8000)
    ui.add_argument("--open", action="store_true", help="open the UI in your browser once it's ready")
    ui.add_argument("--public", action="store_true",
                    help="preview the public website locally (as TRAIL_SCOUT_PUBLIC=1 does)")
    ui.add_argument("--stop-with", type=int, metavar="PID", help=argparse.SUPPRESS)  # the Live preview's parent

    args = parser.parse_args(argv)
    if args.command == "log":
        return cmd_log(args)
    if args.command == "ui":
        return cmd_ui(args)
    return cmd_plan(args)


if __name__ == "__main__":
    raise SystemExit(main())
