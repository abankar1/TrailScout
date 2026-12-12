"""Hike plans: walking pace, hike-length targets, hikes in the log, the crew's hike
prompts, and the guarantee that run plans are exactly as before (the replay
cassettes still match their recordings byte for byte). No network, no model."""

from __future__ import annotations

import codecs
import hashlib
import json
import os
import re
import threading
from datetime import date, timedelta
from pathlib import Path

import pytest
import yaml
from pydantic import ConfigDict, PrivateAttr

from trailscout import cassettes, runlog, scoring, tools
from trailscout import flow as flow_mod
from trailscout.crew.guardrails import make_pick_guardrail, make_target_guardrail
from trailscout.decision_tree import build_tree, ranking, render_text
from trailscout.models import (HikeConditionsReport, HikeTarget, RunRecord, RunRequest, ScoutState,
                                SessionTarget, TrailPick, TrainingLoad)
from trailscout.recommend import format_report, load_text

CONFIG = Path(__file__).parent.parent / "trailscout" / "crew" / "config"
TRAILS = {t.trail_id: t for t in tools.get_demo_trails()}
SATURDAY, WEDNESDAY = date(2026, 12, 12), date(2026, 12, 9)


def record(day: str, trail_id: str, minutes: int, effort: str, activity: str = "run") -> RunRecord:
    trail = TRAILS[trail_id]
    return RunRecord(date=day, trail_id=trail_id, trail_name=trail.name, km=trail.length_km,
                     minutes=minutes, effort=effort, activity=activity)


# --- Run plans stay exactly as recorded ---------------------------------------------

def test_run_plans_still_match_the_recordings():
    """Every recorded run plan sends the models exactly the bytes it was recorded with:
    prompts, load JSON, answer schemas and tool lists (cassettes note any difference)."""
    for sc in cassettes.list_scenarios():
        s = flow_mod.run_plan(day=date.fromisoformat(sc.day), backend="replay", verbose=False)
        assert s.path == "crew" and s.activity == "run", sc.day
        assert not [n for n in s.notes if "differ from the recording" in n], (sc.day, s.notes)


def test_the_run_tool_is_exactly_as_recorded():
    """A run plan's Score trails tool, as the model gets it. The cassettes' digest hashes only
    tool names, so this pins the description and argument text too: they are what qwen and
    hosted run plans are sent."""
    from crewai.utilities.agent_utils import convert_tools_to_openai_schema
    from trailscout.crew.tools import ScoreTrailsTool

    schemas = convert_tools_to_openai_schema([ScoreTrailsTool.for_activity("run", trails=[], load=None,
                                                                           max_minutes=90)])[0]
    text = json.dumps(schemas, sort_keys=True)
    assert hashlib.sha256(text.encode()).hexdigest() == \
        "fb1b8d9e77b59815cb680257cf8cd64ff140aeeb0575e04099b144dc478f0dc1", text


def test_run_tables_are_unchanged():
    assert scoring.PACE_MIN_PER_KM == {"Easy": 6.5, "Moderate": 8.0, "Strenuous": 10.0}
    assert scoring.EFFORT_MINUTES == {"easy": 45, "moderate": 60, "long": 100}
    assert scoring.EFFORT_FIT["easy"] == {"Easy": 1.0, "Moderate": 0.6, "Strenuous": 0.1}
    assert scoring.EFFORT_FIT["long"] == {"Easy": 0.6, "Moderate": 1.0, "Strenuous": 0.8}


def test_a_log_of_runs_serializes_as_before():
    runs = runlog.demo_history(SATURDAY, list(TRAILS.values()))
    load = runlog.training_load(SATURDAY, runs, source="run log")
    text = load.model_dump_json(exclude={"source"})
    assert "activity" not in text and "hike" not in text
    assert list(json.loads(text)) == ["runs_7d", "km_7d", "minutes_7d", "km_14d", "days_since_last_run",
                                      "days_since_long", "days_since_hard", "trail_days_ago", "last_runs"]
    assert list(runs[0].model_dump()) == ["date", "trail_id", "trail_name", "km", "minutes", "effort", "notes"]


# --- Pace, targets and fit --------------------------------------------------------

def test_hikes_move_at_walking_pace():
    old_mill, cedar = TRAILS["demo:old-mill-path"], TRAILS["demo:cedar-hollow-trail"]   # 5.0 km Easy, 6.5 km Moderate
    assert scoring.estimate_minutes(old_mill) == 32 and scoring.estimate_minutes(old_mill, "hike") == 60
    assert scoring.estimate_minutes(cedar) == 52 and scoring.estimate_minutes(cedar, "hike") == 98
    assert scoring.estimate_minutes(TRAILS["demo:summit-scramble"], "hike") == 226    # 11.3 km Strenuous


def target(load: TrainingLoad | None, window: int, day: date) -> tuple[str, int, str]:
    t = scoring.default_target(load, window, day, "hike")
    return t.effort, t.target_minutes, t.rationale


