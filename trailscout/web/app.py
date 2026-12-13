"""TrailScout web UI: a FastAPI app serving one page and a small JSON API.

  GET  /                 the page (static/index.html, app.js, app.css)
  GET  /about, /privacy  short static pages
  GET  /healthz          a liveness check for the host
  GET  /api/options      planners and whether each can run, recorded replay days
  GET  /api/places       place suggestions for the Where field (?q=boul)
  POST /api/calendar     busy mornings from a calendar file the page stripped to times;
                         nothing is stored, the browser keeps the answer
  GET  /api/sample-calendar  the made-up data/sample-calendar.ics, to try an import (local only)
  POST /api/plan         start a plan; returns a job id (202)
  GET  /api/plan/{job}   the job's status and stage, and the plan once it's done
  POST /api/plan/{job}/stop  stop a plan: a waiting one at once, a running one at its next stage
  POST /api/log          record a run you did (public site: checks it and hands it back
                         for the browser to keep; nothing is stored on the server)

Plans run as background jobs (web/jobs.py): rules, replay and demo-data plans side by
side, agent-mode plans a couple at a time, local Qwen one at a time. The page polls
for the result, so no request stays open while a plan runs.

Locally the server binds to 127.0.0.1 and is a tool for you. With TRAIL_SCOUT_PUBLIC=1
it is the public website (trailscout.fyi): see web/settings.py and docs/hosting.md.

Usage:
    python main.py ui                     # http://127.0.0.1:8000
    python main.py ui --public            # preview the public website locally
                                          # (or the local page's Live preview link: GET /preview)
    uvicorn trailscout.web.app:app --reload
"""

from __future__ import annotations

import datetime as dt
import hmac
import logging
import os
import time
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

from .. import config  # noqa: E402

config.load()   # config.json (gitignored); the environment wins

from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from .. import cassettes, runlog, scoring, tools  # noqa: E402
from ..crew import llms  # noqa: E402
from ..decision_tree import build_tree  # noqa: E402
from ..flow import check_backend, configured_location, run_plan  # noqa: E402
from ..models import RunRecord, RunRequest, ScoutState  # noqa: E402
from ..decision_tree import ranking  # noqa: E402
from ..providers import ics, location  # noqa: E402
from ..providers.trails import cache_dir  # noqa: E402
from ..recommend import format_report, planner_label  # noqa: E402
from . import preview, settings  # noqa: E402
from .jobs import Busy, JobQueue  # noqa: E402
from .limits import HostedBudget, RateLimiter, client_ip  # noqa: E402

STATIC = Path(__file__).parent / "static"
SAMPLE_CALENDAR = tools.DATA / "sample-calendar.ics"   # made up: scripts/sample_calendar.py
TIME = r"^([01]\d|2[0-3]):[0-5]\d$"
log = logging.getLogger("trailscout.web")

app = FastAPI(title="TrailScout", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

JOBS = JobQueue()
PLAN_LIMIT = RateLimiter(burst=10, per_minute=1)      # public site: plans per visitor
AGENT_LIMIT = RateLimiter(burst=3, per_minute=0.1)    # public site: agent-mode plans per visitor (6 an hour)
LOOKUP_LIMIT = RateLimiter(burst=40, per_minute=60)   # public site: place searches and run checks
CALENDAR_LIMIT = RateLimiter(burst=6, per_minute=2)   # public site: calendar imports per visitor
HOSTED = HostedBudget(lambda: cache_dir() / "hosted-usage.json")   # agent-mode plans today, for everyone
SUGGESTIONS = 5                                       # the pick and up to four more

SECURITY_HEADERS = {
    # The page loads nothing from other sites, so everything can be locked to this origin.
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                                "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
                                "frame-ancestors 'none'"),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(self)",
    "Cross-Origin-Opener-Policy": "same-origin",
}
PAGES = {"/", "/about", "/privacy"}



