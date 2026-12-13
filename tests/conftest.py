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
os.environ["TRAIL_SCOUT_CONFIG"] = str(Path(__file__).parent / "no-config.json")  # never your config.json or its key

from trailscout.providers import http  # noqa: E402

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
def isolated(tmp_path, monkeypatch, request):
    replay = Replay()
    if request.node.path.name != "test_ollama.py":
        # Local Qwen is the default planner, so a test that leaves the planner unset would start
        # Ollama and run the real model. Tests see it as unavailable unless they say otherwise.
        from trailscout.crew import llms
        monkeypatch.setattr(llms, "qwen_status", lambda: (False, "Ollama isn't used in tests"))
    http.set_transport(replay)
    from trailscout.providers import trails
    trails.reset_servers()   # no server resting, no query on its way, from an earlier test
    monkeypatch.setenv("TRAIL_SCOUT_RUN_LOG", str(tmp_path / "run_log.csv"))
    monkeypatch.setenv("TRAIL_SCOUT_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("TRAIL_SCOUT_PREFS", str(tmp_path / "trail_prefs.csv"))
    for var in ("TRAIL_SCOUT_LOCATION", "WEATHER", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                "TRAIL_SCOUT_PUBLIC", "TRAIL_SCOUT_PASSPHRASE", "TRAIL_SCOUT_AGENT_DAILY_CAP",
                "TRAIL_SCOUT_CLIENT_IP_HEADER", "TRAIL_SCOUT_MODEL", "TRAIL_SCOUT_WRITER_MODEL"):
        monkeypatch.delenv(var, raising=False)
    yield replay
    http.set_transport(None)


def finish_plan(client, body: dict, timeout_s: float = 60) -> dict:
    """POST /api/plan, then poll the job until it's done; returns the plan."""
    import time

    r = client.post("/api/plan", json=body)
    assert r.status_code == 202, r.text
    job = r.json()["job"]
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        status = client.get(f"/api/plan/{job}").json()
        if status["status"] == "done":
            return status["result"]
        assert status["status"] != "error", status
        time.sleep(0.05)
    raise AssertionError("the plan did not finish")


@pytest.fixture
def meta() -> dict:
    return json.loads((FIXTURES / "meta.json").read_text())