def test_hike_targets():
    nothing = TrainingLoad(source="x")
    assert target(nothing, 120, WEDNESDAY) == ("moderate", 90, "nothing logged yet, so a steady moderate hike")
    busy_week = TrainingLoad(source="x", runs_7d=4, hikes_7d=2, days_since_last_run=1, days_since_last_hike=3)
    assert target(busy_week, 120, SATURDAY)[:2] == ("easy", 45)
    hard_hike = TrainingLoad(source="x", hikes_7d=1, days_since_last_hike=1, days_since_hard_hike=1)
    assert target(hard_hike, 210, SATURDAY)[:2] == ("easy", 60)
    hard_run = TrainingLoad(source="x", runs_7d=1, days_since_last_run=1, days_since_hard=1)
    assert target(hard_run, 210, SATURDAY)[:2] == ("easy", 60)        # the same legs do both
    rested = TrainingLoad(source="x", runs_7d=2, days_since_last_run=2, days_since_hard=4)
    assert target(rested, 210, SATURDAY)[:2] == ("long", 150)
    assert target(rested, 120, SATURDAY) == ("moderate", 90, "weekend, but 120 min is too short for a long hike")
    recent_long = rested.model_copy(update={"hikes_7d": 1, "days_since_last_hike": 3, "days_since_long_hike": 3})
    assert target(recent_long, 210, SATURDAY)[:2] == ("moderate", 90)
    assert target(rested, 105, WEDNESDAY)[:2] == ("moderate", 90)
    assert target(rested, 75, WEDNESDAY)[:2] == ("moderate", 75)       # never more than the window

    # A run plan counts hikes too: a long hike yesterday means an easy run today.
    long_hike = TrainingLoad(source="x", hikes_7d=1, days_since_last_hike=1, days_since_long_hike=1,
                             days_since_hard_hike=1)
    run_after = scoring.default_target(long_hike, 210, SATURDAY)
    assert (run_after.effort, run_after.target_minutes) == ("easy", 45)
    assert run_after.rationale == "a hard or long run or hike was in the last 2 days"
    assert scoring.default_target(rested, 210, SATURDAY).rationale == "weekend with no long run in the last 6 days"


def test_asked_effort_uses_hike_lengths():
    base = SessionTarget(effort="moderate", target_minutes=90, rationale="r")
    assert scoring.with_request(base, "long", None, 210, "hike").target_minutes == 150
    assert scoring.with_request(base, "long", None, 120, "hike").target_minutes == 120
    assert scoring.with_request(base, "long", None, 210).target_minutes == 100


def test_an_asked_effort_sets_a_hike_plans_length():
    """Thursday 2026-12-10's demo window is 150 min, where the rules alone would say moderate 90."""
    s = flow_mod.run_plan(day=date(2026, 12, 10), offline=True, verbose=False, backend="rules",
                          asked=RunRequest(activity="hike", effort="long"))
    assert s.window.minutes == 150
    assert (s.target.effort, s.target.target_minutes) == ("long", 150)
    # The starting shortlist was scored for 150 minutes too.
    assert all(row["parts"]["duration"] == round(1 - min(1, abs(row["est_minutes"] - 150) / 150), 3)
               for row in s.shortlist)
    assert "A hike at long effort, aiming for about 150 min at walking pace." in format_report(s)


def test_long_hikes_favor_steep_trails():
    fit = scoring.HIKE_EFFORT_FIT
    assert fit["long"]["Strenuous"] > fit["long"]["Moderate"] > fit["long"]["Easy"]
    assert fit["easy"]["Easy"] > fit["easy"]["Moderate"] > fit["easy"]["Strenuous"]
    rows = scoring.score_trails(list(TRAILS.values()), target_minutes=90, max_minutes=120, preference="any",
                                effort="moderate", activity="hike", top=None)
    assert rows and all(r["est_minutes"] == scoring.estimate_minutes(TRAILS[r["trail_id"]], "hike") <= 120
                        for r in rows)


# --- The log: hikes are counted apart from runs -----------------------------------------

def test_hikes_count_apart_from_runs():
    entries = [record("2026-12-11", "demo:old-mill-path", 33, "easy"),
               record("2026-12-10", "demo:cedar-hollow-trail", 98, "long", "hike"),
               record("2026-12-01", "demo:riverside-loop", 80, "moderate", "hike")]
    load = runlog.training_load(SATURDAY, entries)
    assert (load.runs_7d, load.km_7d, load.minutes_7d) == (1, 5.0, 33)
    assert (load.hikes_7d, load.hike_km_7d, load.hike_minutes_7d) == (1, 6.5, 98)
    assert (load.days_since_last_run, load.days_since_long, load.days_since_hard) == (1, None, None)
    assert (load.days_since_last_hike, load.days_since_long_hike, load.days_since_hard_hike) == (2, 2, 2)
    assert load.trail_days_ago == {"demo:riverside-loop": 11, "demo:cedar-hollow-trail": 2,
                                   "demo:old-mill-path": 1}
    data = json.loads(load.model_dump_json(exclude={"source"}))
    assert [e["activity"] for e in data["last_runs"]] == ["hike", "hike", "run"]
    assert data["hikes_7d"] == 1 and data["days_since_hard_hike"] == 2
    assert load.hike_summary() == ("1 hike, 6.5 km in 7 days; last hike 2 days ago, last long hike 2 days ago, "
                                   "last hard or long hike 2 days ago")
    assert not load.nothing_logged and TrainingLoad(source="x").nothing_logged
    line = load_text(ScoutState(load=load))
    assert line.startswith("1 run, 5.0 km in 7 days; ") and "; 1 hike, 6.5 km" in line
    two = runlog.training_load(SATURDAY, entries[:1] + [record("2026-12-09", "demo:old-mill-path", 30, "easy")])
    assert load_text(ScoutState(load=two)).startswith("2 runs, ")


