# trail-scout 🏃🌲

An agentic app that plans your morning trail run. Every time it fires, the agent:

1. **Checks your calendar** for the morning's schedule
2. **Works out how much free time** you have before your first meeting (with a get-ready buffer)
3. **Checks the weather** — `Sunny`, `Shaded`, or `Cloudy`
4. **Reads the approved-trails Excel file** (hike name, length, strenuous level, surrounding type)
5. **Suggests one trail** that fits your time window and the weather, plus alternatives

It runs in two modes:

| Mode | When | How it decides |
|------|------|----------------|
| **Claude agent** | `ANTHROPIC_API_KEY` is set | A Claude tool-use loop (`claude-opus-4-8` via the Anthropic SDK tool runner) calls the four tools and reasons about the best pick |
| **Rule-based fallback** | No API key, or `--no-llm` | Deterministic scoring: filter trails by estimated duration vs. free minutes, then rank by weather↔surroundings fit |

All data sources are dummy/mock by design — swap them for real ones later (see [Extending](#extending)).

## Quickstart

```bash
git clone https://github.com/abankar1/trail-scout.git
cd trail-scout
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python main.py
```

Sample output (rule-based mode):

```
Morning run suggestion for 2026-07-14
============================================
Weather:   Sunny (mock (deterministic by date))
Free time: 105 min (06:30-08:15; first event 'Team stand-up' at 09:00)
Morning schedule:
  09:00-09:30  Team stand-up
  11:00-12:00  Project sync

>> Whispering Pines Loop — 8.2 km, Moderate, Shaded forest (~65 min)
...
```

### Options

```bash
python main.py --date 2026-07-19      # plan another day
python main.py --no-llm               # force the rule-based recommender
WEATHER=Cloudy python main.py         # override the mock weather
```

### Enabling the Claude agent

```bash
export ANTHROPIC_API_KEY=sk-ant-...
python main.py
```

The agent defines four tools (`get_morning_schedule`, `get_available_time`, `get_weather`, `get_approved_trails`) and lets Claude drive the loop until it lands on a suggestion. If the API call fails for any reason, the CLI falls back to the rule-based recommender automatically.

## Data (all dummy, regenerable)

| File | Contents |
|------|----------|
| `data/trails.xlsx` | 12 approved trails: **Hike Name, Length (km), Strenuous Level, Surrounding Type** |
| `data/calendar.json` | Two weeks of fake calendar events starting from generation day |

Regenerate anytime:

```bash
python scripts/generate_data.py
```

## Run it daily (GitHub Actions)

`.github/workflows/daily-suggestion.yml` runs the agent every morning (05:30 UTC) and on manual dispatch, writing the suggestion to the workflow run summary. It works with zero secrets in rule-based mode; add an `ANTHROPIC_API_KEY` repo secret to run the Claude agent instead.

## Project layout

```
main.py                    CLI entry point
trail_scout/
  tools.py                 Data sources: calendar, time window, weather, Excel trails
  agent.py                 Claude tool-use loop (Anthropic SDK tool runner)
  recommend.py             Rule-based fallback recommender
scripts/generate_data.py   Dummy-data generator
data/                      trails.xlsx + calendar.json (committed dummy data)
```

## Extending

- **Real calendar** — replace `get_morning_schedule()` in `trail_scout/tools.py` with a Google Calendar / CalDAV fetch; the agent and fallback both consume the same shape.
- **Real weather** — swap `get_weather()` for a free API like [Open-Meteo](https://open-meteo.com/) and map conditions onto `Sunny/Shaded/Cloudy`.
- **Your trails** — edit `data/trails.xlsx` directly; the columns are the only contract.
- **Pace tuning** — adjust `PACE_MIN_PER_KM` in `tools.py` to your own pace per difficulty level.

## License

MIT
