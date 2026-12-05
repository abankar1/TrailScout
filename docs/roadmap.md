---
type: Roadmap
title: Roadmap
description: Ideas for extending Trail-Scout, ordered roughly by value for effort, each naming the CrewAI feature it would exercise.
tags: [roadmap, ideas]
status: proposed
timestamp: "2026-12-05T00:00:00Z"
---

# Roadmap

None of these are built. They are ordered roughly by value for effort.

1. **Private brief delivery.** The daily workflow sends the brief to Slack, Telegram or email using a secret. This is what would make live-location runs in CI safe.
2. **Real calendar.** Read a private Google Calendar ICS link (a secret) in place of the weekday template.
3. **Trail closures researcher.** A fifth agent using the NPS Alerts API (free key, US national parks) and a web-search tool to read recent trail reports and closures.
4. **Travel time to the trailhead.** Use OSRM or OpenRouteService to take drive time out of the free window, and let the selector weigh closer trails.
5. **Confirm or swap the pick.** An interactive mode using CrewAI Flow's `human_feedback` to accept, swap or shorten the pick before the brief is written.
6. **Weekly planner crew.** A Sunday branch of the Flow plans the week (the long run on the freest morning, plus rest days) and the daily crew follows it.
7. **Strava or Garmin import.** Fill the run log automatically.
8. **Gear and fuel advisor agent.** Layers, a headlamp and water from the run time, temperature and sunrise.
9. **Group runs.** One coach agent per runner, each with their own pace and calendar, negotiating a shared trail.
10. **Evaluation set.** Fixed scenarios checking that runs fit the window, trails don't repeat within 3 days, and effort matches load; compare the crew with the rules path, and use `crew.test()` for model-judged quality.
11. **Cost and tracing.** Log `token_usage` per run (the report already prints it in crew mode) and add opt-in tracing.
12. **Keep the daily run alive.** A keepalive or an external scheduler, since GitHub disables schedules after 60 days without a push, and a cron in your time zone.

Smaller tuning items:

- Revisit the scoring weights, since a short shaded loop can beat a trail that fits the target better ([scoring.md](scoring.md)).
- Offer a turnaround point on long out-and-back trails instead of dropping them.
- Join forest relations whose outer rings are split across several ways, for better shade estimates.

## Related

- [Architecture](architecture.md)
- [Scoring](scoring.md)
- [Project Log](log.md)
- [Documentation Index](index.md)