def test_an_old_log_gains_the_activity_column(tmp_path):
    log = tmp_path / "run_log.csv"
    log.write_text("date,trail_id,trail_name,km,minutes,effort,notes\n"
                   "2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,felt good\n")
    assert [r.activity for r in runlog.read_runs(log)] == ["run"]
    runlog.append_run(record("2026-12-02", "demo:old-mill-path", 60, "easy", "hike"), log)
    runlog.append_run(record("2026-12-03", "demo:old-mill-path", 31, "easy"), log)
    assert log.read_text().splitlines() == [
        "date,trail_id,trail_name,km,minutes,effort,notes,activity",
        "2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,felt good,run",
        "2026-12-02,demo:old-mill-path,Old Mill Path,5.0,60,easy,,hike",
        "2026-12-03,demo:old-mill-path,Old Mill Path,5.0,31,easy,,run"]
    assert [r.activity for r in runlog.read_runs(log)] == ["run", "hike", "run"]
    assert not list(tmp_path.glob("*.tmp"))


def test_a_new_log_writes_every_column(tmp_path):
    log = tmp_path / "new.csv"
    runlog.append_run(record("2026-12-02", "demo:old-mill-path", 33, "easy"), log)
    assert log.read_text().splitlines() == ["date,trail_id,trail_name,km,minutes,effort,notes,activity",
                                            "2026-12-02,demo:old-mill-path,Old Mill Path,5.0,33,easy,,run"]


def test_a_log_row_with_extra_cells_still_reads(tmp_path):
    log = tmp_path / "run_log.csv"
    log.write_text("date,trail_id,trail_name,km,minutes,effort,notes,activity\n"
                   "2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,,hike,stray\n"
                   "2026-12-02,demo:old-mill-path,Old Mill Path,5.0,33,easy,,\n")
    assert [r.activity for r in runlog.read_runs(log)] == ["hike", "run"]


OLD_HEADER = "date,trail_id,trail_name,km,minutes,effort,notes"
NEW_HEADER = OLD_HEADER + ",activity"


def test_the_upgrade_keeps_every_column_and_cell(tmp_path):
    log = tmp_path / "run_log.csv"
    log.write_text(f"{OLD_HEADER},shoes\n"
                   "2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,,Pegasus 41\n"
                   "2026-12-02,demo:old-mill-path,Old Mill Path,5.0,33,easy,\"felt good, legs heavy\",Pegasus 41,stray\n")
    runlog.append_run(record("2026-12-03", "demo:old-mill-path", 60, "easy", "hike"), log)
    assert log.read_text().splitlines() == [
        f"{OLD_HEADER},shoes,activity",
        "2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,,Pegasus 41,run",
        "2026-12-02,demo:old-mill-path,Old Mill Path,5.0,33,easy,\"felt good, legs heavy\",Pegasus 41,run,stray",
        "2026-12-03,demo:old-mill-path,Old Mill Path,5.0,60,easy,,,hike"]
    assert [(r.notes, r.activity) for r in runlog.read_runs(log)] == [
        ("", "run"), ("felt good, legs heavy", "run"), ("", "hike")]


def test_an_entry_never_joins_a_last_row_without_a_newline(tmp_path):
    path = tmp_path / "log.csv"
    path.write_text(NEW_HEADER + "\r\n2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,,run")
    runlog.append_run(record("2026-12-02", "demo:old-mill-path", 60, "easy", "hike"), path)
    assert [(r.date, r.activity) for r in runlog.read_runs(path)] == [("2026-12-01", "run"), ("2026-12-02", "hike")]


def test_a_log_saved_from_excel_keeps_its_dates(tmp_path):
    """Excel's "CSV UTF-8" starts the file with a byte-order mark."""
    log = tmp_path / "run_log.csv"
    log.write_bytes(codecs.BOM_UTF8 + f"{OLD_HEADER}\n2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,\n"
                    .encode())
    assert [r.date for r in runlog.read_runs(log)] == ["2026-12-01"]
    runlog.append_run(record("2026-12-02", "demo:old-mill-path", 60, "easy", "hike"), log)
    runlog.append_run(record("2026-12-03", "demo:old-mill-path", 31, "easy"), log)
    assert log.read_bytes().startswith(codecs.BOM_UTF8 + NEW_HEADER.encode())
    assert [(r.date, r.activity) for r in runlog.read_runs(log)] == [
        ("2026-12-01", "run"), ("2026-12-02", "hike"), ("2026-12-03", "run")]


