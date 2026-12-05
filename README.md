---
type: Project
title: Trail-Scout
description: A multi-agent app that plans your morning trail run from your calendar, the local weather, real trails near you and your recent training.
resource: https://github.com/abankar1/Trail-Scout
tags: [crewai, multi-agent, running, open-meteo, openstreetmap]
status: active
timestamp: "2026-12-05T00:00:00Z"
---

# Trail-Scout 🏃🌲

A multi-agent app that plans your morning trail run. Before every answer it prints its working: your calendar, the free window, the weather, your training load, and the trails it considered.

A CrewAI Flow gathers the facts in plain Python, then four agents make the judgment calls: a coach sets today's effort, a conditions analyst reads the weather, a trail selector picks from real trails near you, and a brief writer turns it into a short plan. Without an API key the same scoring runs as fixed rules, for free. The [documentation index](docs/index.md) maps the rest of the docs.

## Quickstart

CrewAI needs Python 3.10 to 3.13.

```bash
git clone https://github.com/abankar1/Trail-Scout.git
cd Trail-Scout
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

python main.py --offline                 # demo data, no network, no key
python main.py --near "Boulder, CO"      # live weather and real trails near a place
```

Put your location in `.env` (copy `.env.example`) so you can drop `--near`:

```bash
TRAIL_SCOUT_LOCATION="Boulder, CO"   # or "lat,lon"
```

### Turn on the crew

```bash
export ANTHROPIC_API_KEY=sk-ant-...
python scripts/smoke_test_models.py      # one-time check, costs a few cents
python main.py
```

The coach, conditions analyst and selector use `claude-opus-5-5`; the brief writer uses `claude-haiku-5-5`. The smoke test passed with both models on CrewAI 1.15.44 (2026-11-27).

### Everyday commands

```bash
python main.py                       # plan today
python main.py --date 2026-12-05     # plan another day
python main.py --radius-km 10        # wider trail search (default 6 km)
python main.py --no-llm              # force the free rules path
python main.py --quiet               # answer only, no trace
python main.py --show-agents         # also print CrewAI's live agent log
python main.py log --trail "Mesa Trail" --minutes 52 --effort easy
python -m pytest -q                  # tests, no network
```

## Privacy in one paragraph

Your location lives only in `.env` or a repo secret, is rounded to about 1 km before it reaches any API, and is never printed. Your run log, trail preferences and trail cache are gitignored. This repo is public, so its Actions logs are too: the daily workflow plans with demo data on purpose. CrewAI telemetry and tracing are off by default.

## License

MIT

## Related

- [Documentation Index](docs/index.md)
- [Architecture](docs/architecture.md)
- [The Crew](docs/crew.md)
- [Data Sources](docs/data-sources.md)
- [Scoring](docs/scoring.md)
- [Running and Operating Trail-Scout](docs/operations.md)
- [Privacy](docs/privacy.md)
- [Roadmap](docs/roadmap.md)
- [Project Log](docs/log.md)
