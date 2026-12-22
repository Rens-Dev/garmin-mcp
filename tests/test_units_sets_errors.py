import pytest

from garmin_mcp import server
from garmin_mcp.client import explain
from garmin_mcp.schema import Workout
from garmin_mcp.sets import SetIn, apply, diff, to_simple
from garmin_mcp.units import InputError, format_time, parse_distance, parse_time


@pytest.mark.parametrize("v,secs", [("10:00", 600), ("1:05:00", 3900), (90, 90), ("90s", 90),
                                    ("10min", 600), ("2'", 120), ("2'30", 150), ("0:45", 45)])
def test_parse_time(v, secs):
    assert parse_time(v) == secs


@pytest.mark.parametrize("v", ["abc", "1:75", 0, "-5"])
def test_parse_time_bad(v):
    with pytest.raises(InputError):
        parse_time(v)


@pytest.mark.parametrize("v,m", [(400, 400), ("400m", 400), ("5km", 5000), ("1,5 km", 1500)])
def test_parse_distance(v, m):
    assert parse_distance(v) == m


def test_format_time():
    assert format_time(3900) == "1:05:00" and format_time(75) == "1:15"


SETS = {
    "activityId": 1,
    "exerciseSets": [
        {"exercises": [{"category": "SQUAT", "name": "GOBLET_SQUAT", "probability": 88.0}],
         "repetitionCount": 10, "weight": 20000.0, "duration": 40.0, "setType": "ACTIVE",
         "startTime": "2026-12-01T18:00:00.0", "messageIndex": 0},
        {"exercises": [], "repetitionCount": None, "weight": None, "duration": 90.0, "setType": "REST",
         "startTime": "2026-12-01T18:00:40.0", "messageIndex": 1},
        {"exercises": [{"category": "UNKNOWN", "name": None, "probability": 40.0}],
         "repetitionCount": 8, "weight": 0.0, "duration": 35.0, "setType": "ACTIVE",
         "startTime": "2026-12-01T18:02:10.0", "messageIndex": 2},
    ],
}


def test_sets_to_simple_converts_grams_to_kg():
    rows = to_simple(SETS)
    assert rows[0] == {"index": 0, "type": "active", "time": "0:40", "exercise": "SQUAT/GOBLET_SQUAT",
                       "exercise_name": "Goblet Squat", "reps": 10, "weight": 20.0,
                       "start": "2026-12-01T18:00:00.0"}
    assert rows[1]["type"] == "rest" and rows[1]["time"] == "1:30"


def test_sets_apply_edit_add_delete():
    desired = [
        SetIn(index=0, reps=12, weight=22.5),
        SetIn(index=1),
        SetIn(index=2, exercise="CORE/CABLE_CORE_PRESS", reps=12, weight=7.5),
        SetIn(type="rest", time="1:00"),
        SetIn(exercise="CORE/CABLE_CORE_PRESS", reps=12, weight=7.5, time="0:40"),
    ]
    out = apply(SETS, desired)
    s = out["exerciseSets"]
    assert len(s) == 5
    assert s[0]["weight"] == 22500.0 and s[0]["repetitionCount"] == 12 and s[0]["messageIndex"] == 0
    assert s[2]["exercises"] == [{"category": "CORE", "name": "CABLE_CORE_PRESS", "probability": 100.0}]
    assert s[3]["setType"] == "REST" and s[3]["duration"] == 60.0
    assert s[3]["startTime"] == "2026-12-01T18:02:45.0"    # 18:02:10 + 35 s
    assert s[4]["startTime"] == "2026-12-01T18:03:45.0"
    assert SETS["exerciseSets"][0]["weight"] == 20000.0      # original untouched
    # delete: leave rows out
    assert len(apply(SETS, [SetIn(index=0)])["exerciseSets"]) == 1
    assert any("→" in line for line in diff(to_simple(SETS), to_simple(out)))


def test_sets_apply_errors():
    with pytest.raises(InputError, match="does not exist"):
        apply(SETS, [SetIn(index=9)])
    with pytest.raises(InputError, match="exercise"):
        apply(SETS, [SetIn(reps=10)])
    with pytest.raises(InputError, match="Unknown exercise"):
        apply(SETS, [SetIn(index=0, exercise="xyz-no-such-thing")])


