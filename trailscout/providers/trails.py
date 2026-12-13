"""Trails near you from OpenStreetMap, via the Overpass API (free, no key).

One Overpass query returns named paths, tracks and footways plus hiking,
foot and running route relations in a box around you, and the wood/forest
polygons in the same box. From those, plain Python works out:
  length       from the geometry; loops count once, everything else out and back
  surroundings share of the trail inside wood or forest: shaded, mixed or exposed
  difficulty   OSM sac_scale if tagged, otherwise climb per km from the
               Open-Meteo elevation API
Results are cached per rounded location (about 1 km) and radius in data/cache/ (gitignored):
trails barely change, so a place's trails are kept 6 months, and "no trails here" 30 days.
The cache is capped (TRAIL_SCOUT_CACHE_MAX_MB, default 100 MB, at most 40 trails or about
9 KB a place); past the cap the places used least recently are dropped first.

Overpass is slow (often 30-60 s), and overpass-api.de bans scripts that break its rules:
one query at a time, at least 30 s after a 429 before the next, and as few calls as
possible. So this module sends each server at most one query at a time; after a 429 leaves
it alone for at least 30 s (or as long as it asks); retries a server at capacity (502, 503,
504) after 5, 10 and 20 s, as its error page asks; gives a ban a day; joins an identical
query already on its way instead of sending it twice; and widens a search only once. The
servers are asked in turn: the next one when the last fails, or hasn't answered in
HEDGE_AFTER_S.

data/trail_prefs.csv (optional) lets you block trails or mark favorites:
    trail,status,note
    Mesa Trail,favorite,
    osm:way:12345,block,runs along a road

Usage:
    from trailscout.providers.trails import nearby_trails
    trails, source = nearby_trails(location, radius_km=10)
"""

from __future__ import annotations

import csv
import json
import math
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path

import httpx

from ..models import Trail
from . import http
from .location import Location

OVERPASS_URLS = [u.strip() for u in os.environ.get(
    "TRAIL_SCOUT_OVERPASS_URL",
    "https://overpass-api.de/api/interpreter,https://overpass.private.coffee/api/interpreter,"
    "https://overpass.kumi.systems/api/interpreter",
).split(",") if u.strip()]
RATE_LIMITED_STATUS = {429}          # too many queries from this address
AT_CAPACITY_STATUS = {502, 503, 504} # the server is full for everyone: retry with growing waits
BANNED_STATUS = {403, 406}           # refused outright (406: a banned user agent)
BUSY_REST_S = 30.0                   # overpass-api.de: after a 429, wait at least 30 s
CAPACITY_BACKOFF_S = (5.0, 10.0, 20.0)   # "wait a short interval, then retry ... double the wait"
BANNED_REST_S = 24 * 3600.0          # a server that has banned this client is tried again a day later
HEDGE_AFTER_S = 10.0                 # a server this slow is often just queueing: ask the next one too
ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
ROOT = Path(__file__).resolve().parents[2]
DAY_S = 24 * 3600
CACHE_TTL_S = 182 * DAY_S          # trails barely change: keep a place's trails 6 months
EMPTY_CACHE_TTL_S = 30 * DAY_S     # "no trails here" is re-checked after 30 days, as new trails get mapped
DEFAULT_CACHE_MAX_MB = 100.0
WIDER_RADII_KM = (15.0,)           # tried when nothing is mapped within the asked radius (once: each try is a heavy query)
MAX_TRAILS = 40
MIN_ONE_WAY_KM = 0.8
MAX_RUN_KM = 30.0

TRAIL_WORDS = ("trail", "path", "loop", "greenway", "creek", "canyon", "ridge", "mesa", "route", "way")
SKIP_WORDS = ("mall", "climbing", "parking", "driveway", "sidewalk", "access road", "crosswalk")
UNPAVED = {"ground", "dirt", "gravel", "fine_gravel", "compacted", "earth", "grass", "mud", "sand",
           "rock", "pebblestone", "woodchips", "unpaved"}
SAC_DIFFICULTY = {"hiking": "Easy", "mountain_hiking": "Moderate"}


