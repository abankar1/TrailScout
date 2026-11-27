"""Run log: what you actually ran, and the training load it adds up to.

The log is data/run_log.csv (gitignored, since it is personal). When it is
empty, demo mode builds a synthetic two-week history relative to the planned
day, so the coach always has something to read and it never goes stale.

Usage:
    python main.py log --trail "Mesa Trail" --minutes 52 --effort easy
    python main.py log --trail demo:old-mill-path --minutes 35 --effort easy --date 2026-12-03

    from trail_scout import runlog
    runs = runlog.read_runs()
    load = runlog.training_load(date.today(), runs)
"""

from __future__ import annotations

import csv
import hashlib
import os
from datetime import date, timedelta
from pathlib import Path

from .models import RunRecord, Trail, TrainingLoad

FIELDS = ["date", "trail_id", "trail_name", "km", "minutes", "effort", "notes"]
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "run_log.csv"
HARD_EFFORTS = {"hard", "long"}


def log_path() -> Path:
    return Path(os.environ.get("TRAIL_SCOUT_RUN_LOG", DEFAULT_PATH))


def read_runs(path: Path | None = None) -> list[RunRecord]:
    path = path or log_path()
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return [RunRecord(**row) for row in csv.DictReader(f) if row.get("date")]


def append_run(run: RunRecord, path: Path | None = None) -> Path:
    path = path or log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS, lineterminator="\n")
        if new:
            writer.writeheader()
        writer.writerow(run.model_dump())
    return path


def demo_history(day: date, trails: list[Trail]) -> list[RunRecord]:
    """A deterministic synthetic fortnight ending the day before `day`."""
    if not trails:
        return []
    pattern = {1: "easy", 2: "moderate", 4: "easy", 6: "long", 8: "easy", 9: "hard", 11: "easy", 13: "long"}
    runs = []
    for offset, effort in pattern.items():
        d = day - timedelta(days=offset)
        h = hashlib.sha256(d.isoformat().encode()).digest()
        t = trails[h[1] % len(trails)]
        minutes = {"easy": 40, "moderate": 55, "hard": 60, "long": 95}[effort]
        runs.append(RunRecord(date=d.isoformat(), trail_id=t.trail_id, trail_name=t.name,
                              km=round(minutes / 7.5, 1), minutes=minutes, effort=effort,
                              notes="synthetic demo history"))
    return sorted(runs, key=lambda r: r.date)


def training_load(day: date, runs: list[RunRecord], source: str = "run log") -> TrainingLoad:
    """Summarize runs strictly before `day`."""
    past = sorted((r for r in runs if r.date < day.isoformat()), key=lambda r: r.date)

    def days_ago(r: RunRecord) -> int:
        return (day - date.fromisoformat(r.date)).days

    last7 = [r for r in past if days_ago(r) <= 7]
    last14 = [r for r in past if days_ago(r) <= 14]
    trail_days: dict[str, int] = {}
    for r in last14:
        trail_days[r.trail_id] = min(trail_days.get(r.trail_id, 99), days_ago(r))

    def since(efforts: set[str]) -> int | None:
        matching = [days_ago(r) for r in past if r.effort in efforts]
        return min(matching) if matching else None

    return TrainingLoad(
        source=source,
        runs_7d=len(last7),
        km_7d=round(sum(r.km for r in last7), 1),
        minutes_7d=sum(r.minutes for r in last7),
        km_14d=round(sum(r.km for r in last14), 1),
        days_since_last_run=days_ago(past[-1]) if past else None,
        days_since_long=since({"long"}),
        days_since_hard=since(HARD_EFFORTS),
        trail_days_ago=trail_days,
        last_runs=past[-5:],
    )
