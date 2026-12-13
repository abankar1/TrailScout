"""Progress while a plan runs, the Stop button, the Overpass fallbacks and the hosted
model's settings."""

from __future__ import annotations

import threading
import time
from datetime import date

import httpx
import pytest

from trailscout import cassettes, progress
from trailscout import flow as flow_mod
from trailscout.providers import http
from trailscout.providers import trails
from trailscout.web.jobs import JobQueue

RECORDED = [s.day for s in cassettes.list_scenarios()]
needs_cassette = pytest.mark.skipif(not RECORDED, reason="no cassettes recorded")


def wait_for(check, timeout_s: float = 10):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


# --- progress.step ----------------------------------------------------------------

def test_step_does_nothing_outside_a_job():
    progress.step("Checking the forecast")          # no tracker: no error, nothing kept


def test_step_records_stages_and_stops():
    tracker = progress.Tracker()
    with progress.tracking(tracker):
        progress.step("Finding Boulder")
        progress.step()                              # a check only, no new stage
        progress.step("Checking the forecast")
        tracker.stop.set()
        with pytest.raises(progress.Stopped):
            progress.step("Scoring the trails")
    assert tracker.stages == ["Finding Boulder", "Checking the forecast"]
    assert tracker.stage == "Checking the forecast"


# --- the Flow reports each agent, and stops between them ------------------------

@needs_cassette
def test_a_plan_reports_each_agent_in_turn():
    tracker = progress.Tracker()
    with progress.tracking(tracker):
        s = flow_mod.run_plan(day=date.fromisoformat(RECORDED[0]), backend="replay", verbose=False)
    assert s.path == "crew"
    assert [st for st in tracker.stages if st in progress.AGENT_STAGES] == list(progress.AGENT_STAGES)


class StopAt(progress.Tracker):
    """Presses Stop as soon as the plan reaches a stage."""

    def __init__(self, stage: str):
        super().__init__()
        self.at = stage

    def report(self, stage: str) -> None:
        super().report(stage)
        if stage == self.at:
            self.stop.set()


@needs_cassette
def test_stop_ends_a_crew_plan_without_falling_back_to_the_rules():
    tracker = StopAt(progress.AGENT_STAGES[1])
    with progress.tracking(tracker), pytest.raises(progress.Stopped):
        flow_mod.run_plan(day=date.fromisoformat(RECORDED[0]), backend="replay", verbose=False)
    assert progress.AGENT_STAGES[2] not in tracker.stages     # the selector never started


def test_a_stopped_rules_plan_ends_before_scoring():
    tracker = progress.Tracker()
    tracker.stop.set()
    with progress.tracking(tracker), pytest.raises(progress.Stopped):
        flow_mod.run_plan(day=date(2030, 6, 3), offline=True, backend="rules", verbose=False)
    assert "Scoring the trails" not in tracker.stages


# --- the job queue ------------------------------------------------------------

def busy_work(started: threading.Event):
    def work() -> dict:
        progress.step("Working")
        started.set()
        while True:                                  # like a plan between its stages
            progress.step()
            time.sleep(0.01)
    return work


def test_a_running_job_shows_its_stage_and_stops():
    queue = JobQueue(workers={"fast": 1}, max_waiting={"fast": 5})
    started = threading.Event()
    job = queue.submit("fast", busy_work(started))
    assert started.wait(5)
    assert job.status == "running" and job.tracker.stage == "Working"
    queue.stop(job.id)
    wait_for(lambda: job.status == "stopped")
    assert job.result is None and job.error is None and job.finished


def test_a_waiting_job_stops_at_once_and_never_runs():
    queue = JobQueue(workers={"fast": 1}, max_waiting={"fast": 5})
    started, ran = threading.Event(), []
    first = queue.submit("fast", busy_work(started))
    assert started.wait(5)
    second = queue.submit("fast", lambda: ran.append(1) or {})
    assert queue.stop(second.id).status == "stopped"
    queue.stop(first.id)
    wait_for(lambda: first.status == "stopped")
    time.sleep(0.1)
    assert ran == [] and second.status == "stopped"


