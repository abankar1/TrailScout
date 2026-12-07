---
type: Runbook
title: Running and Operating Trail-Scout
description: Installing Trail-Scout, every CLI option, logging runs, configuration, tests and recorded fixtures, and the daily GitHub Actions workflow.
resource: main.py
tags: [cli, setup, testing, ci]
status: active
timestamp: "2026-12-06T00:00:00Z"
---

# Running and Operating Trail-Scout

## Install

CrewAI 1.15.44 needs Python 3.10 to 3.13; the local `.venv` uses Python 3.11.

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
```

Or let `run.sh` do it: it creates `.venv` with the newest Python from 3.10 to 3.13 and reinstalls whenever a requirements file changes.

- **With no arguments** it asks what to do: plan a run, open the web UI, log a run, record the cassettes, or run the tests. For a plan it asks who should plan it, then the recorded day for replay, or the place, radius and day for the others. It offers to save a new location (and a pasted API key, which is off by default) to the gitignored `.env`, and prints the equivalent command before running it.
- **With arguments** it passes them to `main.py` (`./run.sh --llm rules --offline`, `./run.sh log ...`, `./run.sh ui`). `./run.sh record` runs `scripts/record_cassettes.py`, and `./run.sh test` runs the test suite.

`requirements.txt` pins `crewai[anthropic]==1.15.44` (which brings `anthropic~=0.73.0`), plus `httpx`, `fastapi` and `uvicorn`; `requirements-dev.txt` adds `pytest`. For the local model, install [Ollama](https://ollama.com) and `ollama pull qwen3.8:27b`. There's no need to keep Ollama running: Trail-Scout starts it for a Qwen run and stops it afterwards ([details](models-and-replay.md#ollama-runs-only-when-needed)).

## Plan a run

```bash
python main.py                          # replay the first recorded demo day (the default)
python main.py --date 2026-12-13        # replay another recorded day
python main.py --list-replays           # the recorded days you can replay
python main.py --llm qwen               # today, the crew on local Qwen
python main.py --llm hosted             # today, the crew on the hosted models
python main.py --llm rules              # today, the free rules path (same as --no-llm)
python main.py --llm qwen --near "Boulder, CO"   # live data near a place
python main.py --radius-km 10           # wider trail search (default 6)
python main.py --llm rules --offline    # demo weather and trails, no network
python main.py --quiet                  # the answer only, no trace or decision tree
python main.py --show-agents            # CrewAI's live agent log and Flow panels
WEATHER=Cloudy python main.py --llm rules --offline   # override the demo weather
python main.py ui                       # the web UI on http://127.0.0.1:8000
```

### Your own choices

By default the coach (or the rules) chooses the effort and run time, and the calendar sets the window. Any of these replaces that choice; anything left out is still decided for you:

```bash
python main.py --llm qwen --effort long          # easy, moderate or long
python main.py --llm qwen --minutes 75           # run time in minutes
python main.py --llm rules --km 9                # trails of about 9 km (7.2 to 10.8 km)
python main.py --llm rules --start 06:00 --end 07:15   # your own window
```

- **Effort and minutes** go to the coach as fixed, and its guardrail rejects a target that changes them. The coach still writes the rationale against the training load. Effort alone takes the usual length for it (easy 45, moderate 60, long 100 min); minutes alone keep the coach's effort.
- **Length** keeps trails within 20% of it. If none fits the window, the plan says so and suggests another length, a longer window or a bigger radius.
- **Start and end** replace the calendar's free window; the trace notes what the calendar allowed. A window under 10 minutes, or minutes longer than the window, are refused before planning.
- **Replay** refuses all of these, because the recorded answers only fit the recorded requests.

`./run.sh` asks the same questions after the day and place; answering yes to the first one skips them.

`--llm` chooses who plans; [models-and-replay.md](models-and-replay.md) compares the four. Replay covers recorded demo days only: it refuses `--near` and unrecorded dates, and says which days exist. A Qwen or hosted plan stops with a clear message when Ollama or the model isn't installed, or no key is set. The report ends with the decision tree described in [web-ui.md](web-ui.md).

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
| `ANTHROPIC_API_KEY` | Needed for `--llm hosted` |
| `TRAIL_SCOUT_QWEN_MODEL`, `OLLAMA_HOST`, `TRAIL_SCOUT_QWEN_CONTEXT` | Local model name, Ollama address and context size for `--llm qwen` |
| `TRAIL_SCOUT_CASSETTES` | Move the replay cassettes |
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

The tests also replay every cassette through the real crew, check the decision tree, and call the web API with FastAPI's test client.

`scripts/smoke_test_models.py` checks the hosted models; see [crew.md](crew.md). `scripts/record_cassettes.py` re-records the replay cassettes with local Qwen; see [models-and-replay.md](models-and-replay.md).

## Daily workflow

`.github/workflows/daily-suggestion.yml` runs at 05:30 UTC and on manual dispatch, on Python 3.12: it installs the dev requirements, runs the tests, then plans with `--offline` and writes the plan to the job summary. It plans today's demo day with `--llm rules`, or `--llm hosted` when an `ANTHROPIC_API_KEY` repo secret is set. Why it stays offline is explained in [privacy.md](privacy.md).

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
- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Web UI and Decision Tree](web-ui.md)
- [Data Sources](data-sources.md)
- [Privacy](privacy.md)
- [Documentation Index](index.md)
