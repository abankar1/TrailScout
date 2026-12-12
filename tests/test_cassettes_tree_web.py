"""Replay cassettes, the decision tree and the web API. No network, no model."""

from __future__ import annotations

import json
from datetime import date

import pytest

from conftest import finish_plan
from trailscout import cassettes
from trailscout import flow as flow_mod
from trailscout.decision_tree import build_tree, render_text
from trailscout.models import SessionTarget

RECORDED = [s.day for s in cassettes.list_scenarios()]


def _walk(node):
    yield node
    for child in node["children"]:
        yield from _walk(child)


# --- Cassette mechanics -------------------------------------------------------

def test_cassette_round_trip_text_model_and_tool_calls(tmp_path, monkeypatch):
    monkeypatch.setenv("TRAIL_SCOUT_CASSETTES", str(tmp_path))
    tape = cassettes.Cassette.new("2030-01-01", title="t", recorder="fake")
    tool_call = {"id": "call_1", "type": "function", "function": {"name": "score_trails", "arguments": '{"a": 1}'}}
    target = SessionTarget(effort="easy", target_minutes=40, rationale="r")
    tape.record("Coach", "d1", target)
    tape.record("Selector", "d2", [tool_call])
    tape.record("Selector", "d3", "Final Answer: done")
    tape.save()

    again = cassettes.Cassette.load("2030-01-01")
    assert again.replay("Coach", "d1", SessionTarget) == target
    assert again.replay("Selector", "d2", None) == [tool_call]
    assert again.replay("Selector", "changed", None) == "Final Answer: done"
    assert again.drift == ["Selector"]
    with pytest.raises(cassettes.CassetteError):
        again.replay("Selector", "d4", None)


def test_missing_cassette_lists_recorded_days(tmp_path, monkeypatch):
    monkeypatch.setenv("TRAIL_SCOUT_CASSETTES", str(tmp_path))
    with pytest.raises(cassettes.CassetteError, match="no cassette for 2030-01-02"):
        cassettes.Cassette.load("2030-01-02")


def test_check_backend_replay_rules(tmp_path, monkeypatch):
    if not RECORDED:
        pytest.skip("no cassettes recorded")
    day, err = flow_mod.check_backend("replay", None, None)
    assert err is None and day.isoformat() == RECORDED[0]
    assert flow_mod.check_backend("replay", date(2030, 1, 1), None)[1].startswith("No replay cassette")
    assert "demo data only" in flow_mod.check_backend("replay", None, "Boulder, CO")[1]
    assert flow_mod.check_backend("hosted", None, None)[1].startswith("The hosted models need")


# --- The committed cassettes replay end to end ---------------------------------

@pytest.mark.parametrize("day", RECORDED)
def test_recorded_cassette_replays_the_crew(day):
    s = flow_mod.run_plan(day=date.fromisoformat(day), backend="replay", verbose=False)
    assert s.path == "crew", s.notes
    assert s.pick.trail_id in {t.trail_id for t in s.trails}
    assert s.pick.est_minutes <= s.window.minutes
    assert s.brief
    assert not any("inputs differ" in n for n in s.notes), s.notes
    recorded = json.loads(cassettes.Cassette.path_for(day).read_text())
    assert s.pick.trail_name == recorded["pick"]


def test_replay_ignores_the_real_run_log_and_location(monkeypatch):
    if not RECORDED:
        pytest.skip("no cassettes recorded")
    monkeypatch.setenv("TRAIL_SCOUT_LOCATION", "Boulder, CO")
    s = flow_mod.run_plan(day=date.fromisoformat(RECORDED[0]), backend="replay", verbose=False)
    assert s.offline and s.trails_source.startswith("demo") and s.load.source.startswith("synthetic")


# --- Decision tree ------------------------------------------------------------

def test_tree_marks_the_pick_and_alternatives():
    s = flow_mod.run_plan(day=date(2026, 12, 13), offline=True, backend="rules", verbose=False)
    tree = build_tree(s)
    nodes = list(_walk(tree))
    picks = [n for n in nodes if n["status"] == "pick"]
    assert len(picks) == 1 and picks[0]["question"] == s.pick.trail_name
    assert {n["question"] for n in nodes if n["status"] == "alternative"} == {
        t.name for t in s.trails if t.trail_id in s.pick.alternatives}
    text = render_text(tree)
    assert f"✔ {s.pick.trail_name}" in text and text.startswith("Free time this morning?")


def test_tree_dead_end_when_nothing_fits(monkeypatch, tmp_path):
    sched = tmp_path / "schedule.json"
    sched.write_text('{"weekly": {"Mon": [{"start": "07:00", "end": "08:00", "title": "Early call"}]}}')
    monkeypatch.setenv("TRAIL_SCOUT_SCHEDULE", str(sched))
    s = flow_mod.run_plan(day=date(2026, 12, 7), offline=True, backend="rules", verbose=False)
    statuses = [n["status"] for n in _walk(build_tree(s))]
    assert statuses[-1] == "dead_end" and "pick" not in statuses


# --- Web API ------------------------------------------------------------------

@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from trailscout.web.app import app
    return TestClient(app)


def test_api_options(client, monkeypatch):
    from trailscout.crew import llms
    monkeypatch.setattr(llms, "qwen_status", lambda: (False, "not running"))
    body = client.get("/api/options").json()
    assert body["default"] == "rules"                      # Qwen is the default, but it can't run here
    assert [b["id"] for b in body["backends"]] == ["replay", "qwen", "hosted", "rules"]
    assert [s["day"] for s in body["scenarios"]] == RECORDED
    assert body["sample_calendar"] is True
    monkeypatch.setattr(llms, "qwen_status", lambda: (True, "qwen3.8:27b; Ollama starts when needed"))
    assert client.get("/api/options").json()["default"] == "qwen"


