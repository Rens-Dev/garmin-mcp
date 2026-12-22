"""Strength activity exercise sets: Garmin JSON <-> simple list."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import exercises
from .constants import SET_WEIGHT_PER_KG
from .units import InputError, format_time, parse_time

_TS_FORMATS = ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S")


class SetIn(BaseModel):
    """One set in the desired list. Send the COMPLETE list (active and rest sets) in order."""

    model_config = ConfigDict(extra="forbid")

    index: int | None = Field(
        None, description="Index of the existing set (from get_activity) this row keeps. Omit for a new set."
    )
    type: Literal["active", "rest"] | None = Field(
        None, description="Omit to keep the type of the existing row; new rows default to 'active'."
    )
    exercise: str | None = Field(None, description="'CATEGORY/EXERCISE' code from search_exercises (active sets).")
    reps: int | None = Field(None, ge=0)
    weight: float | None = Field(None, ge=0, description="Weight in kg. 0 = bodyweight.")
    time: str | int | None = Field(None, description="Duration of the set: 'm:ss' or seconds.")


def _parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    for f in _TS_FORMATS:
        try:
            return datetime.strptime(s.rstrip("Z"), f)
        except ValueError:
            continue
    return None


def _fmt_ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.0")


def to_simple(payload: dict) -> list[dict]:
    out = []
    for i, s in enumerate(payload.get("exerciseSets") or []):
        ex = (s.get("exercises") or [{}])
        best = max(ex, key=lambda e: e.get("probability") or 0) if ex else {}
        row: dict[str, Any] = {
            "index": i,
            "type": "rest" if s.get("setType") == "REST" else "active",
            "time": format_time(s.get("duration")),
        }
        if row["type"] == "active":
            if best.get("category"):
                row["exercise"] = f"{best['category']}/{best.get('name') or ''}".rstrip("/")
                row["exercise_name"] = exercises.display_name(best["category"], best.get("name"))
            row["reps"] = s.get("repetitionCount")
            w = s.get("weight")
            row["weight"] = round(w / SET_WEIGHT_PER_KG, 2) if w is not None else None
        if s.get("startTime"):
            row["start"] = s["startTime"]
        out.append({k: v for k, v in row.items() if v is not None})
    return out


def apply(payload: dict, desired: list[SetIn]) -> dict:
    """Build the full PUT payload from the original payload and the desired list."""
    original = payload.get("exerciseSets") or []
    new_sets: list[dict] = []
    for pos, d in enumerate(desired):
        if d.index is not None:
            if not 0 <= d.index < len(original):
                raise InputError(f"Set index {d.index} does not exist (0..{len(original) - 1}).")
            s = copy.deepcopy(original[d.index])
            kind = d.type or ("rest" if s.get("setType") == "REST" else "active")
        else:
            s = {"exercises": [], "repetitionCount": None, "weight": None, "duration": None, "startTime": None}
            kind = d.type or "active"
        if kind == "rest" and (d.exercise or d.reps or d.weight):
            raise InputError(f"Row {pos} is a rest set; it cannot have exercise, reps or weight.")
        s["setType"] = "REST" if kind == "rest" else "ACTIVE"
        if kind == "rest":
            s["exercises"] = []
            s["repetitionCount"] = None
            s["weight"] = None
        else:
            if d.exercise:
                cat, name = exercises.resolve(d.exercise)
                s["exercises"] = [{"category": cat, "name": name or None, "probability": 100.0}]
            elif d.index is None:
                raise InputError(f"New active set at position {pos} needs an 'exercise'.")
            if d.reps is not None:
                s["repetitionCount"] = d.reps
            if d.weight is not None:
                s["weight"] = float(d.weight) * SET_WEIGHT_PER_KG
        if d.time is not None:
            s["duration"] = float(parse_time(d.time))
        new_sets.append(s)

    # Fill in start times for new sets: previous start + previous duration.
    for i, s in enumerate(new_sets):
        if s.get("startTime") is None and i > 0:
            prev = new_sets[i - 1]
            ts = _parse_ts(prev.get("startTime"))
            if ts is not None:
                s["startTime"] = _fmt_ts(ts + timedelta(seconds=prev.get("duration") or 0))
        if s.get("duration") is None:
            s["duration"] = 30.0 if s["setType"] == "ACTIVE" else 60.0

    out = copy.deepcopy(payload)
    out["exerciseSets"] = new_sets
    return out


def summary(rows: list[dict]) -> dict:
    active = [r for r in rows if r["type"] == "active"]
    return {
        "active_sets": len(active),
        "rest_sets": len(rows) - len(active),
        "total_reps": sum(r.get("reps") or 0 for r in active),
        "volume_kg": round(sum((r.get("reps") or 0) * (r.get("weight") or 0) for r in active), 1),
    }


def diff(before: list[dict], after: list[dict]) -> list[str]:
    def line(r: dict) -> str:
        if r["type"] == "rest":
            return f"rest {r.get('time') or '?'}"
        w = f" @ {r['weight']:g} kg" if r.get("weight") else ""
        reps = f"{r['reps']}x " if r.get("reps") is not None else ""
        return f"{reps}{r.get('exercise_name') or r.get('exercise') or '?'}{w} ({r.get('time') or '?'})"
    b = [line(r) for r in before]
    a = [line(r) for r in after]
    out = []
    for i in range(max(len(a), len(b))):
        x = b[i] if i < len(b) else None
        y = a[i] if i < len(a) else None
        if x != y:
            out.append(f"#{i}: {x or '—'}  →  {y or '— (removed)'}")
    return out or ["no changes"]