def test_stopping_a_finished_job_changes_nothing():
    queue = JobQueue(workers={"fast": 1}, max_waiting={"fast": 5})
    job = queue.submit("fast", lambda: {"answer": 42})
    wait_for(lambda: job.status == "done")
    assert queue.stop(job.id).status == "done" and job.result == {"answer": 42}
    assert queue.stop("no-such-job") is None


def test_the_stop_endpoint(monkeypatch):
    from fastapi.testclient import TestClient

    from trailscout.web import app as web

    client = TestClient(web.app)
    assert client.post("/api/plan/nope/stop").status_code == 404
    started = threading.Event()
    job = web.JOBS.submit("fast", busy_work(started))
    assert started.wait(5)
    status = client.get(f"/api/plan/{job.id}").json()
    assert status["status"] == "running" and status["stage"] == "Working"
    assert client.post(f"/api/plan/{job.id}/stop").json()["status"] == "stopping"
    wait_for(lambda: client.get(f"/api/plan/{job.id}").json()["status"] == "stopped")


# --- Overpass -------------------------------------------------------------------

A, B = "https://a.example/api/interpreter", "https://b.example/api/interpreter"
GOOD = {"elements": [{"type": "way", "id": 1}]}


def overpass(monkeypatch, answer):
    """Two fake Overpass servers; answer(host) gives each one's response."""
    monkeypatch.setattr(trails, "OVERPASS_URLS", [A, B])
    asked = []

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.host)
        return answer(request.url.host)

    http.set_transport(httpx.MockTransport(handle))
    return asked


def test_an_error_page_is_not_taken_as_no_trails(monkeypatch):
    page = "<html><body>Error: runtime error: open64: No such file or directory</body></html>"
    asked = overpass(monkeypatch, lambda host: httpx.Response(200, text=page) if host == "a.example"
                     else httpx.Response(200, json=GOOD))
    assert trails.fetch_overpass((0, 0, 1, 1)) == GOOD
    assert asked == ["a.example", "b.example"]


def test_a_server_that_banned_us_is_not_taken_as_no_trails(monkeypatch):
    """overpass-api.de answers a banned address at once, with 200 and an error instead of
    elements. That must send the query to the next server, not win the race as no trails."""
    banned = {"error": "Your queries are permanently banned from overpass-api.de."}
    asked = overpass(monkeypatch, lambda host: httpx.Response(200, json=banned) if host == "a.example"
                     else httpx.Response(200, json=GOOD))
    assert trails.fetch_overpass((0, 0, 1, 1)) == GOOD
    assert asked == ["a.example", "b.example"]


def test_a_ban_rests_that_server_for_a_day(monkeypatch):
    banned = {"error": "Your queries are permanently banned from overpass-api.de."}
    overpass(monkeypatch, lambda host: httpx.Response(200, json=banned) if host == "a.example"
             else httpx.Response(200, json=GOOD))
    trails.fetch_overpass((0, 0, 1, 1))
    assert trails.resting(A) > 23 * 3600 and trails.resting(B) == 0


def test_a_busy_server_rests_as_long_as_it_asks(monkeypatch):
    overpass(monkeypatch, lambda host: httpx.Response(429, headers={"Retry-After": "120"}) if host == "a.example"
             else httpx.Response(200, json=GOOD))
    trails.fetch_overpass((0, 0, 1, 1))
    assert 110 < trails.resting(A) <= 120


def test_every_server_resting_is_an_error_without_a_request(monkeypatch):
    asked = overpass(monkeypatch, lambda host: httpx.Response(200, json=GOOD))
    trails._rest(A, 30)
    trails._rest(B, 30)
    with pytest.raises(trails.OverpassError, match="resting"):
        trails.fetch_overpass((0, 0, 1, 1))
    assert asked == []


def test_one_query_at_a_time_per_server(monkeypatch):
    """Two plans for different places at once: the second waits its turn at the server
    instead of running alongside the first."""
    monkeypatch.setattr(trails, "HEDGE_AFTER_S", 60.0)
    running, most = [0], [0]
    lock = threading.Lock()

    def answer(host):
        with lock:
            running[0] += 1
            most[0] = max(most[0], running[0])
        time.sleep(0.5)
        with lock:
            running[0] -= 1
        return httpx.Response(200, json=GOOD)

    overpass(monkeypatch, answer)
    results = []
    plans = [threading.Thread(target=lambda b=b: results.append(trails.fetch_overpass(b)))
             for b in ((0, 0, 1, 1), (0, 0, 2, 2))]
    for p in plans:
        p.start()
    for p in plans:
        p.join()
    assert results == [GOOD, GOOD] and most[0] == 1