def test_a_file_that_isnt_a_log_is_left_alone(tmp_path):
    hike = record("2026-12-02", "demo:old-mill-path", 60, "easy", "hike")
    log = tmp_path / "run_log.csv"
    for text in ["\n2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,felt good\n",   # a blank first line
                 "2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,felt good\n"]:  # no header at all
        log.write_text(text)
        with pytest.raises(ValueError, match="doesn't start with the log's header"):
            runlog.append_run(hike, log)
        assert log.read_text() == text
    log.write_text("\n  \n")    # only blank lines: a new log
    runlog.append_run(hike, log)
    assert log.read_text().splitlines() == [NEW_HEADER, "2026-12-02,demo:old-mill-path,Old Mill Path,5.0,60,easy,,hike"]


def test_the_upgrade_follows_a_symlink_and_keeps_permissions(tmp_path):
    real = tmp_path / "synced" / "run_log.csv"
    real.parent.mkdir()
    real.write_text(f"{OLD_HEADER}\n2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,\n")
    real.chmod(0o600)
    link = tmp_path / "run_log.csv"
    link.symlink_to(real)
    runlog.append_run(record("2026-12-02", "demo:old-mill-path", 60, "easy", "hike"), link)
    assert link.is_symlink() and real.read_text().splitlines()[0] == NEW_HEADER
    assert len(real.read_text().splitlines()) == 3 and (real.stat().st_mode & 0o777) == 0o600
    assert not [p for p in real.parent.iterdir() if p != real]     # no temporary file left


def test_saves_at_the_same_moment_keep_every_entry(tmp_path):
    """The web UI saves from a thread pool; the first save on an old log also rewrites it."""
    log = tmp_path / "run_log.csv"
    log.write_text(f"{OLD_HEADER}\n2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,\n")
    start, errors = threading.Barrier(8), []

    def save(n: int) -> None:
        start.wait()
        try:
            runlog.append_run(record(f"2026-12-{n + 2:02d}", "demo:old-mill-path", 60, "easy", "hike"), log)
        except Exception as exc:     # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=save, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert sorted(r.date for r in runlog.read_runs(log)) == [f"2026-12-{d:02d}" for d in range(1, 10)]
    assert os.listdir(tmp_path) == ["run_log.csv"]


def test_a_partial_dump_of_the_load_keeps_true_labels():
    entries = [record("2026-12-09", "demo:old-mill-path", 33, "easy"),
               record("2026-12-10", "demo:cedar-hollow-trail", 98, "long", "hike"),
               record("2026-12-11", "demo:old-mill-path", 31, "easy")]
    load = runlog.training_load(SATURDAY, entries)
    assert [e["activity"] for e in load.model_dump()["last_runs"]] == ["run", "hike", "run"]
    unlabelled = load.model_dump(exclude={"last_runs": {"__all__": {"activity"}}})["last_runs"]
    assert len(unlabelled) == 3 and not [e for e in unlabelled if "activity" in e]
    dates = load.model_dump(include={"last_runs": {"__all__": {"date"}}})["last_runs"]
    assert dates == [{"date": "2026-12-09"}, {"date": "2026-12-10"}, {"date": "2026-12-11"}]


# --- What was asked, and what the coach hears ------------------------------------------

def test_a_run_is_the_default_activity():
    assert RunRequest(activity="run").activity is None and not RunRequest(activity="run").is_set()
    hike = RunRequest(activity="hike", start="06:00")
    assert hike.is_set() and hike.describe() == "a hike, hiking 06:00 to the usual end"
    assert RunRequest(start="06:00").describe() == "running 06:00 to the usual end"
    with pytest.raises(ValueError):
        RunRequest(activity="swim")


def test_the_coach_hears_what_the_hiker_asked_for():
    assert flow_mod.requests_text(RunRequest(activity="hike")) == ""
    assert ("The hiker asked for an easy hike of 60 minutes. Use exactly that effort and target"
            in flow_mod.requests_text(RunRequest(activity="hike", effort="easy", minutes=60)))
    assert "The runner asked for a long run. Use that effort" in flow_mod.requests_text(RunRequest(effort="long"))
    assert "The runner asked for an easy run." in flow_mod.requests_text(RunRequest(effort="easy"))


def test_replay_cant_plan_a_hike():
    day = date.fromisoformat(cassettes.list_scenarios()[0].day)
    _, problem = flow_mod.check_backend("replay", day, None, RunRequest(activity="hike"))
    assert problem and "can't plan a hike" in problem
    assert flow_mod.check_backend("replay", day, None, RunRequest(activity="run")) == (day, None)
    _, problem = flow_mod.check_backend("rules", day, None, RunRequest(activity="hike"), public=True)
    assert problem == "Say when you can hike: a start time and a back-by time (or import your calendar)."


def test_a_hike_is_never_replayed_or_recorded():
    """Below check_backend too: a hike crew has no recorded calls, and recording one would
    replace that day's run cassette."""
    day = date.fromisoformat(cassettes.list_scenarios()[0].day)
    before = {p: p.read_bytes() for p in cassettes.cassette_dir().glob("*.json")}
    for options in ({"backend": "replay"}, {"backend": "qwen", "record": True}):
        with pytest.raises(ValueError, match="can't be replayed or recorded"):
            flow_mod.run_plan(day=day, offline=True, verbose=False, asked=RunRequest(activity="hike"), **options)
    assert before and {p: p.read_bytes() for p in cassettes.cassette_dir().glob("*.json")} == before


