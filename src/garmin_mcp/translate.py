"""Translate the simple schema <-> Garmin workout JSON, and estimate durations."""

from __future__ import annotations

import copy
from typing import Any

from . import exercises
from .constants import (
    CONDITIONS,
    METER_UNIT,
    POOL_UNIT_M,
    SECONDS_PER_REP,
    SPORT_BY_KEY,
    SPORTS,
    STEP_BY_KEY,
    STEP_TYPES,
    STROKE_BY_KEY,
    STROKES,
    TARGETS,
    WEIGHT_UNIT_KG,
)
from .schema import Repeat, Step, Workout
from .units import (
    InputError,
    format_distance,
    format_time,
    mps_to_pace,
    pace_range_to_mps,
    pace_to_seconds,
    parse_distance,
    parse_time,
)

ALLOWED_TARGETS = {
    "run": {"hr", "hr_zone", "pace", "cadence"},
    "bike": {"power", "power_zone", "cadence", "hr", "hr_zone"},
    "swim": {"pace_100m", "stroke"},
    "strength": {"exercise", "reps", "weight", "sets", "rest"},
}
TARGET_FIELDS = {"hr", "hr_zone", "pace", "power", "power_zone", "cadence", "pace_100m",
                 "stroke", "exercise", "reps", "weight", "sets", "rest"}
SECTION_REST_NOTE = "Rest: cap and goggles (lap button)"


# ---------------------------------------------------------------- builders

def _step_type(ours: str) -> dict:
    sid, key = STEP_TYPES[ours]
    return {"stepTypeId": sid, "stepTypeKey": key, "displayOrder": sid}


def _condition(kind: str) -> dict:
    cid, key, displayable = CONDITIONS[kind]
    return {"conditionTypeId": cid, "conditionTypeKey": key, "displayOrder": cid, "displayable": displayable}


def _target(kind: str) -> dict:
    tid, key = TARGETS[kind]
    return {"workoutTargetTypeId": tid, "workoutTargetTypeKey": key, "displayOrder": tid}


