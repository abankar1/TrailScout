---
type: Architecture
title: Architecture
description: How a TrailScout plan is made, from the CrewAI Flow's plain-Python data gathering to the crew or the rules path and the printed report.
resource: trailscout/flow.py
tags: [architecture, crewai, flow, hikes]
status: active
timestamp: "2026-12-12T00:00:00Z"
---

# Architecture

## The one rule

**Models choose, code computes.** Every number a plan depends on comes from plain Python: the free window, trail lengths and run or hike times, distances, weather figures, training load and trail scores. The agents receive those as task inputs or through a tool, and make the judgment calls on top. Deterministic guardrails check three of the four answers: the coach's target must keep any effort and minutes you chose and fit the window, the selector can only return a trail that the code put on today's candidate list, and the brief may only use numbers from the plan.

## Step by step

1. **Gather.** The Flow computes the free window from the calendar (the demo calendar or an imported one) or your own times, resolves your location, fetches the weather and nearby trails, and summarizes your training load. Weather and location have demo fallbacks; whenever one is used, a note is added to the report. Trails for a real place come only from OpenStreetMap: when there are none, even after widening the search, the plan ends with no pick and says why. Trails that can't fit the window at the plan's pace (running, or walking for a hike) are dropped here, and a starting shortlist is scored with the rules path's default target for that activity. The sources are described in [data-sources.md](data-sources.md).
2. **Route.** No trail fits: `no_fit`, and the report suggests a short run from home (a short walk, for a hike). The backend is `rules`: `rules`. Otherwise (`replay`, `qwen` or `hosted`): `crew`.
3. **Crew.** Four agents run in order, each with a typed output, on the models the backend supplies ([models-and-replay.md](models-and-replay.md)). The selector calls the Score trails tool, which runs the same scoring as the rules path. A hike plan's crew reads the hike prompts ([Runs and hikes](#runs-and-hikes)). Any exception from the crew (a bad key, a model error, a failed guardrail) is caught, noted, and the rules path runs instead. See [crew.md](crew.md).
4. **Rules.** A fixed target from the training load and day of week (a hike target for a hike), a weather preference from the forecast, and the shared scoring at the plan's pace. Free and deterministic. See [scoring.md](scoring.md).
5. **Report.** The calendar, window, weather, training load, shortlist and every agent's (or the rules') reasoning print before the pick, and the decision tree after it ([web-ui.md](web-ui.md)). `--quiet` prints only the answer.

## Runs and hikes

A plan is for a run (the default) or a hike: `--hike` on the CLI, or `"activity": "hike"` in `POST /api/plan`, which the web page sends when you choose Hike. `RunRequest.activity` holds the choice, "hike" or None for a run, so a plain run plan sets nothing. `ScoutState.activity` reads it as "hike" or "run". That one value sets the pace wherever a trail's length becomes time: the window filter and starting shortlist in gather, the rules, the Score trails tool, the pick guardrail, the brief's allowed times, the report, the web page and the decision tree. A run is timed at running pace (6.5, 8 and 10 min per km on Easy, Moderate and Strenuous trails) and a hike at walking pace (12, 15 and 20). The same value picks a hike's usual minutes per effort (easy 60, moderate 90, long 150), how well each difficulty suits a hike's effort, and the rules' hike target ([scoring.md](scoring.md)).

Logged hikes reach every plan. Each log entry says whether it was a run or a hike (the `activity` column in `data/run_log.csv`, or the browser's log on the public site). The training load counts hikes apart from runs, and the rules count both as outings, so a logged hike changes a run plan's target and its coach's load too ([data-sources.md](data-sources.md#training-load), [scoring.md](scoring.md#the-rules-path)).

A hike plan's crew is the same four agents and tasks, briefed for a hike from `config/agents_hike.yaml` and `config/tasks_hike.yaml`. Its coach and analyst answer with `HikeTarget` and `HikeConditionsReport`, the hike coach also gets the usual hike lengths, and the Score trails tool scores at walking pace. How the crew picks the hike files is in [crew.md](crew.md#hike-plans).

The run prompt files, the run answer classes and a run plan's Score trails tool are unchanged, and so is the training-load JSON while only runs are logged. So the four replay cassettes still replay with no drift. They are recorded run plans, so `check_backend` refuses a hike on replay before the Flow starts, and `run_plan` refuses to replay or record one ([models-and-replay.md](models-and-replay.md)).

## Code map

| Module | Role |
|---|---|
| `main.py` | CLI: plan (default), `log` and `ui`; loads `config.json`; turns CrewAI telemetry off |
| `trailscout/config.py` | Copies `config.json` into the environment at startup, without overriding variables already set |
| `run.sh` | Sets up `.venv`; asks what to do when run without arguments |
| `trailscout/web/` | FastAPI app (`app.py`), plan jobs (`jobs.py`), rate limits and the daily agent cap (`limits.py`), public-site settings (`settings.py`), and the page with its script and styles (`static/`) |
| `trailscout/cassettes.py` | Recording and replaying the crew's model calls |
| `trailscout/decision_tree.py` | The decision tree behind a pick, as data and as text |
| `trailscout/flow.py` | `TrailScoutFlow` and `run_plan()` |
| `trailscout/progress.py` | What a running plan is doing, for the page, and stopping it: the Flow, the trail search and each agent call `step()`, which raises `Stopped` once the runner presses Stop |
| `trailscout/crew/` | `crew.py` (`@CrewBase`), `config/agents.yaml` and `config/tasks.yaml` (`agents_hike.yaml` and `tasks_hike.yaml` for a hike), `tools.py`, `guardrails.py`, `llms.py` (backends) |
| `trailscout/scoring.py` | Shared scoring, running and walking pace, the rules path's run and hike targets, and weather preference |
| `trailscout/recommend.py` | The rules path and the report |
| `trailscout/models.py` | Pydantic shapes, including the Flow state `ScoutState` |
| `trailscout/tools.py` | Calendar template, free-window rule, demo weather and demo trails |
| `trailscout/runlog.py` | Run log (runs and hikes) and training load |
| `trailscout/providers/` | Location, Open-Meteo weather, OpenStreetMap trails, calendar files (`ics.py`), shared HTTP client |

## Related

- [The Crew](crew.md)
- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Web UI and Decision Tree](web-ui.md)
- [Hosting the Public Website](hosting.md)
- [Data Sources](data-sources.md)
- [Scoring](scoring.md)
- [Running and Operating TrailScout](operations.md)
- [Documentation Index](index.md)
