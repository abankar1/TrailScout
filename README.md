---
type: Project
title: TrailScout
description: Morning trail planner for runs and hikes. A CrewAI crew of four agents picks a nearby trail from real weather and OpenStreetMap trails, then shows its decision tree. Runs on local Qwen through Ollama, hosted models, replay cassettes or plain rules, from a CLI, a web UI or a public website.
resource: https://github.com/abankar1/TrailScout
tags: [crewai, multi-agent, ai-agents, llm, ollama, qwen, trail-running, hiking, open-meteo, openstreetmap, fastapi, python, fly-io]
status: active
timestamp: "2026-12-12T00:00:00Z"
---

# TrailScout 🏃🌲

Morning trail planner for runs and hikes. A CrewAI crew of four agents picks a nearby trail from real weather and OpenStreetMap trails, then shows the decision tree that led to it. A hike is planned at walking pace, with hike-length targets.

- **Four agents.** A CrewAI Flow gathers the facts in plain Python: your calendar's free window, the Open-Meteo forecast and air quality, trails from OpenStreetMap, and your recent training. Then the agents make the judgment calls. A coach sets today's effort, a conditions analyst reads the weather, a trail selector picks from the trails near you, and a brief writer turns it into a short plan.
- **Four ways to plan.** The crew runs on a local Qwen model through Ollama (the default on your machine), on hosted models through an API (agent mode, the public site's default), or from recorded replay cassettes (free, instant, no model; run plans only, and not on the public site). The same scoring also runs as plain rules, with no model at all.
- **Shows its working.** Every answer comes after the trace: the window, the weather, the training load and the trails considered. Then the decision tree shows each question, who answered it, and why the other trails lost.
- **CLI and web UI.** `python main.py` in a terminal, or `python main.py ui` for a local web page. Each plans a run or a hike (`--hike`, or the Run or Hike switch above the page's search bar). `./run.sh` asks what you want and runs it.
- **Ready to host.** The web UI also runs as a public website with no accounts. Visitors pick a run or a hike, a place, a window and the kind of trail, or import a calendar file, and their runs and hikes stay in their browser. An agent mode switch runs the crew on `claude-haiku-5-5` under daily caps. See [Hosting the Public Website](docs/hosting.md).

The [documentation index](docs/index.md) maps the rest of the docs.

## Quickstart

CrewAI needs Python 3.10 to 3.13.

```bash
git clone https://github.com/abankar1/TrailScout.git
cd TrailScout
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

python main.py                           # the crew on local Qwen (the default; the rules if Ollama isn't installed)
python main.py --llm replay              # replay a recorded crew run on demo data: no model, instant
python main.py ui --open                 # the web UI on http://127.0.0.1:8000, opened in your browser
python main.py --llm rules --near "Boulder, CO"   # live weather and real trails near a place
```

Or skip the setup: `./run.sh` creates `.venv` and installs the requirements on first use. With no arguments it asks what to do; with arguments it passes them to `main.py`:

```bash
./run.sh
```

Settings live in `config.json`, which is gitignored: copy `config.example.json`, which lists every key, and fill in what you need. With your location there you can drop `--near`:

```json
{
  "TRAIL_SCOUT_LOCATION": "Boulder, CO",
  "ANTHROPIC_API_KEY": ""
}
```

The location is a place name or `"lat,lon"`. The key is only for the hosted models. A variable set in the environment overrides the file ([configuration](docs/operations.md#configuration)).

### Choose who plans

| `--llm` | Who plans | Needs |
|---|---|---|
| `qwen` (default) | The crew on `qwen3.8:27b`, locally. Without Ollama, the rules plan instead | Ollama installed, `ollama pull qwen3.8:27b` (Ollama starts and stops on its own) |
| `replay` | The crew, from recorded cassettes on demo days (run plans only) | Nothing |
| `hosted` | The crew on `claude-haiku-5-5`, under a cent a plan | `ANTHROPIC_API_KEY` in `config.json` |
| `rules` | Deterministic scoring, no crew | Nothing |

```bash
python main.py --llm qwen --near "Boulder, CO"   # free, local, a few minutes
python scripts/record_cassettes.py               # re-record the replay cassettes with Qwen
```

See [Model Backends and Replay Cassettes](docs/models-and-replay.md).

### Everyday commands

```bash
python main.py --list-replays        # the recorded demo days (a bare replay asks which)
python main.py --date 2026-12-13     # replay another recorded day
python main.py --llm qwen            # plan today with the local model
python main.py --radius-km 10        # wider trail search (default 6 km)
python main.py --llm rules --hike    # a hike: walking pace and hike-length targets
python main.py --llm qwen --effort long --minutes 75 --km 9   # your own effort, time and trail length
python main.py --llm rules --start 06:00 --end 07:15          # your own window instead of the calendar's
python main.py --llm rules --difficulty easy --shape loop --shade shaded   # the kind of trail
python main.py --llm rules --calendar ~/Downloads/work.ics    # busy times from your own calendar file
python main.py --llm rules --calendar data/sample-calendar.ics   # a made-up year of meetings to try
python main.py --no-llm              # the free rules path (same as --llm rules)
python main.py --quiet               # answer only, no trace or decision tree
python main.py --show-agents         # also print CrewAI's live agent log
python main.py log --trail "Mesa Trail" --minutes 52 --effort easy
python main.py log --trail "Mesa Trail" --minutes 95 --effort moderate --hike
python -m pytest -q                  # tests, no network
```

## Privacy in one paragraph

With `qwen` or `replay`, nothing goes to a model provider. Your location and API key live only in the gitignored `config.json` or a repo secret; the location is rounded to about 1 km before it reaches any API, and is never printed. Your run log, trail preferences and trail cache are gitignored. This repo is public, so its Actions logs are too: the daily workflow plans with demo data on purpose. CrewAI telemetry and tracing are off by default. On the public website, visitors' runs, hikes and calendars stay in their browsers, and the server logs no addresses or places ([privacy](docs/privacy.md)).

## License

All rights reserved. The code is public to read, but no licence is granted to copy, modify, host or distribute it ([LICENSE](LICENSE)).

## Related

- [Documentation Index](docs/index.md)
- [Architecture](docs/architecture.md)
- [The Crew](docs/crew.md)
- [Model Backends and Replay Cassettes](docs/models-and-replay.md)
- [Web UI and Decision Tree](docs/web-ui.md)
- [Hosting the Public Website](docs/hosting.md)
- [Data Sources](docs/data-sources.md)
- [Scoring](docs/scoring.md)
- [Running and Operating TrailScout](docs/operations.md)
- [Privacy](docs/privacy.md)
- [Roadmap](docs/roadmap.md)
- [Project Log](docs/log.md)
