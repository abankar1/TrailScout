"""Scoring, the free-window rule, the calendar template and the run log.

Usage:
    .venv/bin/python -m pytest -q tests/test_scoring_and_data.py
"""

from datetime import date, timedelta

from trail_scout import runlog, scoring, tools
from trail_scout.flow import run_plan
from trail_scout.models import RunRecord, Trail


def test_mixed_trail_weather_fit_is_half():
    assert scoring.weather_fit("mixed", "shaded") == 0.5
    assert scoring.weather_fit("mixed", "exposed") == 0.5
    assert scoring.weather_fit("shaded", "exposed") == 0.0
    assert scoring.weather_fit("exposed", "any") == 1.0


def test_duration_fit_peaks_at_target_not_window():
    short = Trail(trail_id="a", name="A", length_km=6.0, difficulty="Moderate", surroundings="shaded")   # 48 min
    long_ = Trail(trail_id="b", name="B", length_km=11.0, difficulty="Moderate", surroundings="shaded")  # 88 min
    rows = scoring.score_trails([short, long_], target_minutes=45, max_minutes=200, preference="shaded", effort="moderate")
    assert rows[0]["trail_id"] == "a"


def test_window_with_event_never_longer_than_free_morning(tmp_path, monkeypatch):
    sched = tmp_path / "schedule.json"
    sched.write_text('{"weekly": {}, "dated": {"2026-12-05": [{"start": "11:30", "end": "12:30", "title": "Brunch"}]}}')
    monkeypatch.setenv("TRAIL_SCOUT_SCHEDULE", str(sched))
    free = tools.get_available_time(date(2026, 12, 6))
    late_event = tools.get_available_time(date(2026, 12, 5))
    assert free.minutes == 210
    assert late_event.minutes <= free.minutes


def test_calendar_template_covers_any_date():
    for d in (date(2026, 7, 28), date(2030, 2, 14), date(2041, 1, 7)):
        if d.weekday() < 5:
            assert tools.get_morning_schedule(d), d
        assert tools.get_available_time(d).minutes > 0


def test_training_load_summary():
    day = date(2026, 12, 10)
    runs = [
        RunRecord(date="2026-12-09", trail_id="t1", trail_name="T1", km=6, minutes=45, effort="easy"),
        RunRecord(date="2026-12-07", trail_id="t2", trail_name="T2", km=14, minutes=100, effort="long"),
        RunRecord(date="2026-12-01", trail_id="t1", trail_name="T1", km=8, minutes=60, effort="hard"),
        RunRecord(date="2026-12-10", trail_id="t3", trail_name="T3", km=5, minutes=40, effort="easy"),  # same day: ignored
    ]
    load = runlog.training_load(day, runs)
    assert (load.runs_7d, load.km_7d, load.minutes_7d) == (2, 20.0, 145)
    assert load.km_14d == 28.0
    assert (load.days_since_last_run, load.days_since_long, load.days_since_hard) == (1, 3, 3)
    assert load.trail_days_ago == {"t1": 1, "t2": 3}


def test_run_log_round_trip(tmp_path):
    path = tmp_path / "log.csv"
    runlog.append_run(RunRecord(date="2026-12-01", trail_id="x", trail_name="X", km=5, minutes=40, effort="easy"), path)
    runlog.append_run(RunRecord(date="2026-12-02", trail_id="y", trail_name="Y", km=6, minutes=45, effort="hard"), path)
    assert [r.trail_id for r in runlog.read_runs(path)] == ["x", "y"]


def test_longest_trail_bias_is_gone():
    """30 offline days on the rules path, logging each pick like a real runner would."""
    start = date(2026, 12, 1)
    picks = []
    for i in range(30):
        day = start + timedelta(days=i)
        s = run_plan(day=day, offline=True, use_llm=False, verbose=False)
        assert s.pick is not None
        picks.append(s.pick.trail_name)
        trail = next(t for t in s.trails if t.trail_id == s.pick.trail_id)
        runlog.append_run(RunRecord(date=day.isoformat(), trail_id=trail.trail_id, trail_name=trail.name,
                                    km=trail.length_km, minutes=s.pick.est_minutes, effort=s.target.effort))
    assert len(set(picks)) >= 10, picks