def cache_dir() -> Path:
    return Path(os.environ.get("TRAIL_SCOUT_CACHE_DIR", ROOT / "data" / "cache"))


def prefs_path() -> Path:
    return Path(os.environ.get("TRAIL_SCOUT_PREFS", ROOT / "data" / "trail_prefs.csv"))


# ---------- geometry helpers ----------

def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def line_km(points: list[tuple[float, float]]) -> float:
    return sum(haversine_km(points[i], points[i + 1]) for i in range(len(points) - 1))


def bbox(loc: Location, radius_km: float) -> tuple[float, float, float, float]:
    dlat = radius_km / 111.0
    dlon = radius_km / (111.0 * max(0.1, math.cos(math.radians(loc.lat))))
    return (round(loc.lat - dlat, 4), round(loc.lon - dlon, 4), round(loc.lat + dlat, 4), round(loc.lon + dlon, 4))


def point_in_ring(pt: tuple[float, float], ring: list[tuple[float, float]]) -> bool:
    lat, lon = pt
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        yi, xi = ring[i]
        yj, xj = ring[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def sample(points: list, n: int) -> list:
    if len(points) <= n:
        return list(points)
    step = (len(points) - 1) / (n - 1)
    return [points[round(i * step)] for i in range(n)]


# ---------- Overpass ----------

def overpass_query(box: tuple[float, float, float, float]) -> str:
    b = ",".join(str(v) for v in box)
    return f"""[out:json][timeout:90];
(
  way["highway"~"^(path|footway|track|bridleway)$"]["name"]["access"!~"^(private|no)$"]["foot"!~"^(no|private)$"]({b});
  relation["route"~"^(hiking|foot|running)$"]({b});
);
out tags geom;
(
  way["natural"="wood"]({b});
  way["landuse"="forest"]({b});
  relation["natural"="wood"]({b});
  relation["landuse"="forest"]({b});
);
out geom;"""


class OverpassError(Exception):
    """A server answered, but not with data: an error page, a ban, a query that timed out,
    or a server this process mustn't ask right now."""


class OverpassBanned(OverpassError):
    """The server has banned this client."""


def overpass_json(r: httpx.Response) -> dict:
    """The answer's data. Overpass reports some failures with status 200: an HTML error
    page, JSON with an "error" and no elements (a server that has banned this client
    answers so, at once), or JSON whose remark says the query timed out (with no or partial
    elements). None may be taken, or cached, as "no trails here"."""
    try:
        data = r.json()
    except ValueError:
        raise OverpassError("not JSON (an error page)") from None
    if not isinstance(data, dict) or "elements" not in data:
        error = str((data.get("error") if isinstance(data, dict) else None) or "no elements in the answer")
        raise (OverpassBanned if "banned" in error.lower() else OverpassError)(error[:160])
    remark = str(data.get("remark") or "")
    if "error" in remark.lower() or "timed out" in remark.lower():
        raise OverpassError(remark[:120])
    return data


# What this process has asked of each server, shared by every plan in it.
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="overpass")
_state = threading.Lock()
_server_locks: dict[str, threading.Lock] = {}     # one query at a time per server
_resting_until: dict[str, float] = {}             # url -> time.monotonic() it may be asked again
_in_flight: dict[tuple[str, str], "_Query"] = {}  # (url, query) -> the request plans are waiting on


_sleep = time.sleep   # the waits between retries (tests replace it)


class _Query:
    """One query at one server, shared by every plan that wants its answer."""

    def __init__(self, url: str, query: str):
        self.url, self.query = url, query
        self.waiters = 0
        self.future: Future | None = None


def reset_servers() -> None:
    """Forget which servers are resting and which queries are on their way (for tests)."""
    with _state:
        _resting_until.clear()
        _in_flight.clear()


def resting(url: str) -> float:
    """Seconds until this server may be asked again; 0 when it may be asked now."""
    with _state:
        return max(0.0, _resting_until.get(url, 0.0) - time.monotonic())


def _rest(url: str, seconds: float) -> None:
    with _state:
        _resting_until[url] = max(_resting_until.get(url, 0.0), time.monotonic() + seconds)


