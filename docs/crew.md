---
type: Agent Design
title: The Crew
description: TrailScout's four CrewAI agents, their tasks, models and outputs, the hike prompts and answers, the Score trails tool, the guardrails on the coach, selector and brief, and model settings that matter on CrewAI 1.15.
resource: trailscout/crew/crew.py
tags: [crewai, agents, guardrails, models, hikes]
status: active
timestamp: "2026-12-12T00:00:00Z"
---

# The Crew

`TrailScoutCrew` follows the standard CrewAI scaffold: an `@CrewBase` class, agents and tasks described in `config/agents.yaml` and `config/tasks.yaml`, and a sequential process. A hike plan reads `config/agents_hike.yaml` and `config/tasks_hike.yaml` instead (see [Hike plans](#hike-plans)). The Flow fills the tasks' `{placeholders}` with precomputed JSON: the window, the training load, the weather summary, the location label and the candidate count.

## Agents and tasks

The models come from the backend chosen with `--llm` (see [models-and-replay.md](models-and-replay.md)). On the hosted backend all four use `claude-haiku-5-5` by default, under a cent a plan. On local Qwen all four use `qwen3.8:27b`. In replay mode, which plans runs only, their recorded answers play back.

| Agent | Hosted model | Task | Output |
|---|---|---|---|
| Running Coach | `claude-haiku-5-5` | Pick today's effort (rest, easy, moderate or long) and a target time within the window, from the training load | `SessionTarget` |
| Trail Conditions Analyst | `claude-haiku-5-5` | Read the window's forecast, air quality, recent rain and sunrise: shade or open, avoid unpaved or not, earliest start, hazards, gear | `ConditionsReport` |
| Trail Selector | `claude-haiku-5-5` | Call Score trails with the coach's target and the analyst's preference, then pick one trail and up to two alternatives | `TrailPick` |
| Morning Brief Writer | `claude-haiku-5-5` | Write a brief of at most 10 lines: the trail, start and finish times, gear, alternatives, and why | markdown |

The selection task gets the coach's and the analyst's outputs as context; the brief task gets all three. Agents can't delegate, and each has a small iteration cap (3 to 6).

## Hike plans

A plan is for a run (the default) or a hike. A hike plan's crew has the same four agents and tasks, in the same order, with prompts from `config/agents_hike.yaml` and `config/tasks_hike.yaml`. The run files and the run answer classes stay exactly as they were, because the replay cassettes were recorded with them, and replay never plans a hike ([models-and-replay.md](models-and-replay.md)). A whole hike crew runs end to end in `test_a_hike_crew_runs_end_to_end` on a scripted stand-in model. On 2026-12-12 a hike plan also ran on local Qwen (`qwen3.8:27b`) with demo data, one logged run and one logged long hike: every answer passed its checks and the crew made the pick, with no fallback to the rules. It hasn't yet run on the hosted models.

- **Choosing the files.** `TrailScoutCrew(activity="hike")` sets CrewBase's `original_agents_config_path` and `original_tasks_config_path` in `__init__`. In crewai 1.15.44, CrewBase loads the YAML from those two paths right after `__init__` (`load_configurations`), so the agents and tasks are built from the hike files and the run files aren't read. This depends on CrewAI internals, so `test_a_hike_crew_reads_the_hike_prompts` in `tests/test_hikes.py` checks that a hike crew still gets the hike roles, tasks, answers and tool, and a run crew the run ones.
- **Roles.** Hiking Coach, Trail Conditions Analyst, Trail Selector and Morning Brief Writer. Only the coach's role differs from a run plan's.
- **Prompts.** Parallel instructions, written for a hiker at walking pace: the hiking window, Score trails times at hiking pace, and water, layers and sun cover in what to wear or carry. The coach's rules of thumb differ: an easy hike after a hard or long day and a long hike when the morning allows, where the run coach has no two hard or long days in a row and one long run a week. The analyst is told that a hiker is out longer than a runner, so layers matter when it is cool. The coach's task has one extra placeholder, `{hike_minutes}`, which the Flow fills with "easy about 60, moderate about 90, long about 150". It also tells the coach to weigh recent runs as well as hikes: "the same legs do both". `test_the_hike_prompts_parallel_the_run_prompts` checks that both sets have the same agents, tasks and placeholders, apart from `{hike_minutes}`.
- **Training load.** A hike plan's coach always sees the load's hike fields (`hikes_7d`, `days_since_last_hike` and the rest) and an `activity` on each entry of `last_runs` (the last five runs and hikes). A run plan's coach sees them only once a hike has been logged, so a log of runs only gives the same JSON as before.
- **Answers.** The coach answers with `HikeTarget` and the analyst with `HikeConditionsReport`; the selector still answers with `TrailPick`. CrewAI adds the answer's JSON schema, docstring and field descriptions included, to the task prompt. A hike needs its own wording there: "The coach's call for today's hike.", and `target_minutes` as "Hiking time to aim for, at walking pace, within the free window". `SessionTarget` and `ConditionsReport` must keep their recorded text, so the hike answers are separate classes. They subclass the run ones, so the Flow and the brief check read them like the run answers.

## The Score trails tool

`ScoreTrailsTool` (`trailscout/crew/tools.py`) takes `target_minutes`, `preference`, `effort` and optional `exclude_ids`, and returns up to 10 ranked rows as JSON, each with its score breakdown. It scores only the trails that fit today's window, using the shared function described in [scoring.md](scoring.md). The model chooses the inputs; the numbers come back from code.

A hike plan's selector gets `ScoreTrailsTool.for_activity("hike", ...)`. It keeps the name "Score trails" and the same four arguments, but scores at walking pace with the hike effort fit, so the rows' `est_minutes` are walking times. Its description and argument text say so ("fit the free window at hiking pace", "Hiking time to aim for, from the coach", "Today's hike effort, from the coach"). The pace comes from the crew, not from an argument, so the model can't change it. A run plan's tool is exactly as it was when the cassettes were recorded; `test_the_run_tool_is_exactly_as_recorded` pins it as the model gets it, since the replay digest hashes only tool names.

## The guardrails

Three of the four answers are checked in code before anything is reported (`trailscout/crew/guardrails.py`). Each failure goes back to the agent as an error, with up to 2 retries.

### The coach's target

`make_target_guardrail` checks the coach's `SessionTarget` (`HikeTarget` for a hike):

- If you chose an effort or minutes (`--effort`, `--minutes`), the target must keep them. The coach gets them in its task as fixed, and still explains them against the training load. For a hike, the task and the errors speak of the hiker and the hike: the task says, for example, "The hiker asked for a long hike of 150 minutes. Use exactly that effort and target", and an answer with another effort gets back "The hiker asked for an easy hike: set effort to 'easy'." Choosing a hike and nothing else adds no such line to the task.
- The target must not be longer than the free window.
- A rest day has a target of 0 minutes, and any other effort a target above 0.

If the coach still gets it wrong after its retries, the crew raises and the Flow plans with the rules.

### The pick

`make_pick_guardrail` checks the selector's answer:

- The `trail_id` must be one of today's candidates, so the model can't invent a trail.
- The trail's time at the plan's pace (running, or walking for a hike), recomputed by the code and not taken from the model, must fit the window.
- Alternatives are kept only if they are real candidates, and at most two.

After 2 failed retries the crew raises, and the Flow falls back to the rules path. On success the guardrail returns a corrected `TrailPick` with the code's name and its time at the plan's pace.

### The brief's numbers

`make_brief_guardrail` checks that the brief invents no numbers. Every number and clock time in it must appear in one of these places:

- the facts the Flow gave the crew: the date, the window, the weather and the training load (and for a hike, the usual hike lengths)
- the coach's, analyst's or selector's answers
- the picked trail and its alternatives
- a start time (the window's start, or the analyst's start-after time) plus a run or hike time (the coach's target, or a picked trail's minutes at the plan's pace), so "back by 07:24" is allowed when it adds up

List markers such as "1." are ignored, and so is the sign of a number, so "−7 °C" matches "-7". If the writer still invents a number after 2 retries, the plan isn't failed for it. The brief is left out, the report says which numbers didn't match, and the code-written summary of the pick stands in. The pick card and the decision tree never depend on the brief, because they come from the checked answers.

## Model settings on CrewAI 1.15

Set in `trailscout/crew/llms.py`. `TrailScoutCrew` takes two model factories, judgment and writer, so the Flow can hand it hosted, Qwen or cassette models. For the hosted models:

- **No `temperature` or `top_p`.** The newest models reject sampling parameters.
- **Thinking off for Haiku.** The agents make short, structured choices that code then checks, and thinking first made every call slower: on demo data a hosted plan took 18 s with Haiku's adaptive thinking and 13 s without, with half the output tokens, and passed every check both ways. `hosted_llm()` sends `thinking: {"type": "disabled"}` as a plain dict, since CrewAI's own config class would also send `"budget_tokens": null`. Haiku 5.5 allows it at its default effort. Other models keep their adaptive thinking: Opus 5.5 rejects `disabled`.
- **`max_tokens=16000`.** The calls don't stream, so the ceiling stays moderate.
- **Overrides.** `TRAIL_SCOUT_MODEL` replaces the three judgment agents' model; `TRAIL_SCOUT_WRITER_MODEL` replaces the writer's. Both default to `claude-haiku-5-5`, chosen for the public site's cost. `claude-opus-5-5` is a stronger judge at about 40 times the price.

`scripts/smoke_test_models.py` checks both models through CrewAI: a two-call tool loop with a structured answer, and a plain-text task. It passed on 2026-11-27 with `claude-opus-5-5` as the judge. It hasn't yet run with `claude-haiku-5-5` as the judge, so run it before relying on the default. If the tool-loop check fails with a 400 about thinking blocks or `output_format`, set `TRAIL_SCOUT_MODEL=claude-opus-5-5`.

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
- [Running and Operating TrailScout](operations.md)
- [Documentation Index](index.md)
