---
type: Log
title: Project Log
description: Chronological history of TrailScout, newest first.
tags: [log, history]
status: active
timestamp: "2026-12-15T00:00:00Z"
---

# Project Log

## 2026-12-15

- **No links to the code host.** The site's footer, the About page and the Privacy page no longer link to the repository, and the Questions section is gone. A test keeps any such link off the public pages.
- **About and Privacy match the home page.** Both pages open on the home page's green mountain hero and set their text on rounded cards, in light and dark and on a phone. The About page now says the code is public to read with all rights reserved, no longer MIT.

## 2026-12-12

- **Search without a calendar.** On the public site, Difficulty and How long? (20 minutes to 8 hours) sit in the search bar, and Day and the times appear only once a calendar is imported. Without one, a plan is for any time of the day: any trail length fits and the forecast covers 06:00 to 20:00. The suggested 06:30 start is gone. "Back by" can no longer be at or before "Start after": it moves to 30 minutes after the start ([web-ui.md](web-ui.md#what-it-shows)).
- **Day and time pickers.** The site's own calendar and time lists replace the browser's date and time inputs, in the plan bar and the log card: a month calendar with Today and Tomorrow, a list of times you can also type into, and a Back by list that counts from the start and shows how long each time gives you.
- **trailscout.fyi is live, on its own server.** systemd runs the app behind Caddy, which gets the HTTPS certificates and passes on each visitor's address for the limits. A timer deploys the `release` branch within 5 minutes of a merge and goes back if the new version fails its health check. Caddy keeps no access log, and answers with a sentence while the app restarts, so no log holds a visitor's address or what they typed. The files are in `deploy/server/`, and the privacy page now names the host ([hosting.md](hosting.md#run-on-your-own-server)).
- **Overpass's rules, followed.** Each server gets one query at a time from the app; a 429 leaves that server alone for at least 30 s; a server at capacity is retried after 5, 10 and 20 s; an identical query already on its way is joined, not sent twice; and a search widens once, to 15 km, not 30 km. A ban answer (JSON with an `error`) is a failure, never "no trails here" ([data-sources.md](data-sources.md#trails-openstreetmap)).
- **Live preview.** The local UI's header links to the public website as it would look with this code, started on the next port on first click and stopped with the local UI; `./run.sh` offers it too ([web-ui.md](web-ui.md#live-preview)).
- **Plans show their progress and can be stopped.** While a plan runs, the page says what it is doing and for how long (finding the place, the forecast, the trail search and its widening, then each agent in turn). Stop, or Esc, ends it at the next step ([web-ui.md](web-ui.md)).
- **The same search shows at once.** The page keeps the plans the agents made for 3 hours in the browser, with Plan again to ask afresh. The server still keeps nothing.
- **Faster agents.** Haiku answers without thinking first: 13 s instead of 18 s for a demo plan ([crew.md](crew.md#model-settings-on-crewai-115)).
- **Sturdier trail search.** An Overpass error page or timed-out query is no longer taken, or cached, as "no trails here"; a slow server gets a second one asked alongside after 10 seconds; a third server joins the list ([data-sources.md](data-sources.md)).
- **The page names no model.** The planners read Local model and Hosted model, and "planned by" says the agents. The CLI and the docs still name the models.
- **The history is 10 pull requests.** The repository was rebuilt as a first commit and 10 merged pull requests, and design diagrams are no longer kept in it.
- **The name is TrailScout**, without the hyphen, everywhere:
  - on the website, in the CLI's output and help, and in the docs
  - the GitHub repository `abankar1/TrailScout` and its folder
  - the Python package `trailscout`, the Docker image and Fly app `trailscout` with its volume `trailscout_data`, and the User-Agent `TrailScout/0.3`

  Environment variables keep their `TRAIL_SCOUT_` prefix, so existing settings and Fly secrets still work.
- **The `release` branch is the live site.** The deploy workflow (now "Test and deploy") runs the tests and tries the Docker image on pull requests and pushes to `main` and `release`, but deploys to Fly.io only from a push to `release`. Work reaches trailscout.fyi when `main` is merged into `release` ([operations.md](operations.md#deploy-workflow)).
- **A sample calendar for local runs.** `data/sample-calendar.ics` is a made-up calendar from 1 December 2026 to 31 December 2027, written by `scripts/sample_calendar.py`. It has weekday meetings, school drop-off, Saturday soccer, holidays, a conference and a vacation, a meeting moved and one cancelled, and a few early starts that leave no time to run. Most mornings leave an hour or more. The local web UI offers "Use the sample calendar" under More options, `run.sh` asks whether to use it, and `python main.py --calendar data/sample-calendar.ics` reads it. The public site doesn't offer it ([data-sources.md](data-sources.md#calendar)).
- **"Plan your next trail"** is the website's headline.
- **Choosing a planner shows what it does.** A line under the planners describes the chosen one, for example "No agents: plain scoring picks the trail at once, free." for Rules. Before, Rules and Local Qwen looked the same once chosen, so choosing Rules seemed to do nothing.
- **Switching planners keeps the page still.**
  - The hero sits at the top instead of centring its contents.
  - Replay greys out the Run or Hike switch and More options instead of hiding them.
  - The chosen planner is no longer bold, which had widened it.
  - On a phone the bar keeps its height for Replay.
  - The heading, search bar, planners and options measure the same with all four planners.
- **`config.json` replaces `.env`.** Every setting, the API key included, lives in one gitignored JSON file at the repo root; `config.example.json` lists the keys. A variable set in the environment still wins, so Fly secrets override it. `run.sh` saves a location or key there, readable only by you. `.env.example` is gone, and the tests point `TRAIL_SCOUT_CONFIG` at a file that doesn't exist, so they never read your key ([operations.md](operations.md#configuration)).
- **New defaults.** On your machine local Qwen plans by default: `python main.py`, `run.sh` and the local web UI. When Ollama or the model isn't installed, the rules plan and say why. On the public site, agent mode is the default while it has a key and plans left today ([models-and-replay.md](models-and-replay.md)).
- **No cassettes on the public site.** The Docker image no longer copies `data/cassettes`, the site offers no recorded demo, and it refuses a replay request with a 400.
- **The trail cache keeps places 6 months.** A place's trails are kept 182 days, "no trails here" 30 days, and the cache is capped at 100 MB (`TRAIL_SCOUT_CACHE_MAX_MB`, about 11,000 places). Past the cap, the places used least recently are dropped. Files are written as compact JSON ([data-sources.md](data-sources.md#trails-openstreetmap)).
- **A new landing page.**
  - A large heading over a mountain backdrop.
  - A centered search bar with the Run or Hike switch, Where, Day, times and Find trails.
  - The planners or the agent-mode switch, and More options for the rest.
  - The results appear below, and the page scrolls to them.
  - It replaces the side panel, which left a blank page beside it ([web-ui.md](web-ui.md#the-page)).
- **Hike mode.** A plan can be for a hike instead of a run: the "Run or hike?" choice in the web UI and on the public site, `--hike` on the CLI (`python main.py --llm rules --hike --offline`), or `"activity": "hike"` in `POST /api/plan`. `run.sh` asks "Run or hike?" first, and leaves Replay out of a hike's planners. On the public site a hike's suggested window is 06:30-09:30; a run's stays 06:30-08:00 ([architecture.md](architecture.md#runs-and-hikes)).
- **Walking pace.** A hike is timed at 12, 15 and 20 min per km on Easy, Moderate and Strenuous trails (5, 4 and 3 km/h), everywhere a time on a trail appears, from the window filter to the decision tree. Running pace is unchanged ([scoring.md](scoring.md#run-and-hike-time)).
- **Hike targets.** A hike's usual minutes are easy 60, moderate 90 and long 150 (a run's stay 45, 60 and 100), and a long hike favors Strenuous trails. The rules' hike target puts recovery first, and plans a long hike only on a weekend with no long hike in the last 6 days and at least 150 free minutes.
- **Hikes in the log.** `python main.py log ... --hike`, or the Activity choice on the web page's log card, records a hike. `data/run_log.csv` gains a last column, `activity`: an older log reads as all runs, and its next entry adds the column. On the public site the browser keeps runs and hikes. The training load counts hikes apart from runs (`hikes_7d`, `days_since_last_hike` and the rest); trail freshness and the last five entries cover both, and the report's training-load line adds the hikes ([data-sources.md](data-sources.md#training-load)).
- **The hike crew.** A hike plan's crew reads `config/agents_hike.yaml` and `config/tasks_hike.yaml`: the same four agents and tasks, with a Hiking Coach told to weigh recent runs as well as hikes ("the same legs do both"), answers worded for a hike (`HikeTarget`, `HikeConditionsReport`), and the Score trails tool at walking pace ([crew.md](crew.md#hike-plans)).
- **Replay stays runs only.** The cassettes are recorded run plans, so replay refuses a hike ("Replay cassettes are recorded run plans, so they can't plan a hike. Use --llm qwen, hosted or rules."), and the public site's recorded agents demo is always a run; `run_plan` also refuses to replay or record a hike. The run prompt files, answer classes and Score trails tool are unchanged, and so is the training-load JSON while only runs are logged, so all four recorded days replay with no drift ([models-and-replay.md](models-and-replay.md)).
- **The run rules count hikes.** Once a hike is logged, the rules' run target counts it as an outing, and a long or hard hike as a long or hard day; the reasons then say "run or hike". A run plan's coach sees the hikes in the training load too. With a log of runs only, the targets and the load are exactly as before.
- **"an easy run" and "1 run".** The coach's line about your own effort, and its guardrail's messages, now use "an" before easy (they said "a easy run" and "An moderate run"). Replay never sends either line, because it refuses your own choices and these guardrail messages go out only on a retry. The report's training-load line says "1 run" where it said "1 runs".
- **The log upgrade loses nothing.** Adding the `activity` column keeps every other column and cell, follows a symlink, keeps the file's permissions and any byte-order mark, and replaces the file from a temporary copy beside it. Entries the web UI saves at the same moment are all kept. A file whose first line isn't the log's header is left alone: `log` says so and exits with status 1, and the local web UI answers 409. A log saved from Excel as "CSV UTF-8" reads its first date correctly.
- **The web page.** Times you type stay when you switch between Run and Hike, even if they match a suggestion, and a calendar import keeps them. An easy hike reads "An easy hike". The Save button is off while saving. A saved entry the server would refuse (a trail name over 120 characters) is skipped, so it can't block every plan.
- **`ui --open`.** `python main.py ui --open` opens the web UI in your browser once it answers, and `run.sh`'s Open the web UI uses it.
- A hike plan ran end to end on local Qwen (`qwen3.8:27b`) with demo data: every answer passed its checks. It hasn't run on the hosted models yet ([crew.md](crew.md#hike-plans)).
- Added `tests/test_hikes.py`, 38 tests: pace, targets and fit, the log's new column and its upgrade, the load's JSON, the hike crew's prompts and a whole hike crew run on a scripted stand-in model, the web API, the CLI, the check that every recorded run plan still replays with no drift, and a pin on a run plan's Score trails tool.

## 2026-12-11

- **Public website mode** (`TRAIL_SCOUT_PUBLIC=1`, or `python main.py ui --public`), built for `trailscout.fyi`. No accounts. Each visitor gives their own place and window, and their runs stay in their browser. Plans run as background jobs, with per-visitor limits, security headers and request size caps ([hosting.md](hosting.md)).
- **Agent mode on `claude-haiku-5-5`.** The hosted backend now uses Haiku for all four agents by default, under a cent a plan (the judgment agents were on `claude-opus-5-5`). On the public site a switch turns it on or off, with per-visitor and daily caps and an optional passphrase.
- **Trail choices:** difficulty, route (loop or out and back) and shade, in the web UI and the CLI. Plans suggest up to five trails, with OpenStreetMap links.
- **Calendar import.** A calendar file's busy times set the window, in the web UI or with `--calendar`. The browser strips event names before upload ([web-ui.md](web-ui.md#calendar-import)).
- About and privacy pages. The page's script and styles moved to static files, under a strict Content-Security-Policy.
- A Docker image, a Fly.io config and a deploy workflow that deploys only when a `FLY_API_TOKEN` secret is set.
- Trail cache writes are atomic, and one lookup per place runs at a time, so parallel plans can't corrupt the cache.
- The User-Agent is now `trail-scout/0.3 (+https://trailscout.fyi)`. Training-load lines no longer print "None" when there is no run of a kind.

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
- [The Crew](crew.md)
- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Scoring](scoring.md)
- [Hosting the Public Website](hosting.md)
- [Web UI and Decision Tree](web-ui.md)
- [Data Sources](data-sources.md)
- [Running and Operating TrailScout](operations.md)
- [Documentation Index](index.md)
