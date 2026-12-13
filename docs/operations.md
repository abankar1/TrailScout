---
type: Runbook
title: Running and Operating TrailScout
description: Installing TrailScout, every CLI option, logging runs and hikes, configuration, tests and recorded fixtures, and the daily and deploy GitHub Actions workflows.
resource: main.py
tags: [cli, setup, testing, ci]
status: active
timestamp: "2026-12-12T00:00:00Z"
---

# Running and Operating TrailScout

## Install

CrewAI 1.15.44 needs Python 3.10 to 3.13; the local `.venv` uses Python 3.11.

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
```

Or let `run.sh` do it: it creates `.venv` with the newest Python from 3.10 to 3.13 and reinstalls whenever a requirements file changes.

- **With no arguments** it asks what to do: plan a run or hike, open the web UI, log a run or hike, record the cassettes, or run the tests. For a plan it first asks whether it's a run or a hike, then who should plan it. Enter picks Local Qwen; if Ollama isn't installed, the rules plan instead. A hike's list leaves out Replay, because the recordings are run plans. Replay then asks for a recorded day; the others ask for the place, radius and day. For a log it first asks whether it was a run or a hike. Open the web UI starts it with `--open`, so your browser opens on it. It offers to save a new location (and a pasted API key, which is off by default) to the gitignored `config.json` ([Configuration](#configuration)), and prints the equivalent command before running it.
- **With arguments** it passes them to `main.py` (`./run.sh --llm rules --offline`, `./run.sh log ...`, `./run.sh ui`). `./run.sh record` runs `scripts/record_cassettes.py`, and `./run.sh test` runs the test suite.

`requirements.txt` pins `crewai[anthropic]==1.15.44` (which brings `anthropic~=0.73.0`), plus `httpx`, `fastapi`, `uvicorn`, and `icalendar` with `recurring-ical-events` for calendar files; `requirements-dev.txt` adds `pytest`. For the local model, install [Ollama](https://ollama.com) and `ollama pull qwen3.8:27b`. There's no need to keep Ollama running: TrailScout starts it for a Qwen run and stops it afterwards ([details](models-and-replay.md#ollama-runs-only-when-needed)).

## Plan a run or hike

```bash
python main.py                          # today, the crew on local Qwen (the default)
python main.py --llm replay             # replay the first recorded demo day: no model, instant
python main.py --llm replay --date 2026-12-13   # replay another recorded day
python main.py --list-replays           # the recorded days you can replay
python main.py --llm hosted             # today, the crew on the hosted models
python main.py --llm rules              # today, the free rules path (same as --no-llm)
python main.py --llm qwen --near "Boulder, CO"   # live data near a place
python main.py --radius-km 10           # wider trail search (default 6)
python main.py --llm rules --offline    # demo weather and trails, no network
python main.py --quiet                  # the answer only, no trace or decision tree
python main.py --show-agents            # CrewAI's live agent log and Flow panels
WEATHER=Cloudy python main.py --llm rules --offline   # override the demo weather
python main.py ui                       # the web UI on http://127.0.0.1:8000
python main.py ui --open                # the same, and open it in your browser once it's ready
python main.py ui --public --port 8011   # the web UI as the public website runs it
                                         # (or the local UI's Live preview link, see web-ui.md)
