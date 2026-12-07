---
type: Log
title: Project Log
description: Chronological history of Trail-Scout, newest first.
tags: [log, history]
status: active
timestamp: "2026-12-06T00:00:00Z"
---

# Project Log

## 2026-12-06

- Your own choices: by default the coach and the calendar still decide, but `--effort`, `--minutes`, `--km`, `--start` and `--end` (and the same fields in the web UI and questions in `run.sh`) set the effort, run time, trail length and window. The coach's guardrail keeps the chosen effort and minutes; a length keeps trails within 20%. Replay refuses them.
- Added `run.sh`, a one-command way to set up and run the app; with no arguments it asks what to do.
- The crew can run on a local Qwen (`qwen3.8:27b` through Ollama) as well as the hosted models, chosen with `--llm`.
- Two more guardrails. The coach's target must fit the free window (and a rest day means 0 minutes). The brief may only use numbers from the plan; a brief that keeps inventing them is left out, with a note, instead of failing the plan.
- Real places get real trails or none. With nothing mapped nearby, the search widens from 6 km to 15 km and then 30 km. If there's still nothing, or OpenStreetMap can't be reached, the plan says so instead of showing fictional demo trails. A "no trails here" result is cached for a day, not a week.
- Replay days can be listed (`--list-replays`), and a replay in a terminal asks which recorded day to use.
- The web UI's Where field lists places as you type (Open-Meteo geocoding), plus your saved location and demo data, and refuses a place it can't find.
- Ollama runs only when needed: a Qwen plan or recording starts `ollama serve` if nothing is running and stops it on exit, in the CLI, the web UI, the recording script and `run.sh`. A server you started yourself is left alone.
- Added replay cassettes: crew runs on four demo days recorded with local Qwen, replayed with no model. Replay is now the default planner.
- Added a local web UI (FastAPI and one HTML page) and a decision tree after every pick, in the UI and the terminal.

## 2026-12-05

- Documentation rewritten as an Open Knowledge Format bundle: the README plus `docs/` (index, architecture, crew, data sources, scoring, operations, privacy, roadmap and this log).

## 2026-11-27

- The model smoke test passed with `claude-opus-5-5` and `claude-haiku-5-5` on CrewAI 1.15.44.
- The multi-agent rebuild merged to `main` (`e714738`, `b08c170`).

## 2026-11-23

- Rebuilt as a CrewAI project: a Flow that gathers data in plain Python, and a crew of four agents (coach, conditions analyst, trail selector, brief writer). The single-agent tool loop was removed.
- Added live weather from Open-Meteo and real nearby trails from OpenStreetMap, with caching, retries, a mirror and demo fallbacks.
- Added the run log and `log` command; training load drives the effort.
- Fixed the review findings: the calendar became a weekday template (the fixed-date file had run out on 2026-07-27), scoring stopped always picking the longest trail, mixed surroundings stopped counting twice, and the free window got one consistent 10:00 cap.
- Moved to Python 3.11, since CrewAI needs 3.13 or older. Added the pytest suite with recorded fixtures. The daily workflow now runs the tests and plans offline.

## 2026-09-13

- The daily workflow's last scheduled run. GitHub then disabled it after 60 days without a push.

## 2026-07-14

- First version: a single-agent tool loop and a rule-based fallback over mock calendar, weather and a trails spreadsheet (later a CSV of 32 trails), with a daily GitHub Actions workflow.

## Related

- [Roadmap](roadmap.md)
- [Architecture](architecture.md)
- [Documentation Index](index.md)