class _Builder:
    def __init__(self, workout: Workout):
        self.w = workout
        self.order = 0

    def next_order(self) -> int:
        self.order += 1
        return self.order

    # -- targets
    def _targets(self, s: Step) -> list[tuple[str, Any, Any, int | None]]:
        """Return [(target_kind, value_one, value_two, zone)] in priority order."""
        out: list[tuple[str, Any, Any, int | None]] = []
        if s.power:
            lo, hi = sorted(s.power)
            out.append(("power", float(lo), float(hi), None))
        elif s.power_zone:
            out.append(("power", None, None, s.power_zone))
        if s.pace:
            slow, fast = pace_range_to_mps(s.pace, 1000)
            out.append(("pace", slow, fast, None))
        if s.hr:
            lo, hi = sorted(s.hr)
            out.append(("hr", float(lo), float(hi), None))
        elif s.hr_zone:
            out.append(("hr", None, None, s.hr_zone))
        if s.cadence:
            lo, hi = sorted(s.cadence)
            out.append(("cadence", float(lo), float(hi), None))
        if len(out) > 2:
            raise InputError("A step can have at most two targets (primary and secondary).")
        return out

    def _check_fields(self, s: Step) -> None:
        sport = self.w.sport
        used = {f for f in TARGET_FIELDS if getattr(s, f) not in (None, [])}
        bad = used - ALLOWED_TARGETS[sport]
        if bad:
            raise InputError(
                f"Field(s) {sorted(bad)} do not belong to sport '{sport}'. "
                f"Allowed: {sorted(ALLOWED_TARGETS[sport])}."
            )
        if s.hr and s.hr_zone:
            raise InputError("Give hr or hr_zone, not both.")
        if s.power and s.power_zone:
            raise InputError("Give power or power_zone, not both.")
        ends = [x for x in ("time", "distance") if getattr(s, x) is not None] + (["lap"] if s.lap else [])
        if s.reps is not None:
            ends.append("reps")
        if len(ends) > 1:
            raise InputError(f"Give one end per step (time, distance, lap or reps), not {ends}.")
        if sport == "strength" and s.distance is not None:
            raise InputError("Strength steps take reps, time or lap, not distance.")
        if s.sets is not None and not s.exercise:
            raise InputError("'sets' only works on a step with 'exercise'.")
        if s.rest is not None and s.sets is None:
            raise InputError("'rest' belongs to an exercise with 'sets'. Otherwise use a step with type 'rest'.")

    def executable(self, s: Step) -> dict:
        self._check_fields(s)
        step: dict[str, Any] = {
            "type": "ExecutableStepDTO",
            "stepOrder": self.next_order(),
            "stepType": _step_type(s.type),
        }
        if s.time is not None:
            step["endCondition"] = _condition("time")
            step["endConditionValue"] = float(parse_time(s.time))
        elif s.distance is not None:
            step["endCondition"] = _condition("distance")
            step["endConditionValue"] = parse_distance(s.distance)
            step["preferredEndConditionUnit"] = dict(METER_UNIT)
        elif s.reps is not None:
            step["endCondition"] = _condition("reps")
            step["endConditionValue"] = float(s.reps)
        else:
            step["endCondition"] = _condition("lap")

        targets = self._targets(s)
        if targets:
            kind, v1, v2, zone = targets[0]
            step["targetType"] = _target(kind)
            if zone is not None:
                step["zoneNumber"] = zone
            else:
                step["targetValueOne"], step["targetValueTwo"] = v1, v2
        else:
            step["targetType"] = _target("none")
        if len(targets) == 2:
            kind, v1, v2, zone = targets[1]
            step["secondaryTargetType"] = _target(kind)
            if zone is not None:
                step["secondaryZoneNumber"] = zone
            else:
                step["secondaryTargetValueOne"], step["secondaryTargetValueTwo"] = v1, v2

        if s.pace_100m:
            # Garmin (web editor) stores swim pace as a secondary pace target with one value.
            paces = [s.pace_100m] if isinstance(s.pace_100m, str) else s.pace_100m
            mid = sum(pace_to_seconds(p) for p in paces) / len(paces)
            step["secondaryTargetType"] = _target("pace")
            step["secondaryTargetValueOne"] = round(100 / mid, 7)
        if s.stroke:
            sid, key = STROKES[s.stroke]
            step["strokeType"] = {"strokeTypeId": sid, "strokeTypeKey": key, "displayOrder": sid}
        if s.exercise:
            cat, name = exercises.resolve(s.exercise)
            step["category"] = cat
            step["exerciseName"] = name
            if s.weight is not None:
                step["weightValue"] = float(s.weight)
                step["weightUnit"] = dict(WEIGHT_UNIT_KG)
        if s.note:
            step["description"] = s.note
        return step

    def repeat_group(self, iterations: int, children: list, skip_last: bool) -> dict:
        group: dict[str, Any] = {
            "type": "RepeatGroupDTO",
            "stepOrder": self.next_order(),
            "stepType": _step_type("repeat"),
            "numberOfIterations": iterations,
            "endCondition": _condition("iterations"),
            "endConditionValue": float(iterations),
            "smartRepeat": False,
            "skipLastRestStep": bool(skip_last),
        }
        group["workoutSteps"] = [self.item(c) for c in children]
        return group

    def strength_block(self, s: Step) -> dict:
        """Exercise with N sets -> repeat group [exercise, rest]."""
        exercise = s.model_copy(update={"sets": None, "rest": None})
        rest = Step(type="rest", time=s.rest) if s.rest is not None else Step(type="rest", lap=True)
        # Build group by hand so the rest step is not checked against strength fields.
        group: dict[str, Any] = {
            "type": "RepeatGroupDTO",
            "stepOrder": self.next_order(),
            "stepType": _step_type("repeat"),
            "numberOfIterations": s.sets,
            "endCondition": _condition("iterations"),
            "endConditionValue": float(s.sets),
            "smartRepeat": False,
            "skipLastRestStep": False,
        }
        group["workoutSteps"] = [self.executable(exercise), self.executable(rest)]
        return group

    def item(self, it: Repeat | Step) -> dict:
        if isinstance(it, Repeat):
            return self.repeat_group(it.repeat, it.steps, it.skip_last_recover)
        if it.sets is not None and it.sets > 1:
            return self.strength_block(it)
        if it.sets == 1:
            it = it.model_copy(update={"sets": None, "rest": None})
        return self.executable(it)


