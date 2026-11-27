"""Deterministic check on the trail selector's answer.

The pick must name a trail_id from today's candidates, and that trail's own
estimated time (recomputed here, not taken from the model) must fit the free
window. On failure CrewAI sends the error back to the agent and retries.

Usage:
    guard = make_pick_guardrail(state.trails, window_minutes=90)
    ok, result = guard(task_output)
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from pydantic import ValidationError

from .. import scoring
from ..models import Trail, TrailPick


def _parse(output: Any) -> TrailPick:
    if getattr(output, "pydantic", None) is not None:
        return TrailPick.model_validate(output.pydantic.model_dump())
    raw = getattr(output, "raw", output)
    if isinstance(raw, TrailPick):
        return raw
    text = str(raw)
    match = re.search(r"\{.*\}", text, re.S)
    return TrailPick.model_validate(json.loads(match.group(0) if match else text))


def make_pick_guardrail(trails: list[Trail], window_minutes: int) -> Callable[[Any], tuple[bool, Any]]:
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
        est = scoring.estimate_minutes(trail)
        if est > window_minutes:
            return False, f"{trail.name} takes about {est} min, more than the {window_minutes}-min window."
        alternatives = [a for a in pick.alternatives if a in by_id and a != pick.trail_id][:2]
        return True, pick.model_copy(update={"trail_name": trail.name, "est_minutes": est,
                                             "alternatives": alternatives})

    return guard
