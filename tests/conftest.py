"""Test setup: no network, no personal files, no API keys.

Every HTTP request is answered from tests/fixtures/ (recorded at a public
demo location by scripts/capture_fixtures.py). Elevation answers are
synthetic so any request size works.

Usage:
    .venv/bin/python -m pytest -q
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

from trail_scout.providers import http  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


class Replay(httpx.BaseTransport):
    def __init__(self) -> None:
        self.calls: list[str] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host.split(".")[0]
        self.calls.append(f"{host}{request.url.path}")
        if request.url.path == "/v1/elevation":
            n = len(request.url.params["latitude"].split(","))
            return httpx.Response(200, json={"elevation": [1650.0 + 3 * i for i in range(n)]})
        name = f"{host}{request.url.path.replace('/', '_')}.json"
        path = FIXTURES / name
        if not path.exists():
            raise AssertionError(f"unexpected request in tests: {request.url}")
        return httpx.Response(200, json=json.loads(path.read_text()))


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    replay = Replay()
    http.set_transport(replay)
    monkeypatch.setenv("TRAIL_SCOUT_RUN_LOG", str(tmp_path / "run_log.csv"))
    monkeypatch.setenv("TRAIL_SCOUT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("TRAIL_SCOUT_PREFS", str(tmp_path / "trail_prefs.csv"))
    for var in ("TRAIL_SCOUT_LOCATION", "WEATHER", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    yield replay
    http.set_transport(None)


@pytest.fixture
def meta() -> dict:
    return json.loads((FIXTURES / "meta.json").read_text())
