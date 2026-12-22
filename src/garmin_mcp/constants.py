"""Garmin workout dictionary IDs.

Source: python-garminconnect 0.3.22 (``garminconnect.workout``), which takes
them from ``GET /workout-service/workout/types``. Run ``garmin-mcp check-types``
after logging in to compare these against your live account.
"""

from __future__ import annotations

import os
from zoneinfo import ZoneInfo

# Decides what "today" is and how token expiry times are shown.
TZ = ZoneInfo(os.getenv("GARMIN_MCP_TZ") or "Europe/Brussels")

# Our sport names -> Garmin sportType
SPORTS: dict[str, dict] = {
    "run": {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1},
    "bike": {"sportTypeId": 2, "sportTypeKey": "cycling", "displayOrder": 2},
    "swim": {"sportTypeId": 4, "sportTypeKey": "swimming", "displayOrder": 4},
    "strength": {"sportTypeId": 5, "sportTypeKey": "strength_training", "displayOrder": 3},
}
SPORT_BY_KEY = {v["sportTypeKey"]: k for k, v in SPORTS.items()}
SPORT_ALIASES = {
    "running": "run", "lopen": "run", "hardlopen": "run",
    "cycling": "bike", "fietsen": "bike", "ride": "bike",
    "swimming": "swim", "zwemmen": "swim", "pool": "swim",
    "strength_training": "strength", "kracht": "strength", "gym": "strength",
}

STEP_TYPES: dict[str, tuple[int, str]] = {
    "warmup": (1, "warmup"),
    "cooldown": (2, "cooldown"),
    "interval": (3, "interval"),
    "recover": (4, "recovery"),
    "rest": (5, "rest"),
    "repeat": (6, "repeat"),
    "other": (7, "other"),
    "main": (8, "main"),
}
STEP_BY_KEY = {key: ours for ours, (_, key) in STEP_TYPES.items()}
STEP_ALIASES = {
    "recovery": "recover", "herstel": "recover", "rust": "rest",
    "warm-up": "warmup", "opwarming": "warmup", "cool-down": "cooldown",
    "afkoeling": "cooldown", "kern": "main", "work": "interval",
}

CONDITIONS: dict[str, tuple[int, str, bool]] = {
    "lap": (1, "lap.button", True),
    "time": (2, "time", True),
    "distance": (3, "distance", True),
    "iterations": (7, "iterations", False),
    "reps": (10, "reps", True),
}

TARGETS: dict[str, tuple[int, str]] = {
    "none": (1, "no.target"),
    "power": (2, "power.zone"),
    "cadence": (3, "cadence"),
    "hr": (4, "heart.rate.zone"),
    "speed": (5, "speed.zone"),
    "pace": (6, "pace.zone"),
}

# Swim stroke types.
STROKES: dict[str, tuple[int, str]] = {
    "any": (1, "any_stroke"),
    "back": (2, "backstroke"),
    "breast": (3, "breaststroke"),
    "drill": (4, "drill"),
    "fly": (5, "fly"),
    "free": (6, "free"),
    "im": (7, "individual_medley"),
    "mixed": (8, "mixed"),
}
STROKE_BY_KEY = {key: ours for ours, (_, key) in STROKES.items()}

WEIGHT_UNIT_KG = {"unitId": 8, "unitKey": "kilogram", "factor": 1000.0}
POOL_UNIT_M = {"unitId": 1, "unitKey": "meter", "factor": 100.0}
METER_UNIT = {"unitId": 1, "unitKey": "meter", "factor": 100.0}

# Strength activity exercise sets: weight is in grams (`weight: 60000.0` == 60 kg).
SET_WEIGHT_PER_KG = 1000.0

# Rough time per rep, used only to estimate the total duration.
SECONDS_PER_REP = 3