def _retry_after(r: httpx.Response) -> float:
    value = r.headers.get("retry-after", "").strip()
    return float(value) if value.isdigit() else 0.0


def ask_overpass(url: str, query: str, wanted=lambda: True, sleep=time.sleep) -> dict:
    """Ask one server, never while another query from this process is on its way to it.

    - At capacity (502, 503, 504): ask again after CAPACITY_BACKOFF_S, then give up.
    - Rate-limited (429) or no answer: rest the server for BUSY_REST_S, or its Retry-After
      when longer, and give up. Banned: rest it for BANNED_REST_S.
    The query is dropped unsent if, before a try, `wanted()` says nobody waits for it any more."""
    with _state:
        lock = _server_locks.setdefault(url, threading.Lock())
    with lock:
        for attempt in range(len(CAPACITY_BACKOFF_S) + 1):
            if not wanted():
                raise OverpassError("not needed any more")
            wait_s = resting(url)
            if wait_s:
                raise OverpassError(f"resting for {wait_s:.0f} s after a busy answer")
            try:
                with http.client(timeout=httpx.Timeout(100.0, connect=10.0)) as c:
                    r = c.post(url, data={"data": query})
            except httpx.TransportError:
                _rest(url, BUSY_REST_S)
                raise
            if r.status_code in AT_CAPACITY_STATUS and attempt < len(CAPACITY_BACKOFF_S):
                sleep(CAPACITY_BACKOFF_S[attempt])
                continue
            if r.status_code in RATE_LIMITED_STATUS | AT_CAPACITY_STATUS:
                _rest(url, max(BUSY_REST_S, _retry_after(r)))
                raise httpx.HTTPStatusError(f"{r.status_code} busy", request=r.request, response=r)
            if r.status_code in BANNED_STATUS:
                _rest(url, BANNED_REST_S)
            r.raise_for_status()
            try:
                return overpass_json(r)
            except OverpassBanned:
                _rest(url, BANNED_REST_S)
                raise
        raise OverpassError("no answer")   # not reached: the last try returns or raises


def _join(url: str, query: str) -> _Query:
    """The request for this query at this server: the one already on its way, or a new one."""
    with _state:
        q = _in_flight.get((url, query))
        if q is None:
            q = _in_flight[(url, query)] = _Query(url, query)
            q.future = _POOL.submit(_run, q)
        q.waiters += 1
        return q


def _leave(q: _Query) -> None:
    with _state:
        q.waiters -= 1


def _run(q: _Query) -> dict:
    try:
        return ask_overpass(q.url, q.query, wanted=lambda: q.waiters > 0, sleep=_sleep)
    finally:
        with _state:
            if _in_flight.get((q.url, q.query)) is q:
                del _in_flight[(q.url, q.query)]


def fetch_overpass(box: tuple[float, float, float, float]) -> dict:
    """Ask the servers in turn, skipping any that is resting: the next one starts when the
    last has failed, or has been quiet for HEDGE_AFTER_S. The first good answer wins. A
    request already sent is left to finish (a plan that asks the same again joins it), and
    one still waiting for its server is dropped. While waiting, a stopped plan ends at once."""
    from .. import progress

    query = overpass_query(box)
    urls = iter(OVERPASS_URLS)
    joined: list[_Query] = []
    pending: dict[Future, _Query] = {}
    last: Exception | None = None

    def ask_next() -> None:
        nonlocal last
        for url in urls:
            wait_s = resting(url)
            if wait_s:
                last = OverpassError(f"{url.split('/')[2]} is resting for {wait_s:.0f} s")
                continue
            q = _join(url, query)
            joined.append(q)
            pending[q.future] = q
            return

    try:
        ask_next()
        quiet = 0.0
        while pending:
            done, _ = wait(pending, timeout=1.0, return_when=FIRST_COMPLETED)
            progress.step()
            for future in done:
                pending.pop(future)
                try:
                    return future.result()
                except (httpx.HTTPError, OverpassError) as exc:
                    last = exc
            quiet += 1.0
            if done or quiet >= HEDGE_AFTER_S:     # a server failed, or the ones asked are slow
                ask_next()
                quiet = 0.0
    finally:
        for q in joined:
            _leave(q)
    raise last or OverpassError("no Overpass server configured")


