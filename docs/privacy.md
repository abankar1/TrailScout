---
type: Policy
title: Privacy
description: What TrailScout sends to third parties, what stays on your machine or in a visitor's browser, what the public website keeps, and why the public repo's daily workflow plans with demo data.
tags: [privacy, security]
status: active
timestamp: "2026-12-12T00:00:00Z"
---

# Privacy

## What leaves your machine

- **To Open-Meteo:** your coordinates rounded to about 1 km, the dates, and, for trail difficulty, sampled trail points. A place name you type is sent to its geocoding API. In the web UI that includes the partial text in the Where field as you type (after two letters), to fetch suggestions.
- **To Overpass (OpenStreetMap):** a bounding box around your rounded location.
- **To a model:** with `replay` or `rules`, nothing. With `qwen`, the task inputs go only to Ollama, which runs on your machine (or wherever `OLLAMA_HOST` points). With `hosted` (`--llm hosted`, the local UI's Hosted model, or agent mode on the public site), the task inputs go to the hosted model API. The task inputs are the place label, the date, whether it's a run or a hike, the window and that morning's busy times, the weather summary, the training load, any effort, minutes or trail length you asked for, and today's candidate trails. The training load is totals plus your last five runs and hikes, each with its date, trail, distance, time and effort; from a local log, also its notes. An imported calendar contributes times only, labelled "busy".
- **To CrewAI:** nothing. `main.py` sets `CREWAI_DISABLE_TELEMETRY`, `CREWAI_TRACING_ENABLED=false` and `OTEL_SDK_DISABLED` unless you set them yourself.

Every request uses the generic `TrailScout/0.3 (+https://trailscout.fyi)` User-Agent. The web UI listens on `127.0.0.1` only, unless you run it as the public website.

## What stays local

Gitignored, because they are personal or reveal where you live: `config.json` (your location and API key; also kept out of the Docker image), `data/run_log.csv`, `data/trail_prefs.csv`, and `data/cache/`, whose trail files are named after your rounded coordinates. Reports never print coordinates; they show a place name or "your saved location".

## The public website

Run as a public website ([hosting.md](hosting.md)), the app has no accounts, cookies or analytics, and it never uses the server's own location or run log:

- **In the visitor's browser (localStorage):** their logged runs and hikes, the busy times from an imported calendar, their last choices, the agent mode switch, and the plans agent mode made in the last 3 hours (so the same search shows at once).
- **Sent with a plan:** the place, day, times and choices they entered, their runs and hikes from the last 60 days, and that day's busy times. The finished plan is kept in memory for 15 minutes so the page can fetch it.
- **Logging a run or hike:** the entry, notes included, goes to the server to be checked and comes straight back for the browser to keep. The server keeps none of it, and plans are sent the entries without their notes.
- **Calendar files:** event names, places, notes, guests and links are removed in the browser before upload. The server returns the busy mornings and keeps nothing.
- **The log:** method, path, status and time, plus the error's type and location in the code when a plan fails. No IP addresses or typed text. Addresses are held in memory for the rate limits only, at most half an hour.
- **On disk:** the trail cache, named by place coordinates rounded to about 1 km, and the day's count of agent-mode plans.

The site's own privacy page (`trailscout/web/static/privacy.html`, served at `/privacy`) says this to visitors.

## Why CI plans with demo data

The repository is public, so its Actions logs and job summaries are public too. A live plan lists trails near your home, which gives away roughly where you live. The daily workflow therefore runs `python main.py --offline` and passes no location. Drop `--offline` and add a `TRAIL_SCOUT_LOCATION` secret only if the repository becomes private or the brief is delivered privately (an idea on the [roadmap](roadmap.md)).

The recorded test fixtures come from a public place (Boulder, CO), never from your location. The replay cassettes in `data/cassettes/` hold only fictional demo data: replay and recording ignore your location and your real run log.

## Related

- [Data Sources](data-sources.md)
- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Running and Operating TrailScout](operations.md)
- [Hosting the Public Website](hosting.md)
- [Roadmap](roadmap.md)
- [Documentation Index](index.md)
