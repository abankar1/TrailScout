"""Live providers against recorded fixtures, the guardrail, and Flow routing.

Usage:
    .venv/bin/python -m pytest -q tests/test_providers_and_flow.py
"""

from datetime import date

import pytest

from trailscout import flow as flow_mod
from trailscout import tools
from trailscout.crew.guardrails import make_pick_guardrail
from trailscout.models import TrailPick
from trailscout.providers import location, trails, weather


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


def test_a_busy_overpass_server_is_not_asked_again_and_the_next_one_is(monkeypatch):
    import httpx
    from trailscout.providers import http as http_mod

    monkeypatch.setattr(trails, "OVERPASS_URLS", ["https://a.example/api", "https://b.example/api"])
    asked = []

    def handle(request):
        asked.append(request.url.host)
        if request.url.host == "a.example":
            return httpx.Response(429, text="slow down")
        return httpx.Response(200, json={"elements": []})
    http_mod.set_transport(httpx.MockTransport(handle))
    assert trails.fetch_overpass((0, 0, 1, 1)) == {"elements": []}
    assert asked == ["a.example", "b.example"]          # a.example once, no retry
    assert trails.resting("https://a.example/api") > 25
    assert trails.fetch_overpass((0, 0, 2, 2)) == {"elements": []}
    assert asked == ["a.example", "b.example", "b.example"]   # still resting: skipped


def test_a_server_at_capacity_is_asked_again_with_growing_waits(monkeypatch):
    """overpass-api.de's 502 page: "wait a short interval, then retry ... double the wait"."""
    import httpx
    from trailscout.providers import http as http_mod

    monkeypatch.setattr(trails, "OVERPASS_URLS", ["https://a.example/api"])
    answers = iter([httpx.Response(502, text="at capacity")] * 2 + [httpx.Response(200, json={"elements": []})])
    http_mod.set_transport(httpx.MockTransport(lambda request: next(answers)))
    waits = []
    monkeypatch.setattr(trails, "_sleep", waits.append)
    assert trails.fetch_overpass((0, 0, 1, 1)) == {"elements": []}
    assert waits == [5.0, 10.0] and trails.resting("https://a.example/api") == 0


def test_a_server_still_at_capacity_is_given_up_and_rested(monkeypatch):
    import httpx
    from trailscout.providers import http as http_mod

    monkeypatch.setattr(trails, "OVERPASS_URLS", ["https://a.example/api"])
    asked = []
    http_mod.set_transport(httpx.MockTransport(lambda request: asked.append(1) or httpx.Response(503)))
    waits = []
    monkeypatch.setattr(trails, "_sleep", waits.append)
    with pytest.raises(httpx.HTTPStatusError, match="503 busy"):
        trails.fetch_overpass((0, 0, 1, 1))
    assert waits == [5.0, 10.0, 20.0] and len(asked) == 4
    assert trails.resting("https://a.example/api") > 25


def test_stale_cache_used_when_overpass_is_down(isolated, meta, monkeypatch):
    import os, time
    loc = location.Location(**meta["location"])
    trails.nearby_trails(loc, meta["radius_km"])           # writes the cache
    path = trails._cache_file(loc, meta["radius_km"])
    old = time.time() - 200 * 24 * 3600
    os.utime(path, (old, old))                             # older than 6 months: stale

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
    from trailscout.crew.crew import TrailScoutCrew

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

    def fake(loc, radius_km, prefs=True):
        asked.append(radius_km)
        return (_some_trails(), "OpenStreetMap (fresh)") if radius_km >= 15 else ([], "OpenStreetMap (fresh)")
    monkeypatch.setattr(trails, "nearby_trails", fake)
    loc = location.Location(lat=24.56, lon=-81.78, label="Key West, Florida")
    found, _, used = trails.trails_near(loc, 6)
    assert found and used == 15 and asked == [6, 15]
    monkeypatch.setattr(trails, "nearby_trails", lambda loc, r, prefs=True: ([], "OpenStreetMap (fresh)"))
    assert trails.trails_near(loc, 6)[0] == [] and trails.trails_near(loc, 6)[2] == 15   # widens once
    assert trails.trails_near(loc, 40)[2] == 40              # never narrower than asked


