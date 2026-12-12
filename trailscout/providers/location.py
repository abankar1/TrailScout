"""Resolve where "near you" is.

TRAIL_SCOUT_LOCATION (in config.json or a repo secret) or --near holds either
"lat,lon" or a place name such as "Boulder, CO". Coordinates are rounded to 2
decimals (about 1 km) before they reach any third-party API, and the label
shown in reports never contains coordinates.

Usage:
    from trailscout.providers.location import resolve
    resolve("Boulder, CO")        # geocoded with the Open-Meteo geocoding API
    resolve("40.015,-105.271")    # used as-is, rounded
    search("boul")                # place suggestions for the web UI's Where field
"""

from __future__ import annotations

import re

from pydantic import BaseModel

from . import http

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_COORDS = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)\s*$")

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
    "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}


class Location(BaseModel):
    lat: float
    lon: float
    label: str
    timezone: str | None = None


def resolve(text: str) -> Location:
    m = _COORDS.match(text)
    if m:
        lat, lon = round(float(m.group(1)), 2), round(float(m.group(2)), 2)
        return Location(lat=lat, lon=lon, label="your saved location")
    return geocode(text)


def _lookup(name: str, count: int = 10) -> list[dict]:
    with http.client(timeout=20) as c:
        r = c.get(GEOCODE_URL, params={"name": name, "count": count, "language": "en", "format": "json"})
        r.raise_for_status()
    return r.json().get("results") or []


def _matches(res: dict, qualifier: str) -> bool:
    """Does a result fit what follows the comma: a state, its abbreviation, a country or code?"""
    q = qualifier.strip().lower()
    if not q:
        return False
    wanted = {q, US_STATES.get(qualifier.strip().upper(), "").lower()} - {""}
    fields = {str(res.get(k, "")).lower() for k in ("admin1", "country", "country_code")}
    return bool(wanted & fields) or any(f.startswith(q) for f in fields if len(q) >= 3)


def _region(res: dict) -> str:
    return res.get("admin1") or res.get("country") or ""


def search(text: str, count: int = 8) -> list[dict]:
    """Places matching what the user typed so far, for picking from a list.

    Each has a `value` that resolve() maps back to the same place ("Boulder, Colorado"),
    and a fuller `label` to show ("Boulder, Colorado, United States"). Coordinates are
    rounded like everywhere else and are not part of the value or the label.
    """
    name, _, qualifier = (p.strip() for p in text.partition(","))
    if len(name) < 2 or _COORDS.match(text):
        return []
    results = _lookup(name, count=20)
    if qualifier:  # "Springfield, IL" puts Illinois first; the rest keep the API's order
        results.sort(key=lambda res: not _matches(res, qualifier))
    places, seen = [], set()
    for res in results:
        value = ", ".join(p for p in (res.get("name"), _region(res)) if p)
        if value in seen:
            continue
        seen.add(value)
        detail = ", ".join(p for p in (res.get("admin1"), res.get("country")) if p)
        places.append({"value": value, "name": res.get("name", ""), "detail": detail,
                       "label": ", ".join(p for p in (res.get("name"), detail) if p),
                       "country_code": res.get("country_code", "")})
        if len(places) == count:
            break
    return places


def geocode(text: str) -> Location:
    name, _, qualifier = (p.strip() for p in text.partition(","))
    results = _lookup(name)
    if not results:
        raise LookupError(f"no place found for {text!r}")
    best = next((res for res in results if _matches(res, qualifier)), results[0])
    label = ", ".join(p for p in (best.get("name"), _region(best)) if p)
    return Location(lat=round(best["latitude"], 2), lon=round(best["longitude"], 2),
                    label=label, timezone=best.get("timezone"))
