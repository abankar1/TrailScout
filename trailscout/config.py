"""The app's settings from config.json (gitignored), in one place.

config.json sits in the repository root (or wherever TRAIL_SCOUT_CONFIG points). It is a
JSON object whose keys are the environment variables the app reads, for example:

    {"ANTHROPIC_API_KEY": "...", "TRAIL_SCOUT_LOCATION": "Boulder, CO", "TRAIL_SCOUT_RADIUS_KM": 6}

config.example.json lists every key. A variable already set in the environment wins, so Fly
secrets, CI and one-off overrides still work. Keys starting with "_" are notes, and empty
values are ignored. The file holds secrets: it is gitignored, never copied into the Docker
image, and never printed.

Usage:
    from trailscout import config
    config.load()          # once, at startup, before anything reads the environment
"""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def config_path() -> Path:
    return Path(os.environ.get("TRAIL_SCOUT_CONFIG") or ROOT / "config.json")


def load(path: Path | None = None) -> list[str]:
    """Copy config.json's settings into the environment, without overriding what is already
    set there. Returns the keys it set. A missing file is fine; a broken one raises ValueError."""
    path = path or config_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} isn't valid JSON (line {exc.lineno}, column {exc.colno}): {exc.msg}") from None
    if not isinstance(data, dict):
        raise ValueError(f"{path} must hold one JSON object of settings, like {{\"TRAIL_SCOUT_RADIUS_KM\": 6}}.")
    applied = []
    for key, value in data.items():
        if key.startswith("_") or value is None or value == "" or key in os.environ:
            continue
        if isinstance(value, bool):
            value = "true" if value else "false"
        elif not isinstance(value, (str, int, float)):
            raise ValueError(f"{path}: {key} must be text, a number or true/false.")
        os.environ[key] = str(value)
        applied.append(key)
    return applied
