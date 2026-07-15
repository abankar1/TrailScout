"""Trail-Scout CLI — suggest a trail for this morning's run.

Usage:
    python main.py                      # today, Claude agent if a key is set, else rule-based
    python main.py --date 2026-07-18    # plan a specific day
    python main.py --no-llm             # force the rule-based recommender
    python main.py --quiet              # answer only, without the decision trace
    WEATHER=Cloudy python main.py       # override the mock weather
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date

from trail_scout import recommend


def has_anthropic_credentials() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def main() -> int:
    parser = argparse.ArgumentParser(prog="Trail-Scout",
                                     description="Morning-run trail suggester")
    parser.add_argument("--date", type=date.fromisoformat, default=date.today(),
                        help="Day to plan for (YYYY-MM-DD, default today)")
    parser.add_argument("--no-llm", action="store_true",
                        help="Skip the Claude agent and use the rule-based recommender")
    parser.add_argument("--quiet", action="store_true",
                        help="Print only the suggestion, without the step-by-step trace")
    args = parser.parse_args()

    use_llm = not args.no_llm and has_anthropic_credentials()

    if use_llm:
        from trail_scout import agent
        try:
            print(agent.suggest(args.date))
            return 0
        except Exception as exc:  # fall back rather than leave the user with nothing
            print(f"[Trail-Scout] Claude agent failed ({exc}); using rule-based fallback.\n",
                  file=sys.stderr)

    result = recommend.recommend(args.date)
    print(recommend.format_report(result, verbose=not args.quiet))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
