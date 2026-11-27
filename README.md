# Trail-Scout 🏃🌲

A multi-agent app that plans your morning trail run. Before every answer it prints its working: your calendar, the free window, the weather, your training load, and the trails it considered.

## How it works

**Models choose, code computes.** Windows, distances, run times, scores and weather figures all come from plain Python. Agents make the judgment calls on top of them.

| Data | Live source | Offline / demo |
|---|---|---|
| Weather, sunrise, air quality, recent rain | [Open-Meteo](https://open-meteo.com/) (free, no key) | hash-of-date mock (`WEATHER=` overrides) |
| Trails near you | OpenStreetMap via the [Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API) (free, no key), elevation from Open-Meteo, cached 7 days | `data/trails.csv` (32 fictional trails) |
| Calendar | `data/schedule.json`, a weekday template with optional dated overrides | same |
| Training load | `data/run_log.csv` from `python main.py log ...` | synthetic two-week history |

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

The coach, conditions analyst and selector use `claude-opus-5-5`; the brief writer uses `claude-haiku-5-5`. The smoke test passed with both models on CrewAI 1.15.44 (2026-11-27). Override them with `TRAIL_SCOUT_MODEL` and `TRAIL_SCOUT_WRITER_MODEL`. If the smoke test fails on the judgment model's tool loop, set `TRAIL_SCOUT_MODEL=claude-opus-4-8`. Add `--show-agents` to watch CrewAI's live agent log. CrewAI telemetry and tracing are off by default.

### Log your runs

```bash
python main.py log --trail "Mesa Trail" --minutes 52 --effort easy
python main.py log --trail demo:old-mill-path --minutes 35 --effort hard --date 2026-12-03
```

The coach reads the log: after a hard or long day it eases off, and the selector avoids trails you ran in the last few days.

### Options

```bash
python main.py --date 2026-12-05     # plan another day
python main.py --radius-km 10        # wider trail search (default 6 km)
python main.py --no-llm              # force the free rules path
python main.py --quiet               # answer only, no trace
```

`data/trail_prefs.csv` (optional, gitignored) blocks trails or marks favorites:

```
trail,status,note
Mesa Trail,favorite,
osm:way:12345,block,runs along a busy road
```

## Privacy

- Your location lives only in `.env` or a repo secret. Coordinates are rounded to about 1 km before reaching Open-Meteo or Overpass, and reports never print them.
- `data/run_log.csv`, `data/trail_prefs.csv` and `data/cache/` are gitignored.
- This repo is public, so its Actions logs and job summaries are public. The daily workflow runs with `--offline` (demo data) on purpose: a live plan lists trails near your home. Only change that for a private repo or private delivery.

## Daily run (GitHub Actions)

`.github/workflows/daily-suggestion.yml` runs the tests and a demo plan every day at 05:30 UTC and on manual dispatch. Add an `ANTHROPIC_API_KEY` secret to run the crew. GitHub turns scheduled workflows off after 60 days without a push; re-enable it from the Actions tab.

## Tests

```bash
python -m pytest -q
```

No network: API responses recorded at a public demo location (`scripts/capture_fixtures.py`) are replayed.

## Project layout

```
main.py                        CLI: plan (default) and `log`
trail_scout/
  flow.py                      TrailScoutFlow: gather, route, crew or rules
  crew/crew.py                 @CrewBase crew; config/agents.yaml, config/tasks.yaml
  crew/tools.py                "Score trails" tool
  crew/guardrails.py           closed-vocabulary check on the pick
  crew/llms.py                 model settings
  scoring.py                   shared scoring and the rules path's targets
  recommend.py                 rules path and the report
  runlog.py                    run log and training load
  tools.py                     demo data and the free-window rule
  providers/                   location, weather (Open-Meteo), trails (Overpass)
scripts/                       generate_data, capture_fixtures, smoke_test_models
tests/                         pytest suite and fixtures
```

## Ideas for later

Private brief delivery (Slack, Telegram or email), a real calendar from an ICS link, a trail-closures researcher agent, travel time to the trailhead, a confirm-or-swap step with a person in the loop, a weekly planner crew, Strava import, a gear advisor, group runs, an evaluation set, and token-cost tracking.

## License

MIT