def _pts(geometry: list[dict] | None) -> list[tuple[float, float]]:
    return [(g["lat"], g["lon"]) for g in (geometry or []) if g]


def forest_rings(elements: list[dict]) -> list[tuple[tuple[float, float, float, float], list]]:
    rings = []
    for e in elements:
        tags = e.get("tags", {})
        if tags.get("natural") != "wood" and tags.get("landuse") != "forest":
            continue
        candidates = [_pts(e.get("geometry"))] if e["type"] == "way" else [
            _pts(m.get("geometry")) for m in e.get("members", []) if m.get("role") in ("outer", "")
        ]
        for ring in candidates:
            if len(ring) >= 4 and ring[0] == ring[-1]:
                lats, lons = [p[0] for p in ring], [p[1] for p in ring]
                rings.append(((min(lats), min(lons), max(lats), max(lons)), ring))
    return rings


def _in_forest(pt, rings) -> bool:
    for (s, w, n, e), ring in rings:
        if s <= pt[0] <= n and w <= pt[1] <= e and point_in_ring(pt, ring):
            return True
    return False


def _is_trail(name: str, highway: str | None, surface: str | None) -> bool:
    low = name.lower()
    if any(w in low for w in SKIP_WORDS):
        return False
    if highway == "footway":
        return (surface in UNPAVED) or any(w in low for w in TRAIL_WORDS)
    return True


def build_trails(data: dict, loc: Location, radius_km: float) -> list[dict]:
    """Group raw OSM elements into trail candidates (without difficulty from elevation yet)."""
    elements = data.get("elements", [])
    rings = forest_rings(elements)
    groups: dict[str, dict] = {}

    for e in elements:
        tags = e.get("tags", {})
        name = tags.get("name")
        if not name or tags.get("natural") == "wood" or tags.get("landuse") == "forest":
            continue
        if e["type"] == "relation":
            segs = [_pts(m.get("geometry")) for m in e.get("members", []) if m.get("type") == "way"]
            key = f"rel:{e['id']}"
            groups[key] = {"id": f"osm:relation:{e['id']}", "name": name, "segments": [s for s in segs if len(s) > 1],
                           "surfaces": [tags.get("surface")], "sac": [tags.get("sac_scale")], "route": True}
        elif e["type"] == "way":
            if not _is_trail(name, tags.get("highway"), tags.get("surface")):
                continue
            key = f"name:{name.lower()}"
            g = groups.setdefault(key, {"id": f"osm:way:{e['id']}", "name": name, "segments": [],
                                        "surfaces": [], "sac": [], "route": False})
            g["id"] = min(g["id"], f"osm:way:{e['id']}")
            pts = _pts(e.get("geometry"))
            if len(pts) > 1:
                g["segments"].append(pts)
            g["surfaces"].append(tags.get("surface"))
            g["sac"].append(tags.get("sac_scale"))

    home = (loc.lat, loc.lon)
    out = []
    for g in groups.values():
        segs = g["segments"]
        if not segs:
            continue
        one_way = sum(line_km(s) for s in segs)
        if one_way < MIN_ONE_WAY_KM:
            continue
        all_pts = [p for s in segs for p in s]
        dist = min(haversine_km(home, p) for p in all_pts)
        if dist > radius_km:
            continue
        closed = any(s[0] == s[-1] for s in segs) or "loop" in g["name"].lower()
        run_km = one_way if closed else min(2 * one_way, MAX_RUN_KM)
        probe = sample(all_pts, 30)
        shade = sum(_in_forest(p, rings) for p in probe) / len(probe)
        surroundings = "shaded" if shade >= 0.6 else "exposed" if shade <= 0.2 else "mixed"
        surfaces = [s for s in g["surfaces"] if s]
        surface = max(set(surfaces), key=surfaces.count) if surfaces else None
        sacs = [s for s in g["sac"] if s]
        difficulty = None
        if sacs:
            difficulty = "Strenuous" if any(s not in SAC_DIFFICULTY for s in sacs) else \
                ("Moderate" if "mountain_hiking" in sacs else "Easy")
        longest = sorted(segs, key=line_km, reverse=True)[:3]
        out.append({
            "trail_id": g["id"], "name": g["name"], "length_km": round(run_km, 1),
            "one_way_km": round(one_way, 2), "surroundings": surroundings, "surface": surface,
            "shape": "loop" if closed else "out-and-back", "distance_km": round(dist, 1),
            "difficulty": difficulty,
            "elevation_probe": [sample(s, 6) for s in longest],
        })
    out.sort(key=lambda t: t["distance_km"])
    return out[:MAX_TRAILS]


