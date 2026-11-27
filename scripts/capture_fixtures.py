"""Record live API responses for a PUBLIC demo location into tests/fixtures/.

Runs the real providers once with a recording HTTP transport, so the tests can
replay exactly what Open-Meteo and Overpass returned, with no network. Never
point this at your home: the fixtures are committed to a public repo.

Usage:
    python scripts/capture_fixtures.py                          # Boulder, CO; 3 km; 2026-11-25
    python scripts/capture_fixtures.py --near "Boulder, CO" --radius-km 3 --date 2026-11-25
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from datetime import date
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from trail_scout import tools  # noqa: E402
from trail_scout.providers import http, location, trails, weather  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


def fixture_name(request: httpx.Request) -> str:
    return f"{request.url.host.split('.')[0]}{request.url.path.replace('/', '_')}.json"


class Recorder(httpx.BaseTransport):
    def __init__(self) -> None:
        self.real = httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self.real.handle_request(request)
        body = response.read()
        FIXTURES.mkdir(parents=True, exist_ok=True)
        data = json.loads(body)
        (FIXTURES / fixture_name(request)).write_text(json.dumps(data, separators=(",", ":")))
        print(f"  recorded {fixture_name(request)} ({len(body) // 1024} KB) <- {request.url.host}{request.url.path}")
        return httpx.Response(response.status_code, json=data)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--near", default="Boulder, CO")
    p.add_argument("--radius-km", type=float, default=3.0)
    p.add_argument("--date", type=date.fromisoformat, default=date(2026, 11, 25))
    args = p.parse_args()

    http.set_transport(Recorder())
    loc = location.resolve(args.near)
    window = tools.get_available_time(args.date)
    summary = weather.open_meteo_summary(loc, args.date, window)
    with tempfile.TemporaryDirectory() as tmp:
        import os
        os.environ["TRAIL_SCOUT_CACHE_DIR"] = tmp
        found, _ = trails.nearby_trails(loc, args.radius_km)
    meta = {"near": args.near, "radius_km": args.radius_km, "date": args.date.isoformat(),
            "location": loc.model_dump(), "window": window.model_dump()}
    (FIXTURES / "meta.json").write_text(json.dumps(meta, indent=2))
    print(f"{loc.label}: {summary.condition}, sunrise {summary.sunrise}, {len(found)} trails")


if __name__ == "__main__":
    main()