def quiet_logging() -> None:
    """The public site logs its own one-line request log and warnings, nothing else. The HTTP
    libraries log every outgoing URL at INFO, and those URLs hold the place a visitor typed."""
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger().setLevel(logging.WARNING)
    for name in ("httpx", "httpx2", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    logging.getLogger("trailscout").setLevel(logging.INFO)


if settings.load().public:
    quiet_logging()


class VisitorRun(BaseModel):
    """A run or hike the visitor logged in their browser (public site). Used for that plan only."""
    date: dt.date
    trail_id: str = Field(min_length=1, max_length=120)
    trail_name: str = Field(min_length=1, max_length=120)
    km: float = Field(ge=0, le=200)
    minutes: int = Field(gt=0, le=1000)
    effort: Literal["easy", "moderate", "long", "hard"]
    activity: Literal["run", "hike"] = "run"


class BusyTime(BaseModel):
    """A busy time on the plan day, from a calendar the runner imported. No title."""
    start: str = Field(pattern=TIME)
    end: str = Field(pattern=TIME)


class PlanRequest(BaseModel):
    # Unset: agent mode (hosted) on the public site when it is on, local Qwen on your machine, else the rules.
    backend: Literal["replay", "qwen", "hosted", "rules"] | None = None
    day: date | None = None
    near: str | None = Field(default=None, max_length=120)
    radius_km: float = Field(default=6.0, gt=0, le=50)
    offline: bool = False
    # A hike plans at walking pace, with hike-length targets. Replay can only plan runs.
    activity: Literal["run", "hike"] = "run"
    # The runner's own choices; unset means the coach (effort, minutes) or the calendar (window) decides.
    effort: Literal["easy", "moderate", "long"] | None = None
    minutes: int | None = Field(default=None, gt=0, le=600)
    km: float | None = Field(default=None, gt=0, le=100)
    start: str | None = Field(default=None, pattern=TIME)
    end: str | None = Field(default=None, pattern=TIME)
    # The kind of trail; unset means any.
    difficulty: Literal["Easy", "Moderate", "Strenuous"] | None = None
    shape: Literal["loop", "out-and-back"] | None = None
    surroundings: Literal["shaded", "exposed"] | None = None
    # The plan day's busy times from an imported calendar; null when none was imported.
    busy: list[BusyTime] | None = Field(default=None, max_length=40)
    # Public site only.
    passphrase: str | None = Field(default=None, max_length=200)   # agent mode, when the site sets one
    runs: list[VisitorRun] = Field(default_factory=list, max_length=settings.MAX_VISITOR_RUNS)


class CalendarRequest(BaseModel):
    ics: str = Field(min_length=1, max_length=settings.MAX_CALENDAR_BYTES)
    tz: str = Field(min_length=1, max_length=64)        # the runner's time zone, e.g. America/Denver
    first: date | None = None                           # the runner's today


class LogRequest(BaseModel):
    trail: str = Field(min_length=1, max_length=120)
    minutes: int = Field(gt=0, le=1000)
    effort: Literal["easy", "moderate", "long", "hard"]
    activity: Literal["run", "hike"] = "run"
    km: float | None = Field(default=None, ge=0, le=200)
    day: date | None = None
    notes: str = Field(default="", max_length=500)


# ---------- site plumbing ----------

@app.middleware("http")
async def site_guard(request: Request, call_next):
    """Security headers everywhere; on the public site also the www redirect, a body-size cap
    and a one-line request log (method, path, status, time: no query string, no IP address)."""
    cfg = settings.load()
    if cfg.public:
        host = request.headers.get("host", "")
        if host.startswith("www."):
            return RedirectResponse(str(request.url.replace(scheme="https", netloc=host[4:])), status_code=301)
        size = request.headers.get("content-length", "")
        cap = settings.MAX_CALENDAR_BYTES + 4096 if request.url.path == "/api/calendar" else settings.MAX_BODY_BYTES
        if size.isdigit() and int(size) > cap:
            return JSONResponse({"detail": "That request is too large."}, status_code=413)
    started = time.perf_counter()
    response = await call_next(request)
    for name, value in SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if request.url.path in PAGES or request.url.path.startswith("/static/"):
        response.headers.setdefault("Cache-Control", "no-cache")   # revalidate, so a deploy shows at once
    if cfg.public:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        log.info("%s %s %s %.0fms", request.method, request.url.path, response.status_code,
                 (time.perf_counter() - started) * 1000)
    return response


def _limit(limiter: RateLimiter, request: Request, cfg: settings.Settings, what: str) -> None:
    allowed, wait = limiter.allow(client_ip(request, cfg.client_ip_header))
    if not allowed:
        raise HTTPException(status_code=429, detail=f"Too many {what} from your connection. Try again in {wait} s.",
                            headers={"Retry-After": str(wait)})


def _default_backend(cfg: settings.Settings, agent_mode: dict | None = None) -> str:
    """Who plans when the request doesn't say: agent mode on the public site while it is on
    and not used up, local Qwen on your machine when it can run, otherwise the rules."""
    if cfg.public:
        mode = agent_mode or _agent_mode(cfg)
        return "hosted" if mode["available"] and not mode["used_up"] else "rules"
    return llms.local_default()[0]


def _agent_mode(cfg: settings.Settings) -> dict:
    """What the public page says about agent mode: the four agents on the hosted model,
    which the page doesn't name."""
    left = max(0, cfg.agent_daily_cap - HOSTED.used())
    available = llms.has_api_key() and cfg.agent_daily_cap > 0
    if not available:
        why = "Agent mode isn't switched on for this site."
    elif not left:
        why = "Today's agent-mode plans are used up, so the rules plan. Agent mode is back at midnight UTC."
    else:
        why = "Four agents weigh your training, the weather and the trails. About a minute."
    return {
        "available": available,
        "used_up": available and not left,
        "passphrase": bool(cfg.passphrase),
        "left_today": left if available else 0,
        "why": why,
    }


@app.get("/", include_in_schema=False)
def page() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/preview", include_in_schema=False)
def live_preview(request: Request) -> RedirectResponse:
    """Local tool only: the public website as it would look with this code, on the next free
    port, started on first use (web/preview.py). Not on the public site."""
    if settings.load().public:
        raise HTTPException(status_code=404, detail="Not Found")
    _host, local_port = request.scope.get("server") or (None, 8000)
    try:
        port = preview.start(int(local_port))
    except preview.PreviewError as e:
        return PlainTextResponse(f"The live preview didn't start: {e}.", status_code=503)
    return RedirectResponse(f"http://{preview.HOST}:{port}/", status_code=303)


@app.get("/about", include_in_schema=False)
def about() -> FileResponse:
    return FileResponse(STATIC / "about.html")


@app.get("/privacy", include_in_schema=False)
def privacy() -> FileResponse:
    return FileResponse(STATIC / "privacy.html")


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> FileResponse:
    return FileResponse(STATIC / "favicon.svg", media_type="image/svg+xml")


@app.get("/robots.txt", include_in_schema=False)
def robots() -> PlainTextResponse:
    return PlainTextResponse("User-agent: *\nDisallow: /api/\n")


@app.get("/healthz", include_in_schema=False)
def healthz() -> dict:
    return {"ok": True}


# ---------- the API ----------

@app.get("/api/options")
def options() -> dict:
    cfg = settings.load()
    # The public website has no recorded demos: its image carries no cassettes.
    scenarios = [] if cfg.public else cassettes.list_scenarios()
    agent_mode = _agent_mode(cfg) if cfg.public else None
    if cfg.public:
        backends = [
            {"id": "hosted", "label": "Agent mode", "available": agent_mode["available"], "why": agent_mode["why"]},
            {"id": "rules", "label": "Rules", "available": True,
             "why": "Live weather and OpenStreetMap trails near your place; simple scoring, at once."},
        ]
        default = _default_backend(cfg, agent_mode)
    else:
        qwen_ok, qwen_why = llms.qwen_status()
        # "why" says what each planner does, or why it can't run here. The page shows the chosen one's.
        backends = [
            {"id": "replay", "label": "Replay cassette", "available": bool(scenarios),
             "why": "The four agents' recorded answers on a made-up demo day: instant, no model." if scenarios
             else "No cassettes yet: run scripts/record_cassettes.py."},
            {"id": "qwen", "label": "Local model", "available": qwen_ok,
             "why": "The four agents on a model on this computer: free, a few minutes a plan."
             if qwen_ok else qwen_why},
            {"id": "hosted", "label": "Hosted model", "available": llms.has_api_key(),
             "why": "The four agents on a hosted model: under a cent a plan, about a minute."
             if llms.has_api_key() else "Set ANTHROPIC_API_KEY in config.json."},
            {"id": "rules", "label": "Rules", "available": True,
             "why": "No agents: plain scoring picks the trail at once, free."},
        ]
        default = "qwen" if qwen_ok else "rules"
    return {
        "public": cfg.public,
        "default": default,
        "today": date.today().isoformat(),
        "has_location": not cfg.public and bool(configured_location()),
        "radius_km": float(os.environ.get("TRAIL_SCOUT_RADIUS_KM", 6)),
        "window": list(settings.DEFAULT_WINDOW) if cfg.public else None,
        "hike_window": list(settings.DEFAULT_HIKE_WINDOW) if cfg.public else None,
        "max_days_ahead": settings.MAX_DAYS_AHEAD if cfg.public else None,
        "calendar_days": settings.CALENDAR_DAYS,
        "sample_calendar": not cfg.public and SAMPLE_CALENDAR.exists(),
        "agent_mode": agent_mode,
        "backends": backends,
        "scenarios": [s.__dict__ for s in scenarios],
    }


def osm_url(trail_id: str) -> str | None:
    """The trail's page on openstreetmap.org (ids look like osm:way:123 or osm:relation:45)."""
    kind, _, number = trail_id.removeprefix("osm:").partition(":")
    return f"https://www.openstreetmap.org/{kind}/{number}" if kind in ("way", "relation") and number.isdigit() else None


def _trail(s: ScoutState, trail_id: str) -> dict | None:
    """A trail as the page shows it, with its time at the plan's pace (running or walking)."""
    t = next((t for t in s.trails if t.trail_id == trail_id), None)
    return None if t is None else t.model_dump() | {"est_minutes": scoring.estimate_minutes(t, s.activity),
                                                     "url": osm_url(t.trail_id)}


def _more(s: ScoutState) -> list[dict]:
    """The next best trails after the pick and its alternatives, so a visitor sees a few choices."""
    shown = {s.pick.trail_id, *s.pick.alternatives}
    room = SUGGESTIONS - 1 - len([a for a in s.pick.alternatives if _trail(s, a)])
    rows = [r for r in ranking(s) if r["trail_id"] not in shown][:max(0, room)]
    return [_trail(s, r["trail_id"]) | {"score": r["score"]} for r in rows]


def _result(s: ScoutState) -> dict:
    picked = s.pick is not None and s.path != "no_fit"
    return {
        "day": s.day,
        "activity": s.activity,
        "path": s.path,
        "backend": s.backend,
        "planner": planner_label(s, plain=True),     # the page doesn't name the models
        "location_label": s.location_label,
        "window": s.window.model_dump() if s.window else None,
        "weather": s.weather.model_dump() if s.weather else None,
        "load": s.load.model_dump(exclude={"last_runs"}) if s.load else None,
        "target": s.target.model_dump() if s.target else None,
        "conditions": s.conditions.model_dump() if s.conditions else None,
        "pick": (_trail(s, s.pick.trail_id) | {"reasons": s.pick.reasons}) if picked else None,
        "alternatives": [a for a in (_trail(s, i) for i in s.pick.alternatives) if a] if picked else [],
        "more": _more(s) if picked else [],
        "calendar": s.busy is not None and not (s.asked.start and s.asked.end),   # the calendar set the window
        "brief": s.brief,
        "notes": s.notes,
        "no_trails": s.no_trails,
        "asked": s.asked.model_dump(exclude_none=True),
        "token_usage": s.token_usage,
        "report": format_report(s, plain=True),
        "tree": build_tree(s) if s.window else None,
    }


@lru_cache(maxsize=256)
def _places(q: str) -> tuple[dict, ...]:
    return tuple(location.search(q))


@app.get("/api/places")
def places(request: Request, q: str = "") -> dict:
    """Suggestions for the Where field, from the Open-Meteo geocoding API (cached)."""
    cfg = settings.load()
    if cfg.public:
        _limit(LOOKUP_LIMIT, request, cfg, "place searches")
    q = " ".join(q.split())[:80]
    try:
        return {"places": list(_places(q.lower()))}
    except Exception as exc:  # network trouble: the field still takes free text
        return {"places": [], "error": f"Place search is unavailable ({type(exc).__name__})."}


def _check_public(req: PlanRequest, cfg: settings.Settings) -> None:
    """What the public site refuses before a plan starts."""
    if req.backend == "qwen":
        raise HTTPException(status_code=400, detail="Local Qwen isn't available on this site.")
    if req.backend == "hosted":
        if not _agent_mode(cfg)["available"]:
            raise HTTPException(status_code=400, detail="Agent mode isn't switched on for this site.")
        if cfg.passphrase and not (req.passphrase and hmac.compare_digest(req.passphrase.encode(),
                                                                          cfg.passphrase.encode())):
            raise HTTPException(status_code=403, detail="That passphrase isn't right.")
    if req.backend == "replay":
        raise HTTPException(status_code=400, detail="This site has no recorded demos. Turn agent mode on or off instead.")
    if not (req.near or "").strip() and not req.offline:
        raise HTTPException(status_code=400, detail="Choose a place first (or Demo data).")
    if req.day is not None:
        # The server runs on UTC, so a visitor's today can be the server's yesterday or tomorrow.
        today = date.today()
        first, last = today - timedelta(days=1), today + timedelta(days=settings.MAX_DAYS_AHEAD + 1)
        if not first <= req.day <= last:
            raise HTTPException(status_code=400, detail=(
                f"Pick a day from {first} to {last}: the forecast only reaches about a week ahead."))


def _visitor_runs(runs: list[VisitorRun], day: date) -> list[RunRecord]:
    """The visitor's own runs and hikes from their browser: up to 60 days before the plan day. Not stored."""
    first = day - timedelta(days=settings.RUN_HISTORY_DAYS)
    return [RunRecord(date=r.date.isoformat(), trail_id=r.trail_id, trail_name=r.trail_name,
                      km=r.km, minutes=r.minutes, effort=r.effort, activity=r.activity)
            for r in runs if first <= r.date < day]


@app.post("/api/plan", status_code=202)
def plan(req: PlanRequest, request: Request) -> dict:
    cfg = settings.load()
    if req.backend is None:
        req = req.model_copy(update={"backend": _default_backend(cfg)})
    if cfg.public:
        _limit(PLAN_LIMIT, request, cfg, "plans")
        _check_public(req, cfg)
    near = (req.near or "").strip() or None
    asked = RunRequest(activity=req.activity, effort=req.effort, minutes=req.minutes, km=req.km,
                       start=req.start, end=req.end, difficulty=req.difficulty, shape=req.shape,
                       surroundings=req.surroundings)
    busy = None if req.busy is None else [b.model_dump() for b in req.busy]
    day, error = check_backend(req.backend, req.day, near, asked, public=cfg.public,
                               busy=busy)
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
    if cfg.public and req.backend == "hosted":
        _limit(AGENT_LIMIT, request, cfg, "agent-mode plans")
        if not HOSTED.take(cfg.agent_daily_cap):
            raise HTTPException(status_code=429, detail=(
                "Today's agent-mode plans are used up. Turn agent mode off for the rules, or come back tomorrow."))
    runs = _visitor_runs(req.runs, day) if cfg.public else None

    def work() -> dict:
        return _result(run_plan(day=day, near=near, radius_km=req.radius_km, offline=req.offline,
                                backend=req.backend, verbose=False, asked=asked,
                                public=cfg.public, runs=runs, busy=busy))

    kind = {"hosted": "hosted", "qwen": "local"}.get(req.backend, "fast")
    try:
        job = JOBS.submit(kind, work)
    except Busy:
        raise HTTPException(status_code=503, detail="TrailScout is busy right now. Try again in a minute.",
                            headers={"Retry-After": "30"})
    return {"job": job.id, "status": job.status, "position": JOBS.position(job)}


@app.post("/api/calendar")
def calendar(req: CalendarRequest, request: Request) -> dict:
    """Busy mornings for the next two weeks from a calendar file. The page has already
    removed titles, places, notes and people; the times are read here and not kept."""
    cfg = settings.load()
    if cfg.public:
        _limit(CALENDAR_LIMIT, request, cfg, "calendar imports")
    today = date.today()
    first = req.first if req.first and abs((req.first - today).days) <= 1 else today
    try:
        busy = ics.busy_mornings(req.ics, req.tz, first, settings.CALENDAR_DAYS)
    except ics.CalendarError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"first": first.isoformat(), "days": settings.CALENDAR_DAYS, "busy": busy,
            "count": sum(len(times) for times in busy.values())}


