"""The public website: agent mode and its limits, calendar import, trail choices,
the visitor's own runs and window, and the site's guards. No network, no model."""

from __future__ import annotations

import importlib.util
import json
import threading
from datetime import date, timedelta
from pathlib import Path

import pytest

from conftest import finish_plan
from trailscout import scoring, tools
from trailscout.flow import run_plan
from trailscout.models import RunRequest
from trailscout.providers.ics import CalendarError, busy_mornings

CALENDAR = (Path(__file__).parent / "fixtures" / "calendar.ics").read_text()
ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "data" / "sample-calendar.ics"


@pytest.fixture
def web(monkeypatch, tmp_path):
    """The app in public mode, with fresh limits and a stand-in for the agents: agent-mode
    plans run the rules, so nothing reaches a model."""
    from trailscout.web import app as web_app

    monkeypatch.setenv("TRAIL_SCOUT_PUBLIC", "1")
    for limiter in (web_app.PLAN_LIMIT, web_app.AGENT_LIMIT, web_app.LOOKUP_LIMIT, web_app.CALENDAR_LIMIT):
        limiter.reset()
    monkeypatch.setattr(web_app, "HOSTED", web_app.HostedBudget(lambda: tmp_path / "hosted-usage.json"))

    def no_model(**kwargs):
        if kwargs["backend"] == "hosted":
            kwargs["backend"] = "rules"
        return run_plan(**kwargs)
    monkeypatch.setattr(web_app, "run_plan", no_model)
    return web_app


@pytest.fixture
def client(web):
    from fastapi.testclient import TestClient

    return TestClient(web.app)


def tomorrow() -> str:
    return (date.today() + timedelta(days=1)).isoformat()


def plan_body(**extra) -> dict:
    return {"backend": "rules", "day": tomorrow(), "offline": True, "start": "06:30", "end": "08:00"} | extra


# --- Agent mode -------------------------------------------------------------------

def test_agent_mode_is_off_without_a_key(client):
    body = client.get("/api/options").json()
    assert body["public"] and body["default"] == "rules" and not body["has_location"]
    assert body["agent_mode"]["available"] is False and body["sample_calendar"] is False
    assert client.get("/api/sample-calendar").status_code == 404     # the sample is for local runs
    r = client.post("/api/plan", json=plan_body(backend="hosted"))
    assert r.status_code == 400 and "isn't switched on" in r.json()["detail"]


def test_the_site_has_no_recorded_demos(client):
    body = client.get("/api/options").json()
    assert [b["id"] for b in body["backends"]] == ["hosted", "rules"] and body["scenarios"] == []
    r = client.post("/api/plan", json={"backend": "replay", "day": "2026-12-13"})
    assert r.status_code == 400 and "no recorded demos" in r.json()["detail"]


def test_agent_mode_is_the_default_when_it_is_on(client, monkeypatch, web):
    assert client.get("/api/options").json()["default"] == "rules"     # no key: the rules
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    assert client.get("/api/options").json()["default"] == "hosted"
    body = plan_body()
    del body["backend"]
    r = client.post("/api/plan", json=body)
    assert r.status_code == 202 and web.HOSTED.used() == 1            # a plan that doesn't say runs in agent mode


