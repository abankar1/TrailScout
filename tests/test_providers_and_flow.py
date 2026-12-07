"""Live providers against recorded fixtures, the guardrail, and Flow routing.

Usage:
    .venv/bin/python -m pytest -q tests/test_providers_and_flow.py
"""

from datetime import date

import pytest

from trail_scout import flow as flow_mod
from trail_scout import tools
from trail_scout.crew.guardrails import make_pick_guardrail
from trail_scout.models import TrailPick
from trail_scout.providers import location, trails, weather


def test_geocode_place_with_state(meta):
    loc = location.resolve("Boulder, CO")
    assert loc.label == "Boulder, Colorado"
    assert (loc.lat, loc.lon) == (round(loc.lat, 2), round(loc.lon, 2))


def test_coordinates_are_rounded_and_label_hides_them():
    loc = location.resolve("40.01499, -105.27055")
    assert (loc.lat, loc.lon) == (40.01, -105.27)
    assert "40" not in loc.label


def test_weather_summary_parses_fixture(meta):
    loc = location.Location(**meta["location"])
    day = date.fromisoformat(meta["date"])
    w = weather.open_meteo_summary(loc, day, tools.get_available_time(day))
    assert w.condition in {"Sunny", "Shaded", "Cloudy"}
    assert w.sunrise and len(w.sunrise) == 5
    assert w.temp_c_min is not None and w.rain_last_48h_mm is not None


def test_overpass_trails_and_cache(isolated, meta):
    loc = location.Location(**meta["location"])
    found, source = trails.nearby_trails(loc, meta["radius_km"])
    assert len(found) >= 10 and source == "OpenStreetMap (fresh)"
    assert all(t.trail_id.startswith("osm:") and t.length_km > 0 for t in found)
    assert {t.surroundings for t in found} <= {"shaded", "exposed", "mixed"}
    calls = len(isolated.calls)
    again, source2 = trails.nearby_trails(loc, meta["radius_km"])
    assert source2.startswith("OpenStreetMap (cached")
    assert len(isolated.calls) == calls  # no request on the second lookup
    assert [t.trail_id for t in again] == [t.trail_id for t in found]


def test_overpass_busy_server_is_retried(monkeypatch):
    import httpx
    from trail_scout.providers import http as http_mod

    answers = iter([httpx.Response(502, text="at capacity"), httpx.Response(429, text="slow down"),
                    httpx.Response(200, json={"elements": []})])
    http_mod.set_transport(httpx.MockTransport(lambda request: next(answers)))
    waits = []
    assert trails.fetch_overpass((0, 0, 1, 1), sleep=waits.append) == {"elements": []}
    assert waits == [5, 15]


def test_stale_cache_used_when_overpass_is_down(isolated, meta, monkeypatch):
    import os, time
    loc = location.Location(**meta["location"])
    trails.nearby_trails(loc, meta["radius_km"])           # writes the cache
    path = trails._cache_file(loc, meta["radius_km"])
    old = time.time() - 30 * 24 * 3600
    os.utime(path, (old, old))                             # make it stale

    def down(box, sleep=None):
        raise RuntimeError("Overpass down")
    monkeypatch.setattr(trails, "fetch_overpass", down)
    found, source = trails.nearby_trails(loc, meta["radius_km"])
    assert found and "stale cache" in source


def test_prefs_block_and_favorite(tmp_path, monkeypatch):
    prefs = tmp_path / "prefs.csv"
    prefs.write_text("trail,status,note\nOld Mill Path,block,\ndemo:riverside-loop,favorite,\n")
    monkeypatch.setenv("TRAIL_SCOUT_PREFS", str(prefs))
    kept = trails.apply_prefs(tools.get_demo_trails())
    assert "Old Mill Path" not in {t.name for t in kept}
    assert next(t for t in kept if t.name == "Riverside Loop").favorite


class _Out:
    def __init__(self, raw):
        self.raw, self.pydantic = raw, None


def test_guardrail_rejects_unknown_and_overlong_picks():
    demo = tools.get_demo_trails()
    guard = make_pick_guardrail(demo, window_minutes=60)
    ok, msg = guard(_Out('{"trail_id": "osm:way:1", "trail_name": "Made Up", "est_minutes": 30}'))
    assert not ok and "not a candidate" in msg
    ok, msg = guard(_Out('{"trail_id": "demo:summit-scramble", "trail_name": "Summit Scramble", "est_minutes": 50}'))
    assert not ok and "more than the 60-min window" in msg
    ok, pick = guard(_Out('Here you go: {"trail_id": "demo:old-mill-path", "trail_name": "x", "est_minutes": 1, '
                          '"alternatives": ["demo:riverside-loop", "nope"]}'))
    assert ok and isinstance(pick, TrailPick)
    assert (pick.trail_name, pick.est_minutes, pick.alternatives) == ("Old Mill Path", 32, ["demo:riverside-loop"])


def test_crew_builds_with_todays_candidates(monkeypatch):
    import json
    from trail_scout.crew.crew import TrailScoutCrew

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-used")
    demo = tools.get_demo_trails()
    c = TrailScoutCrew(trails=demo, load=None, window_minutes=60, verbose=False).crew()
    assert [t.name for t in c.tasks] == ["coach_task", "conditions_task", "selection_task", "brief_task"]
    assert all(getattr(a.llm, "temperature", None) is None for a in c.agents)
    rows = json.loads(c.agents[2].tools[0].run(target_minutes=40, preference="any", effort="easy"))
    assert rows and all(r["est_minutes"] <= 60 for r in rows)
    assert c.tasks[2].guardrail is not None


def test_flow_rules_without_key():
    s = flow_mod.run_plan(day=date(2026, 12, 7), offline=True, use_llm=False, verbose=False)
    assert s.path == "rules" and s.pick is not None


