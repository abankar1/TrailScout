---
type: Guide
title: Web UI and Decision Tree
description: TrailScout's web UI (FastAPI, one page, a script and a stylesheet), as a local tool or a public website. Covers the landing page and its search bar, who plans by default, the run or hike choice, the trail choices, calendar import, its JSON API and job queue, and the decision tree shown after a trail is picked.
resource: trailscout/web/app.py
tags: [ui, fastapi, decision-tree, calendar, public-site]
status: active
timestamp: "2026-12-12T00:00:00Z"
---

# Web UI and Decision Tree

## Start it

```bash
python main.py ui              # http://127.0.0.1:8000
python main.py ui --open       # the same, and open it in your browser once it's ready
python main.py ui --port 8080
python main.py ui --public     # as the public website runs it (see hosting.md)
./run.sh ui
```

It binds to `127.0.0.1` by default because it is a local tool, and it reads the same `config.json` as the CLI ([operations.md](operations.md#configuration)). The same app runs as the public website at `trailscout.fyi` in public mode: no planner picker, no recorded demos, no server location, and each visitor's runs and hikes kept in their own browser. See [hosting.md](hosting.md).

### Live preview

**Live preview**, in the local page's header, opens the public website as it would look with this code, in a new tab. The first click starts it (about a second): a second server in public mode, as `python main.py ui --public` runs it, on the first free port after the local UI's (8001 beside 8000), bound to `127.0.0.1`. Later clicks open the running one.

- Its own port is its own origin, so its browser storage (logged runs, an imported calendar, kept plans, last choices) stays apart from the local page's, as the real site's does.
- It runs this checkout's code with your `config.json`, so agent mode there plans on the hosted model with your key, within the public site's limits (a few plans an hour, the daily cap).
- It stops when the local UI stops. If the local UI is killed without stopping it, it notices and stops itself within a few seconds.
- A public-mode TrailScout already answering on one of those ports (for example `./run.sh ui --public --port 8001`, also in `./run.sh`'s menu as "Preview the live website") is opened as it is and left running.
- The public site has no Live preview link, and `/preview` is 404 there.

## The page

- **A large heading**, "Plan your next trail", over a green mountain backdrop (`/static/hero.svg`, served by the app, as the Content-Security-Policy requires), with a line on what TrailScout does. The heading and search bar sit at a fixed place from the top, so nothing that changes below them moves them.
- **A search bar in the middle.**
  - A Run or Hike switch above it.
  - In the bar: Where, Difficulty, **How long?** and **Find trails**.
  - When a calendar sets the window (always on the local tool, and on the public site once you import one), a second row adds Day and the start and back-by times, with the button.
  - On a phone the bar's fields stack, with the button last.
- **Under the bar:**
  - Who plans: the planners (local tool) or the Agent mode switch (public site). On the local tool, a line under the planners says what the chosen one does.
  - **More options**, which opens a panel with the kind of run or hike, the search radius and calendar import. Its label counts the choices you've set, for example "More options (2 set)". It opens by itself when choices kept from last time are set.
- **Three steps** ("Where and how long", "Forecast and trails", "Your trail") fill the space under the hero until the first plan.
- **The results** appear below the bar, in place of the steps. The page scrolls to them once they're drawn, and back to the message if a plan fails.
- **Log a run or hike you did** is a closed card at the foot.
- It follows the system's dark mode, and moves without smooth scrolling when the system asks for reduced motion.

## What it shows

- **Who plans.**
  - **Local tool:** a row of planners: Replay cassette, Local model (Qwen through Ollama), Hosted model and Rules. The local model is the default when it can run here; otherwise the rules are. The page names no model: its labels, the line under them and a plan's "planned by" say only "the agents" (the CLI's report and these docs still name them).
    - The line under them says what the chosen one does, for example "No agents: plain scoring picks the trail at once, free." for Rules. Hovering over any planner shows the same.
    - One that can't run is greyed out, and hovering says why, for example "Ollama is not installed" or "Set ANTHROPIC_API_KEY in config.json."
    - Replay swaps the bar's fields for a list of recorded demo days. The Run or Hike switch shows Run and More options stays where it is (open or closed), both greyed out, because the recordings are run plans on fixed inputs. Choosing another planner turns them back on, with your earlier choices.
    - Switching planners moves nothing else on the page. On a phone, where the bar's fields stack, the bar keeps its height for Replay.
  - **Public site:** an **Agent mode** switch, on by default while agent mode is available. On, the four agents plan (on `claude-haiku-5-5`, which the page doesn't name); off, the rules plan at once. There are no recorded demos: the site's image carries no cassettes, and a replay request is refused.
- **Run or hike?** Run (the default) or Hike (walking pace).
  - A hike times each trail at walking pace (Easy 12, Moderate 15 and Strenuous 20 minutes per km), so the same window fits fewer trails ([scoring.md](scoring.md)).
  - When effort is blank and the length is "Any length", the planner decides from your recent hikes and runs, with a hike's usual lengths: easy about 60, moderate about 90 and long about 150 minutes.
  - The headings follow the choice: "Plan a hike", "When can you hike?" and "What kind of hike?". The hint adds "Times are at walking pace."
  - The recorded demo days are run plans, so the Replay planner greys this switch out at Run.
- **Where.**
  - A list of options opens under the field. Before you type, it offers "Your saved location" (local tool, when `TRAIL_SCOUT_LOCATION` is set) and "Demo data (no location)".
  - As you type a town, it adds matching places from the Open-Meteo geocoding API, with region and country, for example "Boulder: Colorado, United States". Typing a state or country after a comma ranks it first: "Springfield, IL" lists Illinois first.
  - Arrow keys and Enter pick one; Escape closes the list. Typed `lat,lon` is used as is, rounded to about 1 km.
  - A place that can't be found is refused with a message, rather than quietly falling back to demo data.
- **Difficulty** (easy, moderate or strenuous) and **How long?** (20 minutes to 8 hours), in the bar. "Any" leaves them to the planner.
- **Trails within.** The search radius, from 3 to 50 km.
- **When.**
  - **Public site, no calendar:** no day or times. The plan is for any time of the day: today, or tomorrow from 16:00. Any trail length fits, and the forecast covers 06:00 to 20:00. The card reads "Any time that day.", and the decision tree starts with "When? any time that day".
  - **With a calendar:** Day and "When can you run (or hike)?" appear. Blank times let the calendar's busy times set the window ([Calendar import](#calendar-import)); a start or back-by time you set replaces the calendar's. On the local tool, the demo calendar sets the window until you import one.
  - "Back by" stays after "Start after": an end at or before the start moves to 30 minutes after it.
- **The day and time pickers** (`static/picker.js`, the site's own, in place of the browser's date and time inputs).
  - **Day** opens a month calendar: today ringed, the chosen day filled, days outside the range greyed out (on the public site, today to a week ahead), and Today and Tomorrow buttons. The field reads, for example, "Sun, Dec 13" with "Tomorrow" beside it. Arrow keys move by day and week, Page Up and Page Down by month, Enter picks and Escape closes. The log card's Day uses the same calendar, up to today, with Yesterday and Today buttons.
  - **Start after** opens a list of times every 15 minutes, from early morning. You can type instead: "8", "830", "8:30", "8.30" or "8:30 pm". Something that isn't a time shakes the field and stays to be fixed; Escape puts the last time back.
  - **Back by** lists only times after the start, counted from it, with how long each gives you: after an 08:32 start, "08:47 · 15 min", "09:02 · 30 min" and so on.
  - Both lists start with "Calendar decides", which clears the time. On a touch screen the lists step every 5 minutes and no keyboard opens over them.
  - Each keeps its value in a hidden input with the field's usual id (`day`, `start`, `end`, `log-day`), so the rest of the page reads and sets them as before.
- **What kind of run (or hike)?** In More options. Each choice left as "Any" is decided for you ([operations.md](operations.md#your-own-choices)):
  - effort (easy, moderate or long), and trail length (kept within 20%)
  - route (loop or out and back)
  - shade (shaded or open; mixed trails count as either)
- **Remembered choices.** The page keeps your last choices, Run or hike included, in the browser (localStorage) and fills them in next time. If any of them are in **More options**, that panel opens. Times saved by the older page, which filled in suggested times, come back only if you typed them.
- **While it plans.** A line says what the plan is doing and for how long: finding the place, checking the forecast, looking for trails (and widening the search), then which agent is working, for example "The trail selector is picking the trail (agent 3 of 4)… 21 s".
- **Stop.** The button beside that line, or Esc, ends the plan. The page clears at once and says "Stopped"; the server ends the plan at its next step (during a trail lookup, within a second) and a plan still waiting in line never starts.
- **The same search again.** A plan the agents made, locally or hosted, is kept in the browser for 3 hours (up to 8 plans). The same search, with the same place, day, choices, calendar and logged runs, shows it at once with "The same search as at 10:42, so this is that plan." and **Plan again** to ask the agents afresh. Rules plans are instant and never kept, and neither is a plan that fell back to the rules. Deleting your runs or your calendar deletes the kept plans.
- **The pick.** Distance, difficulty, surroundings, estimated time (at walking pace for a hike), route, distance away, the free window and the effort. For a hike the effort reads, for example, "A moderate hike, about 90 min at walking pace." or "An easy hike, ..."; a rest day reads as it does for a run. Real trails link to their OpenStreetMap page.
- **More trails.** The next-ranked trails, up to five suggestions in all, plus any notes, such as a fallback to the rules.
- **No trail.**
  - When OpenStreetMap has no trails within 15 km of the place, or can't be reached, the card says so instead of showing a pick.
  - When no trail fits the window, the card says so and suggests a short run from home, or a short walk for a hike.
  - When your choices rule out every trail that fits the window, it names them, for example "none of the 12 trails that fit the window is rated easy and a loop". It then suggests fewer choices, a longer window or a bigger radius. With no window ("any time that day") it says "trails nearby" and doesn't suggest a longer window.
- **The decision tree** (next section).
- **The brief** from the writer agent, on crew planners.
- **The full trace.** The same text report the CLI prints.
- **Log a run or hike.** The card has an Activity choice, Run or Hike. The button reads "Save run" or "Save hike", is off while a save is under way, and the activity stays selected after saving. For a trail TrailScout knows, a blank distance is estimated from the minutes at that activity's pace.
  - **Local tool:** the same as `python main.py log` (with `--hike` for a hike).
  - **Public site:** the browser keeps each run or hike and sends the last 60 days with each plan, so the coach sees your recent training. Nothing is stored on the server. A line counts what's saved, for example "3 runs and 2 hikes saved in this browser.", and "Clear them" asks before deleting them all. A saved entry the server would refuse (a trail id or name over 120 characters) is skipped, so it can't block every plan.

### How a plan runs

- **A background job.** The page shows progress while it waits. It checks every 0.6 s for quick plans and every 1.5 s for agent plans, and says when a plan is waiting in line.
- **Several at once.** Up to 4 rules or replay plans run together, plus 2 hosted plans and 1 local Qwen plan.
- **Ollama.** The first Qwen plan starts Ollama if it isn't running. Ollama then stays up for later plans and stops when the UI stops ([details](models-and-replay.md#ollama-runs-only-when-needed)).
- **No inline code.** The page loads its script and styles from `/static/app.js` and `/static/app.css`, which lets the server send a strict Content-Security-Policy.

## Calendar import

Someone who'd rather not connect a calendar can import a calendar file instead. Google Calendar, Apple Calendar and Outlook can all export one, and the page says how. Here is what happens to it:

1. **The browser strips the file.** It keeps only the times, durations, repeat rules and time zones. It drops event names, places, notes, guests, links and alarms, and one-off events that ended before yesterday.
2. **The server works out the busy mornings** (`trailscout/providers/ics.py`, using `icalendar` and `recurring-ical-events`). For the next 14 days, in the visitor's time zone, it finds each day's busy times before 12:00.
   - It handles repeating events, repeats that were moved or cancelled, and events that run overnight.
   - It skips all-day, free and cancelled events, and events that repeat every hour or minute.
   - It keeps nothing.
3. **The browser keeps the result.** It sends a day's busy times with each plan for that day. "Remove calendar" forgets them. Several files can be imported at once, for example one per calendar.

The window follows the same rule as the demo calendar:

- It starts at 06:30, or when a busy time already under way then ends.
- It ends 45 minutes before the next busy time, and by 10:00 at the latest.
- A start time you set replaces 06:30, and the calendar sets only the end. If you set both times, yours win, and the trace notes what the calendar allowed.

On the local tool, **Use the sample calendar** imports `data/sample-calendar.ics` the same way, a made-up year from 1 December 2026 to 31 December 2027, so you can try this without exporting your own ([data-sources.md](data-sources.md#calendar)). The public site doesn't offer it.

In the CLI, `--calendar FILE.ics` does the same ([operations.md](operations.md#your-own-choices)).

## The decision tree

`trailscout/decision_tree.py` turns a finished plan into the chain of questions the planner answered. Each node says who answered it:

- the calendar ("your calendar" for an imported one)
- the trail data
- an agent, with its model
- the rules
- "you" for a choice you made, or "you + coach" when you set only the effort or only the minutes

The questions:

1. **Free time this morning?** The window, with the busy times behind it. If no trail fits, the tree ends here at a dead end. On the public site with no calendar or times it is **When?**, answered "any time that day".
2. **Which trails fit the window?** ("Which trails are nearby?" with no window.) How many candidates are left, where they came from, and which of your choices (length, difficulty, route, shade) narrowed them. When none are left, the question names the choice, for example "Which trails are rated easy?", and the tree ends there.
3. **Today's effort?** The coach's (or the rules') effort and target time, with the training load behind it.
4. **Which surroundings suit the weather?** The conditions analyst's (or the rules') preference, with hazards and start time.
5. **Which trail?** The candidates ranked by the target, effort and preference the planner actually used. Each one is marked as the pick (✔), an alternative (○) or not chosen (✗), with its rank, score and score breakdown.

For a hike, trail times are at walking pace and the effort reads, for example, "long hike, about 150 min". When no trail fits, the dead end suggests a short walk from home.

The ranking is recomputed with the same scoring the selector's tool uses, so a crew pick that isn't the top score shows its real rank. The CLI prints the same tree after the report; `--quiet` hides it.

## API

| Method and path | Body | Returns |
|---|---|---|
| `GET /api/options` | (none) | Planners and whether each can run, the `default` planner, recorded days (none on the public site), today's date, the default radius, how many days a calendar covers (`calendar_days`) and whether the sample calendar is on offer (`sample_calendar`, local only). On the public site, also `agent_mode` (`available`, `used_up`, `left_today`, `passphrase`, `why`; no model name), and how many days ahead a plan may be (`max_days_ahead`) |
| `GET /api/places?q=boul` | (none) | Up to 8 places matching the text: `value` (what to send as `near`), `name`, `detail` (region and country), `label`. No coordinates |
| `POST /api/plan` | `day`, `near`, `radius_km`, `offline`. Optional: `backend` (left out: the `default` from `/api/options`), `activity` (`run`, the default, or `hike`), `effort`, `minutes`, `km`, `start` and `end` (HH:MM), `difficulty` (`Easy`, `Moderate`, `Strenuous`), `shape` (`loop`, `out-and-back`), `surroundings` (`shaded`, `exposed`), `busy` (that day's busy times, `[{"start", "end"}]`). Public site only: `runs` (the visitor's logged runs and hikes; a hike has `"activity": "hike"`) and `passphrase`. On the public site, no `busy`, `start` or `end` plans for any time that day, and the result has `"any_time": true` | `202` with a `job` id |
| `GET /api/plan/{job}` | (none) | `status`: `queued` (with `position` in line), `running` (with `stage`, what it is doing now), `done` (with `result`), `error` (with `error`) or `stopped`; and `elapsed_s`. The result holds `activity` (`run` or `hike`), the pick, `alternatives`, `more`, the window, weather and load, the agents' outputs, the brief, notes, the text report, the `tree`, and `calendar` (true when an imported calendar set the window). Each trail's `est_minutes` is at the plan's pace |
| `POST /api/plan/{job}/stop` | (none) | `status`: `stopped` for a plan still in line, `stopping` for a running one (it ends at its next step), or the finished plan's status. `404` once the plan has expired |
| `POST /api/calendar` | `ics` (a stripped calendar, up to 1 MB), `tz` (an IANA zone such as `America/Denver`), `first` (the visitor's today) | `first`, `days`, `busy` (each day's busy times before 12:00) and `count` |
| `GET /api/sample-calendar` | (none) | `data/sample-calendar.ics` as `text/calendar`, for the page to import. Local tool only: 404 on the public site |
| `POST /api/log` | `trail`, `minutes`, `effort`, `activity` (`run`, the default, or `hike`), `km`, `day`, `notes` | A confirmation, for example "Logged Old Mill Path: 60 min, 5.0 km, easy hike on 2026-12-05." (on the public site it starts "Saved in this browser:"), and `known_trail`. On the public site, also the checked `run` for the browser to keep, with `"activity": "hike"` for a hike. Locally, `409` with the reason when the run log file isn't a run log; the file is left as it was |
| `GET /healthz` | (none) | `{"ok": true}`, for the host's health check |
| `GET /preview` | (none) | Local tool only: starts the [live preview](#live-preview) if it isn't running and redirects (`303`) to it. `503` with the reason if it can't start; `404` on the public site |

A plan that can't run as asked returns 400 with the reason, before any job starts. For example:

- replaying a day with no cassette, or replay with your own choices or a hike
- replay on the public site, which has no recorded demos
- minutes that don't fit your window
- a place that can't be found
- on the public site, no window, or a day more than a week away

Other responses:

- **503** when the queue is full.
- **429** when a visitor hits a limit ([hosting.md](hosting.md#other-limits)).
- Finished jobs are kept for 15 minutes, and job ids are random.

Place searches are cached in memory while the server runs. If the geocoding API can't be reached, `/api/places` returns an empty list with an `error`, and the field still takes free text.

## Related

- [Hosting the Public Website](hosting.md)
- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Architecture](architecture.md)
- [Scoring](scoring.md)
- [Running and Operating TrailScout](operations.md)
- [Documentation Index](index.md)