# --- A hike plan, end to end, on the rules ------------------------------------------------

def test_a_hike_plan_uses_walking_pace_throughout():
    hike = flow_mod.run_plan(day=SATURDAY, offline=True, verbose=False, backend="rules",
                             asked=RunRequest(activity="hike"))
    run = flow_mod.run_plan(day=SATURDAY, offline=True, verbose=False, backend="rules")
    assert hike.activity == "hike" and hike.path == "rules" and run.activity == "run"
    assert (hike.target.effort, hike.target.target_minutes) == ("long", 150)
    assert all(scoring.estimate_minutes(t, "hike") <= hike.window.minutes for t in hike.trails)
    assert len(hike.trails) < len(run.trails)
    assert hike.pick.est_minutes == scoring.estimate_minutes(TRAILS[hike.pick.trail_id], "hike")
    assert all(row["est_minutes"] == scoring.estimate_minutes(TRAILS[row["trail_id"]], "hike")
               for row in hike.shortlist)
    report = format_report(hike)
    assert report.startswith("TrailScout: morning hike plan") and "fit the window at walking pace" in report
    assert "A hike at long effort, aiming for about 150 min at walking pace." in report
    assert f"(~{hike.pick.est_minutes} min)" in report
    tree = render_text(build_tree(hike))
    assert "long hike, about 150 min" in tree
    assert format_report(run).startswith("TrailScout: morning run plan")
    # The tree ranks and times every trail at walking pace, with the pick first.
    by_name = {t.name: t for t in TRAILS.values()}
    rows = re.findall(r"([✔○✗]) (.+?): #(\d+)\s+score [\d.]+\s+~(\d+) min", tree)
    assert rows and rows[0][:3] == ("✔", hike.pick.trail_name, "1")
    assert all(int(minutes) == scoring.estimate_minutes(by_name[name], "hike") for _, name, _, minutes in rows)
    assert ranking(hike)[0]["trail_id"] == hike.pick.trail_id


def test_a_hike_that_fits_nowhere_suggests_a_walk(tmp_path, monkeypatch):
    schedule = tmp_path / "schedule.json"
    schedule.write_text('{"weekly": {"Wed": [{"start": "07:00", "end": "08:00", "title": "Early call"}]}}')
    monkeypatch.setenv("TRAIL_SCOUT_SCHEDULE", str(schedule))
    s = flow_mod.run_plan(day=WEDNESDAY, offline=True, verbose=False, backend="rules",
                          asked=RunRequest(activity="hike"))
    assert s.path == "no_fit"
    assert "Consider a short walk from home instead." in format_report(s)
    assert "Suggest a short walk from home." in json.dumps(build_tree(s))


# --- The guardrails and the crew --------------------------------------------------------

def test_hike_guardrails_use_walking_pace():
    demo = list(TRAILS.values())
    pick = TrailPick(trail_id="demo:old-mill-path", trail_name="?", est_minutes=1).model_dump_json()
    assert make_pick_guardrail(demo, 45)(pick)[0] is True
    ok, why = make_pick_guardrail(demo, 45, activity="hike")(pick)
    assert not ok and "about 60 min" in why
    ok, checked = make_pick_guardrail(demo, 60, activity="hike")(pick)
    assert ok and checked.est_minutes == 60
    answer = HikeTarget(effort="long", target_minutes=90, rationale="r").model_dump_json()
    ok, why = make_target_guardrail(120, effort="easy", activity="hike")(answer)
    assert not ok and why == "The hiker asked for an easy hike: set effort to 'easy'."
    ok, why = make_target_guardrail(120, activity="hike")(HikeTarget(effort="easy", target_minutes=0,
                                                                     rationale="r").model_dump_json())
    assert not ok and why == "An easy hike needs target_minutes above 0."


def test_the_hike_prompts_parallel_the_run_prompts():
    placeholders = lambda path: set(re.findall(r"\{(\w+)\}", path.read_text()))  # noqa: E731
    for kind in ("agents", "tasks"):
        run, hike = (yaml.safe_load((CONFIG / f"{kind}{suffix}.yaml").read_text()) for suffix in ("", "_hike"))
        assert list(hike) == list(run), kind
        for key in run:
            assert set(hike[key]) == set(run[key]), (kind, key)
    assert placeholders(CONFIG / "tasks_hike.yaml") == placeholders(CONFIG / "tasks.yaml") | {"hike_minutes"}
    assert placeholders(CONFIG / "agents_hike.yaml") == placeholders(CONFIG / "agents.yaml")


