---
type: Roadmap
title: Roadmap
description: Ideas for extending TrailScout, ordered roughly by value for effort, each naming the CrewAI feature or service it would use.
tags: [roadmap, ideas]
status: proposed
timestamp: "2026-12-12T00:00:00Z"
---

# Roadmap

These are not built yet, except where an item says what already exists. They are ordered roughly by value for effort.

1. **Private brief delivery.** The daily workflow sends the brief to Slack, Telegram or email using a secret. This is what would make live-location runs in CI safe.
2. **Accounts on the public site.** A signed-in version of the [public website](hosting.md), for visitors who want their runs, hikes and choices on any device. It needs:
   - a sign-in method
   - a small database for each visitor's runs, hikes and choices
   - a privacy page that covers stored data
3. **Connected calendar.** Today you can import a calendar file ([web-ui.md](web-ui.md#calendar-import)), and the CLI reads one with `--calendar`. Next:
   - on the CLI, read a private calendar link (an ICS feed) kept as a secret
   - for signed-in visitors, read free/busy times from Google Calendar, which needs Google's OAuth app verification
4. **Trail closures researcher.** A fifth agent using the NPS Alerts API (free key, US national parks) and a web-search tool to read recent trail reports and closures.
5. **Travel time to the trailhead.** Use OSRM or OpenRouteService to take drive time out of the free window, and let the selector weigh closer trails.
6. **Confirm or swap the pick.** An interactive mode using CrewAI Flow's `human_feedback` to accept, swap or shorten the pick before the brief is written.
7. **Weekly planner crew.** A Sunday branch of the Flow plans the week (the long run on the freest morning, plus rest days) and the daily crew follows it.
8. **Strava or Garmin import.** Fill the run log automatically.
9. **Gear and fuel advisor agent.** Layers, a headlamp and water from the run or hike time, temperature and sunrise.
10. **Group runs.** One coach agent per runner, each with their own pace and calendar, negotiating a shared trail.
11. **Evaluation set.** Fixed scenarios checking that runs and hikes fit the window, trails don't repeat within 3 days, and effort matches load. It would compare the crew with the rules path, and use `crew.test()` for model-judged quality.
12. **Cost and tracing.** Log `token_usage` per run (the report already prints it in crew mode) and add opt-in tracing.
13. **Keep the daily run alive.** GitHub disables schedules after 60 days without a push. Add a keepalive or an external scheduler, and a cron in your time zone.

Smaller tuning items:

- Revisit the scoring weights, since a short shaded loop can beat a trail that fits the target better ([scoring.md](scoring.md)).
- Offer a turnaround point on long out-and-back trails instead of dropping them.
- Join forest relations whose outer rings are split across several ways, for better shade estimates.
- Move the public site's limits, daily count and plan queue to a shared store before running more than one machine ([hosting.md](hosting.md#one-machine-on-purpose)).
- Record hike plans as replay cassettes too. The cassettes are recorded run plans, so replay refuses a hike ([models-and-replay.md](models-and-replay.md)).

## Related

- [Architecture](architecture.md)
- [Scoring](scoring.md)
- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Hosting the Public Website](hosting.md)
- [Web UI and Decision Tree](web-ui.md)
- [Project Log](log.md)
- [Documentation Index](index.md)
