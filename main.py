"""Trail-Scout CLI: suggest a trail for this morning's run.

Usage:
    python main.py                          # replay a recorded crew run on demo data (no model, free)
    python main.py --date 2026-12-13        # replay another recorded demo day
    python main.py --list-replays           # the recorded demo days you can replay
    python main.py --llm qwen               # the crew on a local Qwen through Ollama (free)
    python main.py --llm hosted             # the crew on the hosted models (needs ANTHROPIC_API_KEY)
    python main.py --llm rules              # no crew: the deterministic rules (same as --no-llm)
    python main.py --llm qwen --near "Boulder, CO"   # live weather and OpenStreetMap trails
    python main.py --llm rules --offline    # demo weather and demo trails, no network
    python main.py --llm qwen --effort long --minutes 75      # your own effort and time; the coach explains
    python main.py --llm rules --km 8 --start 06:00 --end 07:30   # a trail of about 8 km, your own window
    python main.py --quiet                  # answer only, without the trace and decision tree
    python main.py --show-agents            # also print CrewAI's live agent log
    WEATHER=Cloudy python main.py --llm rules --offline   # override the demo weather
    python main.py ui                       # the web UI on http://127.0.0.1:8000

    python main.py log --trail "Mesa Trail" --minutes 52 --effort easy
    python main.py log --trail demo:old-mill-path --minutes 35 --effort easy --date 2026-12-03

By default the coach picks the effort and minutes, and the calendar sets the run window. Any of
--effort, --minutes, --km (trail length, within 20%), --start and --end overrides that part only;
replay cassettes can't take them, because they were recorded on fixed inputs.

In a terminal, a replay without --date asks which recorded day to use (Enter takes the first).

Set TRAIL_SCOUT_LOCATION in .env ("lat,lon" or a place name) so --near is not needed.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import date

# Privacy defaults, set before CrewAI is imported.
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


def list_replays() -> int:
    from trail_scout.cassettes import list_scenarios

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
    from trail_scout.cassettes import list_scenarios
    from trail_scout.decision_tree import build_tree, render_text
    from trail_scout.flow import check_backend, run_plan
    from trail_scout.recommend import format_report

    from trail_scout.models import RunRequest

    if args.list_replays:
        return list_replays()
    backend = "rules" if args.no_llm else args.llm
    asked = RunRequest(effort=args.effort, minutes=args.minutes, km=args.km, start=args.start, end=args.end)
    scenarios = list_scenarios() if backend == "replay" else []
    if (backend == "replay" and args.date is None and not args.near and not asked.is_set() and len(scenarios) > 1
            and sys.stdin.isatty() and sys.stdout.isatty()):
        args.date = choose_replay_day(scenarios)
        if args.date is None:
            return 130
    day, error = check_backend(backend, args.date, args.near, asked)
    if error:
        print(error, file=sys.stderr)
        return 2
    state = run_plan(day=day, near=args.near, radius_km=args.radius_km, offline=args.offline,
                     backend=backend, verbose=args.show_agents, asked=asked)
    print(format_report(state, verbose=not args.quiet))
    if not args.quiet and state.window is not None:
        print("\nDecision tree:")
        print(render_text(build_tree(state)))
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    import uvicorn

    from trail_scout.crew.llms import exit_cleanly_on_signals

    exit_cleanly_on_signals()   # so an Ollama server a Qwen plan started stops with the UI
    print(f"Trail-Scout UI on http://{args.host}:{args.port}  (Ctrl+C to stop)")
    uvicorn.run("trail_scout.web.app:app", host=args.host, port=args.port, log_level="warning")
    return 0


def cmd_log(args: argparse.Namespace) -> int:
    from trail_scout import runlog, scoring, tools
    from trail_scout.models import RunRecord
    from trail_scout.providers.trails import cached_trails

    wanted = args.trail.strip().lower()
    known = tools.get_demo_trails() + cached_trails()
    trail = next((t for t in known if wanted in (t.trail_id.lower(), t.name.lower())), None)
    trail_id = trail.trail_id if trail else f"custom:{tools.slug(args.trail)}"
    name = trail.name if trail else args.trail.strip()
    km = args.km if args.km is not None else (
        round(trail.length_km * args.minutes / max(scoring.estimate_minutes(trail), 1), 1) if trail else 0.0)
    run = RunRecord(date=args.date.isoformat(), trail_id=trail_id, trail_name=name, km=km,
                    minutes=args.minutes, effort=args.effort, notes=args.notes)
    path = runlog.append_run(run)
    print(f"Logged {name} ({trail_id}), {args.minutes} min, {km} km, {args.effort} on {run.date} -> {path}")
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
    parser = argparse.ArgumentParser(prog="Trail-Scout", description="Morning-run trail planner")
    sub = parser.add_subparsers(dest="command")

    parser.add_argument("--date", type=date.fromisoformat, default=None,
                        help="Day to plan (YYYY-MM-DD); default today. For replay, a recorded day: "
                             "in a terminal you're asked which, otherwise the first")
    parser.add_argument("--near", help='Place name or "lat,lon"; overrides TRAIL_SCOUT_LOCATION')
    parser.add_argument("--radius-km", type=float, default=float(os.environ.get("TRAIL_SCOUT_RADIUS_KM", 6)),
                        help="Search radius for trails in km (default 6)")
    parser.add_argument("--offline", action="store_true", help="Demo weather and trails, no network")
    parser.add_argument("--llm", choices=["replay", "qwen", "hosted", "rules"], default="replay",
                        help="Who plans: a replay cassette (default), local Qwen, the hosted models, or the rules")
    parser.add_argument("--no-llm", action="store_true", help="Same as --llm rules")
    parser.add_argument("--list-replays", action="store_true", help="List the recorded demo days you can replay")
    parser.add_argument("--quiet", action="store_true", help="Print only the suggestion")
    own = parser.add_argument_group("your own choices (default: the coach and the calendar decide)")
    own.add_argument("--effort", choices=["easy", "moderate", "long"], help="How hard today's run should be")
    own.add_argument("--minutes", type=_positive(int), help="How long to run, in minutes")
    own.add_argument("--km", type=_positive(float), help="Trail length in km; trails within 20%% are kept")
    own.add_argument("--start", type=_clock, help="Earliest start, HH:MM (instead of the calendar's)")
    own.add_argument("--end", type=_clock, help="Latest finish, HH:MM (instead of the calendar's)")
    parser.add_argument("--show-agents", action="store_true", help="Print CrewAI's live agent log")

    log = sub.add_parser("log", help="Record a run you did")
    log.add_argument("--trail", required=True, help="Trail name or trail_id")
    log.add_argument("--minutes", type=int, required=True)
    log.add_argument("--effort", choices=["easy", "moderate", "long", "hard"], required=True)
    log.add_argument("--km", type=float, help="Distance; estimated from the trail if omitted")
    log.add_argument("--date", type=date.fromisoformat, default=date.today())
    log.add_argument("--notes", default="")

    ui = sub.add_parser("ui", help="Start the web UI")
    ui.add_argument("--host", default="127.0.0.1")
    ui.add_argument("--port", type=int, default=8000)

    args = parser.parse_args(argv)
    if args.command == "log":
        return cmd_log(args)
    if args.command == "ui":
        return cmd_ui(args)
    return cmd_plan(args)


if __name__ == "__main__":
    raise SystemExit(main())
