"""Garmin Connect MCP server (FastMCP)."""

from __future__ import annotations

import base64
import os
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from . import auth, exercises, translate
from . import sets as setsmod
from .client import GarminError, GarminService
from .constants import SPORTS, TZ
from .schema import Item, Repeat, Step, Workout
from .units import InputError, format_distance, format_time, mps_to_pace

INSTRUCTIONS = """\
Works directly in the user's Garmin Connect account. Weights in kg, distances in m and km.

Rules:
- Tools that write have dry_run. Show the user the preview first (above all the total duration)
  for anything that is not trivial.
- confirm=true only after the user explicitly said yes in the chat to exactly this change, having seen
  the preview. Without confirm, delete and overwrite tools change nothing and only return the preview.
- Exercises: always look them up with search_exercises first and use the code 'CATEGORY/EXERCISE'.
- Defaults the server applies itself: swims get an open rest (lap button) between warm-up, main set and
  cool-down; 'skip last recover' is off on repeats (also in copies); rest between strength sets ends with
  the lap button unless a time is given.
- After a login or rate-limit error, do not repeat the call; pass the suggested fix on to the user.
"""

mcp = FastMCP("garmin", instructions=INSTRUCTIONS)
svc = GarminService()

RO = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True}
ADD = {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True}
DESTRUCTIVE = {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": True}

DryRun = Annotated[bool, Field(description="Only show what would change; write nothing.")]
Confirm = Annotated[
    bool,
    Field(description="Must be true to execute. Set it ONLY after the user explicitly said yes in chat to this exact change."),
]


def _fail(e: Exception) -> ToolError:
    if isinstance(e, GarminError | InputError):
        return ToolError(str(e))
    if isinstance(e, ValueError):
        return ToolError(f"Invalid input: {e}")
    return ToolError(f"Unexpected error: {type(e).__name__}: {e}")


def _today() -> date:
    return datetime.now(TZ).date()


def _check_date(d: str) -> tuple[str, str | None]:
    try:
        day = date.fromisoformat(d)
    except ValueError:
        raise InputError(f"Invalid date {d!r}: use YYYY-MM-DD.") from None
    warn = f"Note: {d} is in the past." if day < _today() else None
    return day.isoformat(), warn


def _preview(**kw: Any) -> dict:
    return {"status": "preview", "written": False, **{k: v for k, v in kw.items() if v is not None}}


def _need_confirm(preview: dict) -> dict:
    preview["next_step"] = (
        "Nothing changed. Show this preview to the user and ask for confirmation. "
        "Call the tool again with confirm=true only after the user said yes."
    )
    return preview


# ---------------------------------------------------------------- helpers

def _workout(workout_id: int) -> dict:
    return svc.call(lambda g: g.get_workout_by_id(workout_id))


def _schedule_id(resp: Any) -> int | None:
    if isinstance(resp, dict):
        for k in ("workoutScheduleId", "scheduleId", "id"):
            if isinstance(resp.get(k), int):
                return resp[k]
    return None


def _months(start: date, end: date) -> list[tuple[int, int]]:
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _calendar(start: date, end: date) -> list[dict]:
    items: list[dict] = []
    for y, m in _months(start, end):
        data = svc.call(lambda g, y=y, m=m: g.connectapi(f"/calendar-service/year/{y}/month/{m - 1}"))
        for it in (data or {}).get("calendarItems") or []:
            d = it.get("date")
            if d and start.isoformat() <= d <= end.isoformat():
                items.append(it)
    items.sort(key=lambda it: (it.get("date"), it.get("itemType") != "workout"))
    return items


def _calendar_row(it: dict) -> dict:
    kind = it.get("itemType")
    row: dict[str, Any] = {"date": it.get("date"), "type": kind, "title": it.get("title")}
    if kind == "workout":
        row["schedule_id"] = it.get("id")
        row["workout_id"] = it.get("workoutId")
    elif kind == "activity":
        row["activity_id"] = it.get("id")
    else:
        row["id"] = it.get("id")
    if it.get("duration"):
        row["duration"] = format_time(it["duration"])
    if it.get("distance"):
        row["distance"] = format_distance(round(it["distance"]))
    return {k: v for k, v in row.items() if v is not None}


def _find_schedule(workout_id: int, day: str) -> dict | None:
    d = date.fromisoformat(day)
    for it in _calendar(d, d):
        if it.get("itemType") == "workout" and it.get("workoutId") == workout_id:
            return it
    return None


def _schedule(workout_id: int, day: str) -> dict:
    resp = svc.call(lambda g: g.schedule_workout(workout_id, day))
    sid = _schedule_id(resp)
    found = _find_schedule(workout_id, day)
    if found and not sid:
        sid = found.get("id")
    return {"schedule_id": sid, "date": day, "verified_in_calendar": bool(found)}


def _after_create(wid: int, day: str | None, extra: dict | None = None) -> dict:
    """After a successful upload: never raise, so the new workout_id is never lost."""
    result: dict[str, Any] = {"status": "created", "workout_id": wid, **(extra or {})}
    try:
        result.update(_readback(wid))
    except Exception as e:  # noqa: BLE001
        result["readback_error"] = str(e)
    if day:
        try:
            result["schedule"] = _schedule(wid, day)
        except Exception as e:  # noqa: BLE001
            result["schedule_error"] = (
                f"{e} The workout does exist (workout_id {wid}); schedule it with schedule_workout, "
                "do not create it again."
            )
    return result


def _readback(workout_id: int) -> dict:
    gw = _workout(workout_id)
    simple = translate.from_garmin(gw)
    return {
        "workout_id": gw.get("workoutId"),
        "name": gw.get("workoutName"),
        "sport": simple.get("sport"),
        "total_duration": simple["duration"]["text"],
        "duration_seconds": simple["duration"]["seconds"],
        "total_distance": format_distance(simple["duration"]["distance_m"]) if simple["duration"]["distance_m"] else None,
        "skip_last_recover": translate.repeats_skip_flags(gw),
        "steps": simple["steps"],
    }


# ---------------------------------------------------------------- tools: auth & exercises

@mcp.tool(title="Login status", annotations=RO)
def auth_status(
    check_online: Annotated[bool, Field(description="Also make one call to Garmin to confirm the token works.")] = False,
) -> dict:
    """Is the Garmin login active, and until when are the tokens valid? Login itself is a local step
    the user does in Terminal (`garmin-mcp login`); never ask for a password in chat."""
    try:
        st = auth.token_status()
        if check_online and st.get("logged_in"):
            st["account"] = svc.call(lambda g: g.get_full_name())
            st = {**auth.token_status(), "account": st["account"], "online_check": "ok"}
        return st
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


@mcp.tool(title="Search exercises", annotations=RO)
def search_exercises(
    query: Annotated[str, Field(description="Exercise name in English or Dutch, e.g. 'pallof', 'bulgarian split squat'.")],
    limit: Annotated[int, Field(ge=1, le=30)] = 10,
) -> dict:
    """Find Garmin strength exercises and their exact codes. Use the returned `code`
    ('CATEGORY/EXERCISE', e.g. 'CORE/CABLE_CORE_PRESS') in create_workout and update_strength_sets."""
    res = exercises.search(query, limit)
    if not res:
        return {"results": [], "hint": "Nothing found. Try an English name or part of the name."}
    return {"results": res}


# ---------------------------------------------------------------- tools: workouts

@mcp.tool(title="Create workout", annotations=ADD)
def create_workout(workout: Workout, dry_run: DryRun = False) -> dict:
    """Create a structured workout (run, bike, pool swim, strength) from the simple schema,
    and optionally schedule it on `workout.date`.

    Steps: {type, time|distance|lap, targets..., note}. Repeats: {repeat: N, steps: [...]}.
    Targets: run hr/hr_zone/pace (min/km); bike power (W)/power_zone/cadence; swim distance +
    pace_100m/stroke; strength exercise (code) + reps|time + weight (kg) + sets (+ rest).
    Example bike step: {"type": "interval", "time": "2:00", "power": [315, 325]}.
    Example strength: {"exercise": "CORE/CABLE_CORE_PRESS", "sets": 3, "reps": 12, "weight": 10}.
    Returns IDs, schedule date and total duration after reading the workout back."""
    try:
        gjson = translate.to_garmin(workout)
        simple = translate.from_garmin(gjson)
        day, warn = _check_date(workout.date) if workout.date else (None, None)
        if dry_run:
            return _preview(
                action="create_workout", name=workout.name, sport=workout.sport,
                total_duration=simple["duration"]["text"],
                total_distance=format_distance(simple["duration"]["distance_m"]) if simple["duration"]["distance_m"] else None,
                schedule_date=day, warning=warn, steps=simple["steps"],
            )
        resp = svc.call(lambda g: g.upload_workout(gjson))
        wid = resp.get("workoutId") if isinstance(resp, dict) else None
        if not wid:
            raise GarminError(f"Garmin returned no workoutId: {resp!r}")
        result = _after_create(wid, day)
        if warn:
            result["warning"] = warn
        return result
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


@mcp.tool(title="Get workout", annotations=RO)
def get_workout(
    workout_id: int,
    include_garmin_json: Annotated[bool, Field(description="Also return Garmin's raw JSON.")] = False,
) -> dict:
    """Read one workout in the simple schema, with total duration."""
    try:
        gw = _workout(workout_id)
        out = translate.from_garmin(gw)
        out["skip_last_recover"] = translate.repeats_skip_flags(gw)
        if include_garmin_json:
            out["garmin_json"] = gw
        return out
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


@mcp.tool(title="List workouts", annotations=RO)
def list_workouts(
    sport: Annotated[str | None, Field(description="run, bike, swim or strength.")] = None,
    name_contains: str | None = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 30,
) -> dict:
    """List the user's workouts in the Garmin library (newest first)."""
    try:
        rows = svc.call(lambda g: g.get_workouts(0, 200 if name_contains else limit))
        out = []
        for w in rows or []:
            key = (w.get("sportType") or {}).get("sportTypeKey")
            s = translate.SPORT_BY_KEY.get(key, key)
            if sport and s != sport:
                continue
            if name_contains and name_contains.lower() not in (w.get("workoutName") or "").lower():
                continue
            out.append({
                "workout_id": w.get("workoutId"), "name": w.get("workoutName"), "sport": s,
                "duration": format_time(w.get("estimatedDurationInSecs")) if w.get("estimatedDurationInSecs") else None,
                "updated": w.get("updateDate") or w.get("updatedDate"),
            })
        return {"workouts": out[:limit]}
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


def _rebuild(existing: dict, name: str | None, description: str | None,
             steps: list[Item] | None, pool_length: int | None) -> dict:
    new = dict(existing)
    sport = translate.SPORT_BY_KEY.get((existing.get("sportType") or {}).get("sportTypeKey"))
    if steps is not None:
        if sport not in SPORTS:
            raise InputError("Replacing steps is not supported for this sport.")
        w = Workout(
            name=name or existing.get("workoutName"), sport=sport,
            description=description if description is not None else existing.get("description"),
            pool_length=pool_length or int(existing.get("poolLength") or 25), steps=steps,
        )
        built = translate.to_garmin(w)
        for k in ("workoutSegments", "estimatedDurationInSecs", "estimatedDistanceInMeters",
                  "poolLength", "poolLengthUnit"):
            if k in built:
                new[k] = built[k]
    if name:
        new["workoutName"] = name
    if description is not None:
        new["description"] = description
    new["estimatedDurationInSecs"] = translate.estimate(new)["seconds"]
    return new


@mcp.tool(title="Update workout", annotations=DESTRUCTIVE)
def update_workout(
    workout_id: int,
    name: str | None = None,
    description: str | None = None,
    steps: Annotated[list[Repeat | Step] | None, Field(description="New complete step list (simple schema). Omit to keep steps.")] = None,
    pool_length: int | None = None,
    confirm: Confirm = False,
    dry_run: DryRun = False,
) -> dict:
    """Overwrite an existing workout (same ID, schedules stay). Without confirm=true this only
    returns a before/after preview. Use duplicate_workout to keep the original."""
    try:
        existing = _workout(workout_id)
        new = _rebuild(existing, name, description, steps, pool_length)
        before, after = translate.from_garmin(existing), translate.from_garmin(new)
        prev = _preview(
            action="update_workout", workout_id=workout_id,
            before={"name": before.get("name"), "total_duration": before["duration"]["text"], "steps": before["steps"]},
            after={"name": after.get("name"), "total_duration": after["duration"]["text"], "steps": after["steps"]},
        )
        if dry_run or not confirm:
            return prev if dry_run else _need_confirm(prev)
        svc.call(lambda g: g.update_workout(workout_id, new))
        return {"status": "updated", **_readback(workout_id)}
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


@mcp.tool(title="Duplicate workout", annotations=ADD)
def duplicate_workout(
    workout_id: int,
    new_name: str | None = None,
    description: str | None = None,
    steps: Annotated[list[Repeat | Step] | None, Field(description="Optional new step list for the copy.")] = None,
    date: Annotated[str | None, Field(description="Optional: schedule the copy on YYYY-MM-DD.")] = None,
    keep_skip_last_recover: Annotated[bool, Field(description="Keep the original's skip-last-recover flags. Default: all off.")] = False,
    dry_run: DryRun = False,
) -> dict:
    """Copy a workout and change the copy. The original stays unchanged (verified).
    'Skip last recover' is switched off in the copy unless keep_skip_last_recover=true."""
    try:
        original = _workout(workout_id)
        name = new_name or f"{original.get('workoutName')} (copy)"
        new = translate.clean_copy(original, name, keep_skip_last_recover)
        if steps is not None or description is not None:
            new = _rebuild(new, None, description, steps, None)
            if not keep_skip_last_recover:
                translate.force_skip_last_off(new)
        day, warn = _check_date(date) if date else (None, None)
        simple = translate.from_garmin(new)
        if dry_run:
            return _preview(action="duplicate_workout", source_workout_id=workout_id, name=name,
                            total_duration=simple["duration"]["text"], schedule_date=day, warning=warn,
                            skip_last_recover=translate.repeats_skip_flags(new), steps=simple["steps"])
        resp = svc.call(lambda g: g.upload_workout(new))
        wid = resp.get("workoutId") if isinstance(resp, dict) else None
        if not wid:
            raise GarminError(f"Garmin returned no workoutId: {resp!r}")
        result = _after_create(wid, day, {"source_workout_id": workout_id})
        try:
            after_orig = _workout(workout_id)
            result["original_unchanged"] = after_orig.get("updatedDate") == original.get("updatedDate")
        except Exception as e:  # noqa: BLE001
            result["original_check_error"] = str(e)
        if warn:
            result["warning"] = warn
        return result
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


@mcp.tool(title="Delete workout", annotations=DESTRUCTIVE)
def delete_workout(workout_id: int, confirm: Confirm = False, dry_run: DryRun = False) -> dict:
    """Delete a workout from the library (scheduled copies may disappear too). Without confirm=true
    this only returns what would be deleted."""
    try:
        gw = _workout(workout_id)
        simple = translate.from_garmin(gw)
        prev = _preview(action="delete_workout", workout_id=workout_id, name=gw.get("workoutName"),
                        sport=simple.get("sport"), total_duration=simple["duration"]["text"],
                        warning="Cannot be undone. Scheduled copies may disappear too.")
        if dry_run or not confirm:
            return prev if dry_run else _need_confirm(prev)
        svc.call(lambda g: g.delete_workout(workout_id))
        try:
            _workout(workout_id)
            gone = False
        except GarminError as e:
            gone = "404" in str(e)
        return {"status": "deleted", "workout_id": workout_id, "name": gw.get("workoutName"), "verified_gone": gone}
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


# ---------------------------------------------------------------- tools: calendar

@mcp.tool(title="List calendar", annotations=RO)
def list_calendar(
    start_date: Annotated[str, Field(description="YYYY-MM-DD")],
    end_date: Annotated[str, Field(description="YYYY-MM-DD, at most 93 days after start_date")],
) -> dict:
    """Scheduled workouts (with schedule_id and workout_id) and completed activities between two dates."""
    try:
        s, e = _check_date(start_date)[0], _check_date(end_date)[0]
        s, e = date.fromisoformat(s), date.fromisoformat(e)
        if e < s or (e - s).days > 93:
            raise InputError("end_date must not be before start_date, and at most 93 days after it.")
        return {"items": [_calendar_row(it) for it in _calendar(s, e)]}
    except Exception as ex:  # noqa: BLE001
        raise _fail(ex) from None


@mcp.tool(title="Schedule workout", annotations=ADD)
def schedule_workout(workout_id: int, date: Annotated[str, Field(description="YYYY-MM-DD")], dry_run: DryRun = False) -> dict:
    """Put an existing workout on a date in the Garmin calendar."""
    try:
        day, warn = _check_date(date)
        gw = _workout(workout_id)
        if dry_run:
            return _preview(action="schedule_workout", workout_id=workout_id, name=gw.get("workoutName"),
                            date=day, total_duration=translate.estimate(gw)["text"], warning=warn)
        res = {"status": "scheduled", "workout_id": workout_id, "name": gw.get("workoutName"),
               "total_duration": translate.estimate(gw)["text"], **_schedule(workout_id, day)}
        if warn:
            res["warning"] = warn
        return res
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


@mcp.tool(title="Reschedule workout", annotations=DESTRUCTIVE)
def reschedule_workout(
    schedule_id: Annotated[int, Field(description="schedule_id from list_calendar (not the workout_id).")],
    new_date: Annotated[str, Field(description="YYYY-MM-DD")],
    dry_run: DryRun = False,
) -> dict:
    """Move a scheduled workout to another date."""
    try:
        day, warn = _check_date(new_date)
        cur = svc.call(lambda g: g.get_scheduled_workout_by_id(schedule_id)) or {}
        wid = (cur.get("workout") or {}).get("workoutId")
        old = cur.get("calendarDate")
        name = (cur.get("workout") or {}).get("workoutName")
        if dry_run:
            return _preview(action="reschedule_workout", schedule_id=schedule_id, name=name,
                            from_date=old, to_date=day, warning=warn)
        svc.call(lambda g: g.reschedule_workout(schedule_id, day))
        after = svc.call(lambda g: g.get_scheduled_workout_by_id(schedule_id)) or {}
        return {"status": "rescheduled", "schedule_id": schedule_id, "workout_id": wid, "name": name,
                "from_date": old, "date": after.get("calendarDate"),
                "verified": after.get("calendarDate") == day, **({"warning": warn} if warn else {})}
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


@mcp.tool(title="Unschedule workout", annotations=DESTRUCTIVE)
def unschedule_workout(
    schedule_id: Annotated[int, Field(description="schedule_id from list_calendar.")],
    confirm: Confirm = False,
    dry_run: DryRun = False,
) -> dict:
    """Remove a workout from the calendar. The workout itself stays in the library.
    Without confirm=true this only returns what would be removed."""
    try:
        cur = svc.call(lambda g: g.get_scheduled_workout_by_id(schedule_id)) or {}
        prev = _preview(action="unschedule_workout", schedule_id=schedule_id,
                        name=(cur.get("workout") or {}).get("workoutName"), date=cur.get("calendarDate"))
        if dry_run or not confirm:
            return prev if dry_run else _need_confirm(prev)
        svc.call(lambda g: g.unschedule_workout(schedule_id))
        try:
            svc.call(lambda g: g.get_scheduled_workout_by_id(schedule_id))
            gone = False
        except GarminError as e:
            gone = "404" in str(e)
        return {"status": "unscheduled", "schedule_id": schedule_id, "date": cur.get("calendarDate"),
                "verified_gone": gone}
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


# ---------------------------------------------------------------- tools: activities

# Garmin rejects a subtype as activityType; send it as activitySubType under its parent.
SUBTYPE_PARENT = {
    "strength_training": "fitness_equipment", "indoor_cardio": "fitness_equipment",
    "indoor_cycling": "cycling", "virtual_ride": "cycling", "road_biking": "cycling",
    "mountain_biking": "cycling", "gravel_cycling": "cycling",
    "treadmill_running": "running", "trail_running": "running", "track_running": "running",
    "lap_swimming": "swimming", "open_water_swimming": "swimming",
}


def _activity_row(a: dict) -> dict:
    t = (a.get("activityType") or {}).get("typeKey")
    row: dict[str, Any] = {
        "activity_id": a.get("activityId"), "name": a.get("activityName"), "type": t,
        "start": a.get("startTimeLocal"), "duration": format_time(a.get("duration")),
        "distance": format_distance(round(a["distance"])) if a.get("distance") else None,
        "avg_hr": a.get("averageHR"), "avg_power": a.get("avgPower"),
    }
    if a.get("averageSpeed") and t and ("running" in t or "swim" in t):
        per = 100 if "swim" in t else 1000
        row["avg_pace"] = mps_to_pace(a["averageSpeed"], per) + ("/100m" if per == 100 else "/km")
    if a.get("totalSets"):
        row["sets"] = a.get("activeSets") or a.get("totalSets")
        row["reps"] = a.get("totalReps")
    return {k: v for k, v in row.items() if v is not None}


@mcp.tool(title="List activities", annotations=RO)
def list_activities(
    start_date: Annotated[str | None, Field(description="YYYY-MM-DD (default: 14 days ago)")] = None,
    end_date: Annotated[str | None, Field(description="YYYY-MM-DD (default: today)")] = None,
    activity_type: Annotated[str | None, Field(description="running, cycling, swimming, strength_training, multi_sport, ...")] = None,
    limit: Annotated[int, Field(ge=1, le=100)] = 20,
) -> dict:
    """Completed activities, newest first."""
    try:
        end = end_date or _today().isoformat()
        start = start_date or (_today() - timedelta(days=14)).isoformat()
        params: dict[str, Any] = {"startDate": start, "endDate": end, "start": 0, "limit": limit}
        if activity_type:
            parent = SUBTYPE_PARENT.get(activity_type)
            if parent:
                params["activityType"], params["activitySubType"] = parent, activity_type
            else:
                params["activityType"] = activity_type
        rows = svc.call(lambda g: g.connectapi("/activitylist-service/activities/search/activities", params=params))
        return {"activities": [_activity_row(a) for a in rows or []]}
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


def _activity_summary(activity_id: int, a: dict) -> dict:
    summary = a.get("summaryDTO") or {}
    t = (a.get("activityTypeDTO") or {}).get("typeKey")
    out: dict[str, Any] = {
        "activity_id": activity_id, "name": a.get("activityName"), "type": t,
        "start": summary.get("startTimeLocal"), "duration": format_time(summary.get("duration")),
        "distance": format_distance(round(summary["distance"])) if summary.get("distance") else None,
        "avg_hr": summary.get("averageHR"), "avg_power": summary.get("averagePower"),
        "calories": summary.get("calories"),
    }
    return {k: v for k, v in out.items() if v is not None}


@mcp.tool(title="Get activity", annotations=RO)
def get_activity(activity_id: int) -> dict:
    """One activity with laps (endurance) or exercise sets (strength). Set rows carry an `index`
    you can pass back to update_strength_sets."""
    try:
        a = svc.call(lambda g: g.get_activity(activity_id))
        t = (a.get("activityTypeDTO") or {}).get("typeKey")
        out: dict[str, Any] = _activity_summary(activity_id, a)
        if t == "strength_training" or "strength" in (t or ""):
            payload = svc.call(lambda g: g.get_activity_exercise_sets(activity_id))
            rows = setsmod.to_simple(payload or {})
            out["sets"] = rows
            out["sets_summary"] = setsmod.summary(rows)
        else:
            splits = svc.call(lambda g: g.get_activity_splits(activity_id)) or {}
            laps = []
            for i, lap in enumerate(splits.get("lapDTOs") or [], 1):
                row = {
                    "lap": i, "duration": format_time(lap.get("duration")),
                    "distance": format_distance(round(lap["distance"])) if lap.get("distance") else None,
                    "avg_hr": lap.get("averageHR"), "avg_power": lap.get("averagePower"),
                    "avg_cadence": lap.get("averageBikeCadence") or lap.get("averageRunCadence"),
                }
                if lap.get("averageSpeed") and t and ("run" in t or "swim" in t):
                    row["avg_pace"] = mps_to_pace(lap["averageSpeed"], 100 if "swim" in t else 1000)
                laps.append({k: v for k, v in row.items() if v is not None})
            out["laps"] = laps
        return {k: v for k, v in out.items() if v is not None}
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


@mcp.tool(title="Update strength sets", annotations=DESTRUCTIVE)
def update_strength_sets(
    activity_id: int,
    sets: Annotated[list[setsmod.SetIn], Field(
        description="The COMPLETE new list of sets in order (active and rest). Start from get_activity: "
                    "keep `index` on rows you keep, change fields, leave out rows to delete, add rows without index.",
    )],
    confirm: Confirm = False,
    dry_run: DryRun = False,
) -> dict:
    """Correct the sets of a completed strength activity: exercise, reps, weight (kg), time,
    rest, add or remove sets. Replaces all sets. Without confirm=true this only returns a diff."""
    try:
        payload = svc.call(lambda g: g.get_activity_exercise_sets(activity_id)) or {}
        before = setsmod.to_simple(payload)
        new_payload = setsmod.apply(payload, sets)
        after = setsmod.to_simple(new_payload)
        prev = _preview(action="update_strength_sets", activity_id=activity_id,
                        changes=setsmod.diff(before, after),
                        before_summary=setsmod.summary(before), after_summary=setsmod.summary(after))
        if dry_run or not confirm:
            return prev if dry_run else _need_confirm(prev)
        svc.call(lambda g: g.set_activity_exercise_sets(activity_id, new_payload))
        readback = setsmod.to_simple(svc.call(lambda g: g.get_activity_exercise_sets(activity_id)) or {})

        def key(r: dict) -> tuple:
            return (r["type"], r.get("exercise"), r.get("reps"), r.get("weight"))

        mismatches = [f"#{i}" for i, (x, y) in enumerate(zip(after, readback)) if key(x) != key(y)]
        if len(after) != len(readback):
            mismatches.append(f"{len(readback)} sets instead of {len(after)}")
        return {"status": "updated", "activity_id": activity_id, "sets": readback,
                "sets_summary": setsmod.summary(readback), "verified": not mismatches,
                **({"mismatches": mismatches} if mismatches else {})}
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None


@mcp.tool(title="Upload activity file", annotations=ADD)
def upload_activity(
    path: Annotated[str | None, Field(description="Path to a .fit, .gpx or .tcx file on the Mac running this server.")] = None,
    content_base64: Annotated[str | None, Field(description="File content in base64 (instead of path).")] = None,
    filename: Annotated[str | None, Field(description="File name with extension, required with content_base64.")] = None,
    dry_run: DryRun = False,
) -> dict:
    """Upload a FIT, GPX or TCX activity file to Garmin Connect."""
    tmpdir = None
    try:
        if bool(path) == bool(content_base64):
            raise InputError("Give either path or content_base64 (with filename).")
        if path:
            p = Path(path).expanduser()
            if not p.is_file():
                raise InputError(f"File not found: {p}")
        else:
            if not filename:
                raise InputError("filename is required with content_base64.")
            tmpdir = tempfile.mkdtemp(prefix="garmin-upload-")
            p = Path(tmpdir) / Path(filename).name
            p.write_bytes(base64.b64decode(content_base64))
        ext = p.suffix.lower()
        if ext not in (".fit", ".gpx", ".tcx"):
            raise InputError(f"File type {ext or '(none)'} is not supported: only .fit, .gpx, .tcx.")
        size = p.stat().st_size
        if dry_run:
            return _preview(action="upload_activity", file=p.name, size_kb=round(size / 1024, 1))
        try:
            resp = svc.call(lambda g: g.upload_activity(str(p)))
        except GarminError as e:
            if "409" in str(e):
                raise GarminError("This activity is already in Garmin Connect (duplicate, 409).") from None
            raise
        data = resp.json() if hasattr(resp, "json") else resp
        res = (data or {}).get("detailedImportResult") or {}
        ids = [s.get("internalId") for s in res.get("successes") or [] if s.get("internalId")]
        out: dict[str, Any] = {"status": "uploaded", "file": p.name, "activity_ids": ids}
        if res.get("failures"):
            out["failures"] = [m.get("content") for f in res["failures"] for m in f.get("messages") or []]
        if ids:
            try:
                out["activity"] = _activity_summary(ids[0], svc.call(lambda g: g.get_activity(ids[0])))
            except GarminError:
                out["note"] = "Upload received; Garmin is still processing the activity. Check later with list_activities."
        else:
            out["note"] = "Upload received; Garmin is still processing the activity. Check later with list_activities."
        return out
    except Exception as e:  # noqa: BLE001
        raise _fail(e) from None
    finally:
        if tmpdir:
            for f in Path(tmpdir).iterdir():
                f.unlink()
            os.rmdir(tmpdir)
