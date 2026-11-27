"""Weather for the run window from Open-Meteo (free, no key).

One forecast call covers the two days before the run (for recent rain), the
run window itself (hourly), and sunrise. A second call gets the US AQI. Both
are reduced to a WeatherSummary; the old Sunny/Shaded/Cloudy condition comes
from average cloud cover so the rules path keeps working.

Usage:
    from trail_scout.providers.weather import open_meteo_summary
    open_meteo_summary(location, date(2026, 12, 5), window)
"""

from __future__ import annotations

from datetime import date, timedelta

from ..models import WeatherSummary, Window
from . import http
from .location import Location

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
HOURLY = ("temperature_2m,apparent_temperature,precipitation_probability,precipitation,"
          "wind_speed_10m,uv_index,cloud_cover,is_day")


def _condition(cloud_cover_avg: float | None) -> str:
    if cloud_cover_avg is None:
        return "Shaded"
    if cloud_cover_avg < 35:
        return "Sunny"
    if cloud_cover_avg > 70:
        return "Cloudy"
    return "Shaded"


def _window_hours(times: list[str], day: date, window: Window) -> list[int]:
    """Indexes of hourly slots that overlap the run window on `day`."""
    start_h = int(window.start[:2])
    end_h = int(window.end[:2]) if window.end[3:] == "00" else int(window.end[:2]) + 1
    prefix = day.isoformat()
    return [i for i, t in enumerate(times) if t.startswith(prefix) and start_h <= int(t[11:13]) < max(end_h, start_h + 1)]


def _vals(series: list, idx: list[int]) -> list[float]:
    return [series[i] for i in idx if series[i] is not None]


def open_meteo_summary(loc: Location, day: date, window: Window) -> WeatherSummary:
    params = {
        "latitude": loc.lat, "longitude": loc.lon, "hourly": HOURLY,
        "daily": "sunrise,sunset", "timezone": "auto",
        "start_date": (day - timedelta(days=2)).isoformat(), "end_date": day.isoformat(),
    }
    with http.client(timeout=30) as c:
        r = c.get(FORECAST_URL, params=params)
        r.raise_for_status()
        fc = r.json()
        aqi = None
        try:
            a = c.get(AIR_URL, params={"latitude": loc.lat, "longitude": loc.lon, "hourly": "us_aqi",
                                       "timezone": "auto", "start_date": day.isoformat(),
                                       "end_date": day.isoformat()})
            a.raise_for_status()
            air = a.json()["hourly"]
            idx = _window_hours(air["time"], day, window)
            vals = _vals(air["us_aqi"], idx)
            aqi = int(max(vals)) if vals else None
        except Exception:  # air quality is optional; the forecast is not
            aqi = None

    h = fc["hourly"]
    idx = _window_hours(h["time"], day, window)
    if not idx:
        raise ValueError(f"forecast has no hours for {day} {window.start}-{window.end}")
    first = idx[0]
    rain_48h = sum(v for v in h["precipitation"][:first] if v is not None)
    temps, feels = _vals(h["temperature_2m"], idx), _vals(h["apparent_temperature"], idx)
    clouds = _vals(h["cloud_cover"], idx)
    cloud_avg = round(sum(clouds) / len(clouds), 1) if clouds else None
    daily = fc.get("daily", {})
    sun_i = daily.get("time", []).index(day.isoformat()) if day.isoformat() in daily.get("time", []) else None
    return WeatherSummary(
        condition=_condition(cloud_avg),
        source="Open-Meteo forecast",
        temp_c_min=min(temps, default=None), temp_c_max=max(temps, default=None),
        feels_like_c_min=min(feels, default=None), feels_like_c_max=max(feels, default=None),
        precip_prob_max=int(max(_vals(h["precipitation_probability"], idx), default=0)),
        precip_mm_window=round(sum(_vals(h["precipitation"], idx)), 1),
        rain_last_48h_mm=round(rain_48h, 1),
        wind_kmh_max=max(_vals(h["wind_speed_10m"], idx), default=None),
        uv_max=max(_vals(h["uv_index"], idx), default=None),
        cloud_cover_avg=cloud_avg,
        us_aqi_max=aqi,
        sunrise=daily["sunrise"][sun_i][11:16] if sun_i is not None else None,
        sunset=daily["sunset"][sun_i][11:16] if sun_i is not None else None,
    )
