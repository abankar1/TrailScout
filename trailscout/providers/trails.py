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
9 KB a place); past the cap the places used least recently are dropped first. Overpass is
slow (often 30-60 s) and asks clients to be gentle: the servers are asked one at a time,
and the next one only when the current one fails or hasn't answered in HEDGE_AFTER_S.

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
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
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
RETRY_STATUS = {429, 502, 503, 504}
BACKOFF_S = (5, 15)
HEDGE_AFTER_S = 10.0               # a server this slow is often just queueing: ask the next one too
ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
ROOT = Path(__file__).resolve().parents[2]
DAY_S = 24 * 3600
CACHE_TTL_S = 182 * DAY_S          # trails barely change: keep a place's trails 6 months
EMPTY_CACHE_TTL_S = 30 * DAY_S     # "no trails here" is re-checked after 30 days, as new trails get mapped
DEFAULT_CACHE_MAX_MB = 100.0
WIDER_RADII_KM = (15.0, 30.0)      # tried in turn when nothing is mapped within the asked radius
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
    """A server answered, but not with data: an error page, or a query that timed out."""


def overpass_json(r: httpx.Response) -> dict:
    """The answer's data. Overpass reports some failures with status 200: an HTML error
    page, or JSON whose remark says the query timed out (with no or partial elements).
    Neither may be taken, or cached, as "no trails here"."""
    try:
        data = r.json()
    except ValueError:
        raise OverpassError("not JSON (an error page)") from None
    remark = str(data.get("remark") or "")
    if "error" in remark.lower() or "timed out" in remark.lower():
        raise OverpassError(remark[:120])
    return data


def ask_overpass(url: str, query: str, sleep=time.sleep) -> dict:
    """One server, backing off when it is busy (429/502/503/504) or unreachable."""
    last: Exception | None = None
    for attempt in range(len(BACKOFF_S) + 1):
        try:
            with http.client(timeout=httpx.Timeout(100.0, connect=10.0)) as c:
                r = c.post(url, data={"data": query})
            if r.status_code in RETRY_STATUS:
                raise httpx.HTTPStatusError(f"{r.status_code} busy", request=r.request, response=r)
            r.raise_for_status()
            return overpass_json(r)
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            last = exc
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status is not None and status not in RETRY_STATUS:
                raise  # a real error from this server
            if attempt < len(BACKOFF_S):
                sleep(BACKOFF_S[attempt])
    raise last or OverpassError("no answer")


def fetch_overpass(box: tuple[float, float, float, float], sleep=time.sleep) -> dict:
    """Ask the servers in turn: the next one starts when the last has failed, or has been
    quiet for HEDGE_AFTER_S. The first good answer wins; a slower request still running
    is left to finish in the background. While waiting, a stopped plan ends at once."""
    from .. import progress

    query = overpass_query(box)
    urls = iter(OVERPASS_URLS)
    pool = ThreadPoolExecutor(max(1, len(OVERPASS_URLS)), thread_name_prefix="overpass")
    pending: set = set()
    last: Exception | None = None

    def ask_next() -> None:
        url = next(urls, None)
        if url:
            pending.add(pool.submit(ask_overpass, url, query, sleep))

    try:
        ask_next()
        quiet = 0.0
        while pending:
            done, _ = wait(pending, timeout=1.0, return_when=FIRST_COMPLETED)
            progress.step()
            for future in done:
                pending.discard(future)
                try:
                    return future.result()
                except (httpx.HTTPError, OverpassError) as exc:
                    last = exc
            quiet += 1.0
            if done or quiet >= HEDGE_AFTER_S:     # a server failed, or the ones asked are slow
                ask_next()
                quiet = 0.0
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    raise last or RuntimeError("no Overpass endpoint configured")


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
    """Like nearby_trails, but widen the search (15 km, then 30 km) when nothing is mapped.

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
