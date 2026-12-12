---
type: Algorithm
title: Scoring
description: How TrailScout estimates run and hike times and ranks trails, shared by the crew's tool and the free rules path, and how the rules path picks its target.
resource: trailscout/scoring.py
tags: [scoring, rules, algorithm]
status: active
timestamp: "2026-12-12T00:00:00Z"
---

# Scoring

One function, `score_trails` in `trailscout/scoring.py`, ranks trails for both paths: the crew's Score trails tool calls it with the agents' choices, and the rules path calls it with fixed ones.

A plan is for a run (the default) or a hike (`--hike`, or "Run or hike?" in the web UI). Runs and hikes differ in pace, in how difficulty suits each effort, in the usual minutes for each effort and in the rules' targets. The score's weights are the same for both.

## Run and hike time

Length × pace, rounded (`estimate_minutes`). The plan's activity picks the pace, in minutes per km:

| Pace | Easy | Moderate | Strenuous |
|---|---|---|---|
| Run (`PACE_MIN_PER_KM`) | 6.5 | 8 | 10 |
| Hike (`HIKE_PACE_MIN_PER_KM`) | 12 | 15 | 20 |

Walking pace is 5, 4 and 3 km/h. Python rounds halves to even, so Old Mill Path (5.0 km, Easy) takes 32 min running and 60 hiking, and Cedar Hollow Trail (6.5 km, Moderate) 52 and 98. A plan uses its one pace for every time on a trail, from the window filter and the Score trails tool to the pick guardrail, the brief's numbers, the web page and the decision tree.

Trails whose estimated time exceeds the free window are never scored, so a window holds fewer trails for a hike. Of the 32 demo trails, a 90-min window fits 29 at running pace but 16 at walking pace, none of them Strenuous. The demo calendar's 210-min weekend window fits them all running, and all but Summit Scramble (226 min) hiking.

## The score

Each part runs from 0 to 1:

| Part | Weight | Rule |
|---|---|---|
| Duration | 0.40 | `1 − min(1, abs(estimated time − target) / target)`: highest at the target time, not at the size of the window |
| Weather | 0.25 | Preference `any`: 1 for all. Otherwise 1 for a match, 0.5 for mixed surroundings, 0 for the opposite |
| Freshness | 0.20 | 0 if run or hiked in the last 3 days, 0.5 within 7 days, otherwise 1 |
| Effort | 0.15 | How well the trail's difficulty suits today's effort (tables below) |

A favorite gets +0.05. Ties go to the nearer trail, then by name.

For a run (`EFFORT_FIT`):

| Effort | Easy | Moderate | Strenuous |
|---|---|---|---|
| rest | 1.0 | 0.3 | 0.0 |
| easy | 1.0 | 0.6 | 0.1 |
| moderate | 0.5 | 1.0 | 0.6 |
| long | 0.6 | 1.0 | 0.8 |

For a hike (`HIKE_EFFORT_FIT`):

| Effort | Easy | Moderate | Strenuous |
|---|---|---|---|
| rest | 1.0 | 0.3 | 0.0 |
| easy | 1.0 | 0.5 | 0.0 |
| moderate | 0.6 | 1.0 | 0.6 |
| long | 0.3 | 0.8 | 1.0 |

A long hike is the big day out, so steep trails suit it best; an easy hike stays on easy ground.

## The rules path

The rules path stands in for the coach and the analyst.

**Target** (`default_target`). For a run, checked in order:

1. Nothing logged yet, neither runs nor hikes (for example, a first-time visitor on the public site): moderate, 60 min.
2. Six or more runs and hikes in the last week, the latest yesterday: easy, 30 min.
3. A weekend with no long run or hike in the last 6 days: long, 100 min.
4. At least 2 days since the last hard or long run or hike, or no hard or long one logged: moderate, 60 min.
5. Otherwise: easy, 45 min.

Logged hikes count in these rules as runs do, because the same legs do both ([data-sources.md](data-sources.md#training-load)). The reasons speak of runs until a hike is logged; then they say "run or hike", for example "a hard or long run or hike was in the last 2 days" or "six runs or hikes in the last week, so keep it short and easy".

For a hike, `default_target` hands over to `hike_target`, checked in order:

1. Nothing logged yet: moderate, 90 min.
2. Six or more runs and hikes in the last week, the latest yesterday: easy, 45 min.
3. A hard or long run or hike yesterday: easy, 60 min.
4. A weekend with no long hike in the last 6 days: long, 150 min, or moderate, 90 min when the window is under 150 min.
5. Otherwise: moderate, 90 min.

Unlike a run, a hard or long run or hike yesterday comes before the weekend's long outing, because a long hike the day after a hard or long one is what to avoid.

The target never exceeds the free window.

**Your own choices** (`with_request`) replace parts of the target on the rules path, and in the starting shortlist on both paths. An asked effort with no minutes takes its usual length (`EFFORT_MINUTES` for a run: easy 45, moderate 60, long 100 min; `HIKE_EFFORT_MINUTES` for a hike: easy 60, moderate 90, long 150 min). Asked minutes keep the target's effort (easy instead of rest). The result is capped at the window. If the target already has the asked effort, its minutes stay. On the crew path the coach must keep an asked effort and minutes, and picks any minutes you left blank; a hike's coach is told the usual hike lengths. An asked length (`--km`) keeps only trails within 20% of it before scoring (`km_range`).

**Weather preference** (`preference_for`): shaded when it's sunny, when it feels 26 °C or warmer, or when wind reaches 35 km/h; exposed when it's cloudy; otherwise any.

The top score is the pick, and the next two are the alternatives.

## Why it's shaped this way

An earlier version scored trails by how much of the window they filled, so a free morning always got the longest trail: only 4 of the 32 demo trails ever won. Aiming at a target time, adding freshness, and letting the training load set the target fixed that. A test simulates 30 days of planning and logging and requires at least 10 different picks. Mixed surroundings used to count as both shaded and exposed; they now score 0.5 either way.

One known trade-off: a short shaded loop can beat a longer trail that fits the target better, because shade carries a quarter of the score. That showed up in a live Boulder run; the weights are a tuning point.

## Related

- [The Crew](crew.md)
- [Data Sources](data-sources.md)
- [Architecture](architecture.md)
- [Documentation Index](index.md)
