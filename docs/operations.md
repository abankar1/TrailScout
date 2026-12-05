---
type: Runbook
title: Running and Operating Trail-Scout
description: Installing Trail-Scout, every CLI option, logging runs, configuration, tests and recorded fixtures, and the daily GitHub Actions workflow.
resource: main.py
tags: [cli, setup, testing, ci]
status: active
timestamp: "2026-12-05T00:00:00Z"
---

# Running and Operating Trail-Scout

## Install

CrewAI 1.15.44 needs Python 3.10 to 3.13; the local `.venv` uses Python 3.11.

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
```

`requirements.txt` pins `crewai[anthropic]==1.15.44` (which brings `anthropic~=0.73.0`) and `httpx`; `requirements-dev.txt` adds `pytest`.

## Plan a run

```bash
python main.py                          # today; the crew if a key is set, else the rules
python main.py --near "Boulder, CO"     # live data near a place
python main.py --date 2026-12-05        # another day
python main.py --radius-km 10           # wider trail search (default 6)
python main.py --offline                # demo weather and trails, no network
python main.py --no-llm                 # force the free rules path
python main.py --quiet                  # the answer only
python main.py --show-agents            # CrewAI's live agent log and Flow panels
WEATHER=Cloudy python main.py --offline # override the demo weather
```

## Log a run

```bash
python main.py log --trail "Mesa Trail" --minutes 52 --effort easy
python main.py log --trail demo:old-mill-path --minutes 35 --effort hard --date 2026-12-03 --notes "windy"
```

`--trail` matches a demo trail or any cached OpenStreetMap trail by name or id; anything else is stored as a custom trail. `--km` is estimated from the trail when left out. Efforts: easy, moderate, long, hard.

## Configuration

Set in `.env` (see `.env.example`) or the environment:

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | Turns on the crew |
| `TRAIL_SCOUT_LOCATION` | Place name or `lat,lon`; `--near` overrides it |
| `TRAIL_SCOUT_RADIUS_KM` | Trail search radius (default 6) |
| `TRAIL_SCOUT_MODEL`, `TRAIL_SCOUT_WRITER_MODEL` | Crew model overrides |
| `TRAIL_SCOUT_OVERPASS_URL` | Overpass endpoints, comma-separated |
| `TRAIL_SCOUT_RUN_LOG`, `TRAIL_SCOUT_CACHE_DIR`, `TRAIL_SCOUT_PREFS`, `TRAIL_SCOUT_SCHEDULE` | Move the data files (the tests use these) |
| `WEATHER` | Demo weather override |

## Tests

```bash
python -m pytest -q
```

The suite makes no network calls and needs no key. `tests/conftest.py` answers every HTTP request from `tests/fixtures/`, responses recorded at a public demo location (Boulder, CO) by `scripts/capture_fixtures.py`; elevation answers are synthetic. Re-record only at a public place, never your home, since the fixtures are committed. The tests cover scoring, the window rule, the calendar, the run log, every provider, the trail cache and Overpass retries, the guardrail, crew construction, and each Flow route including the crew-failure fallback.

`scripts/smoke_test_models.py` is the one check that calls the models; see [crew.md](crew.md).

## Daily workflow

`.github/workflows/daily-suggestion.yml` runs at 05:30 UTC and on manual dispatch, on Python 3.12: it installs the dev requirements, runs the tests, then plans with `--offline` and writes the plan to the job summary. An `ANTHROPIC_API_KEY` repo secret makes it use the crew. Why it stays offline is explained in [privacy.md](privacy.md).

GitHub turns off scheduled workflows after 60 days without a push. To turn it back on:

```bash
gh workflow enable daily-suggestion.yml -R abankar1/Trail-Scout
```

## Regenerate demo data

```bash
python scripts/generate_data.py   # rewrites data/trails.csv and data/schedule.json
```

## Related

- [Architecture](architecture.md)
- [The Crew](crew.md)
- [Data Sources](data-sources.md)
- [Privacy](privacy.md)
- [Documentation Index](index.md)