@app.get("/api/sample-calendar")
def sample_calendar() -> PlainTextResponse:
    """The made-up calendar, for trying calendar import on your own computer. The page
    imports it like a file you picked. Not on the public site."""
    if settings.load().public or not SAMPLE_CALENDAR.exists():
        raise HTTPException(status_code=404, detail="No sample calendar here.")
    return PlainTextResponse(SAMPLE_CALENDAR.read_text(), media_type="text/calendar")


@app.get("/api/plan/{job_id}")
async def plan_status(job_id: str) -> dict:
    job = JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="That plan has expired. Plan again.")
    out = {"job": job.id, "status": job.status, "elapsed_s": round((job.finished or time.time()) - job.created)}
    if job.status == "queued":
        out["position"] = JOBS.position(job)
    elif job.status == "running":
        out["stage"] = job.tracker.stage
    elif job.status == "done":
        out["result"] = job.result
    elif job.status == "error":
        out["error"] = job.error
    return out


@app.post("/api/plan/{job_id}/stop")
def stop_plan(job_id: str) -> dict:
    """Stop a plan the runner no longer wants. The id is the secret: only the page that
    started the plan knows it."""
    job = JOBS.stop(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="That plan has expired.")
    return {"job": job.id, "status": "stopping" if job.status == "running" else job.status}


