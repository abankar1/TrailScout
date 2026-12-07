---
type: Design
title: Model Backends and Replay Cassettes
description: The four ways Trail-Scout can plan (replay cassette, local Qwen through Ollama, hosted models, rules), how cassettes record and replay the crew's model calls, and how to re-record them.
resource: trail_scout/cassettes.py
tags: [models, ollama, qwen, replay, cassettes, crewai]
status: active
timestamp: "2026-12-06T00:00:00Z"
---

# Model Backends and Replay Cassettes

The crew's agents don't care which model answers them. `--llm` (or the planner picker in the [web UI](web-ui.md)) chooses one of four backends:

| Backend | What answers | Cost | Data |
|---|---|---|---|
| `replay` (default) | Recorded answers from `data/cassettes/` | Free, instant, no model | Demo scenarios only |
| `qwen` | `qwen3.8:27b` running locally in Ollama | Free; a few minutes a plan | Demo or live |
| `hosted` | `claude-opus-5-5` and `claude-haiku-5-5` through the model API | A few cents a plan | Demo or live |
| `rules` | No crew: the deterministic [rules path](scoring.md) | Free, instant | Demo or live |

`--no-llm` still works and means `--llm rules`. Every crew backend keeps the safety net described in [architecture.md](architecture.md): if the crew fails, the Flow plans with the rules and says so.

## Local Qwen through Ollama

CrewAI 1.15 has a native Ollama provider that talks to Ollama's OpenAI-compatible endpoint, so `trail_scout/crew/llms.py` builds `LLM(model="ollama/qwen3.8:27b", base_url=".../v1")`. Qwen 3.8 supports native tool calls, so the trail selector calls Score trails the same way the hosted models do. All four agents use the same local model.

- **Setup.** Install Ollama and `ollama pull qwen3.8:27b` (17 GB, Q4_K_M). It runs fully on the GPU of a 48 GB Apple Silicon Mac. You don't need to start Ollama yourself: see the next section.
- **Context window.** CrewAI's model catalog doesn't know local models and assumes 8,192 tokens, which makes it summarize too early. `llms.py` passes the 32,768 tokens Ollama serves; change it with `TRAIL_SCOUT_QWEN_CONTEXT`.
- **Overrides.** `TRAIL_SCOUT_QWEN_MODEL` picks another Ollama model. `OLLAMA_HOST` points at another machine.
- **Speed.** A demo plan takes about 2 to 3 minutes: five model calls of roughly 12,500 tokens in all.

### Ollama runs only when needed

Trail-Scout starts Ollama only when a plan or a recording actually calls the local model, and stops it afterwards (`ensure_ollama` and `stop_started_ollama` in `trail_scout/crew/llms.py`):

- **Checking.** Qwen counts as available when Ollama answers, or when the `ollama` binary is installed and the model's manifest is on disk (under `~/.ollama/models`, or `OLLAMA_MODELS`). Checking starts nothing.
- **Starting.** When the crew is about to run on Qwen and nothing answers at `OLLAMA_HOST`, Trail-Scout runs `ollama serve` and waits until it answers. Its output goes to `data/cache/ollama.log`. Replay, rules and hosted plans never start it, and neither does a Qwen plan whose window fits no trail.
- **Stopping.** A server Trail-Scout started stops when the process that started it exits: after a CLI plan, after the recording script, or when the web UI shuts down. Ctrl+C, SIGTERM and SIGHUP all stop it too. The model unloads with it.
- **Your own server is left alone.** If Ollama was already running (`ollama serve` or the Ollama app), Trail-Scout uses it and never stops it.
- **Remote hosts.** When `OLLAMA_HOST` points at another machine, that server must already be running.

## Replay cassettes

A cassette is one recorded crew run on a fixed demo scenario: the demo calendar, demo weather and demo trails for that date, plus the synthetic run history. Replaying it runs the real Flow, crew, Score trails tool and guardrail; only the model answers come from the file. That makes the whole multi-agent path free, fast and repeatable, which is why it's the default.

**How it works** (`trail_scout/cassettes.py`). `CassetteLLM` is a CrewAI `BaseLLM`:

- **Recording.** It wraps a live model, passes every call through, and stores the answer under the agent's role. Text, structured answers (pydantic models) and native tool calls are all stored as JSON.
- **Replaying.** It returns each agent's recorded answers in order. It reports the same tool-calling ability the recording used, so CrewAI takes the same path.
- **Drift.** Each call also stores a digest of its request. If the inputs changed since recording, for example an edited `data/schedule.json` or a `WEATHER` override, the replay still runs and the report says which agents drifted.
- **Isolation.** In replay mode the Flow ignores your location and your real run log, because the recorded answers only make sense for the demo inputs. For the same reason replay refuses your own effort, minutes, length or window.

**Recorded scenarios:**

| Day | Scenario |
|---|---|
| 2026-12-07 | Monday: cloudy, 105 free minutes |
| 2026-12-10 | Thursday: sunny, 150 free minutes |
| 2026-12-11 | Friday: cloudy, only 75 free minutes |
| 2026-12-13 | Sunday: sunny, 210 free minutes, long-run day |

`python main.py --list-replays` lists the recorded days. In a terminal, a replay without `--date` asks which recorded day to use (Enter takes the first); without a terminal, as in scripts and CI, it uses the first. The web UI and `./run.sh` show the same list. Asking for a day with no cassette is an error that lists the recorded days.

**Re-record** after changing prompts, tasks, the tool or the demo data:

```bash
python scripts/record_cassettes.py                    # all scenarios with local Qwen
python scripts/record_cassettes.py --day 2026-12-13   # one scenario
python scripts/record_cassettes.py --llm hosted       # record with the hosted models instead
```

The demo data is fictional, so the cassettes are committed. The tests replay every cassette and check that the pick matches the recording and that no agent drifted.

## Related

- [The Crew](crew.md)
- [Architecture](architecture.md)
- [Web UI and Decision Tree](web-ui.md)
- [Running and Operating Trail-Scout](operations.md)
- [Privacy](privacy.md)
- [Documentation Index](index.md)
