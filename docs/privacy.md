---
type: Policy
title: Privacy
description: What Trail-Scout sends to third parties, what stays on your machine, and why the public repo's daily workflow plans with demo data.
tags: [privacy, security]
status: active
timestamp: "2026-12-06T00:00:00Z"
---

# Privacy

## What leaves your machine

- **To Open-Meteo:** your coordinates rounded to about 1 km, the dates, and, for trail difficulty, sampled trail points. A place name you type is sent to its geocoding API. In the web UI that includes the partial text in the Where field as you type (after two letters), to fetch suggestions.
- **To Overpass (OpenStreetMap):** a bounding box around your rounded location.
- **To a model:** with `replay` or `rules`, nothing. With `qwen`, the task inputs go only to Ollama, which runs on your machine (or wherever `OLLAMA_HOST` points). With `hosted`, the task inputs go to the hosted model API. The task inputs are the place label, the window, the weather summary, the training-load summary and today's candidate trails.
- **To CrewAI:** nothing. `main.py` sets `CREWAI_DISABLE_TELEMETRY`, `CREWAI_TRACING_ENABLED=false` and `OTEL_SDK_DISABLED` unless you set them yourself.

Every request uses the generic `trail-scout/0.2` User-Agent. The web UI listens on `127.0.0.1` only.

## What stays local

Gitignored, because they are personal or reveal where you live: `.env`, `data/run_log.csv`, `data/trail_prefs.csv`, and `data/cache/`, whose trail files are named after your rounded coordinates. Reports never print coordinates; they show a place name or "your saved location".

## Why CI plans with demo data

The repository is public, so its Actions logs and job summaries are public too. A live plan lists trails near your home, which gives away roughly where you live. The daily workflow therefore runs `python main.py --offline` and passes no location. Drop `--offline` and add a `TRAIL_SCOUT_LOCATION` secret only if the repository becomes private or the brief is delivered privately (an idea on the [roadmap](roadmap.md)).

The recorded test fixtures come from a public place (Boulder, CO), never from your location. The replay cassettes in `data/cassettes/` hold only fictional demo data: replay and recording ignore your location and your real run log.

## Related

- [Data Sources](data-sources.md)
- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Running and Operating Trail-Scout](operations.md)
- [Documentation Index](index.md)