def test_a_hike_crew_reads_the_hike_prompts(monkeypatch):
    from trailscout.crew.crew import TrailScoutCrew
    from trailscout.crew.tools import ScoreHikeTrailsInput, ScoreTrailsInput

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-used")
    demo = list(TRAILS.values())
    hike = TrailScoutCrew(trails=demo, load=None, window_minutes=120, verbose=False, activity="hike").crew()
    run = TrailScoutCrew(trails=demo, load=None, window_minutes=120, verbose=False).crew()
    roles = lambda crew: [a.role.strip() for a in crew.agents]  # noqa: E731
    assert roles(hike) == ["Hiking Coach", "Trail Conditions Analyst", "Trail Selector", "Morning Brief Writer"]
    assert roles(run) == ["Running Coach", "Trail Conditions Analyst", "Trail Selector", "Morning Brief Writer"]
    assert [t.output_pydantic for t in hike.tasks[:3]] == [HikeTarget, HikeConditionsReport, TrailPick]
    assert run.tasks[0].output_pydantic is SessionTarget and run.tasks[1].output_pydantic.__name__ == "ConditionsReport"
    hike_tool, run_tool = hike.agents[2].tools[0], run.agents[2].tools[0]
    assert hike_tool.name == run_tool.name == "Score trails"
    assert hike_tool.args_schema is ScoreHikeTrailsInput and run_tool.args_schema is ScoreTrailsInput
    assert "hiking pace" in hike_tool.description and "hiking pace" not in run_tool.description
    rows = json.loads(hike_tool.run(target_minutes=90, preference="any", effort="moderate"))
    assert rows and all(r["est_minutes"] == scoring.estimate_minutes(TRAILS[r["trail_id"]], "hike") <= 120
                        for r in rows)
    assert "Plan today's hike" in hike.tasks[0].description and "Plan today's run" in run.tasks[0].description


class ScriptedLLM:
    """Stands in for the models: answers each agent with a fixed reply (the selector calls
    the scoring tool first) and keeps everything it was sent."""

    @staticmethod
    def make(seen: list[dict], picked: dict):
        """picked: shared by the models of one plan, so the writer can cite the selector's pick."""
        from crewai.llms.base_llm import BaseLLM

        class Scripted(BaseLLM):
            model_config = ConfigDict(arbitrary_types_allowed=True)
            model: str = "scripted"
            llm_type: str = "scripted"
            _seen: list = PrivateAttr(default=None)

            def call(self, messages, tools=None, callbacks=None, available_functions=None,
                     from_task=None, from_agent=None, response_model=None):
                role = (getattr(from_agent, "role", None) or "unknown").strip()
                self._seen.append({"role": role, "messages": messages, "tools": tools,
                                   "response_model": response_model})
                if role == "Hiking Coach":
                    answer = {"effort": "moderate", "target_minutes": 90, "rationale": "nothing logged yet"}
                elif role == "Trail Conditions Analyst":
                    answer = {"preference": "any", "rationale": "mild and dry"}
                elif role == "Trail Selector":
                    results = [m for m in messages if isinstance(m, dict) and m.get("role") == "tool"]
                    if not results:
                        return [{"id": "call_1", "type": "function", "function": {
                            "name": "score_trails",
                            "arguments": json.dumps({"target_minutes": 90, "preference": "any",
                                                     "effort": "moderate", "exclude_ids": []})}}]
                    rows = json.loads(results[-1]["content"])
                    picked.update(rows[0])
                    return json.dumps({"trail_id": rows[0]["trail_id"], "trail_name": rows[0]["name"],
                                       "est_minutes": rows[0]["est_minutes"],
                                       "alternatives": [r["trail_id"] for r in rows[1:3]],
                                       "reasons": ["top score"]})
                else:
                    # The pick's hiking time and the back-by time it gives: the brief's check
                    # allows them only if it works at walking pace too.
                    back = 6 * 60 + 30 + picked["est_minutes"]
                    return (f"Hike the pick, {picked['name']}: about {picked['est_minutes']} min at walking pace, "
                            f"so start at 06:30 and be back by {back // 60:02d}:{back % 60:02d}. "
                            "Carry water and a warm layer.")
                return response_model.model_validate(answer) if response_model else json.dumps(answer)

            async def acall(self, *args, **kwargs):
                return self.call(*args, **kwargs)

            def supports_function_calling(self) -> bool:
                return True

            def supports_stop_words(self) -> bool:
                return True

            def get_context_window_size(self) -> int:
                return 131072

        llm = Scripted(model="scripted")
        llm._seen = seen
        return llm


