---
type: Data Sources
title: Data Sources
description: Where TrailScout's location, weather, trails, calendar and training data come from, how each is processed, cached and replaced by demo data when unavailable.
resource: trailscout/providers/
tags: [open-meteo, openstreetmap, overpass, data]
status: active
timestamp: "2026-12-12T00:00:00Z"
---

# Data Sources

| Data | Live source | Demo fallback |
|---|---|---|
| Location | `TRAIL_SCOUT_LOCATION` or `--near`, geocoded by Open-Meteo | none: without one, the plan uses demo data |
| Weather, sunrise, air quality, recent rain | Open-Meteo forecast and air-quality APIs | mock condition from a hash of the date |
| Trails | OpenStreetMap via the Overpass API, plus Open-Meteo elevation | `data/trails.csv`, 32 fictional trails |
| Calendar | `data/schedule.json`, or a calendar file you import (web UI, `--calendar`), such as the sample `data/sample-calendar.ics` | `data/schedule.json` |
| Training load | `data/run_log.csv` | a synthetic two-week history |

All live APIs are free and need no key. Requests share one client (`trailscout/providers/http.py`) that sends a generic `TrailScout/0.3 (+https://trailscout.fyi)` User-Agent and nothing that identifies you.

## Location

A value like `40.015,-105.271` is used directly. A place name like `Boulder, CO` goes to the Open-Meteo geocoding API, and the part after the comma (a US state code, state name, country or country code) picks the right match. Either way the coordinates are rounded to 2 decimals, about 1 km, and the report shows only a place name or "your saved location".

## Weather (Open-Meteo)

One forecast call covers the plan day and the two days before it: hourly temperature, feels-like, rain chance, rain, wind, UV, cloud cover and daylight, plus daily sunrise and sunset. The hours that overlap the free window are summarized into a `WeatherSummary`. Rain before the window start becomes "rain in the last 48 h". A second call gets the US AQI for the window; if it fails, the AQI is just left empty.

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

