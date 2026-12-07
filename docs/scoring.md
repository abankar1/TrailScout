---
type: Algorithm
title: Scoring
description: How Trail-Scout estimates run times and ranks trails, shared by the crew's tool and the free rules path, and how the rules path picks its target.
resource: trail_scout/scoring.py
tags: [scoring, rules, algorithm]
status: active
timestamp: "2026-12-05T00:00:00Z"
---

# Scoring

One function, `score_trails` in `trail_scout/scoring.py`, ranks trails for both paths: the crew's Score trails tool calls it with the agents' choices, and the rules path calls it with fixed ones.

## Run time

Length × pace, rounded: Easy 6.5, Moderate 8 and Strenuous 10 minutes per km. Trails whose run time exceeds the free window are never scored.

## The score

Each part runs from 0 to 1:

| Part | Weight | Rule |
|---|---|---|
| Duration | 0.40 | `1 − min(1, abs(run time − target) / target)`: highest at the target time, not at the size of the window |
| Weather | 0.25 | Preference `any`: 1 for all. Otherwise 1 for a match, 0.5 for mixed surroundings, 0 for the opposite |
| Freshness | 0.20 | 0 if run in the last 3 days, 0.5 within 7 days, otherwise 1 |
| Effort | 0.15 | How well the trail's difficulty suits today's effort (table below) |

A favorite gets +0.05. Ties go to the nearer trail, then by name.

| Effort | Easy | Moderate | Strenuous |
|---|---|---|---|
| rest | 1.0 | 0.3 | 0.0 |
| easy | 1.0 | 0.6 | 0.1 |
| moderate | 0.5 | 1.0 | 0.6 |
| long | 0.6 | 1.0 | 0.8 |

## The rules path

The rules path stands in for the coach and the analyst.

**Target** (`default_target`), checked in order:

1. Six runs in the last week, the latest yesterday: easy, 30 min.
2. A weekend with no long run in the last 6 days: long, 100 min.
3. At least 2 days since the last hard or long run: moderate, 60 min.
4. Otherwise: easy, 45 min.

The target never exceeds the free window.

**Your own choices** (`with_request`) replace parts of the target, on both paths: an asked effort with no minutes takes its usual length (easy 45, moderate 60, long 100 min), asked minutes keep the chosen effort, and the result is capped at the window. An asked length (`--km`) keeps only trails within 20% of it before scoring (`km_range`).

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