def test_a_hike_crew_runs_end_to_end(monkeypatch):
    seen: list[dict] = []
    picked: dict = {}
    make = lambda: ScriptedLLM.make(seen, picked)  # noqa: E731
    monkeypatch.setattr(flow_mod.TrailScoutFlow, "_llm_factories", lambda self: (None, make, make))
    day = WEDNESDAY
    runs = [record((day - timedelta(days=2)).isoformat(), "demo:old-mill-path", 33, "easy"),
            record((day - timedelta(days=4)).isoformat(), "demo:cedar-hollow-trail", 98, "long", "hike")]
    s = flow_mod.run_plan(day=day, offline=True, verbose=False, backend="hosted", public=True, runs=runs,
                          asked=RunRequest(activity="hike", start="06:30", end="08:30"))
    assert s.path == "crew", s.notes
    assert not [n for n in s.notes if "crew failed" in n]
    by_role = {}
    for call in seen:
        by_role.setdefault(call["role"], []).append(call)
    assert list(by_role) == ["Hiking Coach", "Trail Conditions Analyst", "Trail Selector", "Morning Brief Writer"]
    coach = "\n".join(str(m.get("content")) for m in by_role["Hiking Coach"][0]["messages"])
    assert "Plan today's hike" in coach and "easy about 60, moderate about 90, long about 150" in coach
    assert "{hike_minutes}" not in coach and "{requests}" not in coach
    assert '"activity":"hike"' in coach and '"activity":"run"' in coach and '"hikes_7d":1' in coach
    assert "runs and hikes logged in this browser" in coach
    assert by_role["Hiking Coach"][0]["response_model"] is HikeTarget
    assert by_role["Trail Conditions Analyst"][0]["response_model"] is HikeConditionsReport
    tool_spec = json.dumps(by_role["Trail Selector"][0]["tools"])
    assert "hiking pace" in tool_spec and "Hiking time to aim for, from the coach" in tool_spec
    trail = TRAILS[s.pick.trail_id]
    assert s.pick.est_minutes == scoring.estimate_minutes(trail, "hike") <= s.window.minutes == 120
    back = 6 * 60 + 30 + s.pick.est_minutes
    assert s.brief.startswith("Hike the pick") and f"be back by {back // 60:02d}:{back % 60:02d}" in s.brief
    assert len(by_role["Morning Brief Writer"]) == 1      # the brief's check passed it first time
    assert format_report(s).startswith("TrailScout: morning hike plan")


# --- The website -------------------------------------------------------------------------

def tomorrow() -> str:
    return (date.today() + timedelta(days=1)).isoformat()


@pytest.fixture
def web():
    from fastapi.testclient import TestClient
    from trailscout.web import app as web_app

    for limiter in (web_app.PLAN_LIMIT, web_app.AGENT_LIMIT, web_app.LOOKUP_LIMIT, web_app.CALENDAR_LIMIT):
        limiter.reset()
    return TestClient(web_app.app)


@pytest.fixture
def public(web, monkeypatch):
    monkeypatch.setenv("TRAIL_SCOUT_PUBLIC", "1")
    return web


def public_body(**extra) -> dict:
    return {"backend": "rules", "day": tomorrow(), "offline": True, "start": "06:30", "end": "08:00"} | extra


def shown_trails(result: dict) -> list[dict]:
    return [result["pick"], *result["alternatives"], *result["more"]]


def test_a_public_hike_plan(public):
    from conftest import finish_plan

    options = public.get("/api/options").json()
    assert options["window"] == ["06:30", "08:00"] and options["hike_window"] == ["06:30", "09:30"]
    hike = finish_plan(public, public_body(activity="hike"))
    assert hike["activity"] == "hike" and hike["asked"] == {"activity": "hike", "start": "06:30", "end": "08:00"}
    assert hike["load"]["source"] == "nothing logged in this browser yet"
    assert hike["target"] == {"effort": "moderate", "target_minutes": 90,
                              "rationale": "nothing logged yet, so a steady moderate hike"}
    trails = shown_trails(hike)
    assert len(trails) == 5
    assert all(t["est_minutes"] == scoring.estimate_minutes(TRAILS[t["trail_id"]], "hike") <= 90 for t in trails)
    assert hike["report"].startswith("TrailScout: morning hike plan")
    run = finish_plan(public, public_body())
    assert run["activity"] == "run" and run["asked"] == {"start": "06:30", "end": "08:00"}
    assert run["load"]["source"] == "no runs logged in this browser yet" and "hikes_7d" not in run["load"]
    assert all(t["est_minutes"] == scoring.estimate_minutes(TRAILS[t["trail_id"]]) for t in shown_trails(run))


def test_a_public_plan_counts_the_visitors_hikes(public):
    from conftest import finish_plan

    day = date.fromisoformat(tomorrow())
    entry = {"trail_id": "demo:old-mill-path", "trail_name": "Old Mill Path", "km": 5.0, "effort": "easy"}
    runs = [entry | {"date": (day - timedelta(days=1)).isoformat(), "minutes": 60, "activity": "hike"},
            entry | {"date": (day - timedelta(days=2)).isoformat(), "minutes": 33}]
    result = finish_plan(public, public_body(activity="hike", runs=runs))
    load = result["load"]
    assert load["source"] == "runs and hikes logged in this browser"
    assert (load["runs_7d"], load["hikes_7d"], load["days_since_last_hike"]) == (1, 1, 1)
    hikes_only = finish_plan(public, public_body(runs=runs[:1]))
    assert hikes_only["load"]["source"] == "hikes logged in this browser"
    assert "no runs logged; 1 hike, 5.0 km in 7 days" in hikes_only["report"]
    bad = public.post("/api/plan", json=public_body(runs=[runs[0] | {"activity": "swim"}]))
    assert bad.status_code == 422


def test_the_site_refuses_what_it_cant_plan(public):
    assert public.post("/api/plan", json=public_body(activity="swim")).status_code == 422
    r = public.post("/api/plan", json={"backend": "replay", "activity": "hike"})
    assert r.status_code == 400 and "no recorded demos" in r.json()["detail"]
    r = public.post("/api/plan", json={"backend": "rules", "day": tomorrow(), "offline": True, "activity": "hike"})
    assert r.status_code == 400 and r.json()["detail"].startswith("Say when you can hike")