def test_the_sample_calendar_imports_locally(client):
    r = client.get("/api/sample-calendar")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
    r = client.post("/api/calendar", json={"ics": r.text, "tz": "America/Denver", "first": str(date.today())})
    assert r.status_code == 200 and "busy" in r.json()        # dated checks: test_public_site.py


def test_a_plan_without_a_planner_uses_the_local_default(client, monkeypatch):
    body = finish_plan(client, {"day": "2026-12-13", "offline": True})
    assert body["pick"] and body["backend"] == "rules"


def test_api_plan_rules_returns_tree(client):
    body = finish_plan(client, {"backend": "rules", "day": "2026-12-13", "offline": True})
    assert body["pick"]["name"] and body["tree"]["children"]
    names = [t["name"] for t in [body["pick"], *body["alternatives"], *body["more"]]]
    assert len(names) == 5 == len(set(names))      # the pick and four more, all different
    assert "Decision" not in body["report"]  # the tree is separate from the text report


def test_api_plan_rejects_unrecorded_replay_day(client):
    r = client.post("/api/plan", json={"backend": "replay", "day": "2030-01-01"})
    assert r.status_code == 400


FAKE_GEOCODE = [
    {"name": "Boulder", "admin1": "Colorado", "country": "United States", "country_code": "US",
     "latitude": 40.01499, "longitude": -105.27055, "timezone": "America/Denver"},
    {"name": "Boulder", "admin1": "Colorado", "country": "United States", "country_code": "US",
     "latitude": 40.0, "longitude": -105.3},
    {"name": "Boulder City", "admin1": "Nevada", "country": "United States", "country_code": "US",
     "latitude": 35.98, "longitude": -114.83},
]


def test_api_places_suggests_places(client, monkeypatch):
    from trailscout.providers import location
    from trailscout.web import app as web

    web._places.cache_clear()
    monkeypatch.setattr(location, "_lookup", lambda name, count=10: FAKE_GEOCODE if name == "boul" else [])
    places = client.get("/api/places", params={"q": "Boul"}).json()["places"]
    assert [p["value"] for p in places] == ["Boulder, Colorado", "Boulder City, Nevada"]   # duplicates merged
    assert places[0]["label"] == "Boulder, Colorado, United States"
    assert "latitude" not in places[0]
    nevada_first = client.get("/api/places", params={"q": "Boul, NV"}).json()["places"]
    assert nevada_first[0]["value"] == "Boulder City, Nevada"                            # the typed state ranks first
    assert client.get("/api/places", params={"q": "b"}).json()["places"] == []
    assert client.get("/api/places", params={"q": "40.01,-105.27"}).json()["places"] == []


def test_api_places_survives_a_network_error(client, monkeypatch):
    from trailscout.providers import location
    from trailscout.web import app as web

    web._places.cache_clear()

    def down(name, count=10):
        raise OSError("offline")
    monkeypatch.setattr(location, "_lookup", down)
    body = client.get("/api/places", params={"q": "zzplace"}).json()
    assert body["places"] == [] and "unavailable" in body["error"]


def test_api_plan_rejects_an_unknown_place(client, monkeypatch):
    from trailscout.providers import location

    monkeypatch.setattr(location, "_lookup", lambda name, count=10: [])
    r = client.post("/api/plan", json={"backend": "rules", "day": "2026-12-13", "near": "anything"})
    assert r.status_code == 400 and "No place called" in r.json()["detail"]


def test_api_log_writes_the_run_log(client, tmp_path):
    r = client.post("/api/log", json={"trail": "Old Mill Path", "minutes": 33, "effort": "easy", "day": "2026-12-05"})
    assert r.status_code == 200 and r.json()["known_trail"]
    assert "demo:old-mill-path" in (tmp_path / "run_log.csv").read_text()


# --- CLI: listing and picking recorded days ------------------------------------

def test_cli_picks_a_recorded_day():
    import io

    import main

    scenarios = cassettes.list_scenarios()
    answers = iter(["9", "nope", "2"])
    out = io.StringIO()
    assert main.choose_replay_day(scenarios, ask=lambda _: next(answers), out=out) == date.fromisoformat(scenarios[1].day)
    assert out.getvalue().count("Enter a number") == 2 and scenarios[0].title in out.getvalue()
    assert main.choose_replay_day(scenarios, ask=lambda _: "", out=out) == date.fromisoformat(scenarios[0].day)
    assert main.choose_replay_day(scenarios, ask=lambda _: scenarios[-1].day, out=out) == date.fromisoformat(scenarios[-1].day)

    def quit_(_):
        raise EOFError
    assert main.choose_replay_day(scenarios, ask=quit_, out=out) is None


def test_cli_lists_recorded_days(capsys):
    import main

    assert main.main(["--list-replays"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert [line.split()[0] for line in lines] == RECORDED


def test_api_plan_with_own_choices(client):
    body = finish_plan(client, {"backend": "rules", "day": "2026-12-09", "offline": True,
                                "effort": "long", "minutes": 75, "km": 9})
    assert body["target"]["target_minutes"] == 75
    assert body["asked"] == {"effort": "long", "minutes": 75, "km": 9.0}
    assert client.post("/api/plan", json={"backend": "replay", "minutes": 40}).status_code == 400
    assert client.post("/api/plan", json={"backend": "rules", "start": "6am"}).status_code == 422