def test_dry_run_never_calls_garmin():
    w = Workout(name="Test", sport="bike", date="2099-01-05",
                steps=[{"type": "warmup", "time": "10:00", "power": [150, 160]}])
    res = server.create_workout(w, dry_run=True)
    assert res["status"] == "preview" and res["written"] is False
    assert res["total_duration"] == "10:00" and res["schedule_date"] == "2099-01-05"


def test_error_messages():
    from garminconnect import GarminConnectAuthenticationError, GarminConnectTooManyRequestsError
    from garminconnect.exceptions import GarminConnectConnectionError

    assert "garmin-mcp login" in str(explain(GarminConnectAuthenticationError("x")))
    assert "Wait" in str(explain(GarminConnectTooManyRequestsError("x")))
    assert "Wait" in str(explain(GarminConnectConnectionError("API Error 429")))
    assert "search_exercises" in str(explain(GarminConnectConnectionError("API Error 400 - Invalid Sub-Category Passed")))
    assert "404" in str(explain(GarminConnectConnectionError("API Error 404")))


def test_tool_annotations():
    import asyncio

    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    assert len(tools) == 16
    for name in ("delete_workout", "update_workout", "unschedule_workout", "update_strength_sets"):
        assert tools[name].annotations.destructive_hint is True
        assert "confirm" in tools[name].parameters["properties"]
    for name, t in tools.items():
        assert t.title and len(name) <= 64
        if t.annotations.read_only_hint:
            assert "dry_run" not in t.parameters["properties"]
        else:
            assert "dry_run" in t.parameters["properties"], name


def test_created_workout_id_survives_schedule_failure(monkeypatch):
    from garmin_mcp.client import GarminError

    calls = []

    def fake_call(fn):
        class G:
            def upload_workout(self, j):
                calls.append("upload")
                return {"workoutId": 1}

            def get_workout_by_id(self, wid):
                calls.append("get")
                return {"workoutId": wid, "workoutName": "x", "sportType": {"sportTypeKey": "cycling"},
                        "workoutSegments": []}

            def schedule_workout(self, wid, day):
                raise GarminError("Garmin is limiting requests (429)")
        return fn(G())

    monkeypatch.setattr(server.svc, "call", fake_call)
    w = Workout(name="x", sport="bike", date="2099-01-05", steps=[{"time": "10:00"}])
    res = server.create_workout(w)
    assert res["status"] == "created" and res["workout_id"] == 1
    assert "schedule_error" in res and "workout_id 1" in res["schedule_error"]
    assert calls == ["upload", "get"]


def test_exercise_sets_fixture_in_garmin_shape():
    """Shape of a real Garmin response with made-up values: weight is in grams."""
    import json
    from pathlib import Path

    real = json.loads((Path(__file__).parent / "fixtures" / "exercise_sets_sample.json").read_text())
    rows = to_simple(real)
    assert rows[0]["exercise"] == "BENCH_PRESS" and rows[0]["reps"] == 8 and rows[0]["weight"] == 20.0
    assert rows[1]["type"] == "rest"
    assert rows[2]["exercise"] == "PULL_UP/LAT_PULLDOWN" and rows[2]["weight"] == 30.0
    out = apply(real, [SetIn(index=0, exercise="PUSH_UP/PUSH_UP", weight=0), SetIn(index=1),
                       SetIn(index=2, reps=10)])
    s0 = out["exerciseSets"][0]
    assert s0["exercises"] == [{"category": "PUSH_UP", "name": "PUSH_UP", "probability": 100.0}]
    assert s0["weight"] == 0.0 and s0["messageIndex"] == 0 and "avgConcentricRom" in s0
    assert out["exerciseSets"][2]["repetitionCount"] == 10 and out["exerciseSets"][2]["weight"] == 30000.0
    assert len(out["exerciseSets"]) == 3


def test_kept_rows_keep_their_type():
    """Regression: a rest row kept by index only must stay a rest (found by a live dry run)."""
    out = apply(SETS, [SetIn(index=0), SetIn(index=1), SetIn(index=2, reps=9)])
    assert [x["setType"] for x in out["exerciseSets"]] == ["ACTIVE", "REST", "ACTIVE"]
    assert out["exerciseSets"] == [SETS["exerciseSets"][0], SETS["exerciseSets"][1],
                                   {**SETS["exerciseSets"][2], "repetitionCount": 9}]
    assert diff(to_simple(SETS), to_simple(out)) == ["#2: 8x Unknown (0:35)  →  9x Unknown (0:35)"]
    with pytest.raises(InputError, match="rest set"):
        apply(SETS, [SetIn(index=1, reps=5)])