```

### Your own choices

By default a plan is for a run, the coach (or the rules) chooses the effort and minutes, and the calendar sets the window. Any of these replaces that choice; anything left out is still decided for you:

```bash
python main.py --llm rules --hike --offline      # a hike: walking pace and hike-length targets
python main.py --llm qwen --effort long          # easy, moderate or long
python main.py --llm qwen --minutes 75           # how long to be out, in minutes
python main.py --llm rules --km 9                # trails of about 9 km (7.2 to 10.8 km)
python main.py --llm rules --start 06:00 --end 07:15   # your own window
python main.py --llm rules --difficulty easy --shape loop --shade shaded   # the kind of trail
python main.py --llm rules --calendar ~/Downloads/work.ics            # busy times from your calendar
python main.py --llm rules --calendar data/sample-calendar.ics        # the made-up sample year
```

- **Hike** (`--hike`) plans a hike instead of a run. Every trail time is at walking pace: 12, 15 or 20 min per km on an easy, moderate or strenuous trail, against 6.5, 8 or 10 for a run. The coach (or the rules) aims for hike lengths ([scoring.md](scoring.md)).
- **Effort and minutes** go to the coach as fixed, and its guardrail rejects a target that changes them. The coach still writes the rationale against the training load. With effort alone, the coach chooses the minutes (a hike's coach is told the usual lengths: easy about 60, moderate about 90, long about 150). The rules take the usual length for that effort (easy 45, moderate 60, long 100 min; for a hike 60, 90 and 150), unless their own target already had that effort, in which case its minutes stay. Minutes alone leave the effort to the coach, which may not choose rest; the rules keep their own effort, with easy in place of rest.
- **Length** keeps trails within 20% of it.
- **Difficulty** (`easy`, `moderate`, `strenuous`), **route** (`--shape loop` or `out-and-back`) and **shade** (`--shade shaded` or `exposed`) keep only trails that match; a trail with mixed surroundings counts as either. With several choices, a trail must match them all. If none fits the window, the plan names the choices and suggests fewer, a longer window or a bigger radius.
- **Start and end** replace the calendar's free window; the trace notes what the calendar allowed. A window under 10 minutes, or minutes longer than the window, are refused before planning.
- **Calendar** (`--calendar FILE.ics`) uses the busy times in an exported calendar file, in your computer's time zone, in place of the demo calendar, with the same window rule. Your own start and end still win. Only times are read, never event names ([web-ui.md](web-ui.md#calendar-import)). `data/sample-calendar.ics` is a made-up one to try, from 1 December 2026 to 31 December 2027 ([data-sources.md](data-sources.md#calendar)).
- **Replay** refuses all of these, because the recorded answers only fit the recorded requests. The recorded plans are all runs, so a hike needs `--llm qwen`, `hosted` or `rules`: `python main.py --llm replay --hike` stops with a message saying so.

`./run.sh` asks whether it's a run or a hike before who should plan it, and after the day offers the effort, minutes, length, start and end, unless you leave them to TrailScout and your calendar. When a calendar sets the time, it asks whether to use the sample calendar instead of the demo week (no by default).

`--llm` chooses who plans; [models-and-replay.md](models-and-replay.md) compares the four. Without it, local Qwen plans; when Ollama or the model isn't installed, the rules plan instead, and a line on stderr says why. Replay covers recorded demo days only: it refuses `--near` and unrecorded dates, and says which days exist. A Qwen or hosted plan stops with a clear message when Ollama or the model isn't installed, or no key is set. The report ends with the decision tree described in [web-ui.md](web-ui.md).

## Log a run or hike

```bash
python main.py log --trail "Mesa Trail" --minutes 52 --effort easy
python main.py log --trail demo:old-mill-path --minutes 35 --effort hard --date 2026-12-03 --notes "windy"
python main.py log --trail "Mesa Trail" --minutes 95 --effort moderate --hike
```

`--trail` matches a demo trail or any cached OpenStreetMap trail by name or id; anything else is stored as a custom trail. `--hike` records a hike. `--km` is estimated from the trail when left out (at walking pace for a hike). Efforts: easy, moderate, long, hard.

Entries go to `data/run_log.csv`, whose last column, `activity`, is `run` or `hike`; a blank one reads as a run. A log from before hikes has no such column and reads as all runs: the next entry rewrites it with the column added, marking the older rows `run` and keeping every other column ([details](data-sources.md#training-load)). A file whose first line isn't the log's header is left alone, and `log` says so and exits with status 1. The training load counts runs and hikes apart, and both count as recent outings.

## Configuration

Settings live in `config.json` at the repo root: one JSON object whose keys are the variables below. It is gitignored and left out of the Docker image, because it holds your API key and location. To make one, copy `config.example.json`, which lists every key, or let `./run.sh` create it when it saves a location or key (readable only by you).

```json
{
  "ANTHROPIC_API_KEY": "",
  "TRAIL_SCOUT_LOCATION": "Boulder, CO",
  "TRAIL_SCOUT_RADIUS_KM": 6,
  "TRAIL_SCOUT_PUBLIC": false
}
```

- **The environment wins.** A variable already set in the environment is kept, so Fly secrets and one-off runs (`WEATHER=Cloudy python main.py ...`) override the file.
- **Empty values are skipped.** Keys starting with `_` are notes. `true` and `false` become `"true"` and `"false"`.
- **Bad files stop the app.** A file that isn't valid JSON stops the CLI and the web UI with the line and column.
- **Another file.** `TRAIL_SCOUT_CONFIG` names a different file. The tests point it at a file that doesn't exist, so they never read your key.

| Variable | Purpose |
|---|---|
| `ANTHROPIC_API_KEY` | Needed for `--llm hosted`, and for agent mode on the public site |
| `TRAIL_SCOUT_QWEN_MODEL`, `OLLAMA_HOST`, `TRAIL_SCOUT_QWEN_CONTEXT` | Local model name, Ollama address and context size for `--llm qwen` |
| `TRAIL_SCOUT_CASSETTES` | Move the replay cassettes |
| `TRAIL_SCOUT_LOCATION` | Place name or `lat,lon`; `--near` overrides it |
| `TRAIL_SCOUT_RADIUS_KM` | Trail search radius (default 6) |
| `TRAIL_SCOUT_MODEL`, `TRAIL_SCOUT_WRITER_MODEL` | Crew model overrides (both default to `claude-haiku-5-5`) |
| `TRAIL_SCOUT_PUBLIC`, `TRAIL_SCOUT_AGENT_DAILY_CAP`, `TRAIL_SCOUT_PASSPHRASE`, `TRAIL_SCOUT_CLIENT_IP_HEADER` | The public website ([hosting.md](hosting.md#settings)) |
| `TRAIL_SCOUT_OVERPASS_URL` | Overpass endpoints, comma-separated |
| `TRAIL_SCOUT_CACHE_MAX_MB` | The trail cache's cap, in MB (default 100); past it the places used least recently are dropped ([data-sources.md](data-sources.md#trails-openstreetmap)) |
| `TRAIL_SCOUT_RUN_LOG`, `TRAIL_SCOUT_CACHE_DIR`, `TRAIL_SCOUT_PREFS`, `TRAIL_SCOUT_SCHEDULE` | Move the data files (the tests use these) |
| `WEATHER` | Demo weather override |

## Tests

```bash
python -m pytest -q
```

The suite makes no network calls and needs no key. `tests/conftest.py` answers every HTTP request from `tests/fixtures/`, responses recorded at a public demo location (Boulder, CO) by `scripts/capture_fixtures.py`; elevation answers are synthetic. Re-record only at a public place, never your home, since the fixtures are committed. The tests cover scoring, the window rule, the calendar, the run log, every provider, the trail cache and Overpass retries, the guardrail, crew construction, and each Flow route including the crew-failure fallback.

The tests also replay every cassette through the real crew, check the decision tree, and call the web API with FastAPI's test client. `tests/test_public_site.py` covers the public website: agent mode and its limits (with the rules standing in for the model), calendar import (`tests/fixtures/calendar.ics`, and the sample calendar matching its script and reading as a year), trail choices, the visitor's own window and runs, the job queue, and the headers, redirect, size cap and log. `tests/test_hikes.py` covers hikes: walking pace and hike targets, hikes in the run log (including an older log gaining the `activity` column), the hike prompts and a whole hike crew run on a scripted stand-in model, the web API (local and public) and the CLI. It also replays every recorded run plan to check for drift, and pins a run plan's Score trails tool as the model gets it, since the replay digest hashes only tool names.

`scripts/smoke_test_models.py` checks the hosted models; see [crew.md](crew.md). `scripts/record_cassettes.py` re-records the replay cassettes with local Qwen; see [models-and-replay.md](models-and-replay.md).

## Daily workflow

`.github/workflows/daily-suggestion.yml` runs at 05:30 UTC and on manual dispatch, on Python 3.12: it installs the dev requirements, runs the tests, then plans with `--offline` and writes the plan to the job summary. It plans today's demo day with `--llm rules`, or `--llm hosted` when an `ANTHROPIC_API_KEY` repo secret is set. Why it stays offline is explained in [privacy.md](privacy.md).

GitHub turns off scheduled workflows after 60 days without a push. To turn it back on:

```bash
gh workflow enable daily-suggestion.yml -R abankar1/TrailScout
```

## Deploy workflow

`.github/workflows/deploy.yml` runs on pull requests and pushes to `main` and `release`, and on manual dispatch. It runs the tests, then builds the Docker image, starts it and plans once with it.

The `release` branch is the live site, so work merges into `main` first and reaches trailscout.fyi when `main` is merged into `release`. trailscout.fyi runs on its own server, which checks `release` every 5 minutes and deploys it when it moves, going back to the running commit if the new one fails its health check ([hosting.md](hosting.md#run-on-your-own-server)). The workflow deploys nothing there.

The workflow can also deploy to Fly.io instead: only a push to `release` (or a manual run on it) does, and only when a `FLY_API_TOKEN` repository secret is set; until then it says so and stops. Setting it up is in [hosting.md](hosting.md#or-deploy-on-flyio).

## Regenerate demo data

```bash
python scripts/generate_data.py   # rewrites data/trails.csv and data/schedule.json
python scripts/sample_calendar.py # rewrites data/sample-calendar.ics (2027); add a year for another
```

## Related

- [Architecture](architecture.md)
- [The Crew](crew.md)
- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Web UI and Decision Tree](web-ui.md)
- [Scoring](scoring.md)
- [Data Sources](data-sources.md)
- [Privacy](privacy.md)
- [Hosting the Public Website](hosting.md)
- [Documentation Index](index.md)