def test_agent_mode_is_open_to_anyone_and_names_no_model(client, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    options = client.get("/api/options").json()
    mode = options["agent_mode"]
    assert mode["available"] and not mode["used_up"] and not mode["passphrase"]
    assert mode["left_today"] == 100 and "model" not in mode
    result = finish_plan(client, plan_body(backend="hosted"))
    assert result["pick"]
    for text in (json.dumps(options), result["planner"], result["report"]):
        assert "haiku" not in text.lower() and "claude" not in text.lower()


def test_agent_mode_limits_each_visitor(client, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    codes = [client.post("/api/plan", json=plan_body(backend="hosted")).status_code for _ in range(4)]
    assert codes == [202, 202, 202, 429]
    assert client.post("/api/plan", json=plan_body()).status_code == 202   # the rules still plan


def test_agent_mode_daily_cap(client, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("TRAIL_SCOUT_AGENT_DAILY_CAP", "1")
    assert client.post("/api/plan", json=plan_body(backend="hosted")).status_code == 202
    r = client.post("/api/plan", json=plan_body(backend="hosted"))
    assert r.status_code == 429 and "used up" in r.json()["detail"]
    mode = client.get("/api/options").json()["agent_mode"]
    assert mode["left_today"] == 0 and mode["used_up"] and "used up" in mode["why"]


def test_agent_mode_passphrase_when_the_site_sets_one(client, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("TRAIL_SCOUT_PASSPHRASE", "open sesame")
    assert client.get("/api/options").json()["agent_mode"]["passphrase"] is True
    assert client.post("/api/plan", json=plan_body(backend="hosted")).status_code == 403
    assert client.post("/api/plan", json=plan_body(backend="hosted", passphrase="nope")).status_code == 403
    assert client.post("/api/plan", json=plan_body(backend="hosted", passphrase="open sesame")).status_code == 202


def test_public_site_never_runs_local_qwen(client):
    assert client.post("/api/plan", json=plan_body(backend="qwen")).status_code == 400


# --- The visitor's place, window and runs -------------------------------------------

def test_public_plan_needs_a_place_and_a_near_day(client):
    r = client.post("/api/plan", json={"backend": "rules", "day": tomorrow()})
    assert r.status_code == 400 and "place" in r.json()["detail"]
    far = (date.today() + timedelta(days=30)).isoformat()
    assert client.post("/api/plan", json=plan_body(day=far)).status_code == 400


def test_a_plan_without_a_calendar_or_times_is_for_any_time_that_day(client):
    """Someone just looking for a trail: no calendar and no times plan for the open day, where
    any trail length fits and the forecast covers the day's usual outing hours."""
    from trailscout.models import OPEN_DAY

    plan = finish_plan(client, {"backend": "rules", "day": tomorrow(), "offline": True, "minutes": 45})
    assert plan["any_time"] and not plan["calendar"]
    assert (plan["window"]["start"], plan["window"]["end"]) == OPEN_DAY
    assert plan["target"]["target_minutes"] == 45
    assert "Calendar: none imported and no times set, so any time that day." in plan["report"]
    assert "Any time that day." in plan["report"]
    assert plan["tree"]["question"] == "When?" and plan["tree"]["answer"] == "any time that day"
    assert plan["tree"]["children"][0]["question"] == "Which trails are nearby?"

    timed = finish_plan(client, plan_body())
    assert not timed["any_time"] and timed["window"]["constraint"] == "set by you"
    back_by = finish_plan(client, plan_body(start=None, end="09:00"))   # just a back-by time: from the open day's start
    assert (back_by["window"]["start"], back_by["window"]["end"]) == ("06:00", "09:00") and not back_by["any_time"]


def test_the_end_must_come_after_the_start(client):
    r = client.post("/api/plan", json=plan_body(start="08:32", end="08:30"))
    assert r.status_code == 400 and "too short" in r.json()["detail"]


def test_public_plan_uses_only_the_visitors_window_and_runs(client):
    first = finish_plan(client, plan_body())
    assert first["window"]["start"] == "06:30" and first["window"]["end"] == "08:00"
    assert first["load"]["source"] == "no runs logged in this browser yet"
    assert "no runs logged yet" in first["target"]["rationale"]
    day = date.fromisoformat(tomorrow())
    runs = [{"date": (day - timedelta(days=n)).isoformat(), "trail_id": "demo:old-mill-path",
             "trail_name": "Old Mill Path", "km": 5.0, "minutes": 33, "effort": "easy"} for n in (1, 2, 3)]
    second = finish_plan(client, plan_body(runs=runs))
    assert second["load"]["source"] == "runs logged in this browser" and second["load"]["runs_7d"] == 3


def test_public_log_hands_the_run_back_without_storing_it(client, tmp_path):
    r = client.post("/api/log", json={"trail": "Old Mill Path", "minutes": 33, "effort": "easy", "day": "2026-12-05"})
    assert r.status_code == 200 and r.json()["run"]["trail_id"] == "demo:old-mill-path"
    assert not (tmp_path / "run_log.csv").exists()


# --- Calendar import ------------------------------------------------------------------

def test_busy_mornings_expands_repeats_in_the_runners_time_zone():
    busy = busy_mornings(CALENDAR, "America/New_York", date(2026, 12, 11))
    assert busy["2026-12-14"] == [{"start": "07:45", "end": "08:15"}]     # a moved repeat
    assert busy["2026-12-15"] == [{"start": "08:00", "end": "09:00"}]     # UTC, shown in New York time
    assert "2026-12-16" not in busy                                        # an excluded repeat
    assert busy["2026-12-17"] == [{"start": "07:00", "end": "07:45"}]     # floating time with a duration
    assert "2026-12-18" not in busy                                        # free and cancelled events
    assert busy["2026-12-20"] == [{"start": "00:00", "end": "08:00"}]     # an overnight event
    assert busy["2026-12-21"] == [{"start": "09:00", "end": "09:30"}]
    denver = busy_mornings(CALENDAR, "America/Denver", date(2026, 12, 11))
    assert denver["2026-12-21"] == [{"start": "07:00", "end": "07:30"}]
    with pytest.raises(CalendarError):
        busy_mornings("not a calendar", "UTC", date(2026, 12, 11))
    with pytest.raises(CalendarError):
        busy_mornings(CALENDAR, "Mars/Base", date(2026, 12, 11))


def test_api_calendar(client):
    r = client.post("/api/calendar", json={"ics": CALENDAR, "tz": "America/New_York", "first": date.today().isoformat()})
    assert r.status_code == 200 and r.json()["days"] == 14
    r = client.post("/api/calendar", json={"ics": "hello", "tz": "UTC"})
    assert r.status_code == 400 and "calendar file" in r.json()["detail"]


def test_sample_calendar_is_current_and_reads_as_a_year():
    spec = importlib.util.spec_from_file_location("sample_calendar", ROOT / "scripts" / "sample_calendar.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert SAMPLE.read_bytes() == script.build(2027).encode(), "rerun python scripts/sample_calendar.py"
    busy = busy_mornings(SAMPLE.read_text(), "America/Denver", date(2026, 12, 1), 396)
    assert (min(busy), max(busy)) == ("2026-12-01", "2027-12-31")
    standup, with_one_on_one = [{"start": "09:15", "end": "09:30"}], [{"start": "08:45", "end": "09:30"}]
    assert busy["2027-03-09"] == [{"start": "08:00", "end": "08:30"}] + standup    # Tuesday: drop-off too
    assert busy["2027-03-19"] == with_one_on_one                          # a Friday: 1:1 then stand-up
    assert busy["2027-03-12"] == standup                                  # the 1:1 moved to Thursday
    assert {"start": "11:00", "end": "11:30"} in busy["2027-03-11"]
    assert busy["2027-04-02"] == standup                                  # and was cancelled once
    for free in ("2027-01-18", "2027-07-20", "2027-06-06"):               # a holiday, the vacation, a
        assert free not in busy                                           # Sunday market marked free
    windows = [tools.window_from_busy(date.fromisoformat(d), busy.get(d, [])).minutes
               for d in (str(date(2027, 1, 1) + timedelta(days=i)) for i in range(365))]
    assert sum(m >= 60 for m in windows) > 250 and sum(m < 20 for m in windows) <= 5   # mostly runnable


def test_window_from_busy_times():
    day = date(2026, 12, 14)
    assert tools.window_from_busy(day, []).model_dump(include={"start", "end", "minutes"}) == \
        {"start": "06:30", "end": "10:00", "minutes": 210}
    w = tools.window_from_busy(day, [{"start": "08:30", "end": "09:15"}])
    assert (w.start, w.end, w.minutes) == ("06:30", "07:45", 75) and w.events[0]["title"] == "busy"
    w = tools.window_from_busy(day, [{"start": "06:00", "end": "07:00"}, {"start": "09:00", "end": "09:30"}])
    assert (w.start, w.end) == ("07:00", "08:15") and w.constraint.startswith("busy until 07:00")
    w = tools.window_from_busy(day, [{"start": "07:30", "end": "08:15"}, {"start": "09:15", "end": "09:30"}],
                               start="08:15")    # the runner's own start: the calendar sets only the end
    assert (w.start, w.end) == ("08:15", "08:30")


def test_plan_with_an_imported_calendar(client):
    body = plan_body(busy=[{"start": "07:30", "end": "08:00"}])
    body.pop("start"), body.pop("end")
    plan = finish_plan(client, body)
    assert (plan["window"]["start"], plan["window"]["end"]) == ("06:30", "06:45") and plan["calendar"]
    assert plan["tree"]["by"] == "your calendar" and "07:30-08:00 busy" in plan["tree"]["detail"]
    own = finish_plan(client, plan_body(busy=[{"start": "07:30", "end": "08:00"}]))   # their own times win
    assert (own["window"]["start"], own["window"]["end"]) == ("06:30", "08:00") and not own["calendar"]
    full = plan_body(busy=[{"start": "06:00", "end": "11:30"}])
    full.pop("start"), full.pop("end")
    r = client.post("/api/plan", json=full)
    assert r.status_code == 400 and "calendar leaves" in r.json()["detail"]


# --- Trail choices --------------------------------------------------------------------

def test_trail_choices_filter_the_candidates(client):
    plan = finish_plan(client, plan_body(difficulty="Easy", surroundings="shaded"))
    shown = [plan["pick"], *plan["alternatives"], *plan["more"]]
    assert shown and all(t["difficulty"] == "Easy" and t["surroundings"] in ("shaded", "mixed") for t in shown)
    assert "Kept only trails that are rated easy and shaded or mixed" in plan["tree"]["children"][0]["detail"]
    loops = finish_plan(client, plan_body(shape="loop"))
    assert all(t["shape"] == "loop" for t in [loops["pick"], *loops["alternatives"], *loops["more"]])
    none = finish_plan(client, plan_body(km=4, difficulty="Strenuous", shape="out-and-back"))
    assert none["pick"] is None and none["no_trails"].startswith("none of the")
    assert none["tree"]["children"][0]["question"] == "Which trails match your choices?"


def test_trail_filters_labels():
    labels = [label for label, _ in scoring.trail_filters(RunRequest(km=8, difficulty="Easy", shape="loop",
                                                                     surroundings="exposed"))]
    assert labels == ["about 8 km (6.4 to 9.6 km)", "rated easy", "a loop", "exposed or mixed"]
    assert scoring.join_and(labels[:2]) == "about 8 km (6.4 to 9.6 km) and rated easy"


def test_osm_links():
    from trailscout.web.app import osm_url

    assert osm_url("osm:way:123") == "https://www.openstreetmap.org/way/123"
    assert osm_url("osm:relation:45") == "https://www.openstreetmap.org/relation/45"
    assert osm_url("demo:old-mill-path") is None and osm_url("osm:way:../x") is None


# --- Site guards ----------------------------------------------------------------------

def test_public_site_headers_redirect_and_size_cap(client):
    page = client.get("/")
    assert page.status_code == 200 and "app.js" in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["strict-transport-security"] and page.headers["x-content-type-options"] == "nosniff"
    for path in ("/about", "/privacy", "/static/app.css", "/favicon.ico", "/healthz", "/robots.txt"):
        assert client.get(path).status_code == 200, path
    r = client.get("/about", headers={"host": "www.trailscout.fyi"}, follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "https://trailscout.fyi/about"
    big = client.post("/api/log", content=b"{}", headers={"content-length": str(200_000),
                                                         "content-type": "application/json"})
    assert big.status_code == 413



def test_the_public_site_never_links_to_the_code_host(client):
    # Visitors are sent nowhere near the repository: no page, script or stylesheet names it.
    for path in ("/", "/about", "/privacy", "/static/app.js", "/static/picker.js", "/static/app.css", "/robots.txt"):
        assert "github" not in client.get(path).text.lower(), path

def test_the_day_and_times_use_the_sites_own_pickers(client):
    # The browser's date and time inputs are swapped for picker.js, served by the site itself as the
    # Content-Security-Policy requires, which keeps each value in a hidden input under the field's usual id.
    page = client.get("/").text
    assert page.index("/static/picker.js") < page.index("/static/app.js")   # the pickers are ready before app.js sets values
    for field in ("day", "start", "end", "log-day"):
        assert f'id="{field}" type="hidden" data-picker=' in page, field
    assert 'type="date"' not in page and 'type="time"' not in page
    script = client.get("/static/picker.js")
    assert script.status_code == 200 and "javascript" in script.headers["content-type"]


def test_public_logs_leave_out_what_visitors_typed(caplog):
    import logging

    from trailscout.web.app import quiet_logging
    from trailscout.web.jobs import JobQueue

    root, ours = logging.getLogger(), logging.getLogger("trailscout")
    before = root.level, ours.level
    try:
        quiet_logging()
        assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)     # it logs whole URLs
        assert logging.getLogger("trailscout.web").isEnabledFor(logging.INFO)
        typed = "Secret Lane"    # what a visitor typed: in the error's message, never in its stack

        def fail():
            raise ValueError(f"no place called {typed}")
        queue = JobQueue(workers={"fast": 1}, max_waiting={"fast": 1})
        job = queue.submit("fast", fail)
        for _ in range(100):
            if queue.get(job.id).status == "error":
                break
            threading.Event().wait(0.02)
        assert "ValueError" in caplog.text and typed not in caplog.text
    finally:
        root.setLevel(before[0])
        ours.setLevel(before[1])


def test_job_queue_refuses_when_full():
    from trailscout.web.jobs import Busy, JobQueue

    gate = threading.Event()
    queue = JobQueue(workers={"fast": 1}, max_waiting={"fast": 1})
    running = queue.submit("fast", lambda: (gate.wait(5), {"ok": True})[1])
    waiting = queue.submit("fast", lambda: {"ok": True})
    with pytest.raises(Busy):
        queue.submit("fast", lambda: {"ok": True})
    assert queue.position(waiting) == 0
    gate.set()
    for job in (running, waiting):
        for _ in range(100):
            if queue.get(job.id).status == "done":
                break
            threading.Event().wait(0.02)
        assert queue.get(job.id).result == {"ok": True}