# ---------- elevation ----------

def fetch_elevations(points: list[tuple[float, float]]) -> list[float]:
    elevations: list[float] = []
    with http.client(timeout=30) as c:
        for i in range(0, len(points), 100):
            chunk = points[i:i + 100]
            r = c.get(ELEVATION_URL, params={
                "latitude": ",".join(f"{p[0]:.5f}" for p in chunk),
                "longitude": ",".join(f"{p[1]:.5f}" for p in chunk),
            })
            r.raise_for_status()
            elevations.extend(r.json()["elevation"])
    return elevations


def add_difficulty(trails: list[dict]) -> None:
    """Fill difficulty from climb per km wherever OSM had no sac_scale."""
    todo = [t for t in trails if not t["difficulty"]]
    flat = [p for t in todo for seg in t["elevation_probe"] for p in seg]
    try:
        elev = iter(fetch_elevations(flat)) if flat else iter(())
        for t in todo:
            climb, km = 0.0, 0.0
            for seg in t["elevation_probe"]:
                heights = [next(elev) for _ in seg]
                climb += sum(max(0.0, heights[i + 1] - heights[i]) for i in range(len(heights) - 1))
                km += line_km(seg)
            per_km = climb / km if km else 0.0
            t["climb_m_per_km"] = round(per_km, 1)
            t["difficulty"] = "Easy" if per_km < 25 else "Moderate" if per_km < 60 else "Strenuous"
    except Exception:
        for t in todo:
            t["difficulty"] = "Moderate"
    for t in trails:
        t.pop("elevation_probe", None)


# ---------- prefs and the public entry point ----------

def read_prefs() -> dict[str, dict]:
    path = prefs_path()
    if not path.exists():
        return {}
    with path.open(newline="") as f:
        return {row["trail"].strip().lower(): row for row in csv.DictReader(f) if row.get("trail")}


def apply_prefs(trails: list[Trail]) -> list[Trail]:
    prefs = read_prefs()
    kept = []
    for t in trails:
        p = prefs.get(t.trail_id.lower()) or prefs.get(t.name.lower())
        status = (p or {}).get("status", "").strip().lower()
        if status == "block":
            continue
        if status == "favorite":
            t = t.model_copy(update={"favorite": True})
        kept.append(t)
    return kept


def _cache_file(loc: Location, radius_km: float) -> Path:
    return cache_dir() / f"trails-{loc.lat:.2f}_{loc.lon:.2f}-r{radius_km:g}.json"


_place_locks: dict[str, threading.Lock] = {}
_place_locks_guard = threading.Lock()


def _place_lock(path: Path) -> threading.Lock:
    """One lookup per cache file at a time: when two plans ask about the same new place,
    the second waits and reads the first one's cache instead of querying Overpass again."""
    with _place_locks_guard:
        return _place_locks.setdefault(str(path), threading.Lock())