def _section(it: Repeat | Step) -> int | None:
    if isinstance(it, Step):
        if it.type == "rest":
            return None
        if it.type == "warmup":
            return 0
        if it.type == "cooldown":
            return 2
    return 1


def with_swim_section_rests(steps: list[Repeat | Step]) -> list[Repeat | Step]:
    """Insert an open rest between warm-up, main set and cool-down (if not already there)."""
    out: list[Repeat | Step] = []
    for it in steps:
        if out:
            prev_sec, sec = _section(out[-1]), _section(it)
            if prev_sec is not None and sec is not None and prev_sec != sec:
                out.append(Step(type="rest", lap=True, note=SECTION_REST_NOTE))
        out.append(it)
    return out


def to_garmin(workout: Workout) -> dict:
    """Simple schema -> Garmin workout JSON (for POST /workout-service/workout)."""
    steps = list(workout.steps)
    if workout.sport == "swim" and workout.swim_section_rest:
        steps = with_swim_section_rests(steps)
    b = _Builder(workout)
    workout_steps = [b.item(it) for it in steps]
    sport = dict(SPORTS[workout.sport])
    result: dict[str, Any] = {
        "workoutName": workout.name,
        "sportType": sport,
        "workoutSegments": [
            {"segmentOrder": 1, "sportType": dict(sport), "workoutSteps": workout_steps}
        ],
    }
    if workout.description:
        result["description"] = workout.description
    if workout.sport == "swim":
        result["poolLength"] = float(workout.pool_length)
        result["poolLengthUnit"] = dict(POOL_UNIT_M)
    est = estimate(result)
    result["estimatedDurationInSecs"] = est["seconds"]
    if est["distance_m"]:
        result["estimatedDistanceInMeters"] = est["distance_m"]
    return result


# ---------------------------------------------------------------- estimate

def _speed_hint(step: dict) -> float | None:
    """Average m/s from a pace target, if any."""
    for prefix in ("", "secondary"):
        tt = step.get(f"{prefix}TargetType" if prefix else "targetType") or {}
        if tt.get("workoutTargetTypeKey") in ("pace.zone", "speed.zone"):
            a = step.get(f"{prefix}TargetValueOne" if prefix else "targetValueOne")
            b = step.get(f"{prefix}TargetValueTwo" if prefix else "targetValueTwo")
            if a and b:
                return (a + b) / 2
            if a:
                return a
    return None


def _estimate_steps(steps: list[dict], acc: dict) -> float:
    total = 0.0
    for st in steps:
        if st.get("type") == "RepeatGroupDTO" or (st.get("stepType") or {}).get("stepTypeKey") == "repeat":
            n = int(st.get("numberOfIterations") or 1)
            children = st.get("workoutSteps") or []
            sub = {"open": 0, "distance": 0.0, "approx": False}
            one = _estimate_steps(children, sub)
            t = one * n
            acc["open"] += sub["open"] * n
            acc["distance"] += sub["distance"] * n
            acc["approx"] |= sub["approx"]
            if st.get("skipLastRestStep") and children:
                last = children[-1]
                if (last.get("stepType") or {}).get("stepTypeKey") in ("rest", "recovery"):
                    last_acc = {"open": 0, "distance": 0.0, "approx": False}
                    t -= _estimate_steps([last], last_acc)
                    acc["open"] -= last_acc["open"]
                    acc["distance"] -= last_acc["distance"]
            total += t
            continue
        key = (st.get("endCondition") or {}).get("conditionTypeKey")
        val = st.get("endConditionValue") or 0
        if key == "time":
            total += val
        elif key == "distance":
            acc["distance"] += val
            v = _speed_hint(st)
            if v:
                total += val / v
                acc["approx"] = True
            else:
                acc["open"] += 1
        elif key == "reps":
            total += val * SECONDS_PER_REP
            acc["approx"] = True
        else:  # lap button
            acc["open"] += 1
    return total


