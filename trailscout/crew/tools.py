"""The trail selector's tool: deterministic scoring over today's candidates.

The agent chooses the target, preference, effort and exclusions; the numbers
come back from scoring.score_trails, never from the model. For a hike plan the
tool scores at walking pace, and its description and argument text (which the
model reads) say so; a run plan's tool is exactly as it was recorded in the
replay cassettes.

Usage:
    tool = ScoreTrailsTool(trails=state.trails, load=state.load, max_minutes=90)
    tool.run(target_minutes=45, preference="shaded", effort="easy")
    tool = ScoreTrailsTool.for_activity("hike", trails=state.trails, load=state.load, max_minutes=180)
"""

from __future__ import annotations

import json
from typing import Literal

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from .. import scoring
from ..models import Trail, TrainingLoad


class ScoreTrailsInput(BaseModel):
    target_minutes: int = Field(description="Running time to aim for, from the coach")
    preference: Literal["shaded", "exposed", "any"] = Field(description="Surroundings that suit today, from the conditions analyst")
    effort: Literal["rest", "easy", "moderate", "long"] = Field(description="Today's effort, from the coach")
    exclude_ids: list[str] = Field(default_factory=list, description="trail_ids to leave out, e.g. muddy dirt trails")


class ScoreHikeTrailsInput(ScoreTrailsInput):
    target_minutes: int = Field(description="Hiking time to aim for, from the coach")
    effort: Literal["rest", "easy", "moderate", "long"] = Field(description="Today's hike effort, from the coach")


HIKE_DESCRIPTION = (
    "Ranks today's candidate trails that fit the free window at hiking pace. Returns JSON rows with trail_id, "
    "name, est_minutes (walking time), difficulty, surroundings, surface, distance_km and the score breakdown "
    "(duration, weather, freshness, effort). Only trail_ids returned here may be picked."
)


class ScoreTrailsTool(BaseTool):
    name: str = "Score trails"
    description: str = (
        "Ranks today's candidate trails that fit the free window. Returns JSON rows with trail_id, "
        "name, est_minutes, difficulty, surroundings, surface, distance_km and the score breakdown "
        "(duration, weather, freshness, effort). Only trail_ids returned here may be picked."
    )
    args_schema: type[BaseModel] = ScoreTrailsInput
    trails: list[Trail] = []
    load: TrainingLoad | None = None
    max_minutes: int = 0
    activity: str = "run"      # not part of args_schema: the model never sets it

    @classmethod
    def for_activity(cls, activity: str, **fields) -> "ScoreTrailsTool":
        """The tool for a run plan (exactly as recorded), or for a hike plan (walking pace, hike wording)."""
        if activity == "hike":
            return cls(activity="hike", description=HIKE_DESCRIPTION, args_schema=ScoreHikeTrailsInput, **fields)
        return cls(**fields)

    def _run(self, target_minutes: int, preference: str, effort: str, exclude_ids: list[str] | None = None) -> str:
        rows = scoring.score_trails(self.trails, target_minutes=target_minutes, max_minutes=self.max_minutes,
                                    preference=preference, effort=effort, load=self.load,
                                    exclude_ids=exclude_ids or [], top=10, activity=self.activity)
        return json.dumps(rows)