def test_empty_result_is_rechecked_after_30_days(isolated, monkeypatch):
    import json, os, time
    loc = location.Location(lat=42.76, lon=-104.45, label="Lusk, Wyoming")
    path = trails._cache_file(loc, 6)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"radius_km": 6, "trails": []}))
    calls = []
    monkeypatch.setattr(trails, "fetch_overpass", lambda box: calls.append(box) or {"elements": []})
    for days in (0, 29):
        old = time.time() - days * 24 * 3600
        os.utime(path, (old, old))
        trails.nearby_trails(loc, 6)
    assert calls == []                                       # "none here" is trusted for 30 days
    old = time.time() - 31 * 24 * 3600
    os.utime(path, (old, old))
    trails.nearby_trails(loc, 6)
    assert len(calls) == 1                                   # then re-checked


def test_trails_are_kept_six_months(isolated, meta):
    import os, time
    loc = location.Location(**meta["location"])
    trails.nearby_trails(loc, meta["radius_km"])
    path = trails._cache_file(loc, meta["radius_km"])
    calls = len(isolated.calls)
    old = time.time() - 180 * 24 * 3600
    os.utime(path, (old, old))
    assert trails.nearby_trails(loc, meta["radius_km"])[1].startswith("OpenStreetMap (cached")
    assert len(isolated.calls) == calls                      # nearly 6 months old: still used
    assert os.stat(path).st_mtime == old                     # a hit doesn't make it look newer
    old = time.time() - 183 * 24 * 3600
    os.utime(path, (old, old))
    assert trails.nearby_trails(loc, meta["radius_km"])[1] == "OpenStreetMap (fresh)"


def test_the_cache_drops_the_least_recently_used_places(isolated, monkeypatch):
    import os, time
    cache = trails.cache_dir()
    cache.mkdir(parents=True)
    now = time.time()
    for i in range(5):                                        # 5 places of 300 KB, place-0 used longest ago
        f = cache / f"trails-{i}.00_0.00-r6.json"
        f.write_text("x" * 300_000)
        os.utime(f, (now - (10 - i) * 3600, now - 100 * 24 * 3600))
    (cache / "ollama.log").write_text("y" * 900_000)          # not a trail file: never counted or dropped
    monkeypatch.setenv("TRAIL_SCOUT_CACHE_MAX_MB", "1")       # 1 MB holds 3 of them
    newest = cache / "trails-0.00_0.00-r6.json"               # just written, so it stays even though oldest
    removed = trails.trim_cache(keep=newest)
    assert [f.name for f in removed] == ["trails-1.00_0.00-r6.json", "trails-2.00_0.00-r6.json"]
    assert sorted(f.name for f in cache.glob("trails-*.json")) == [
        "trails-0.00_0.00-r6.json", "trails-3.00_0.00-r6.json", "trails-4.00_0.00-r6.json"]
    assert (cache / "ollama.log").exists()
    monkeypatch.delenv("TRAIL_SCOUT_CACHE_MAX_MB")
    assert trails.cache_max_bytes() == 100 * 1024 * 1024 and trails.trim_cache() == []


def _real_place(monkeypatch, trails_near):
    loc = location.Location(lat=30.31, lon=-104.02, label="Marfa, Texas")
    monkeypatch.setattr(location, "resolve", lambda text: loc)
    monkeypatch.setattr(weather, "open_meteo_summary", lambda *a: (_ for _ in ()).throw(RuntimeError("off")))
    monkeypatch.setattr(trails, "trails_near", trails_near)


