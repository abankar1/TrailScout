"""Resolve where "near you" is.

TRAIL_SCOUT_LOCATION (in .env or a repo secret) or --near holds either
"lat,lon" or a place name such as "Boulder, CO". Coordinates are rounded to 2
decimals (about 1 km) before they reach any third-party API, and the label
shown in reports never contains coordinates.

Usage:
    from trail_scout.providers.location import resolve
    resolve("Boulder, CO")        # geocoded with the Open-Meteo geocoding API
    resolve("40.015,-105.271")    # used as-is, rounded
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


def geocode(text: str) -> Location:
    name, _, qualifier = (p.strip() for p in text.partition(","))
    with http.client(timeout=20) as c:
        r = c.get(GEOCODE_URL, params={"name": name, "count": 10, "language": "en", "format": "json"})
        r.raise_for_status()
    results = r.json().get("results") or []
    if not results:
        raise LookupError(f"no place found for {text!r}")
    best = results[0]
    if qualifier:
        q = qualifier.lower()
        wanted = {q, US_STATES.get(qualifier.upper(), "").lower()} - {""}
        for res in results:
            fields = {str(res.get(k, "")).lower() for k in ("admin1", "country", "country_code")}
            if wanted & fields:
                best = res
                break
    label = ", ".join(p for p in (best.get("name"), best.get("admin1") or best.get("country")) if p)
    return Location(lat=round(best["latitude"], 2), lon=round(best["longitude"], 2),
                    label=label, timezone=best.get("timezone"))
