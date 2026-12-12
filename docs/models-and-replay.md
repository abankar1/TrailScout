---
type: Design
title: Model Backends and Replay Cassettes
description: The four ways TrailScout can plan (replay cassette, local Qwen through Ollama, hosted models, rules), how cassettes record and replay the crew's model calls for run plans, and how to re-record them.
resource: trailscout/cassettes.py
tags: [models, ollama, qwen, replay, cassettes, crewai]
status: active
timestamp: "2026-12-12T00:00:00Z"
---

# Model Backends and Replay Cassettes

The crew's agents don't care which model answers them. `--llm` (or the planner picker in the [web UI](web-ui.md)) chooses one of four backends:

| Backend | What answers | Cost | Data |
|---|---|---|---|
| `qwen` (default) | `qwen3.8:27b` running locally in Ollama | Free; a few minutes a plan | Demo or live |
| `replay` | Recorded answers from `data/cassettes/` | Free, instant, no model | Demo run plans only (no hikes); not on the public site |
| `hosted` | `claude-haiku-5-5` for all four agents, through the model API | Under a cent a plan | Demo or live |
| `rules` | No crew: the deterministic [rules path](scoring.md) | Free, instant | Demo or live |

The hosted backend defaults to `claude-haiku-5-5` for every agent, about $0.003 to $0.006 a plan, which is what keeps the public site's agent mode affordable ([hosting.md](hosting.md#agent-mode)). `TRAIL_SCOUT_MODEL=claude-opus-5-5` gives the three judgment agents a stronger model at about 40 times the price ([crew.md](crew.md#model-settings-on-crewai-115)).

Who plans when nobody chooses:

- **On your machine** (the CLI, `run.sh` and the local web UI): local Qwen. When Ollama or the model isn't installed, the rules plan instead, and the CLI says why on stderr.
- **On the public site:** agent mode (`hosted`) while the site has a key and plans left today; otherwise the rules. The site has no recorded demos: its image carries no cassettes, and it refuses `replay`.

`--no-llm` still works and means `--llm rules`. Every crew backend keeps the safety net described in [architecture.md](architecture.md): if the crew fails, the Flow plans with the rules and says so.

## Local Qwen through Ollama

CrewAI 1.15 has a native Ollama provider that talks to Ollama's OpenAI-compatible endpoint, so `trailscout/crew/llms.py` builds `LLM(model="ollama/qwen3.8:27b", base_url=".../v1")`. Qwen 3.8 supports native tool calls, so the trail selector calls Score trails the same way the hosted models do. All four agents use the same local model.

- **Setup.** Install Ollama and `ollama pull qwen3.8:27b` (17 GB, Q4_K_M). It runs fully on the GPU of a 48 GB Apple Silicon Mac. You don't need to start Ollama yourself: see the next section.
- **Context window.** CrewAI's model catalog doesn't know local models and assumes 8,192 tokens, which makes it summarize too early. `llms.py` passes the 32,768 tokens Ollama serves; change it with `TRAIL_SCOUT_QWEN_CONTEXT`.
- **Overrides.** `TRAIL_SCOUT_QWEN_MODEL` picks another Ollama model. `OLLAMA_HOST` points at another machine.
- **Speed.** A demo plan takes about 2 to 3 minutes: five model calls of roughly 12,500 tokens in all.

### Ollama runs only when needed

TrailScout starts Ollama only when a plan or a recording actually calls the local model, and stops it afterwards (`ensure_ollama` and `stop_started_ollama` in `trailscout/crew/llms.py`):

- **Checking.** Qwen counts as available when Ollama answers, or when the `ollama` binary is installed and the model's manifest is on disk (under `~/.ollama/models`, or `OLLAMA_MODELS`). Checking starts nothing.
- **Starting.** When the crew is about to run on Qwen and nothing answers at `OLLAMA_HOST`, TrailScout runs `ollama serve` and waits until it answers. Its output goes to `data/cache/ollama.log`. Replay, rules and hosted plans never start it, and neither does a Qwen plan whose window fits no trail.
- **Stopping.** A server TrailScout started stops when the process that started it exits: after a CLI plan, after the recording script, or when the web UI shuts down. Ctrl+C, SIGTERM and SIGHUP all stop it too. The model unloads with it.
- **Your own server is left alone.** If Ollama was already running (`ollama serve` or the Ollama app), TrailScout uses it and never stops it.
- **Remote hosts.** When `OLLAMA_HOST` points at another machine, that server must already be running.