def _write_atomically(path: Path, text: str) -> None:
    """Write a whole file or nothing, so a plan reading the cache never sees half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def nearby_trails(loc: Location, radius_km: float = 6.0, prefs: bool = True) -> tuple[list[Trail], str]:
    """Return (trails, source description). Uses the cache (6 months; 30 days for no trails) when it can.
    prefs=False ignores data/trail_prefs.csv (the public site never applies the owner's)."""
    path = _cache_file(loc, radius_km)
    with _place_lock(path):
        raw, source = _cached_or_fetched(loc, radius_km, path)
    return _to_trails(raw, prefs), source


def _cached_or_fetched(loc: Location, radius_km: float, path: Path) -> tuple[list[dict], str]:
    cached_on = time.strftime("%Y-%m-%d", time.localtime(path.stat().st_mtime)) if path.exists() else None
    cached = json.loads(path.read_text())["trails"] if path.exists() else None
    ttl = CACHE_TTL_S if cached else EMPTY_CACHE_TTL_S
    if cached is not None and time.time() - path.stat().st_mtime < ttl:
        _mark_used(path)
        raw = cached
        source = f"OpenStreetMap (cached {cached_on})"
    else:
        try:
            raw = build_trails(fetch_overpass(bbox(loc, radius_km)), loc, radius_km)
        except Exception:
            if not cached:
                raise
            _mark_used(path)
            return cached, f"OpenStreetMap (stale cache from {cached_on}; Overpass unavailable)"
        add_difficulty(raw)
        _write_atomically(path, json.dumps({"radius_km": radius_km, "trails": raw}, separators=(",", ":")))
        trim_cache(keep=path)
        source = "OpenStreetMap (fresh)"
    return raw, source


def cache_max_bytes() -> int:
    """The trail cache's cap: TRAIL_SCOUT_CACHE_MAX_MB (default 100)."""
    try:
        mb = float(os.environ.get("TRAIL_SCOUT_CACHE_MAX_MB") or DEFAULT_CACHE_MAX_MB)
    except ValueError:
        mb = DEFAULT_CACHE_MAX_MB
    return int(max(mb, 0) * 1024 * 1024)


def _mark_used(path: Path) -> None:
    """Record a cache hit in the file's access time; its modified time stays the day it was fetched."""
    try:
        os.utime(path, (time.time(), path.stat().st_mtime))
    except OSError:
        pass


_TRIMMING = threading.Lock()


def trim_cache(keep: Path | None = None) -> list[Path]:
    """Drop the places used least recently until the trail cache fits its cap. Never drops
    `keep` (the file just written). Returns the files removed."""
    limit = cache_max_bytes()
    removed: list[Path] = []
    with _TRIMMING:
        files = []
        for f in cache_dir().glob("trails-*.json"):
            try:
                st = f.stat()
            except OSError:
                continue
            files.append((st.st_atime, st.st_size, f))
        total = sum(size for _, size, _ in files)
        for _, size, f in sorted(files):
            if total <= limit:
                break
            if keep is not None and f == keep:
                continue
            f.unlink(missing_ok=True)
            total -= size
            removed.append(f)
    return removed


def trails_near(loc: Location, radius_km: float = 6.0, prefs: bool = True) -> tuple[list[Trail], str, float]:
    """Like nearby_trails, but widen the search once (to 15 km) when nothing is mapped.

    Returns (trails, source, radius actually used). An empty list means OpenStreetMap has
    no usable trails even at the widest radius.
    """
    from .. import progress

    radii = [radius_km] + [r for r in WIDER_RADII_KM if r > radius_km]
    source = "OpenStreetMap"
    for i, r in enumerate(radii):
        progress.step(f"Looking for trails within {r:g} km on OpenStreetMap" if i == 0 else
                      f"Nothing mapped within {radii[i - 1]:g} km, so looking within {r:g} km")
        trails, source = nearby_trails(loc, r, prefs)
        if trails:
            return trails, source, r
    return [], source, radii[-1]


def _to_trails(raw: list[dict], prefs: bool = True) -> list[Trail]:
    trails = [Trail(trail_id=t["trail_id"], name=t["name"], length_km=t["length_km"],
                    difficulty=t["difficulty"] or "Moderate", surroundings=t["surroundings"],
                    source="osm", distance_km=t["distance_km"], surface=t.get("surface"),
                    shape=t.get("shape")) for t in raw]
    return apply_prefs(trails) if prefs else trails


def cached_trails() -> list[Trail]:
    """Every trail in any cache file, for resolving names in `main.py log`."""
    found = []
    for f in sorted(cache_dir().glob("trails-*.json")):
        for t in json.loads(f.read_text()).get("trails", []):
            found.append(Trail(trail_id=t["trail_id"], name=t["name"], length_km=t["length_km"],
                               difficulty=t.get("difficulty") or "Moderate",
                               surroundings=t["surroundings"], source="osm"))
    return found