def estimate(garmin_workout: dict) -> dict:
    """Total duration of a Garmin workout JSON.

    Time steps count exactly; distance steps count only with a pace target;
    reps count ~3 s each; lap-button steps are open (counted in open_steps).
    """
    acc = {"open": 0, "distance": 0.0, "approx": False}
    secs = 0.0
    for seg in garmin_workout.get("workoutSegments") or []:
        secs += _estimate_steps(seg.get("workoutSteps") or [], acc)
    secs_i = int(round(secs))
    text = format_time(secs_i) or "0:00"
    if acc["approx"]:
        text = "≈" + text
    if acc["open"]:
        text += f" + {acc['open']} open step(s) (lap button)"
    return {
        "seconds": secs_i,
        "text": text,
        "open_steps": acc["open"],
        "distance_m": round(acc["distance"], 1),
        "approximate": acc["approx"],
    }


# ---------------------------------------------------------------- reverse

def _range(step: dict, prefix: str = "") -> tuple[Any, Any, Any]:
    def k(name: str) -> str:
        return f"{prefix}{name[0].upper()}{name[1:]}" if prefix else name
    return step.get(k("targetValueOne")), step.get(k("targetValueTwo")), step.get(
        "secondaryZoneNumber" if prefix else "zoneNumber"
    )


def _target_to_simple(step: dict, sport: str, out: dict, prefix: str = "") -> None:
    tt = step.get(f"{prefix}TargetType" if prefix else "targetType") or {}
    key = tt.get("workoutTargetTypeKey")
    if not key or key == "no.target":
        return
    v1, v2, zone = _range(step, prefix)
    if key == "power.zone":
        if zone:
            out["power_zone"] = zone
        elif v1 is not None:
            out["power"] = [round(v1), round(v2)]
    elif key == "heart.rate.zone":
        if zone:
            out["hr_zone"] = zone
        elif v1 is not None:
            out["hr"] = [round(v1), round(v2)]
    elif key == "cadence":
        out["cadence"] = [round(v1), round(v2)]
    elif key == "pace.zone":
        per = 100 if sport == "swim" else 1000
        field = "pace_100m" if sport == "swim" else "pace"
        if v1 and v2:
            out[field] = [mps_to_pace(max(v1, v2), per), mps_to_pace(min(v1, v2), per)]  # fast, slow
        elif v1:
            out[field] = mps_to_pace(v1, per)
    else:
        out.setdefault("other_targets", []).append({"type": key, "values": [v1, v2], "zone": zone})


def _step_to_simple(step: dict, sport: str) -> dict:
    out: dict[str, Any] = {"type": STEP_BY_KEY.get((step.get("stepType") or {}).get("stepTypeKey"), "other")}
    key = (step.get("endCondition") or {}).get("conditionTypeKey")
    val = step.get("endConditionValue")
    if key == "time":
        out["time"] = format_time(val)
    elif key == "distance":
        out["distance"] = format_distance(val)
    elif key == "reps":
        out["reps"] = int(val)
    elif key == "lap.button":
        out["lap"] = True
    elif key:
        out["end"] = {"type": key, "value": val}
    _target_to_simple(step, sport, out)
    _target_to_simple(step, sport, out, "secondary")
    stroke = (step.get("strokeType") or {}).get("strokeTypeKey")
    if stroke and stroke in STROKE_BY_KEY:
        out["stroke"] = STROKE_BY_KEY[stroke]
    if step.get("category"):
        out["exercise"] = f"{step['category']}/{step.get('exerciseName') or ''}".rstrip("/")
        out["exercise_name"] = exercises.display_name(step["category"], step.get("exerciseName"))
    if step.get("weightValue") is not None and step["weightValue"] >= 0:  # Garmin uses -1 for "no weight"
        out["weight"] = step["weightValue"]
    if step.get("description"):
        out["note"] = step["description"]
    return out


