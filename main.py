"""Trail-Scout CLI: suggest a trail for this morning's run.

Usage:
    python main.py                          # today; the crew if a key is set, else the rules
    python main.py --near "Boulder, CO"     # live weather and OpenStreetMap trails near a place
    python main.py --date 2026-12-05        # plan another day
    python main.py --offline                # demo weather and demo trails, no network
    python main.py --no-llm                 # force the rules path (free)
    python main.py --quiet                  # answer only, without the decision trace
    python main.py --show-agents            # also print CrewAI's live agent log
    WEATHER=Cloudy python main.py --offline # override the demo weather

    python main.py log --trail "Mesa Trail" --minutes 52 --effort easy
    python main.py log --trail demo:old-mill-path --minutes 35 --effort easy --date 2026-12-03

Set TRAIL_SCOUT_LOCATION in .env ("lat,lon" or a place name) so --near is not needed.
"""

from __future__ import annotations

import argparse
import os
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


def has_llm_credentials() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def cmd_plan(args: argparse.Namespace) -> int:
    from trail_scout.flow import run_plan
    from trail_scout.recommend import format_report

    use_llm = not args.no_llm and has_llm_credentials()
    state = run_plan(day=args.date, near=args.near, radius_km=args.radius_km, offline=args.offline,
                     use_llm=use_llm, verbose=args.show_agents)
    print(format_report(state, verbose=not args.quiet))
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="Trail-Scout", description="Morning-run trail planner")
    sub = parser.add_subparsers(dest="command")

    parser.add_argument("--date", type=date.fromisoformat, default=date.today(), help="Day to plan (YYYY-MM-DD)")
    parser.add_argument("--near", help='Place name or "lat,lon"; overrides TRAIL_SCOUT_LOCATION')
    parser.add_argument("--radius-km", type=float, default=float(os.environ.get("TRAIL_SCOUT_RADIUS_KM", 6)),
                        help="Search radius for trails in km (default 6)")
    parser.add_argument("--offline", action="store_true", help="Demo weather and trails, no network")
    parser.add_argument("--no-llm", action="store_true", help="Use the rules path instead of the crew")
    parser.add_argument("--quiet", action="store_true", help="Print only the suggestion")
    parser.add_argument("--show-agents", action="store_true", help="Print CrewAI's live agent log")

    log = sub.add_parser("log", help="Record a run you did")
    log.add_argument("--trail", required=True, help="Trail name or trail_id")
    log.add_argument("--minutes", type=int, required=True)
    log.add_argument("--effort", choices=["easy", "moderate", "long", "hard"], required=True)
    log.add_argument("--km", type=float, help="Distance; estimated from the trail if omitted")
    log.add_argument("--date", type=date.fromisoformat, default=date.today())
    log.add_argument("--notes", default="")

    args = parser.parse_args(argv)
    return cmd_log(args) if args.command == "log" else cmd_plan(args)


if __name__ == "__main__":
    raise SystemExit(main())