def test_the_same_query_again_joins_the_one_on_its_way(monkeypatch):
    """A plan stopped while Overpass works, then planned again: the second plan waits for
    the first request instead of sending the query again."""
    def answer(host):
        time.sleep(2)
        return httpx.Response(200, json=GOOD)

    asked = overpass(monkeypatch, answer)
    tracker = progress.Tracker()
    threading.Timer(0.3, tracker.stop.set).start()
    with progress.tracking(tracker), pytest.raises(progress.Stopped):
        trails.fetch_overpass((0, 0, 1, 1))
    assert trails.fetch_overpass((0, 0, 1, 1)) == GOOD
    assert asked == ["a.example"]


def test_a_query_nobody_wants_any_more_is_not_sent(monkeypatch):
    """A query waiting its turn at a server, whose plan has since been answered by another
    server, is dropped unsent."""
    monkeypatch.setattr(trails, "HEDGE_AFTER_S", 1.0)

    def answer(host):
        if host == "a.example":
            time.sleep(3)
        return httpx.Response(200, json=GOOD | {"from": host})

    asked = overpass(monkeypatch, answer)
    first = threading.Thread(target=trails.fetch_overpass, args=((0, 0, 1, 1),))
    first.start()                                    # a.example is busy with this one
    time.sleep(0.2)
    assert trails.fetch_overpass((0, 0, 2, 2))["from"] == "b.example"   # waits at a, b answers
    first.join()
    time.sleep(0.3)
    assert asked.count("a.example") == 1             # the second query never reached a.example


def test_an_answer_without_elements_is_an_error(monkeypatch):
    overpass(monkeypatch, lambda host: httpx.Response(200, json={"version": 0.6}))
    with pytest.raises(trails.OverpassError, match="no elements"):
        trails.fetch_overpass((0, 0, 1, 1))


def test_a_timed_out_query_is_not_taken_as_no_trails(monkeypatch):
    timed_out = {"elements": [], "remark": 'runtime error: Query timed out in "query" at line 3 after 91 seconds.'}
    overpass(monkeypatch, lambda host: httpx.Response(200, json=timed_out))
    with pytest.raises(trails.OverpassError, match="timed out"):
        trails.fetch_overpass((0, 0, 1, 1))


def test_a_slow_server_gets_company(monkeypatch):
    monkeypatch.setattr(trails, "HEDGE_AFTER_S", 1.0)

    def answer(host):
        if host == "a.example":
            time.sleep(4)                            # queueing
        return httpx.Response(200, json=GOOD | {"from": host})

    asked = overpass(monkeypatch, answer)
    t = time.monotonic()
    assert trails.fetch_overpass((0, 0, 1, 1))["from"] == "b.example"
    assert time.monotonic() - t < 3 and asked == ["a.example", "b.example"]


def test_stop_ends_the_wait_for_overpass(monkeypatch):
    def answer(host):
        time.sleep(3)
        return httpx.Response(200, json=GOOD)

    overpass(monkeypatch, answer)
    tracker = progress.Tracker()
    threading.Timer(0.2, tracker.stop.set).start()
    t = time.monotonic()
    with progress.tracking(tracker), pytest.raises(progress.Stopped):
        trails.fetch_overpass((0, 0, 1, 1))
    assert time.monotonic() - t < 2


# --- the hosted model ---------------------------------------------------------------

def test_haiku_answers_without_thinking_first(monkeypatch):
    from trailscout.crew import llms

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    haiku = llms.hosted_llm("claude-haiku-5-5")
    assert haiku.thinking == {"type": "disabled"}
    params = haiku._prepare_completion_params(messages=[{"role": "user", "content": "hi"}])
    assert params["thinking"] == {"type": "disabled"}            # no "budget_tokens": null
    assert llms.hosted_llm("claude-opus-5-5").thinking is None     # Opus can't turn it off