def _items_to_simple(steps: list[dict], sport: str) -> list[dict]:
    out = []
    for st in steps:
        if st.get("type") == "RepeatGroupDTO":
            children = st.get("workoutSteps") or []
            n = int(st.get("numberOfIterations") or 1)
            if sport == "strength" and len(children) == 2 and children[0].get("category") \
                    and (children[1].get("stepType") or {}).get("stepTypeKey") == "rest":
                ex = _step_to_simple(children[0], sport)
                rest = _step_to_simple(children[1], sport)
                ex["sets"] = n
                if "time" in rest:
                    ex["rest"] = rest["time"]
                if st.get("skipLastRestStep"):
                    ex["skip_last_rest"] = True
                out.append(ex)
                continue
            out.append({
                "repeat": n,
                "skip_last_recover": bool(st.get("skipLastRestStep")),
                "steps": _items_to_simple(children, sport),
            })
        else:
            out.append(_step_to_simple(st, sport))
    return out


def from_garmin(gw: dict) -> dict:
    """Garmin workout JSON -> readable simple-schema dict (best effort)."""
    sport = SPORT_BY_KEY.get((gw.get("sportType") or {}).get("sportTypeKey"), "other")
    steps: list[dict] = []
    for seg in gw.get("workoutSegments") or []:
        steps.extend(_items_to_simple(seg.get("workoutSteps") or [], sport))
    out: dict[str, Any] = {
        "workout_id": gw.get("workoutId"),
        "name": gw.get("workoutName"),
        "sport": sport,
        "description": gw.get("description"),
        "steps": steps,
        "duration": estimate(gw),
    }
    if sport == "swim" and gw.get("poolLength"):
        out["pool_length"] = gw.get("poolLength")
    if gw.get("updatedDate"):
        out["updated"] = gw.get("updatedDate")
    return {k: v for k, v in out.items() if v is not None}


# ---------------------------------------------------------------- copies

_DROP_KEYS = {"workoutId", "ownerId", "stepId", "childStepId", "createdDate", "updatedDate",
              "author", "shared", "uploadTimestamp", "consumer", "consumerName",
              "consumerImageURL", "consumerWebsiteURL", "workoutNameI18nKey",
              "descriptionI18nKey", "atpPlanId", "workoutSourceId", "trainingPlanId",
              "isWheelchair", "workoutThumbnailUrl"}


def _walk_repeats(steps: list[dict], fn) -> None:
    for st in steps:
        if st.get("type") == "RepeatGroupDTO":
            fn(st)
            _walk_repeats(st.get("workoutSteps") or [], fn)


def repeats_skip_flags(gw: dict) -> list[bool]:
    flags: list[bool] = []
    for seg in gw.get("workoutSegments") or []:
        _walk_repeats(seg.get("workoutSteps") or [], lambda g: flags.append(bool(g.get("skipLastRestStep"))))
    return flags


def force_skip_last_off(gw: dict) -> dict:
    for seg in gw.get("workoutSegments") or []:
        _walk_repeats(seg.get("workoutSteps") or [], lambda g: g.__setitem__("skipLastRestStep", False))
    return gw


def clean_copy(gw: dict, new_name: str, keep_skip_last_recover: bool = False) -> dict:
    """Deep copy of a Garmin workout suitable for POST as a NEW workout."""
    def strip(obj: Any) -> Any:
        if isinstance(obj, dict):
            return {k: strip(v) for k, v in obj.items() if k not in _DROP_KEYS}
        if isinstance(obj, list):
            return [strip(v) for v in obj]
        return obj

    copy_ = strip(copy.deepcopy(gw))
    copy_["workoutName"] = new_name
    if not keep_skip_last_recover:
        force_skip_last_off(copy_)
    copy_["estimatedDurationInSecs"] = estimate(copy_)["seconds"]
    return copy_
