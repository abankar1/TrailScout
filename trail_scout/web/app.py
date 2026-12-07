"""Trail-Scout web UI: a FastAPI app serving one page and a small JSON API.

  GET  /              the page (trail_scout/web/static/index.html)
  GET  /api/options   planners and whether each can run, recorded replay days
  GET  /api/places    place suggestions for the Where field (?q=boul)
  POST /api/plan      plan a morning; returns the pick, brief, trace and decision tree
  POST /api/log       record a run you did

The server binds to 127.0.0.1 by default: it is a local tool, not a website.

Usage:
    python main.py ui                     # http://127.0.0.1:8000
    python main.py ui --port 8080
    uvicorn trail_scout.web.app:app --reload
"""

from __future__ import annotations

import os
import threading
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from .. import cassettes, runlog, scoring, tools  # noqa: E402
from ..crew import llms  # noqa: E402
from ..decision_tree import build_tree  # noqa: E402
from ..flow import check_backend, configured_location, run_plan  # noqa: E402
from ..models import RunRecord, RunRequest, ScoutState  # noqa: E402
from ..providers import location  # noqa: E402
from ..recommend import format_report, planner_label  # noqa: E402

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Trail-Scout", docs_url=None, redoc_url=None)
_plan_lock = threading.Lock()  # one plan at a time: a local model can only do one anyway


class PlanRequest(BaseModel):
    backend: Literal["replay", "qwen", "hosted", "rules"] = "replay"
    day: date | None = None
    near: str | None = None
    radius_km: float = Field(default=6.0, gt=0, le=50)
    offline: bool = False
    # The runner's own choices; unset means the coach (effort, minutes) or the calendar (window) decides.
    effort: Literal["easy", "moderate", "long"] | None = None
    minutes: int | None = Field(default=None, gt=0, le=600)
    km: float | None = Field(default=None, gt=0, le=100)
    start: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class LogRequest(BaseModel):
    trail: str = Field(min_length=1)
    minutes: int = Field(gt=0, le=1000)
    effort: Literal["easy", "moderate", "long", "hard"]
    km: float | None = Field(default=None, ge=0)
    day: date | None = None
    notes: str = ""


@app.get("/")
def page() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/options")
def options() -> dict:
    qwen_ok, qwen_why = llms.qwen_status()
    scenarios = cassettes.list_scenarios()
    return {
        "default": llms.DEFAULT_BACKEND,
        "today": date.today().isoformat(),
        "has_location": bool(configured_location()),
        "radius_km": float(os.environ.get("TRAIL_SCOUT_RADIUS_KM", 6)),
        "backends": [
            {"id": "replay", "label": "Replay cassette", "available": bool(scenarios),
             "why": "Recorded crew runs on demo data; no model, instant." if scenarios
             else "No cassettes yet: run scripts/record_cassettes.py."},
            {"id": "qwen", "label": "Local Qwen", "available": qwen_ok, "why": qwen_why},
            {"id": "hosted", "label": "Hosted models", "available": llms.has_api_key(),
             "why": llms.backend_label("hosted") if llms.has_api_key() else "Set ANTHROPIC_API_KEY in .env."},
            {"id": "rules", "label": "Rules", "available": True, "why": "Deterministic scoring, no model."},
        ],
        "scenarios": [s.__dict__ for s in scenarios],
    }


def _trail(s: ScoutState, trail_id: str) -> dict | None:
    t = next((t for t in s.trails if t.trail_id == trail_id), None)
    return None if t is None else t.model_dump() | {"est_minutes": scoring.estimate_minutes(t)}


def _result(s: ScoutState) -> dict:
    picked = s.pick is not None and s.path != "no_fit"
    return {
        "day": s.day,
        "path": s.path,
        "backend": s.backend,
        "planner": planner_label(s),
        "location_label": s.location_label,
        "window": s.window.model_dump() if s.window else None,
        "weather": s.weather.model_dump() if s.weather else None,
        "load": s.load.model_dump(exclude={"last_runs"}) if s.load else None,
        "target": s.target.model_dump() if s.target else None,
        "conditions": s.conditions.model_dump() if s.conditions else None,
        "pick": (_trail(s, s.pick.trail_id) | {"reasons": s.pick.reasons}) if picked else None,
        "alternatives": [a for a in (_trail(s, i) for i in s.pick.alternatives) if a] if picked else [],
        "brief": s.brief,
        "notes": s.notes,
        "no_trails": s.no_trails,
        "asked": s.asked.model_dump(exclude_none=True),
        "token_usage": s.token_usage,
        "report": format_report(s),
        "tree": build_tree(s) if s.window else None,
    }


@lru_cache(maxsize=256)
def _places(q: str) -> tuple[dict, ...]:
    return tuple(location.search(q))


@app.get("/api/places")
def places(q: str = "") -> dict:
    """Suggestions for the Where field, from the Open-Meteo geocoding API (cached)."""
    q = " ".join(q.split())[:80]
    try:
        return {"places": list(_places(q.lower()))}
    except Exception as exc:  # network trouble: the field still takes free text
        return {"places": [], "error": f"Place search is unavailable ({type(exc).__name__})."}


@app.post("/api/plan")
def plan(req: PlanRequest) -> dict:
    near = (req.near or "").strip() or None
    asked = RunRequest(effort=req.effort, minutes=req.minutes, km=req.km, start=req.start, end=req.end)
    day, error = check_backend(req.backend, req.day, near, asked)
    if error:
        raise HTTPException(status_code=400, detail=error)
    if near and not req.offline:
        try:
            location.resolve(near)
        except LookupError:
            raise HTTPException(status_code=400, detail=(
                f"No place called “{near}” was found. Pick one from the list, or enter lat,lon."))
        except Exception:
            pass  # network trouble: the Flow notes it and falls back to demo data
    with _plan_lock:
        state = run_plan(day=day, near=near, radius_km=req.radius_km, offline=req.offline,
                         backend=req.backend, verbose=False, asked=asked)
    return _result(state)


@app.post("/api/log")
def log_run(req: LogRequest) -> dict:
    from ..providers.trails import cached_trails

    wanted = req.trail.strip().lower()
    known = tools.get_demo_trails() + cached_trails()
    trail = next((t for t in known if wanted in (t.trail_id.lower(), t.name.lower())), None)
    km = req.km if req.km is not None else (
        round(trail.length_km * req.minutes / max(scoring.estimate_minutes(trail), 1), 1) if trail else 0.0)
    run = RunRecord(date=(req.day or date.today()).isoformat(),
                    trail_id=trail.trail_id if trail else f"custom:{tools.slug(req.trail)}",
                    trail_name=trail.name if trail else req.trail.strip(),
                    km=km, minutes=req.minutes, effort=req.effort, notes=req.notes)
    runlog.append_run(run)
    return {"message": f"Logged {run.trail_name}: {run.minutes} min, {run.km} km, {run.effort} on {run.date}.",
            "known_trail": trail is not None}
