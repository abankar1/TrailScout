"""TrailScoutCrew: four agents in a sequential process.

  coach_task       (judgment model) -> SessionTarget
  conditions_task  (judgment model) -> ConditionsReport
  selection_task   (judgment model, Score trails tool) -> TrailPick, checked by a guardrail
  brief_task       (writer model)   -> markdown brief

The Flow builds the crew with today's candidates, then calls kickoff() with
the precomputed facts as inputs (see trail_scout/flow.py).

Usage:
    crew = TrailScoutCrew(trails=state.trails, load=state.load, window_minutes=90, verbose=True)
    result = crew.crew().kickoff(inputs={...})
"""

from __future__ import annotations

from crewai import Agent, Crew, Process, Task
from crewai.agents.agent_builder.base_agent import BaseAgent
from crewai.project import CrewBase, agent, crew, task

from ..models import ConditionsReport, SessionTarget, Trail, TrailPick, TrainingLoad
from .guardrails import make_pick_guardrail
from .llms import judgment_llm, writer_llm
from .tools import ScoreTrailsTool


@CrewBase
class TrailScoutCrew:
    """Trail-Scout crew."""

    agents_config = "config/agents.yaml"
    tasks_config = "config/tasks.yaml"

    agents: list[BaseAgent]
    tasks: list[Task]

    trails: list[Trail] = []
    load: TrainingLoad | None = None
    window_minutes: int = 0
    verbose: bool = True

    def __init__(self, *, trails: list[Trail] | None = None, load: TrainingLoad | None = None,
                 window_minutes: int = 0, verbose: bool = True) -> None:
        # Set before @CrewBase builds the agents, which happens right after __init__.
        self.trails, self.load, self.window_minutes, self.verbose = trails or [], load, window_minutes, verbose

    @agent
    def coach(self) -> Agent:
        return Agent(config=self.agents_config["coach"], llm=judgment_llm(),
                     allow_delegation=False, max_iter=4, verbose=self.verbose)

    @agent
    def conditions_analyst(self) -> Agent:
        return Agent(config=self.agents_config["conditions_analyst"], llm=judgment_llm(),
                     allow_delegation=False, max_iter=4, verbose=self.verbose)

    @agent
    def trail_selector(self) -> Agent:
        tool = ScoreTrailsTool(trails=self.trails, load=self.load, max_minutes=self.window_minutes)
        return Agent(config=self.agents_config["trail_selector"], llm=judgment_llm(), tools=[tool],
                     allow_delegation=False, max_iter=6, verbose=self.verbose)

    @agent
    def brief_writer(self) -> Agent:
        return Agent(config=self.agents_config["brief_writer"], llm=writer_llm(),
                     allow_delegation=False, max_iter=3, verbose=self.verbose)

    @task
    def coach_task(self) -> Task:
        return Task(config=self.tasks_config["coach_task"], output_pydantic=SessionTarget)

    @task
    def conditions_task(self) -> Task:
        return Task(config=self.tasks_config["conditions_task"], output_pydantic=ConditionsReport)

    @task
    def selection_task(self) -> Task:
        return Task(config=self.tasks_config["selection_task"], output_pydantic=TrailPick,
                    context=[self.coach_task(), self.conditions_task()],
                    guardrail=make_pick_guardrail(self.trails, self.window_minutes),
                    guardrail_max_retries=2)

    @task
    def brief_task(self) -> Task:
        return Task(config=self.tasks_config["brief_task"],
                    context=[self.coach_task(), self.conditions_task(), self.selection_task()])

    @crew
    def crew(self) -> Crew:
        return Crew(agents=self.agents, tasks=self.tasks, process=Process.sequential, verbose=self.verbose)