def test_no_mapped_trails_means_no_pick_not_demo_trails(isolated, monkeypatch):
    from trailscout.decision_tree import build_tree
    from trailscout.recommend import format_report, planner_label

    _real_place(monkeypatch, lambda loc, r, prefs=True: ([], "OpenStreetMap (fresh)", 30.0))
    s = flow_mod.run_plan(day=date(2026, 12, 7), near="Marfa, TX", verbose=False)
    assert s.path == "no_fit" and s.pick is None and not s.trails
    assert s.no_trails == "OpenStreetMap has no mapped trails within 30 km of Marfa, Texas"
    assert "demo" not in s.trails_source
    assert planner_label(s) == "nobody: no suitable trail"
    assert "No trail to suggest" in format_report(s) and "Whispering Pines" not in format_report(s)
    node = build_tree(s)["children"][0]
    assert node["question"] == "Which trails are nearby?" and node["status"] == "dead_end"


def test_trail_service_down_means_no_pick(isolated, monkeypatch):
    def down(loc, r, prefs=True):
        raise RuntimeError("Overpass down")
    _real_place(monkeypatch, down)
    s = flow_mod.run_plan(day=date(2026, 12, 7), near="Marfa, TX", verbose=False)
    assert s.path == "no_fit" and "could not be reached" in s.no_trails


def test_widened_search_is_noted(isolated, monkeypatch):
    _real_place(monkeypatch, lambda loc, r, prefs=True: (_some_trails(), "OpenStreetMap (fresh)", 15.0))
    s = flow_mod.run_plan(day=date(2026, 12, 7), near="Marfa, TX", verbose=False)
    assert s.pick and s.no_trails is None
    assert any("widened to 15 km" in n for n in s.notes)


# --- Checks on the coach's target and the brief's numbers ---------------------

def test_coach_target_must_fit_the_window_and_the_effort():
    from trailscout.crew.guardrails import make_target_guardrail
    from trailscout.models import SessionTarget

    guard = make_target_guardrail(window_minutes=90)
    out = lambda **k: type("O", (), {"pydantic": SessionTarget(rationale="r", **k)})()  # noqa: E731
    assert guard(out(effort="easy", target_minutes=45))[0]
    ok, msg = guard(out(effort="long", target_minutes=120))
    assert not ok and "more than the 90-minute" in msg
    assert not guard(out(effort="rest", target_minutes=30))[0]
    assert not guard(out(effort="easy", target_minutes=0))[0]
    assert guard(out(effort="rest", target_minutes=0))[0]


def test_brief_numbers_must_come_from_the_plan():
    from trailscout.crew.guardrails import make_brief_guardrail, numbers_in, times_in

    assert numbers_in("1. Feels −15 to -13 °C, AQI 29, 7.0 km") == {15, 13, 29, 7}     # list marker skipped
    assert times_in("start 06:30, back by 7:24") == {390, 444}
    allowed = lambda: ({54.0, 15.0, 2026.0, 12.0, 8.0}, {390, 444})                   # noqa: E731
    guard, check = make_brief_guardrail(allowed, max_retries=2)
    brief = lambda text: type("O", (), {"raw": text})()                                  # noqa: E731
    assert guard(brief("2026-12-08: 54 min, 06:30 to 07:24, feels −15"))[0] and not check.unknown
    ok, msg = guard(brief("54 min, back by 07:30, 6.1 km"))
    assert not ok and "6.1" in msg and "07:30" in msg and not check.gave_up
    assert not guard(brief("6.1 km"))[0]
    assert guard(brief("6.1 km"))[0] and check.gave_up and check.unknown == ["6.1"]     # third miss: accepted, marked


def test_every_cassette_passes_the_checks_first_time(isolated):
    from trailscout import cassettes
    from trailscout.crew import crew as crew_mod

    made = []
    original = crew_mod.TrailScoutCrew.__init__

    def spy(self, *a, **k):
        original(self, *a, **k)
        made.append(self)
    crew_mod.TrailScoutCrew.__init__ = spy
    try:
        for sc in cassettes.list_scenarios():
            s = flow_mod.run_plan(day=date.fromisoformat(sc.day), backend="replay", verbose=False)
            check = made[-1].brief_check
            assert s.path == "crew" and s.brief and check.calls == 1 and check.failures == 0, sc.day
    finally:
        crew_mod.TrailScoutCrew.__init__ = original


