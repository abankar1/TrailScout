---
type: Data Sources
title: Data Sources
description: Where Trail-Scout's location, weather, trails, calendar and training data come from, how each is processed, cached and replaced by demo data when unavailable.
resource: trail_scout/providers/
tags: [open-meteo, openstreetmap, overpass, data]
status: active
timestamp: "2026-12-05T00:00:00Z"
---

# Data Sources

| Data | Live source | Demo fallback |
|---|---|---|
| Location | `TRAIL_SCOUT_LOCATION` or `--near`, geocoded by Open-Meteo | none: without one, the plan uses demo data |
| Weather, sunrise, air quality, recent rain | Open-Meteo forecast and air-quality APIs | mock condition from a hash of the date |
| Trails | OpenStreetMap via the Overpass API, plus Open-Meteo elevation | `data/trails.csv`, 32 fictional trails |
| Calendar | `data/schedule.json` | same |
| Training load | `data/run_log.csv` | a synthetic two-week history |

All live APIs are free and need no key. Requests share one client (`trail_scout/providers/http.py`) that sends a generic `trail-scout/0.2` User-Agent and nothing that identifies you.

## Location

A value like `40.015,-105.271` is used directly. A place name like `Boulder, CO` goes to the Open-Meteo geocoding API, and the part after the comma (a US state code, state name, country or country code) picks the right match. Either way the coordinates are rounded to 2 decimals, about 1 km, and the report shows only a place name or "your saved location".

## Weather (Open-Meteo)

One forecast call covers the two days before the run and the run day: hourly temperature, feels-like, rain chance, rain, wind, UV, cloud cover and daylight, plus daily sunrise and sunset. The hours that overlap the free window are summarized into a `WeatherSummary`. Rain before the window start becomes "rain in the last 48 h". A second call gets the US AQI for the window; if it fails, the AQI is just left empty.

Average cloud cover also sets the old three-way condition used by the rules path: under 35% is Sunny, over 70% is Cloudy, anything between is Shaded.

## Trails (OpenStreetMap)

One Overpass query, over a box around you (6 km by default, `--radius-km` to change), returns:

- named paths, footways, tracks and bridleways open on foot
- hiking, foot and running route relations
- wood and forest polygons in the same box

From those, plain Python builds up to 40 candidates, nearest first:

- **Grouping.** Ways with the same name are joined into one trail; route relations stay whole. Footways count only if unpaved or named like a trail, and names such as "Mall" or "Parking" are skipped.
- **Length.** From the geometry. Loops count once and everything else counts out and back, up to 30 km. Trails under 0.8 km one way are dropped.
- **Surroundings.** The share of 30 sampled points inside a forest: 60% or more is shaded, 20% or less is exposed, otherwise mixed.
- **Difficulty.** OSM's `sac_scale` when tagged. Otherwise climb per km from the Open-Meteo elevation API: under 25 m/km is Easy, under 60 is Moderate, the rest Strenuous.

Overpass is slow (often 30 to 60 seconds) and often busy, so Trail-Scout:

- caches the result per rounded location and radius for 7 days in `data/cache/`, and an empty result ("no trails here") for 1 day, so a place is re-checked soon
- retries a busy server (429, 502, 503, 504) after 5 and then 15 seconds, then tries the mirror at `overpass.private.coffee`
- falls back to an expired cache when every server fails

**Widening.** Small towns often have no mapped trails within 6 km. When the asked radius finds none, Trail-Scout searches 15 km and then 30 km, and notes the widening in the report.

**Real places get real trails or none.** If nothing is mapped within 30 km, or Overpass can't be reached and nothing is cached, the plan says so and suggests no trail. It does not show the fictional demo trails, because they would read like real trails at that place. Demo trails are used only when there is no location: demo mode, `--offline`, replay, or a place that can't be found.

`TRAIL_SCOUT_OVERPASS_URL` replaces the endpoint list (comma-separated).

### Favorites and blocks

The optional, gitignored `data/trail_prefs.csv` matches trails by id or name:

```
trail,status,note
Mesa Trail,favorite,
osm:way:12345,block,runs along a busy road
```

Blocked trails are removed. Favorites get a small score bonus.

## Calendar

`data/schedule.json` holds a weekly template (`Mon` to `Sun`) and optional dated overrides keyed by `YYYY-MM-DD`; a dated entry replaces that day's events, and an empty list means a free morning. `scripts/generate_data.py` rewrites the demo template: stand-ups at 09:00 (Mon, Wed) or 09:45 (Tue, Thu), an 08:30 one-on-one on Friday, and an 11:30 brunch at weekends. A real calendar feed is on the [roadmap](roadmap.md).

The free window runs from 06:30 to 45 minutes before the first morning event, and never past 10:00.

## Training load

`python main.py log` appends to `data/run_log.csv` (date, trail_id, trail_name, km, minutes, effort, notes). The training load counts only runs before the planned day: runs, km and minutes over 7 days, km over 14 days, days since the last run, the last long run and the last hard-or-long run, and how many days ago each trail was run in the last 14 days. With an empty log, a synthetic history ending the day before is generated, so demo plans never go stale.

## Related

- [Architecture](architecture.md)
- [Scoring](scoring.md)
- [Privacy](privacy.md)
- [Running and Operating Trail-Scout](operations.md)
- [Documentation Index](index.md)
