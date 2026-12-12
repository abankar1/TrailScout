"""Deterministic checks on the agents' answers. On failure CrewAI sends the
error back to the agent and retries.

  coach     the target must fit the free window; "rest" means 0 minutes, any
            other effort more than 0; the runner's own effort and minutes, if
            they set them, are kept exactly
  selector  the pick must name a trail_id from today's candidates, and that
            trail's own estimated time (recomputed here at the plan's pace, a
            run's or a hike's, not taken from the model) must fit the free window
  brief     every number and time in the brief must come from the plan: the
            facts the Flow gave the crew, the earlier agents' answers, the
            picked trails, or a start time plus a run time. If the writer
            still gets it wrong after its retries, the brief is accepted but
            marked, and the Flow leaves it out rather than fail the plan

Usage:
    guard = make_pick_guardrail(state.trails, window_minutes=90)
    ok, result = guard(task_output)
    guard = make_pick_guardrail(state.trails, window_minutes=180, activity="hike")
    guard = make_target_guardrail(window_minutes=90)
    guard, check = make_brief_guardrail(allowed=lambda: (numbers, times), max_retries=2)
"""

from __future__ import annotations

import json
import re
from types import SimpleNamespace
from typing import Any, Callable

from pydantic import ValidationError

from .. import scoring
from ..models import HikeTarget, SessionTarget, Trail, TrailPick


def _parse(output: Any, model=TrailPick):
    if getattr(output, "pydantic", None) is not None:
        return model.model_validate(output.pydantic.model_dump())
    raw = getattr(output, "raw", output)
    if isinstance(raw, model):
        return raw
    text = str(raw)
    match = re.search(r"\{.*\}", text, re.S)
    return model.model_validate(json.loads(match.group(0) if match else text))


def _article(word: str) -> str:
    return f"{'an' if word[:1].lower() in 'aeiou' else 'a'} {word}"


def make_target_guardrail(window_minutes: int, effort: str | None = None,
                          minutes: int | None = None, activity: str = "run") -> Callable[[Any], tuple[bool, Any]]:
    """The coach's target must fit the free window, agree with the effort, and keep
    the effort and minutes the runner (or hiker) asked for, if they asked."""
    who, what = ("hiker", "hike") if activity == "hike" else ("runner", "run")
    model = HikeTarget if activity == "hike" else SessionTarget

    def guard(output):  # no annotations: CrewAI validates them
        try:
            target = _parse(output, model)
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            return False, f"Answer must be {model.__name__} JSON: {exc}"
        if effort and target.effort != effort:
            return False, f"The {who} asked for {_article(effort)} {what}: set effort to {effort!r}."
        if minutes and target.target_minutes != minutes:
            return False, f"The {who} asked for {minutes} minutes: set target_minutes to {minutes}."
        if target.target_minutes > window_minutes:
            return False, (f"target_minutes {target.target_minutes} is more than the {window_minutes}-minute "
                           f"free window. Choose {window_minutes} or less.")
        if target.effort == "rest" and target.target_minutes != 0:
            return False, "A rest day has target_minutes 0."
        if target.effort != "rest" and target.target_minutes <= 0:
            return False, f"{_article(target.effort).capitalize()} {what} needs target_minutes above 0."
        return True, target

    return guard


def make_pick_guardrail(trails: list[Trail], window_minutes: int,
                        activity: str = "run") -> Callable[[Any], tuple[bool, Any]]:
    by_id = {t.trail_id: t for t in trails}

    def guard(output):  # no annotations: CrewAI validates them, and this module uses postponed ones
        """Return (True, TrailPick) or (False, error message)."""
        try:
            pick = _parse(output)
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            return False, f"Answer must be TrailPick JSON: {exc}"
        trail = by_id.get(pick.trail_id)
        if trail is None:
            return False, f"trail_id {pick.trail_id!r} is not a candidate. Pick a trail_id returned by the Score trails tool."
        est = scoring.estimate_minutes(trail, activity)
        if est > window_minutes:
            return False, f"{trail.name} takes about {est} min, more than the {window_minutes}-min window."
        alternatives = [a for a in pick.alternatives if a in by_id and a != pick.trail_id][:2]
        return True, pick.model_copy(update={"trail_name": trail.name, "est_minutes": est,
                                             "alternatives": alternatives})

    return guard


# --- The brief: every number must come from the plan ------------------------

_TIME = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])")
_LIST_MARKER = re.compile(r"^\s*\d+[.)]\s", re.M)


def times_in(text: str) -> set[int]:
    """Clock times as minutes after midnight: "06:30" -> 390."""
    return {int(h) * 60 + int(m) for h, m in _TIME.findall(text) if int(h) < 24 and int(m) < 60}


def numbers_in(text: str) -> set[float]:
    """Every other number, sign dropped, rounded to 2 decimals ("−7" and "7.0" are both 7)."""
    text = _LIST_MARKER.sub(" ", _TIME.sub(" ", text.replace("\u2212", "-")))
    return {round(abs(float(n)), 2) for n in re.findall(r"(?<![\w.])-?\d+(?:\.\d+)?", text)}


def _clock(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def make_brief_guardrail(allowed: Callable[[], tuple[set[float], set[int]]],
                         max_retries: int = 2) -> tuple[Callable[[Any], tuple[bool, Any]], SimpleNamespace]:
    """A check that the brief invents no numbers, and a record of what it found.

    `allowed` is called at check time (the earlier agents have answered by then) and
    returns the permitted numbers and clock times. After `max_retries` failed retries
    the brief is accepted, with check.gave_up set and check.unknown listing the
    offending values, so the Flow can leave it out instead of failing the plan.
    """
    check = SimpleNamespace(calls=0, failures=0, gave_up=False, unknown=[])

    def guard(output):  # no annotations: CrewAI validates them
        check.calls += 1
        text = str(getattr(output, "raw", output))
        numbers, times = allowed()
        unknown = sorted(f"{n:g}" for n in numbers_in(text) - numbers)
        unknown += sorted(_clock(t) for t in times_in(text) - times)
        check.unknown = unknown
        if not unknown:
            return True, output
        check.failures += 1
        if check.failures > max_retries:
            check.gave_up = True
            return True, output
        return False, ("These numbers are not in the plan you were given: " + ", ".join(unknown)
                       + ". Use only the figures from the earlier tasks and the window, exactly as given.")

    return guard, check