def test_a_brief_that_keeps_inventing_numbers_is_left_out(isolated, monkeypatch):
    from trailscout.crew import crew as crew_mod
    from trailscout.recommend import format_report

    real = crew_mod.make_brief_guardrail
    monkeypatch.setattr(crew_mod, "make_brief_guardrail",
                        lambda allowed, max_retries=2: real(lambda: (set(), set()), max_retries=0))
    s = flow_mod.run_plan(day=date(2026, 12, 13), backend="replay", verbose=False)
    assert s.path == "crew" and s.pick and s.brief == ""
    assert any("left out" in n for n in s.notes)
    assert "Fits your" in format_report(s)          # the code-written summary stands in for the brief


# --- The runner's own effort, minutes, trail length and window -----------------

def test_own_choices_override_only_what_was_set():
    from trailscout import scoring
    from trailscout.models import SessionTarget

    coach = SessionTarget(effort="moderate", target_minutes=60, rationale="load")
    assert scoring.with_request(coach, None, None, 105) is coach
    assert scoring.with_request(coach, "long", None, 105).target_minutes == 100        # usual length of a long run
    assert scoring.with_request(coach, "long", None, 80).target_minutes == 80           # but never past the window
    t = scoring.with_request(coach, None, 40, 105)
    assert (t.effort, t.target_minutes, t.rationale) == ("moderate", 40, "you asked for 40 min")
    assert scoring.km_range(8) == (6.4, 9.6)


def test_own_window_and_checks():
    from trailscout.models import RunRequest

    w = tools.get_available_time(date(2026, 12, 9))
    own = flow_mod.custom_window(w, RunRequest(start="06:00", end="07:15"))
    assert (own.start, own.end, own.minutes) == ("06:00", "07:15", 75) and "set by you" in own.constraint
    assert flow_mod.custom_window(w, RunRequest()) is w
    check = lambda backend, **k: flow_mod.check_backend(backend, date(2026, 12, 9), None, RunRequest(**k))[1]  # noqa: E731
    assert "can't take" in check("replay", effort="long")
    assert "doesn't fit" in check("rules", start="06:00", end="07:00", minutes=90)
    assert "too short" in check("rules", start="07:00", end="07:05")
    assert check("rules", effort="long", minutes=75, km=9) is None
    assert flow_mod.requests_text(RunRequest()) == ""           # no choices: the coach's prompt is unchanged


def test_rules_plan_follows_own_choices(isolated):
    from trailscout.decision_tree import build_tree
    from trailscout.models import RunRequest

    s = flow_mod.run_plan(day=date(2026, 12, 9), offline=True, verbose=False,
                          asked=RunRequest(effort="long", minutes=75, km=9, start="06:00", end="08:00"))
    assert (s.target.effort, s.target.target_minutes) == ("long", 75)
    assert s.window.minutes == 120 and all(7.2 <= t.length_km <= 10.8 for t in s.trails)
    assert any(n.startswith("you asked for") for n in s.notes)
    root = build_tree(s)
    effort = root["children"][0]["children"][0]
    assert root["by"] == "you" and effort["by"] == "you" and "about 9 km" in root["children"][0]["detail"]

    none = flow_mod.run_plan(day=date(2026, 12, 9), offline=True, verbose=False, asked=RunRequest(km=40))
    assert none.path == "no_fit" and "about 40 km" in none.no_trails


def test_coach_must_keep_the_runners_choices():
    from trailscout.crew.guardrails import make_target_guardrail
    from trailscout.models import SessionTarget

    guard = make_target_guardrail(window_minutes=105, effort="long", minutes=75)
    out = lambda **k: type("O", (), {"pydantic": SessionTarget(rationale="r", **k)})()  # noqa: E731
    assert guard(out(effort="long", target_minutes=75))[0]
    assert "asked for a long run" in guard(out(effort="moderate", target_minutes=75))[1]
    assert "asked for 75 minutes" in guard(out(effort="long", target_minutes=90))[1]


def test_cli_rejects_a_bad_time():
    import main

    with pytest.raises(SystemExit):
        main.main(["--llm", "rules", "--start", "25:00"])
