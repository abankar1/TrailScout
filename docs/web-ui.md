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
- **Inputs.** Replay offers the [recorded demo days](models-and-replay.md). The other planners take a day, a place (blank means your saved location, or demo data if you have none) and a search radius.
- **The pick.** Distance, difficulty, surroundings, estimated time, the free window, the effort, alternatives, and any notes such as a fallback to the rules.
- **The decision tree** (next section).
- **The brief** from the writer agent, on crew planners.
- **The full trace.** The same text report the CLI prints.
- **Log a run.** The same as `python main.py log`.

A local model takes a few minutes, so the button shows progress. The server runs one plan at a time. The first Qwen plan starts Ollama if it isn't running; it then stays up for later plans and stops when the UI stops ([details](models-and-replay.md#ollama-runs-only-when-needed)).

## The decision tree

`trail_scout/decision_tree.py` turns a finished plan into the chain of questions the planner answered. Each node says who answered it: the calendar, the trail data, an agent with its model, or the rules.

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
| `POST /api/plan` | `backend`, `day`, `near`, `radius_km`, `offline` | The pick, alternatives, window, weather, load, agents' outputs, brief, notes, text report and `tree` |
| `POST /api/log` | `trail`, `minutes`, `effort`, `km`, `day`, `notes` | A confirmation message |

A plan that can't run as asked, such as replaying a day with no cassette, returns 400 with the reason.

## Related

- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Architecture](architecture.md)
- [Scoring](scoring.md)
- [Running and Operating Trail-Scout](operations.md)
- [Documentation Index](index.md)
