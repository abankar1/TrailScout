"""What a plan is doing right now, and stopping it when the runner asks.

A plan on the web runs as a background job (web/jobs.py). The job sets a Tracker for
the plan (a context variable, which CrewAI carries into the threads it runs the Flow
and the crew on), and the plan calls step() at each stage: finding the place, the
weather, the trails, each agent. step() records the stage for the page to show, and
raises Stopped once the runner has pressed Stop, so the plan ends at the next stage.

Outside a job (the CLI, most tests) there is no Tracker and step() does nothing.

Usage:
    tracker = Tracker()
    with tracking(tracker):
        step("Checking the weather")     # tracker.stage == "Checking the weather"
    tracker.stop.set()                   # the next step() raises Stopped
"""

from __future__ import annotations

import contextvars
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager


class Stopped(BaseException):
    """The runner stopped the plan. A BaseException, so the crew's own retries and the
    Flow's fall-back to the rules (both catch Exception) let it through."""


class Tracker:
    def __init__(self) -> None:
        self.stage: str | None = None
        self.stages: list[str] = []          # every stage so far, in order
        self.since = time.time()             # when the current stage began
        self.stop = threading.Event()

    def report(self, stage: str) -> None:
        self.stage, self.since = stage, time.time()
        self.stages.append(stage)


_current: contextvars.ContextVar[Tracker | None] = contextvars.ContextVar("trailscout_progress", default=None)


@contextmanager
def tracking(tracker: Tracker) -> Iterator[Tracker]:
    token = _current.set(tracker)
    try:
        yield tracker
    finally:
        _current.reset(token)


def step(stage: str | None = None) -> None:
    """Record a stage (if given), or stop here if the runner asked to."""
    tracker = _current.get()
    if tracker is None:
        return
    if tracker.stop.is_set():
        raise Stopped()
    if stage:
        tracker.report(stage)


# The crew's four agents, in the order they work, as the page shows them.
AGENT_STAGES = (
    "The coach is choosing today's effort (agent 1 of 4)",
    "The conditions analyst is reading the weather (agent 2 of 4)",
    "The trail selector is picking the trail (agent 3 of 4)",
    "The brief writer is writing your plan (agent 4 of 4)",
)
