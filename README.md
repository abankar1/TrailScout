---
type: Project
title: Trail-Scout
description: Morning trail-run planner. A CrewAI crew of four agents picks a nearby trail from real weather and OpenStreetMap trails, then shows its decision tree. Runs on local Qwen through Ollama, hosted models, replay cassettes or plain rules, from a CLI or a web UI.
resource: https://github.com/abankar1/Trail-Scout
tags: [crewai, multi-agent, ai-agents, llm, ollama, qwen, trail-running, open-meteo, openstreetmap, fastapi, python]
status: active
timestamp: "2026-12-06T00:00:00Z"
---

# Trail-Scout 🏃🌲

Morning trail-run planner. A CrewAI crew of four agents picks a nearby trail from real weather and OpenStreetMap trails, then shows the decision tree that led to it.

- **Four agents.** A CrewAI Flow gathers the facts in plain Python: your calendar's free window, the Open-Meteo forecast and air quality, trails from OpenStreetMap, and your recent training. Then the agents make the judgment calls. A coach sets today's effort, a conditions analyst reads the weather, a trail selector picks from the trails near you, and a brief writer turns it into a short plan.
- **Four ways to plan.** The crew runs on a local Qwen model through Ollama, on hosted models through an API, or from recorded replay cassettes (the default: free, instant, no model). The same scoring also runs as plain rules, with no model at all.
- **Shows its working.** Every answer comes after the trace: the window, the weather, the training load and the trails considered. Then the decision tree shows each question, who answered it, and why the other trails lost.
- **CLI and web UI.** `python main.py` in a terminal, or `python main.py ui` for a local web page. `./run.sh` asks what you want and runs it.

The [documentation index](docs/index.md) maps the rest of the docs.

## Quickstart

CrewAI needs Python 3.10 to 3.13.

```bash
git clone https://github.com/abankar1/Trail-Scout.git
cd Trail-Scout
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

python main.py                           # replay a recorded crew run on demo data (the default)
python main.py ui                        # the web UI on http://127.0.0.1:8000
python main.py --llm rules --near "Boulder, CO"   # live weather and real trails near a place
```

Or skip the setup: `./run.sh` creates `.venv` and installs the requirements on first use. With no arguments it asks what to do; with arguments it passes them to `main.py`:

```bash
./run.sh
```

Put your location in `.env` (copy `.env.example`) so you can drop `--near`:

```bash
TRAIL_SCOUT_LOCATION="Boulder, CO"   # or "lat,lon"
```

### Choose who plans

| `--llm` | Who plans | Needs |
|---|---|---|
| `replay` (default) | The crew, from recorded cassettes on demo days | Nothing |
| `qwen` | The crew on `qwen3.8:27b`, locally | Ollama installed, `ollama pull qwen3.8:27b` (Ollama starts and stops on its own) |
| `hosted` | The crew on `claude-opus-5-5` and `claude-haiku-5-5` | `ANTHROPIC_API_KEY` |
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
python main.py --llm qwen --effort long --minutes 75 --km 9   # your own effort, time and trail length
python main.py --llm rules --start 06:00 --end 07:15          # your own window instead of the calendar's
python main.py --no-llm              # the free rules path (same as --llm rules)
python main.py --quiet               # answer only, no trace or decision tree
python main.py --show-agents         # also print CrewAI's live agent log
python main.py log --trail "Mesa Trail" --minutes 52 --effort easy
python -m pytest -q                  # tests, no network
```

## Privacy in one paragraph

With `qwen` or `replay`, nothing goes to a model provider. Your location lives only in `.env` or a repo secret, is rounded to about 1 km before it reaches any API, and is never printed. Your run log, trail preferences and trail cache are gitignored. This repo is public, so its Actions logs are too: the daily workflow plans with demo data on purpose. CrewAI telemetry and tracing are off by default.

## License

MIT

## Related

- [Documentation Index](docs/index.md)
- [Architecture](docs/architecture.md)
- [The Crew](docs/crew.md)
- [Model Backends and Replay Cassettes](docs/models-and-replay.md)
- [Web UI and Decision Tree](docs/web-ui.md)
- [Data Sources](docs/data-sources.md)
- [Scoring](docs/scoring.md)
- [Running and Operating Trail-Scout](docs/operations.md)
- [Privacy](docs/privacy.md)
- [Roadmap](docs/roadmap.md)
- [Project Log](docs/log.md)
