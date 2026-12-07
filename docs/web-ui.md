---
type: Guide
title: Web UI and Decision Tree
description: Trail-Scout's local web UI (FastAPI and one HTML page), its JSON API, and the decision tree shown after a trail is picked.
resource: trail_scout/web/app.py
tags: [ui, fastapi, decision-tree]
status: active
timestamp: "2026-12-06T00:00:00Z"
---

# Web UI and Decision Tree

## Start it

```bash
python main.py ui              # http://127.0.0.1:8000
python main.py ui --port 8080
./run.sh ui
```

It binds to `127.0.0.1` by default because it is a local tool. It reads the same `.env` as the CLI.

## What it shows

- **Planner picker.** Replay cassette (the default), local Qwen, hosted models and rules. A planner that can't run is greyed out with the reason, for example "Ollama is not installed" or "Set ANTHROPIC_API_KEY".
- **Inputs.** Replay offers the [recorded demo days](models-and-replay.md). The other planners take a day, a place and a search radius, plus **Your own choices**: effort, duration, trail length, start and back-by time. Each one left blank is decided by the coach (or the rules) and the calendar; see [operations.md](operations.md#your-own-choices).
- **Where.** A list of options opens under the field. Before you type, it offers "Your saved location" (when `TRAIL_SCOUT_LOCATION` is set) and "Demo data (no location)". As you type a town, it adds matching places from the Open-Meteo geocoding API, with region and country, for example "Boulder: Colorado, United States". Typing a state or country after a comma ranks it first: "Springfield, IL" lists Illinois first. Arrow keys and Enter pick one, and Escape closes the list. Typed `lat,lon` is used as is, rounded to about 1 km. Leaving the field blank means your saved location, or demo data if you have none. A place that can't be found is refused with a message, rather than quietly falling back to demo data.
- **The pick.** Distance, difficulty, surroundings, estimated time, the free window, the effort, alternatives, and any notes such as a fallback to the rules.
- **No trails nearby.** When OpenStreetMap has no trails within 30 km of the place, or can't be reached, the card says so instead of showing a pick. When you asked for a length and no trail that fits the window is about that long, it reads "No trail of about 9 km" instead.
- **The decision tree** (next section).
- **The brief** from the writer agent, on crew planners.
- **The full trace.** The same text report the CLI prints.
- **Log a run.** The same as `python main.py log`.

A local model takes a few minutes, so the button shows progress. The server runs one plan at a time. The first Qwen plan starts Ollama if it isn't running; it then stays up for later plans and stops when the UI stops ([details](models-and-replay.md#ollama-runs-only-when-needed)).

## The decision tree

`trail_scout/decision_tree.py` turns a finished plan into the chain of questions the planner answered. Each node says who answered it: the calendar, the trail data, an agent with its model, the rules, or "you" for a choice you made ("you + coach" when you set only the effort or only the minutes).

1. **Free time this morning?** The window, from the calendar. If no trail fits, the tree ends here at a dead end.
2. **Which trails fit the window?** How many candidates survive, and from where.
3. **Today's effort?** The coach's (or the rules') effort and target time, with the training load behind it.
4. **Which surroundings suit the weather?** The conditions analyst's (or the rules') preference, with hazards and start time.
5. **Which trail?** The candidates ranked with the target, effort and preference actually used. Each one is marked as the pick (✔), an alternative (○) or not chosen (✗), with its rank, score and score breakdown.

The ranking is recomputed with the same scoring the selector's tool uses, so a crew pick that isn't the top score shows its real rank. The CLI prints the same tree after the report; `--quiet` hides it.

## API

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/options` | (none) | Planners and whether each can run, recorded days, today's date |
| `GET /api/places?q=boul` | (none) | Up to 8 places matching the text: `value` (what to send as `near`), `name`, `detail` (region and country), `label`. No coordinates. |
| `POST /api/plan` | `backend`, `day`, `near`, `radius_km`, `offline`, and optionally `effort`, `minutes`, `km`, `start`, `end` (HH:MM) | The pick, alternatives, window, weather, load, agents' outputs, brief, notes, text report and `tree` |
| `POST /api/log` | `trail`, `minutes`, `effort`, `km`, `day`, `notes` | A confirmation message |

A plan that can't run as asked, such as replaying a day with no cassette, replay with your own choices, minutes that don't fit your window, or a place that can't be found, returns 400 with the reason. Place searches are cached in memory while the server runs. If the geocoding API can't be reached, `/api/places` returns an empty list with an `error` and the field still takes free text.

## Related

- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Architecture](architecture.md)
- [Scoring](scoring.md)
- [Running and Operating Trail-Scout](operations.md)
- [Documentation Index](index.md)