def test_flow_no_fit(monkeypatch, tmp_path):
    sched = tmp_path / "schedule.json"
    sched.write_text('{"weekly": {"Mon": [{"start": "07:00", "end": "08:00", "title": "Early call"}]}}')
    monkeypatch.setenv("TRAIL_SCOUT_SCHEDULE", str(sched))
    s = flow_mod.run_plan(day=date(2026, 12, 7), offline=True, use_llm=False, verbose=False)
    assert s.path == "no_fit" and s.pick is None


def test_flow_crew_error_falls_back_to_rules(monkeypatch):
    def boom(self):
        raise RuntimeError("simulated API failure")
    monkeypatch.setattr(flow_mod.TrailScoutFlow, "_run_crew", boom)
    s = flow_mod.run_plan(day=date(2026, 12, 7), offline=True, use_llm=True, verbose=False)
    assert s.path == "rules" and s.pick is not None
    assert any("crew failed" in n for n in s.notes)


def test_flow_uses_crew_when_key_set(monkeypatch):
    def fake(self):
        st = self.state
        t = st.trails[0]
        st.pick = TrailPick(trail_id=t.trail_id, trail_name=t.name, est_minutes=30)
        st.path = "crew"
    monkeypatch.setattr(flow_mod.TrailScoutFlow, "_run_crew", fake)
    s = flow_mod.run_plan(day=date(2026, 12, 7), offline=True, use_llm=True, verbose=False)
    assert s.path == "crew"


@pytest.mark.parametrize("bad", ["Nowhere-ville-xyz"])
def test_unresolvable_location_falls_back_to_demo(bad, monkeypatch):
    def fail(text):
        raise LookupError("no place")
    monkeypatch.setattr(location, "resolve", fail)
    s = flow_mod.run_plan(day=date(2026, 12, 7), near=bad, use_llm=False, verbose=False)
    assert s.trails_source.startswith("demo") and any("could not resolve" in n for n in s.notes)


# --- Real places get real trails or none -------------------------------------

def _some_trails():
    return tools.get_demo_trails()[:3]


def test_search_widens_when_nothing_is_mapped(monkeypatch):
    asked = []

    def fake(loc, radius_km):
        asked.append(radius_km)
        return (_some_trails(), "OpenStreetMap (fresh)") if radius_km >= 15 else ([], "OpenStreetMap (fresh)")
    monkeypatch.setattr(trails, "nearby_trails", fake)
    loc = location.Location(lat=24.56, lon=-81.78, label="Key West, Florida")
    found, _, used = trails.trails_near(loc, 6)
    assert found and used == 15 and asked == [6, 15]
    monkeypatch.setattr(trails, "nearby_trails", lambda loc, r: ([], "OpenStreetMap (fresh)"))
    assert trails.trails_near(loc, 6)[0] == [] and trails.trails_near(loc, 6)[2] == 30
    assert trails.trails_near(loc, 40)[2] == 40              # never narrower than asked


def test_empty_result_is_rechecked_after_a_day(isolated, monkeypatch):
    import json, os, time
    loc = location.Location(lat=42.76, lon=-104.45, label="Lusk, Wyoming")
    path = trails._cache_file(loc, 6)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"radius_km": 6, "trails": []}))
    calls = []
    monkeypatch.setattr(trails, "fetch_overpass", lambda box: calls.append(box) or {"elements": []})
    trails.nearby_trails(loc, 6)
    assert calls == []                                       # fresh "none here" is trusted
    old = time.time() - 2 * 24 * 3600
    os.utime(path, (old, old))
    trails.nearby_trails(loc, 6)
    assert len(calls) == 1                                   # but re-checked after a day


def _real_place(monkeypatch, trails_near):
    loc = location.Location(lat=30.31, lon=-104.02, label="Marfa, Texas")
    monkeypatch.setattr(location, "resolve", lambda text: loc)
    monkeypatch.setattr(weather, "open_meteo_summary", lambda *a: (_ for _ in ()).throw(RuntimeError("off")))
    monkeypatch.setattr(trails, "trails_near", trails_near)


def test_no_mapped_trails_means_no_pick_not_demo_trails(isolated, monkeypatch):
    from trail_scout.decision_tree import build_tree
    from trail_scout.recommend import format_report, planner_label

    _real_place(monkeypatch, lambda loc, r: ([], "OpenStreetMap (fresh)", 30.0))
    s = flow_mod.run_plan(day=date(2026, 12, 7), near="Marfa, TX", verbose=False)
    assert s.path == "no_fit" and s.pick is None and not s.trails
    assert s.no_trails == "OpenStreetMap has no mapped trails within 30 km of Marfa, Texas"
    assert "demo" not in s.trails_source
    assert planner_label(s) == "nobody: no trails nearby"
    assert "No trail to suggest" in format_report(s) and "Whispering Pines" not in format_report(s)
    node = build_tree(s)["children"][0]
    assert node["question"] == "Which trails are nearby?" and node["status"] == "dead_end"


def test_trail_service_down_means_no_pick(isolated, monkeypatch):
    def down(loc, r):
        raise RuntimeError("Overpass down")
    _real_place(monkeypatch, down)
    s = flow_mod.run_plan(day=date(2026, 12, 7), near="Marfa, TX", verbose=False)
    assert s.path == "no_fit" and "could not be reached" in s.no_trails


def test_widened_search_is_noted(isolated, monkeypatch):
    _real_place(monkeypatch, lambda loc, r: (_some_trails(), "OpenStreetMap (fresh)", 15.0))
    s = flow_mod.run_plan(day=date(2026, 12, 7), near="Marfa, TX", verbose=False)
    assert s.pick and s.no_trails is None
    assert any("widened to 15 km" in n for n in s.notes)