@app.post("/api/log")
def log_run(req: LogRequest, request: Request) -> dict:
    from ..providers.trails import cached_trails

    cfg = settings.load()
    if cfg.public:
        _limit(LOOKUP_LIMIT, request, cfg, "requests")
    wanted = req.trail.strip().lower()
    known = tools.get_demo_trails() + cached_trails()
    trail = next((t for t in known if wanted in (t.trail_id.lower(), t.name.lower())), None)
    # Unless given, the distance is the trail's share for that time at the activity's own pace.
    km = req.km if req.km is not None else (
        round(trail.length_km * req.minutes / max(scoring.estimate_minutes(trail, req.activity), 1), 1)
        if trail else 0.0)
    run = RunRecord(date=(req.day or date.today()).isoformat(),
                    trail_id=trail.trail_id if trail else tools.custom_trail_id(req.trail),
                    trail_name=trail.name if trail else req.trail.strip(),
                    km=km, minutes=req.minutes, effort=req.effort, notes=req.notes, activity=req.activity)
    hike = " hike" if run.activity == "hike" else ""
    summary = f"{run.trail_name}: {run.minutes} min, {run.km} km, {run.effort}{hike} on {run.date}"
    if cfg.public:   # the browser keeps it; the server stores nothing
        return {"run": run.model_dump(), "message": f"Saved in this browser: {summary}.",
                "known_trail": trail is not None}
    try:
        runlog.append_run(run)
    except ValueError as exc:   # the file isn't a run log; it is left as it was
        raise HTTPException(409, str(exc)) from None
    return {"message": f"Logged {summary}.", "known_trail": trail is not None}