## Replay cassettes

A cassette is one recorded crew run on a fixed demo scenario: the demo calendar, demo weather and demo trails for that date, plus the synthetic run history. Each one is a run plan; there are no hike cassettes. Replaying it runs the real Flow, crew, Score trails tool and guardrails; only the model answers come from the file. That makes the whole multi-agent path free, fast and repeatable, which is why it's the default.

**How it works** (`trailscout/cassettes.py`). `CassetteLLM` is a CrewAI `BaseLLM`:

- **Recording.** It wraps a live model, passes every call through, and stores the answer under the agent's role. Text, structured answers (pydantic models) and native tool calls are all stored as JSON.
- **Replaying.** It returns each agent's recorded answers in order. It reports the same tool-calling ability the recording used, so CrewAI takes the same path.
- **Drift.** Each call also stores a digest of its request. It hashes the messages, the names of the tools offered and the answer's class name. The messages hold the prompts with the Flow's inputs filled in, a structured answer's JSON schema, earlier answers and tool results. If the inputs changed since recording, for example an edited `data/schedule.json` or a `WEATHER` override, the replay still runs and the report says which agents drifted. The digest leaves out the tools' descriptions and argument text. All four cassettes use native tool calls, which send those in a separate tool list, so rewording Score trails alone shows no drift; a test pins the run tool instead (below).
- **Isolation.** In replay mode the Flow ignores your location and your real run log, because the recorded answers only make sense for the demo inputs. For the same reason replay refuses your own effort, minutes, trail choices, window or calendar. It refuses a hike too, with "Replay cassettes are recorded run plans, so they can't plan a hike. Use --llm qwen, hosted or rules." (`check_backend` in `trailscout/flow.py`). So `python main.py --hike` with the default replay prints that and exits with status 2, and below that check `run_plan` itself refuses to replay or record a hike. The web UI replays a recorded day as a run plan, whatever its Run or hike choice says, and `./run.sh` leaves Replay out of a hike's planners.

**Recorded scenarios:**

| Day | Scenario |
|---|---|
| 2026-12-07 | Monday: cloudy, 105 free minutes |
| 2026-12-10 | Thursday: sunny, 150 free minutes |
| 2026-12-11 | Friday: cloudy, only 75 free minutes |
| 2026-12-13 | Sunday: sunny, 210 free minutes, long-run day |

`python main.py --list-replays` lists the recorded days. In a terminal, a replay without `--date` asks which recorded day to use (Enter takes the first); without a terminal, as in scripts and CI, it uses the first. The web UI and `./run.sh` show the same list. Asking for a day with no cassette is an error that lists the recorded days.

**Re-record** after changing the run prompts (`agents.yaml`, `tasks.yaml`), the run answer classes (`SessionTarget`, `ConditionsReport`, `TrailPick`), the training-load JSON, a run plan's Score trails tool or the demo data:

```bash
python scripts/record_cassettes.py                    # all scenarios with local Qwen
python scripts/record_cassettes.py --day 2026-12-13   # one scenario
python scripts/record_cassettes.py --llm hosted       # record with the hosted models instead
```

The demo data is fictional, so the cassettes are committed. The tests replay every cassette and check that the pick matches the recording and that no agent drifted.

`scripts/record_cassettes.py` plans every scenario as a run and has no hike option, and `run_plan` refuses to record a hike, so the hike prompts ([crew.md](crew.md#hike-plans)) and the hike tool can change without a re-record. `test_run_plans_still_match_the_recordings` in `tests/test_hikes.py` also replays every cassette and fails if a run plan drifts, and `test_the_run_tool_is_exactly_as_recorded` pins a run plan's Score trails tool, which the digest leaves out.

## Related

- [The Crew](crew.md)
- [Architecture](architecture.md)
- [Scoring](scoring.md)
- [Web UI and Decision Tree](web-ui.md)
- [Running and Operating TrailScout](operations.md)
- [Privacy](privacy.md)
- [Hosting the Public Website](hosting.md)
- [Documentation Index](index.md)
