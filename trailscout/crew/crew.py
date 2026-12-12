"""TrailScoutCrew: four agents in a sequential process.

  coach_task       (judgment model) -> SessionTarget, checked: the target fits the window
  conditions_task  (judgment model) -> ConditionsReport
  selection_task   (judgment model, Score trails tool) -> TrailPick, checked: a candidate that fits
  brief_task       (writer model)   -> markdown brief, checked: no number that isn't in the plan

The models come from factories, so the same crew runs on the hosted models, a
local Qwen or a replay cassette (see llms.py and trailscout/cassettes.py).

A run plan reads config/agents.yaml and config/tasks.yaml. A hike plan
(activity="hike") reads config/agents_hike.yaml and config/tasks_hike.yaml: the
same agents and tasks, briefed for walking pace, answering with HikeTarget and
HikeConditionsReport, and scoring at hiking pace. The run files and models stay
exactly as they are, because the replay cassettes were recorded with them.

The Flow builds the crew with today's candidates, then calls kickoff() with
the precomputed facts as inputs (see trailscout/flow.py).

Usage:
    crew = TrailScoutCrew(trails=state.trails, load=state.load, window_minutes=90, verbose=True,
                          judgment=qwen_llm, writer=qwen_llm, facts=inputs)
    result = crew.crew().kickoff(inputs={...})
    crew = TrailScoutCrew(..., activity="hike")    # the hike prompts; inputs also need "hike_minutes"
"""

from __future__ import annotations

import json
from typing import Any, Callable

from crewai import Agent, Crew, Process, Task
from crewai.agents.agent_builder.base_agent import BaseAgent
from crewai.project import CrewBase, agent, crew, task

from .. import scoring
from ..models import (ConditionsReport, HikeConditionsReport, HikeTarget, SessionTarget, Trail, TrailPick,
                      TrainingLoad)
from .guardrails import make_brief_guardrail, make_pick_guardrail, make_target_guardrail, numbers_in, times_in
from .llms import judgment_llm, writer_llm
from .tools import ScoreTrailsTool


@CrewBase
class TrailScoutCrew:
    """TrailScout crew."""

    agents_config = "config/agents.yaml"
    tasks_config = "config/tasks.yaml"

    agents: list[BaseAgent]
    tasks: list[Task]

    trails: list[Trail] = []
    load: TrainingLoad | None = None
    window_minutes: int = 0
    verbose: bool = True
    judgment: Callable[[], Any]
    writer: Callable[[], Any]
    facts: dict
    brief_check: Any
    asked_effort: str | None = None
    asked_minutes: int | None = None
    activity: str = "run"

    def __init__(self, *, trails: list[Trail] | None = None, load: TrainingLoad | None = None,
                 window_minutes: int = 0, verbose: bool = True,
                 judgment: Callable[[], Any] | None = None, writer: Callable[[], Any] | None = None,
                 facts: dict | None = None, effort: str | None = None, minutes: int | None = None,
                 activity: str = "run") -> None:
        # Set before @CrewBase builds the agents, which happens right after __init__.
        self.trails, self.load, self.window_minutes, self.verbose = trails or [], load, window_minutes, verbose
        self.judgment, self.writer = judgment or judgment_llm, writer or writer_llm
        self.facts = facts or {}
        self.asked_effort, self.asked_minutes = effort, minutes   # the runner's own choices, if any
        self.activity = "hike" if activity == "hike" else "run"
        if self.activity == "hike":
            # CrewBase loads the YAML from these paths right after __init__ (crewai 1.15.44,
            # crew_base.load_configurations), so a hike crew gets the hike prompts; the run
            # files are never touched. tests/test_hikes.py checks that this still works.
            self.original_agents_config_path = "config/agents_hike.yaml"
            self.original_tasks_config_path = "config/tasks_hike.yaml"
        self._brief_guard, self.brief_check = make_brief_guardrail(self._brief_allowed, max_retries=2)

    def _brief_allowed(self) -> tuple[set[float], set[int]]:
        """Numbers and clock times the brief may use: the facts given to the crew, the earlier
        answers, the picked trails, and each start time plus each run (or hike) time."""
        texts = [json.dumps(self.facts, default=str)]
        outputs = [t.output for t in (self.coach_task(), self.conditions_task(), self.selection_task())]
        for out in outputs:
            if out is not None:
                texts.append(out.raw)
                if out.pydantic is not None:
                    texts.append(out.pydantic.model_dump_json())
        target, conditions, pick = (getattr(o, "pydantic", None) if o is not None else None for o in outputs)
        by_id = {t.trail_id: t for t in self.trails}
        run_minutes = [target.target_minutes] if isinstance(target, SessionTarget) else []
        if isinstance(pick, TrailPick):
            for trail in filter(None, (by_id.get(i) for i in [pick.trail_id, *pick.alternatives])):
                texts.append(trail.model_dump_json())
                run_minutes.append(scoring.estimate_minutes(trail, self.activity))
        numbers = set().union(*(numbers_in(t) for t in texts))
        times = set().union(*(times_in(t) for t in texts))
        starts = times_in(str(self.facts.get("window_start", "")))
        if isinstance(conditions, ConditionsReport) and conditions.start_after:
            starts |= times_in(conditions.start_after)
        times |= {s + m for s in starts for m in run_minutes}
        return numbers, times

    @agent
    def coach(self) -> Agent:
        return Agent(config=self.agents_config["coach"], llm=self.judgment(),
                     allow_delegation=False, max_iter=4, verbose=self.verbose)

    @agent
    def conditions_analyst(self) -> Agent:
        return Agent(config=self.agents_config["conditions_analyst"], llm=self.judgment(),
                     allow_delegation=False, max_iter=4, verbose=self.verbose)

    @agent
    def trail_selector(self) -> Agent:
        tool = ScoreTrailsTool.for_activity(self.activity, trails=self.trails, load=self.load,
                                            max_minutes=self.window_minutes)
        return Agent(config=self.agents_config["trail_selector"], llm=self.judgment(), tools=[tool],
                     allow_delegation=False, max_iter=6, verbose=self.verbose)

    @agent
    def brief_writer(self) -> Agent:
        return Agent(config=self.agents_config["brief_writer"], llm=self.writer(),
                     allow_delegation=False, max_iter=3, verbose=self.verbose)

    @task
    def coach_task(self) -> Task:
        hike = self.activity == "hike"
        return Task(config=self.tasks_config["coach_task"], output_pydantic=HikeTarget if hike else SessionTarget,
                    guardrail=make_target_guardrail(self.window_minutes, effort=self.asked_effort,
                                                    minutes=self.asked_minutes, activity=self.activity),
                    guardrail_max_retries=2)

    @task
    def conditions_task(self) -> Task:
        hike = self.activity == "hike"
        return Task(config=self.tasks_config["conditions_task"],
                    output_pydantic=HikeConditionsReport if hike else ConditionsReport)

    @task
    def selection_task(self) -> Task:
        return Task(config=self.tasks_config["selection_task"], output_pydantic=TrailPick,
                    context=[self.coach_task(), self.conditions_task()],
                    guardrail=make_pick_guardrail(self.trails, self.window_minutes, activity=self.activity),
                    guardrail_max_retries=2)

    @task
    def brief_task(self) -> Task:
        return Task(config=self.tasks_config["brief_task"],
                    context=[self.coach_task(), self.conditions_task(), self.selection_task()],
                    guardrail=self._brief_guard, guardrail_max_retries=2)

    @crew
    def crew(self) -> Crew:
        return Crew(agents=self.agents, tasks=self.tasks, process=Process.sequential, verbose=self.verbose)
