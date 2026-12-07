"""Record the replay cassettes: real crew runs on fixed demo scenarios.

Each scenario plans one demo day (demo calendar, demo weather, demo trails and
the synthetic run history) with a live model and saves every model call to
data/cassettes/<day>.json. Replay mode (the default) plays them back.

The demo data is fictional, so the cassettes are safe to commit.

Usage:
    python scripts/record_cassettes.py                       # all scenarios, local Qwen
    python scripts/record_cassettes.py --llm hosted          # record with the hosted models instead
    python scripts/record_cassettes.py --day 2026-12-13      # one scenario
    python scripts/record_cassettes.py --list                # show the scenarios
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.pop("WEATHER", None)  # the cassettes use the date's own demo weather

try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass

from trail_scout.crew import llms  # noqa: E402
from trail_scout.flow import run_plan  # noqa: E402

# Chosen to cover the demo calendar's range: a short window, a cloudy weekday,
# a sunny weekday and a sunny weekend long run.
SCENARIOS = {
    "2026-12-07": "Monday: cloudy, 105 free minutes",
    "2026-12-10": "Thursday: sunny, 150 free minutes",
    "2026-12-11": "Friday: cloudy, only 75 free minutes",
    "2026-12-13": "Sunday: sunny, 210 free minutes, long-run day",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--llm", choices=["qwen", "hosted"], default="qwen")
    parser.add_argument("--day", action="append", help="Record only this day (repeatable)")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()

    if args.list:
        for day, title in SCENARIOS.items():
            print(f"{day}  {title}")
        return 0
    if args.llm == "qwen":
        ok, why = llms.qwen_status()
        if not ok:
            print(f"Local Qwen is unavailable: {why}", file=sys.stderr)
            return 1
    elif not llms.has_api_key():
        print("The hosted models need ANTHROPIC_API_KEY.", file=sys.stderr)
        return 1

    failed = 0
    for day in args.day or list(SCENARIOS):
        started = time.monotonic()
        print(f"{day}  recording with {llms.backend_label(args.llm)} ...", flush=True)
        state = run_plan(day=date.fromisoformat(day), backend=args.llm, record=True, verbose=False)
        took = time.monotonic() - started
        if state.path != "crew":
            failed += 1
            print(f"           FAILED after {took:.0f}s: " + "; ".join(state.notes), flush=True)
            continue
        print(f"           {state.pick.trail_name} in {took:.0f}s", flush=True)
        _retitle(day)
    return 1 if failed else 0


def _retitle(day: str) -> None:
    import json

    from trail_scout.cassettes import Cassette

    path = Cassette.path_for(day)
    data = json.loads(path.read_text())
    data["title"] = SCENARIOS.get(day, data["title"])
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
