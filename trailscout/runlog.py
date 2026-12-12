"""Run log: the runs and hikes you actually did, and the training load they add up to.

The log is data/run_log.csv (gitignored, since it is personal). Its last column,
"activity", says run or hike; a log written before hikes existed has no such
column, and the next entry adds it (every older row was a run). When the log is
empty, demo mode builds a synthetic two-week history of runs relative to the
planned day, so the coach always has something to read and it never goes stale.

Usage:
    python main.py log --trail "Mesa Trail" --minutes 52 --effort easy
    python main.py log --trail demo:old-mill-path --minutes 35 --effort easy --date 2026-12-03
    python main.py log --trail "Mesa Trail" --minutes 95 --effort moderate --hike

    from trailscout import runlog
    runs = runlog.read_runs()
    load = runlog.training_load(date.today(), runs)
"""

from __future__ import annotations

import codecs
import csv
import hashlib
import io
import os
import shutil
import tempfile
import threading
from datetime import date, timedelta
from pathlib import Path

from .models import SHOW_ACTIVITY, RunRecord, Trail, TrainingLoad

FIELDS = ["date", "trail_id", "trail_name", "km", "minutes", "effort", "notes", "activity"]
DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "run_log.csv"
HARD_EFFORTS = {"hard", "long"}
_WRITING = threading.Lock()   # the web UI saves entries from a thread pool


def log_path() -> Path:
    return Path(os.environ.get("TRAIL_SCOUT_RUN_LOG", DEFAULT_PATH))


def read_runs(path: Path | None = None) -> list[RunRecord]:
    """Every run and hike in the log. A row with more cells than the header has its
    extras dropped (csv files them under the key None) rather than failing every plan.
    A byte-order mark at the start (Excel's "CSV UTF-8") is skipped."""
    path = path or log_path()
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8-sig") as f:
        return [RunRecord(**{k: v for k, v in row.items() if isinstance(k, str)})
                for row in csv.DictReader(f) if row.get("date")]


def _header_with_activity(path: Path) -> list[str] | None:
    """The log's header, after adding the activity column if the log predates hikes; None
    when there is no log yet, or only blank lines.

    Adding the column rewrites the log once. Every older row was a run, and every other
    column and cell stays where it was (a row with extra cells keeps them after the new
    column). The new file replaces the old one from a temporary file beside it, with the
    same permissions, through a symlink to its target, and with a byte-order mark if it
    had one. Raises ValueError, leaving the file alone, when its first line isn't the
    log's header: rewriting that would lose rows."""
    if not path.exists():
        return None
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    if not text.strip():
        return None
    rows = list(csv.reader(io.StringIO(text, newline="")))
    header = rows[0]
    if "date" not in header:
        raise ValueError(f"{path} doesn't start with the log's header ({','.join(FIELDS)}), so nothing "
                         "was added to it. Fix or move that file, then log again.")
    if "activity" in header:
        return header
    width = len(header)
    target = path.resolve()
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        encoding = "utf-8-sig" if raw.startswith(codecs.BOM_UTF8) else "utf-8"
        with os.fdopen(fd, "w", newline="", encoding=encoding) as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow([*header, "activity"])
            for row in rows[1:]:
                if row:
                    writer.writerow([*row[:width], *[""] * (width - len(row)), "run", *row[width:]])
        shutil.copymode(target, tmp)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return [*header, "activity"]


def append_run(run: RunRecord, path: Path | None = None) -> Path:
    """Add a run or hike to the log, with its activity written out. Raises ValueError when
    the file isn't a run log (see _header_with_activity)."""
    path = path or log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _WRITING:
        header = _header_with_activity(path)
        # A new log, or one of only blank lines, starts afresh with the header.
        with path.open("a" if header else "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=header or FIELDS, lineterminator="\n", extrasaction="ignore")
            if not header:
                writer.writeheader()
            elif not path.read_bytes().endswith((b"\n", b"\r")):
                f.write("\n")  # a log saved without a final newline would glue this entry onto its last row
            writer.writerow(run.model_dump(context=SHOW_ACTIVITY))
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
    """Summarize the runs and hikes strictly before `day`. The run fields count runs only and
    the hike fields hikes only; trail freshness and the last five entries cover both."""
    past = sorted((r for r in runs if r.date < day.isoformat()), key=lambda r: r.date)

    def days_ago(r: RunRecord) -> int:
        return (day - date.fromisoformat(r.date)).days

    last14_all = [r for r in past if days_ago(r) <= 14]
    trail_days: dict[str, int] = {}
    for r in last14_all:
        trail_days[r.trail_id] = min(trail_days.get(r.trail_id, 99), days_ago(r))

    def summary(activity: str) -> dict:
        done = [r for r in past if r.activity == activity]
        last7 = [r for r in done if days_ago(r) <= 7]

        def since(efforts: set[str]) -> int | None:
            matching = [days_ago(r) for r in done if r.effort in efforts]
            return min(matching) if matching else None

        return {"count_7d": len(last7), "km_7d": round(sum(r.km for r in last7), 1),
                "minutes_7d": sum(r.minutes for r in last7),
                "km_14d": round(sum(r.km for r in done if days_ago(r) <= 14), 1),
                "last": days_ago(done[-1]) if done else None,
                "long": since({"long"}), "hard": since(HARD_EFFORTS)}

    run, hike = summary("run"), summary("hike")
    return TrainingLoad(
        source=source,
        runs_7d=run["count_7d"],
        km_7d=run["km_7d"],
        minutes_7d=run["minutes_7d"],
        km_14d=run["km_14d"],
        days_since_last_run=run["last"],
        days_since_long=run["long"],
        days_since_hard=run["hard"],
        trail_days_ago=trail_days,
        last_runs=past[-5:],
        hikes_7d=hike["count_7d"],
        hike_km_7d=hike["km_7d"],
        hike_minutes_7d=hike["minutes_7d"],
        days_since_last_hike=hike["last"],
        days_since_long_hike=hike["long"],
        days_since_hard_hike=hike["hard"],
    )