def test_logging_a_hike_on_the_public_site(public, tmp_path):
    r = public.post("/api/log", json={"trail": "Old Mill Path", "minutes": 60, "effort": "easy",
                                      "activity": "hike", "day": "2026-12-05"})
    assert r.status_code == 200
    body = r.json()
    assert body["run"]["activity"] == "hike" and body["run"]["km"] == 5.0     # 60 min at walking pace
    assert body["message"] == "Saved in this browser: Old Mill Path: 60 min, 5.0 km, easy hike on 2026-12-05."
    run = public.post("/api/log", json={"trail": "Old Mill Path", "minutes": 32, "effort": "easy",
                                        "day": "2026-12-05"}).json()
    assert "activity" not in run["run"] and run["run"]["km"] == 5.0
    assert not (tmp_path / "run_log.csv").exists()


def test_a_long_trail_name_never_blocks_later_plans(public):
    """An unknown trail gets a custom id; it must still pass the plan's 120-character check."""
    from conftest import finish_plan

    name = "Long Ridge " + "x" * 109                  # 120 characters, the most /api/log takes
    saved = public.post("/api/log", json={"trail": name, "minutes": 60, "effort": "easy", "activity": "hike",
                                          "day": (date.fromisoformat(tomorrow()) - timedelta(days=1)).isoformat()})
    entry = saved.json()["run"]
    assert entry["trail_id"].startswith("custom:long-ridge-") and len(entry["trail_id"]) <= 120
    assert finish_plan(public, public_body(activity="hike", runs=[entry]))["load"]["hikes_7d"] == 1


def test_a_local_log_that_isnt_a_log_is_left_alone(web, tmp_path):
    log = tmp_path / "run_log.csv"
    log.write_text("2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,\n")
    r = web.post("/api/log", json={"trail": "Old Mill Path", "minutes": 60, "effort": "easy", "activity": "hike"})
    assert r.status_code == 409 and "doesn't start with the log's header" in r.json()["detail"]
    assert log.read_text() == "2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,\n"


def test_logging_a_hike_locally_feeds_the_next_plan(web, tmp_path):
    from conftest import finish_plan

    assert web.get("/api/options").json()["hike_window"] is None
    r = web.post("/api/log", json={"trail": "Old Mill Path", "minutes": 30, "effort": "long", "activity": "hike",
                                   "day": "2026-12-11"})
    assert r.status_code == 200 and r.json()["message"] == "Logged Old Mill Path: 30 min, 2.5 km, long hike on 2026-12-11."
    assert [(x.activity, x.km) for x in runlog.read_runs()] == [("hike", 2.5)]
    result = finish_plan(web, {"backend": "rules", "day": "2026-12-12", "offline": True, "activity": "hike"})
    assert result["load"]["hikes_7d"] == 1 and result["load"]["days_since_long_hike"] == 1
    assert result["target"]["effort"] == "easy"


# --- The CLI -----------------------------------------------------------------------------

def test_the_cli_plans_and_logs_hikes(capsys):
    import main

    assert main.main(["--llm", "rules", "--offline", "--hike", "--date", "2026-12-12", "--quiet"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("TrailScout: morning hike plan") and "at walking pace" in out
    assert main.main(["--llm", "replay", "--hike", "--date", "2026-12-13"]) == 2
    assert "can't plan a hike" in capsys.readouterr().err
    # No --llm: local Qwen, or the rules (saying why) when it can't run, as in these tests.
    assert main.main(["--hike", "--offline", "--date", "2026-12-12", "--quiet"]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("TrailScout: morning hike plan") and "so the rules planned this" in err
    assert main.main(["log", "--trail", "Old Mill Path", "--minutes", "60", "--effort", "easy", "--hike",
                      "--date", "2026-12-11"]) == 0
    assert "60 min, 5.0 km, easy hike on 2026-12-11" in capsys.readouterr().out
    assert [(x.activity, x.km) for x in runlog.read_runs()] == [("hike", 5.0)]
    # --hike and --date before `log` count too (a subcommand's defaults used to replace them).
    assert main.main(["--hike", "--date", "2026-12-10", "log", "--trail", "Old Mill Path", "--minutes", "30",
                      "--effort", "easy"]) == 0
    assert "30 min, 2.5 km, easy hike on 2026-12-10" in capsys.readouterr().out
    assert main.main(["log", "--trail", "Old Mill Path", "--minutes", "32", "--effort", "easy"]) == 0
    assert [(x.date, x.activity, x.km) for x in runlog.read_runs()][1:] == [
        ("2026-12-10", "hike", 2.5), (date.today().isoformat(), "run", 5.0)]


def test_the_cli_leaves_a_file_that_isnt_a_log_alone(capsys, tmp_path):
    import main

    log = tmp_path / "run_log.csv"
    log.write_text("\n2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,felt good\n")
    assert main.main(["log", "--trail", "Old Mill Path", "--minutes", "60", "--effort", "easy", "--hike"]) == 1
    assert "doesn't start with the log's header" in capsys.readouterr().err
    assert log.read_text() == "\n2026-12-01,demo:old-mill-path,Old Mill Path,5.0,33,easy,felt good\n"