Overpass is slow (often 30 to 60 seconds) and often busy, and `overpass-api.de` bans scripts that break its rules: one query at a time from one user, at least 30 seconds after a 429 before the next, as few calls as possible, and a user agent that names the script (TrailScout's names the app and its website). So TrailScout:

- caches the result per rounded location and radius in `data/cache/`. Mapped trails barely change, so a place's trails are kept 6 months (182 days). An empty result ("no trails here") is kept 30 days, so a place is re-checked as trails get mapped there.
- caps the cache at 100 MB (`TRAIL_SCOUT_CACHE_MAX_MB`). A place is one file of at most 40 trails, about 9 KB, so 100 MB holds roughly 11,000 places. After each new place is saved, the places used least recently are dropped until the cache fits. A cache hit counts as a use; the file's age still dates from when it was fetched.
- asks the servers one at a time: `overpass-api.de`, then the mirrors `overpass.private.coffee` and `overpass.kumi.systems`. The next one starts as soon as a server fails, or alongside one that hasn't answered in 10 seconds (`HEDGE_AFTER_S`), since a slow server is often just queueing. The first good answer wins.
- sends each server at most one query at a time, from all the plans in the server process. A second plan for another place waits its turn at that server, and is dropped unsent if another server answers it first or the plan is stopped.
- joins an identical query already on its way instead of sending it again, so stopping a plan and planning the same place again costs one query
- retries a server at capacity (502, 503, 504: full for everyone) after 5, 10 and 20 seconds, as its error page asks, then gives up on it for 30 seconds
- after a 429 (too many queries from this address), leaves that server alone for at least 30 seconds, or as long as its `Retry-After` asks, and asks the next one
- treats an answer that isn't data as a failure, never as "no trails here": an HTML error page sent with status 200, JSON with an `error` and no elements (how `overpass-api.de` answers a banned client), or JSON whose remark says the query timed out. None is cached. A ban rests that server for a day.
- falls back to an expired cache when every server fails

On 2026-12-12, `overpass-api.de` took 40 to 60 seconds per query, even for a 3 km box, and that evening often answered "at capacity" (502); both mirrors sent error pages. So the first plan for a new place can still take a minute or two, or fail. It answers requests that use curl's stock user agent with "Your queries are permanently banned", whatever the address, so check it with a named user agent (`curl -A "TrailScout/0.3 (+https://trailscout.fyi)" https://overpass-api.de/api/status`). The page shows each step while it waits, and Stop ends the plan at once ([web-ui.md](web-ui.md)).

**Widening.** Small towns often have no mapped trails within 6 km. When the asked radius finds none, TrailScout searches once more, within 15 km (each search is a heavy query), and notes the widening in the report. The page says so while it happens: "Nothing mapped within 6 km, so looking within 15 km".

**Real places get real trails or none.** If nothing is mapped within 15 km, or Overpass can't be reached and nothing is cached, the plan says so and suggests no trail. It does not show the fictional demo trails, because they would read like real trails at that place. Demo trails are used only when there is no location: demo mode, `--offline`, replay, or a place that can't be found.

Runs and hikes use the same trails, live or demo; difficulty sets the running or walking pace on each ([scoring.md](scoring.md)). The demo list was a hiking list from the start: the header of `data/trails.csv` reads `Hike Name,Length (km),Strenuous Level,Surrounding Type`.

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

`data/schedule.json` holds a weekly template (`Mon` to `Sun`) and optional dated overrides keyed by `YYYY-MM-DD`; a dated entry replaces that day's events, and an empty list means a free morning. `scripts/generate_data.py` rewrites the demo template: stand-ups at 09:00 (Mon, Wed) or 09:45 (Tue, Thu), an 08:30 one-on-one on Friday, and an 11:30 brunch at weekends. Instead, you can import your own calendar file, in the web UI or with `--calendar`. Only its busy times before noon are used, with the same window rule ([web-ui.md](web-ui.md#calendar-import)). A live calendar feed is on the [roadmap](roadmap.md).

`data/sample-calendar.ics` is a made-up calendar to try that with, from 1 December 2026 to 31 December 2027. `scripts/sample_calendar.py` writes it, for another year if you give one. Its times are floating, with no time zone, so they read the same wherever it's imported.

| | In the sample calendar |
|---|---|
| Weekdays | A 09:15 stand-up; Monday planning at 09:30; a Friday 1:1 at 08:45; a design review every other Wednesday at 10:00; an all-hands on the first Tuesday at 08:00; a quarterly planning morning |
| Family | School drop-off at 08:00 on Tuesdays and Thursdays in term; Saturday soccer at 09:00 in spring and autumn |
| Changes | The 1:1 moved to a Thursday once and cancelled once; meetings skip holidays, a May conference and a two-week July vacation |
| One-offs | A team breakfast, a dentist, a car service, an annual physical, a parent-teacher conference, early flights |
| Skipped by an import | All-day holidays and trips, a Sunday farmers market marked free, a Wednesday afternoon meeting |

With the window rule that gives about two hours on Mondays and Wednesdays, 45 minutes on Tuesdays and Thursdays, 90 minutes on Fridays and long weekend mornings. Three mornings in the year leave no time to run.

The free window runs from 06:30 to 45 minutes before the first morning event, and never past 10:00. Hikes use the same rule.

## Training load

`python main.py log` and the log form in the local web UI append to `data/run_log.csv` (date, trail_id, trail_name, km, minutes, effort, notes, activity). The `activity` column is `run` or `hike` (`log --hike`, or the form's Activity choice). When no distance is given, a known trail's distance is estimated from the minutes, at that activity's pace. A log from before hikes has no `activity` column and reads as all runs. The next entry adds the column, rewriting the file once: every older row gets `run`, and every other column and cell is kept. The new file replaces the old one from a temporary file beside it, with the same permissions, through a symlink to its target, and with a byte-order mark if it had one. If the file's first line isn't the log's header, nothing is written, and `log` (or the web UI) says so. A blank activity reads as a run, a row with extra cells is read without them, and a byte-order mark at the start (Excel's "CSV UTF-8") is skipped.

The training load counts the runs and hikes before the planned day, separately. The run fields count runs only: runs, km and minutes over 7 days, km over 14 days, and days since the last run, the last long run and the last hard-or-long run. The hike fields count hikes the same way, without the 14-day km: `hikes_7d`, `hike_km_7d`, `hike_minutes_7d`, `days_since_last_hike`, `days_since_long_hike` and `days_since_hard_hike`. Both go into how many days ago each trail was run or hiked in the last 14 days, and into the last five entries (`last_runs`). The rules count them together, except that a hike's weekend rule looks only at long hikes ([scoring.md](scoring.md#the-rules-path)).

The coach reads the load as JSON. For a log of runs only, the JSON has no hike fields and no `activity` keys, exactly as before hikes existed. A replay always uses the synthetic history of runs, never your run log, so it still sends the bytes its cassette was recorded with. Once any hike is logged, the hike fields appear and every `last_runs` entry gives its `activity`. A hike plan's coach always sees the hike fields and every entry's `activity`.

With an empty log, a synthetic history of runs ending the day before is generated, so demo plans never go stale. On the public website, the visitor's own runs and hikes are used instead. The browser keeps them in localStorage (`trailscout.runs`) and sends the last 60 days with each plan; a hike entry carries `"activity": "hike"`, and a run leaves it out. The load's source then reads "runs logged in this browser", "hikes logged in this browser" or "runs and hikes logged in this browser". With none, the load is empty and the plan says so: the source reads "no runs logged in this browser yet" for a run plan and "nothing logged in this browser yet" for a hike plan.

## Related

- [Architecture](architecture.md)
- [Scoring](scoring.md)
- [Privacy](privacy.md)
- [Web UI and Decision Tree](web-ui.md)
- [Running and Operating TrailScout](operations.md)
- [Roadmap](roadmap.md)
- [Documentation Index](index.md)
