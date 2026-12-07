---
type: Architecture
title: Architecture
description: How a Trail-Scout plan is made, from the CrewAI Flow's plain-Python data gathering to the crew or the rules path and the printed report.
resource: trail_scout/flow.py
tags: [architecture, crewai, flow]
status: active
timestamp: "2026-12-06T00:00:00Z"
---

# Architecture

## The one rule

**Models choose, code computes.** Every number a plan depends on comes from plain Python: the free window, trail lengths and run times, distances, weather figures, training load and trail scores. The agents receive those as task inputs or through a tool, and make the judgment calls on top. Deterministic guardrails check three of the four answers: the coach's target must keep any effort and minutes you chose and fit the window, the selector can only return a trail that the code put on today's candidate list, and the brief may only use numbers from the plan.

## Step by step

1. **Gather.** The Flow reads the calendar and computes the free window, resolves your location, fetches the weather and nearby trails, and summarizes your training load. Weather and location have demo fallbacks; whenever one is used, a note is added to the report. Trails for a real place come only from OpenStreetMap: when there are none, even after widening the search, the plan ends with no pick and says why. Trails that can't fit the window are dropped here, and a starting shortlist is scored with the rules path's default target. The sources are described in [data-sources.md](data-sources.md).
2. **Route.** No trail fits: `no_fit`, and the report suggests a short run from home. The backend is `rules`: `rules`. Otherwise (`replay`, `qwen` or `hosted`): `crew`.
3. **Crew.** Four agents run in order, each with a typed output, on the models the backend supplies ([models-and-replay.md](models-and-replay.md)). The selector calls the Score trails tool, which runs the same scoring as the rules path. Any exception from the crew (a bad key, a model error, a failed guardrail) is caught, noted, and the rules path runs instead. See [crew.md](crew.md).
4. **Rules.** A fixed target from the training load and day of week, a weather preference from the forecast, and the shared scoring. Free and deterministic. See [scoring.md](scoring.md).
5. **Report.** The calendar, window, weather, training load, shortlist and every agent's (or the rules') reasoning print before the pick, and the decision tree after it ([web-ui.md](web-ui.md)). `--quiet` prints only the answer.

## Code map

| Module | Role |
|---|---|
| `main.py` | CLI: plan (default), `log` and `ui`; loads `.env`; turns CrewAI telemetry off |
| `run.sh` | Sets up `.venv`; asks what to do when run without arguments |
| `trail_scout/web/` | FastAPI app and its one HTML page |
| `trail_scout/cassettes.py` | Recording and replaying the crew's model calls |
| `trail_scout/decision_tree.py` | The decision tree behind a pick, as data and as text |
| `trail_scout/flow.py` | `TrailScoutFlow` and `run_plan()` |
| `trail_scout/crew/` | `crew.py` (`@CrewBase`), `config/agents.yaml`, `config/tasks.yaml`, `tools.py`, `guardrails.py`, `llms.py` (backends) |
| `trail_scout/scoring.py` | Shared scoring, the rules path's target and weather preference |
| `trail_scout/recommend.py` | The rules path and the report |
| `trail_scout/models.py` | Pydantic shapes, including the Flow state `ScoutState` |
| `trail_scout/tools.py` | Calendar template, free-window rule, demo weather and demo trails |
| `trail_scout/runlog.py` | Run log and training load |
| `trail_scout/providers/` | Location, Open-Meteo weather, OpenStreetMap trails, shared HTTP client |

## Related

- [The Crew](crew.md)
- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Web UI and Decision Tree](web-ui.md)
- [Data Sources](data-sources.md)
- [Scoring](scoring.md)
- [Running and Operating Trail-Scout](operations.md)
- [Documentation Index](index.md)
