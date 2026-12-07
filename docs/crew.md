---
type: Agent Design
title: The Crew
description: Trail-Scout's four CrewAI agents, their tasks, models and outputs, the Score trails tool, the guardrails on the coach, selector and brief, and model settings that matter on CrewAI 1.15.
resource: trail_scout/crew/crew.py
tags: [crewai, agents, guardrails, models]
status: active
timestamp: "2026-12-06T00:00:00Z"
---

# The Crew

`TrailScoutCrew` follows the standard CrewAI scaffold: an `@CrewBase` class, agents and tasks described in `config/agents.yaml` and `config/tasks.yaml`, and a sequential process. The Flow fills the tasks' `{placeholders}` with precomputed JSON: the window, the training load, the weather summary, the location label and the candidate count.

## Agents and tasks

The models come from the backend chosen with `--llm` (see [models-and-replay.md](models-and-replay.md)). On the hosted backend the judgment agents use `claude-opus-5-5` and the writer uses `claude-haiku-5-5`. On local Qwen all four use `qwen3.8:27b`. In replay mode their recorded answers play back.

| Agent | Hosted model | Task | Output |
|---|---|---|---|
| Running Coach | `claude-opus-5-5` | Pick today's effort (rest, easy, moderate or long) and a target time within the window, from the training load | `SessionTarget` |
| Trail Conditions Analyst | `claude-opus-5-5` | Read the window's forecast, air quality, recent rain and sunrise: shade or open, avoid unpaved or not, earliest start, hazards, gear | `ConditionsReport` |
| Trail Selector | `claude-opus-5-5` | Call Score trails with the coach's target and the analyst's preference, then pick one trail and up to two alternatives | `TrailPick` |
| Morning Brief Writer | `claude-haiku-5-5` | Write a brief of at most 10 lines: the trail, start and finish times, gear, alternatives, and why | markdown |

The selection task gets the coach's and the analyst's outputs as context; the brief task gets all three. Agents can't delegate, and each has a small iteration cap (3 to 6).

## The Score trails tool

`ScoreTrailsTool` (`trail_scout/crew/tools.py`) takes `target_minutes`, `preference`, `effort` and optional `exclude_ids`, and returns up to 10 ranked rows as JSON, each with its score breakdown. It scores only the trails that fit today's window, using the shared function described in [scoring.md](scoring.md). The model chooses the inputs; the numbers come back from code.

## The guardrails

Three of the four answers are checked in code before anything is reported (`trail_scout/crew/guardrails.py`). Each failure goes back to the agent as an error, with up to 2 retries.

### The coach's target

`make_target_guardrail` checks the coach's `SessionTarget`:

- If you chose an effort or minutes (`--effort`, `--minutes`), the target must keep them. The coach gets them in its task as fixed, and still explains them against the training load.
- The target must not be longer than the free window.
- A rest day has a target of 0 minutes, and any other effort a target above 0.

If the coach still gets it wrong after its retries, the crew raises and the Flow plans with the rules.

### The pick

`make_pick_guardrail` checks the selector's answer:

- The `trail_id` must be one of today's candidates, so the model can't invent a trail.
- The trail's run time, recomputed by the code and not taken from the model, must fit the window.
- Alternatives are kept only if they are real candidates, and at most two.

After 2 failed retries the crew raises, and the Flow falls back to the rules path. On success the guardrail returns a corrected `TrailPick` with the code's name and run time.

### The brief's numbers

`make_brief_guardrail` checks that the brief invents no numbers. Every number and clock time in it must appear in one of these places:

- the facts the Flow gave the crew: the date, the window, the weather and the training load
- the coach's, analyst's or selector's answers
- the picked trail and its alternatives
- a start time (the window's start, or the analyst's start-after time) plus a run time (the coach's target, or a picked trail's minutes), so "back by 07:24" is allowed when it adds up

List markers such as "1." are ignored, and so is the sign of a number, so "−7 °C" matches "-7". If the writer still invents a number after 2 retries, the plan isn't failed for it. The brief is left out, the report says which numbers didn't match, and the code-written summary of the pick stands in. The pick card and the decision tree never depend on the brief, because they come from the checked answers.

## Model settings on CrewAI 1.15

Set in `trail_scout/crew/llms.py`. `TrailScoutCrew` takes two model factories, judgment and writer, so the Flow can hand it hosted, Qwen or cassette models. For the hosted models:

- **No `temperature` or `top_p`.** The newest models reject sampling parameters.
- **No thinking setting.** CrewAI 1.15 accepts only `enabled` or `disabled`, and Opus 5.5 rejects both. Left unset, the model uses its adaptive thinking.
- **`max_tokens=16000`.** The calls don't stream, so the ceiling stays moderate.
- **Overrides.** `TRAIL_SCOUT_MODEL` replaces the three judgment agents' model; `TRAIL_SCOUT_WRITER_MODEL` replaces the writer's.

`scripts/smoke_test_models.py` checks both models through CrewAI: a two-call tool loop with a structured answer, and a plain-text task. It passed on 2026-11-27. If the tool-loop check ever fails with a 400 about thinking blocks or `output_format`, set `TRAIL_SCOUT_MODEL=claude-opus-4-8`.

## CrewAI gotchas found while building it

- `@CrewBase` builds the agents while the class is being constructed, so per-run data must go into `__init__`, not a setter called afterwards.
- A guardrail function must not carry string annotations: CrewAI validates its return annotation, and `from __future__ import annotations` breaks that check.
- During a guardrail, the task's `pydantic` output isn't filled in yet, so the guardrail parses the raw text itself.
- A Flow listener can't have the same name as the router label it listens to.
- Agent roles written as folded YAML end in a newline; the cassette code strips it before using the role as a key.
- CrewAI assumes an 8,192-token window for models its catalog doesn't know, such as local Ollama models. Pass `context_window_size`.

## Related

- [Architecture](architecture.md)
- [Scoring](scoring.md)
- [Model Backends and Replay Cassettes](models-and-replay.md)
- [Running and Operating Trail-Scout](operations.md)
- [Documentation Index](index.md)
