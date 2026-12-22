import pytest

from garmin_mcp.schema import Workout
from garmin_mcp.translate import (
    SECTION_REST_NOTE,
    clean_copy,
    estimate,
    from_garmin,
    repeats_skip_flags,
    to_garmin,
)
from garmin_mcp.units import InputError


def steps_of(g):
    return g["workoutSegments"][0]["workoutSteps"]


def all_orders(steps):
    out = []
    for s in steps:
        out.append(s["stepOrder"])
        out += all_orders(s.get("workoutSteps") or [])
    return out


# ------------------------------------------------------------------ bike

BIKE = {
    "name": "Intervals 5 x 2 min + 3x5'",
    "sport": "bike",
    "steps": [
        {"type": "warmup", "time": "10:00", "power": [150, 160]},
        {"repeat": 5, "steps": [
            {"type": "interval", "time": "2:00", "power": [285, 295]},
            {"type": "recover", "time": "2:00", "power": [155, 165]},
        ]},
        {"type": "recover", "time": "5:00", "power_zone": 1, "note": "Easy spin"},
        {"repeat": 3, "steps": [
            {"type": "interval", "time": "5:00", "power": [270, 280], "cadence": [90, 95]},
            {"type": "recover", "time": "3:00", "power": [150, 160]},
        ]},
        {"type": "cooldown", "time": "10:00", "power": [160, 170], "cadence": [80, 90]},
    ],
}


def test_bike_two_repeat_blocks_structure():
    g = to_garmin(Workout(**BIKE))
    assert g["sportType"] == {"sportTypeId": 2, "sportTypeKey": "cycling", "displayOrder": 2}
    top = steps_of(g)
    assert [s["type"] for s in top] == [
        "ExecutableStepDTO", "RepeatGroupDTO", "ExecutableStepDTO", "RepeatGroupDTO", "ExecutableStepDTO"]

    r1, r2 = top[1], top[3]
    for r, n in ((r1, 5), (r2, 3)):
        assert r["numberOfIterations"] == n
        assert r["endCondition"]["conditionTypeKey"] == "iterations"
        assert r["endConditionValue"] == n
        assert r["skipLastRestStep"] is False          # default: skip last recover OFF
        assert r["stepType"]["stepTypeKey"] == "repeat"

    interval = r1["workoutSteps"][0]
    assert interval["stepType"]["stepTypeKey"] == "interval"
    assert interval["endCondition"]["conditionTypeKey"] == "time"
    assert interval["endConditionValue"] == 120
    assert interval["targetType"]["workoutTargetTypeKey"] == "power.zone"
    assert (interval["targetValueOne"], interval["targetValueTwo"]) == (285, 295)
    assert r1["workoutSteps"][1]["stepType"]["stepTypeKey"] == "recovery"

    # power primary, cadence secondary
    hard = r2["workoutSteps"][0]
    assert hard["secondaryTargetType"]["workoutTargetTypeKey"] == "cadence"
    assert (hard["secondaryTargetValueOne"], hard["secondaryTargetValueTwo"]) == (90, 95)

    # zone target and note
    assert top[2]["zoneNumber"] == 1 and "targetValueOne" not in top[2]
    assert top[2]["description"] == "Easy spin"

    # stepOrder unique and sequential (depth first)
    orders = all_orders(top)
    assert orders == list(range(1, len(orders) + 1))


def test_bike_total_duration():
    g = to_garmin(Workout(**BIKE))
    # 10 + 5*(2+2) + 5 + 3*(5+3) + 10 = 69 min
    assert g["estimatedDurationInSecs"] == 69 * 60
    est = estimate(g)
    assert est["text"] == "1:09:00" and est["open_steps"] == 0 and not est["approximate"]


def test_readme_example_bike():
    w = {
        "name": "Intervals 5 x 2 min", "sport": "bike", "date": "2026-12-10",
        "steps": [
            {"type": "warmup", "time": "10:00", "power": [150, 160]},
            {"repeat": 5, "steps": [
                {"type": "interval", "time": "2:00", "power": [285, 295]},
                {"type": "recover", "time": "2:00", "power": [155, 165]},
            ]},
            {"type": "cooldown", "time": "10:00", "power": [160, 170], "cadence": [80, 90]},
        ],
    }
    g = to_garmin(Workout(**w))
    assert g["estimatedDurationInSecs"] == 40 * 60


# ------------------------------------------------------------------ swim

SWIM = {
    "name": "CSS 10x100",
    "sport": "swim",
    "steps": [
        {"type": "warmup", "distance": 300, "stroke": "free", "note": "easy"},
        {"type": "warmup", "distance": 100, "stroke": "drill"},
        {"repeat": 10, "steps": [
            {"type": "interval", "distance": 100, "pace_100m": ["1:50", "1:55"], "stroke": "free"},
            {"type": "rest", "time": "0:15"},
        ]},
        {"type": "cooldown", "distance": 200},
    ],
}


def test_swim_section_rests_inserted():
    g = to_garmin(Workout(**SWIM))
    top = steps_of(g)
    kinds = [(s["stepType"]["stepTypeKey"], s["endCondition"]["conditionTypeKey"]) for s in top]
    assert kinds == [
        ("warmup", "distance"), ("warmup", "distance"),
        ("rest", "lap.button"),            # warm-up -> main
        ("repeat", "iterations"),
        ("rest", "lap.button"),            # main -> cool-down
        ("cooldown", "distance"),
    ]
    rests = [top[2], top[4]]
    assert all(r["description"] == SECTION_REST_NOTE for r in rests)
    assert all("endConditionValue" not in r for r in rests)
    # no rest between the two warm-up steps
    assert top[1]["stepType"]["stepTypeKey"] == "warmup"


def test_swim_targets_and_pool():
    g = to_garmin(Workout(**SWIM))
    assert g["poolLength"] == 25.0 and g["poolLengthUnit"]["unitKey"] == "meter"
    assert g["sportType"]["displayOrder"] == 4
    rep = steps_of(g)[3]
    assert rep["skipLastRestStep"] is False
    hundred = rep["workoutSteps"][0]
    assert hundred["endConditionValue"] == 100
    assert hundred["preferredEndConditionUnit"] == {"unitId": 1, "unitKey": "meter", "factor": 100.0}
    # Garmin's own swim workouts: primary no.target, secondary pace.zone with ONE value (m/s)
    assert hundred["targetType"]["workoutTargetTypeKey"] == "no.target"
    assert hundred["secondaryTargetType"]["workoutTargetTypeKey"] == "pace.zone"
    assert hundred["secondaryTargetValueOne"] == pytest.approx(100 / 112.5)   # middle of 1:50-1:55
    assert "secondaryTargetValueTwo" not in hundred
    assert hundred["strokeType"] == {"strokeTypeId": 6, "strokeTypeKey": "free", "displayOrder": 6}
    est = estimate(g)
    assert est["distance_m"] == 300 + 100 + 1000 + 200
    assert est["open_steps"] == 2 + 3                   # 2 section rests + 3 distance steps without pace
    assert est["approximate"]


def test_swim_real_garmin_shape_reads_back():
    """Shape copied from a swim workout made in the Garmin web editor."""
    real = {"workoutName": "Swim", "sportType": {"sportTypeId": 4, "sportTypeKey": "swimming", "displayOrder": 4},
            "poolLength": 25.0, "workoutSegments": [{"segmentOrder": 1, "workoutSteps": [
                {"type": "ExecutableStepDTO", "stepOrder": 1, "stepType": {"stepTypeId": 1, "stepTypeKey": "warmup"},
                 "endCondition": {"conditionTypeId": 3, "conditionTypeKey": "distance"}, "endConditionValue": 250.0,
                 "targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target"},
                 "secondaryTargetType": {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone"},
                 "secondaryTargetValueOne": 0.7142857,
                 "strokeType": {"strokeTypeId": 6, "strokeTypeKey": "free"}},
                {"type": "ExecutableStepDTO", "stepOrder": 2, "stepType": {"stepTypeId": 5, "stepTypeKey": "rest"},
                 "endCondition": {"conditionTypeId": 1, "conditionTypeKey": "lap.button"}, "endConditionValue": 200.0,
                 "targetType": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target"}},
                {"type": "RepeatGroupDTO", "stepOrder": 3, "stepType": {"stepTypeId": 6, "stepTypeKey": "repeat"},
                 "numberOfIterations": 5, "workoutSteps": [
                    {"type": "ExecutableStepDTO", "stepOrder": 4, "stepType": {"stepTypeId": 8, "stepTypeKey": "main"},
                     "endCondition": {"conditionTypeId": 3, "conditionTypeKey": "distance"}, "endConditionValue": 100.0,
                     "secondaryTargetType": {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone"},
                     "secondaryTargetValueOne": 0.8333333}]}]}]}
    simple = from_garmin(real)
    assert simple["steps"][0] == {"type": "warmup", "distance": "250m", "pace_100m": "2:20", "stroke": "free"}
    assert simple["steps"][1] == {"type": "rest", "lap": True}
    assert simple["steps"][2]["steps"][0] == {"type": "main", "distance": "100m", "pace_100m": "2:00"}
    # 250 m @ 2:20 + 5 x 100 m @ 2:00 = 350 + 600 s, plus one open rest
    assert simple["duration"]["seconds"] == 950 and simple["duration"]["open_steps"] == 1


def test_swim_no_duplicate_rest_and_opt_out():
    w = dict(SWIM)
    w["steps"] = [SWIM["steps"][0], {"type": "rest", "lap": True}, SWIM["steps"][2], SWIM["steps"][3]]
    top = steps_of(to_garmin(Workout(**w)))
    assert [s["stepType"]["stepTypeKey"] for s in top] == ["warmup", "rest", "repeat", "rest", "cooldown"]

    off = steps_of(to_garmin(Workout(**{**SWIM, "swim_section_rest": False})))
    assert "rest" not in [s["stepType"]["stepTypeKey"] for s in off]


# ------------------------------------------------------------------ strength

STRENGTH = {
    "name": "Strength A",
    "sport": "strength",
    "steps": [
        {"type": "warmup", "time": "5:00", "note": "rowing machine"},
        {"exercise": "SQUAT/GOBLET_SQUAT", "sets": 3, "reps": 10, "weight": 20},
        {"exercise": "CORE/CABLE_CORE_PRESS", "sets": 3, "reps": 12, "weight": 7.5, "rest": "1:00",
         "note": "Pallof, slow"},
        {"exercise": "PLANK/PLANK", "sets": 2, "time": "0:45"},
        {"exercise": "PUSH_UP/PUSH_UP", "reps": 15},
    ],
}


def test_strength_sets_become_repeat_groups():
    g = to_garmin(Workout(**STRENGTH))
    assert g["sportType"]["sportTypeKey"] == "strength_training"
    top = steps_of(g)
    goblet = top[1]
    assert goblet["type"] == "RepeatGroupDTO" and goblet["numberOfIterations"] == 3
    assert goblet["skipLastRestStep"] is False
    ex, rest = goblet["workoutSteps"]
    assert (ex["category"], ex["exerciseName"]) == ("SQUAT", "GOBLET_SQUAT")
    assert ex["endCondition"]["conditionTypeKey"] == "reps" and ex["endConditionValue"] == 10
    assert ex["weightValue"] == 20.0 and ex["weightUnit"]["unitKey"] == "kilogram"
    # default rest between sets = lap button
    assert rest["stepType"]["stepTypeKey"] == "rest"
    assert rest["endCondition"]["conditionTypeKey"] == "lap.button"


def test_strength_timed_rest_note_and_time_based_exercise():
    top = steps_of(to_garmin(Workout(**STRENGTH)))
    ex, rest = top[2]["workoutSteps"]
    assert ex["description"] == "Pallof, slow"
    assert rest["endCondition"]["conditionTypeKey"] == "time" and rest["endConditionValue"] == 60
    plank, _ = top[3]["workoutSteps"]
    assert plank["endCondition"]["conditionTypeKey"] == "time" and plank["endConditionValue"] == 45
    assert "weightValue" not in plank
    single = top[4]
    assert single["type"] == "ExecutableStepDTO" and single["endConditionValue"] == 15


def test_strength_exercise_by_display_name_and_unknown():
    w = {"name": "x", "sport": "strength", "steps": [{"exercise": "Cable Core Press", "reps": 10}]}
    s = steps_of(to_garmin(Workout(**w)))[0]
    assert (s["category"], s["exerciseName"]) == ("CORE", "CABLE_CORE_PRESS")
    bad = {"name": "x", "sport": "strength", "steps": [{"exercise": "pallof", "reps": 10}]}
    with pytest.raises(InputError, match="search_exercises.*CORE/CABLE_CORE_PRESS"):
        to_garmin(Workout(**bad))


# ------------------------------------------------------------------ run + validation

def test_run_pace_and_hr():
    w = {"name": "Tempo", "sport": "run", "steps": [
        {"type": "warmup", "time": "15:00", "hr_zone": 2},
        {"type": "interval", "distance": "5km", "pace": ["4:30", "4:40"], "hr": [160, 170]},
        {"type": "cooldown", "lap": True},
    ]}
    top = steps_of(to_garmin(Workout(**w)))
    assert top[0]["targetType"]["workoutTargetTypeKey"] == "heart.rate.zone" and top[0]["zoneNumber"] == 2
    tempo = top[1]
    assert tempo["endConditionValue"] == 5000
    assert tempo["targetType"]["workoutTargetTypeKey"] == "pace.zone"
    assert tempo["targetValueOne"] == pytest.approx(1000 / 280)
    assert tempo["targetValueTwo"] == pytest.approx(1000 / 270)
    assert tempo["secondaryTargetType"]["workoutTargetTypeKey"] == "heart.rate.zone"
    assert top[2]["endCondition"]["conditionTypeKey"] == "lap.button"


@pytest.mark.parametrize("step,msg", [
    ({"time": "5:00", "power": [200, 210]}, "do not belong to sport 'run'"),
    ({"time": "5:00", "distance": 1000}, "one end per step"),
    ({"time": "5:00", "pace": ["4:30", "4:40"], "hr": [150, 160], "cadence": [150, 160]}, "two targets"),
    ({"time": "5:00", "hr": [150, 160], "hr_zone": 3}, "hr or hr_zone"),
])
def test_validation_errors(step, msg):
    with pytest.raises(InputError, match=msg):
        to_garmin(Workout(name="x", sport="run", steps=[step]))


def test_unknown_field_rejected():
    with pytest.raises(ValueError):
        Workout(name="x", sport="bike", steps=[{"time": "5:00", "pwr": [1, 2]}])


def test_aliases():
    w = Workout(name="x", sport="Cycling", steps=[{"type": "Recovery", "time": 60}])
    assert w.sport == "bike" and w.steps[0].type == "recover"


# ------------------------------------------------------------------ reverse + copies

def test_round_trip_bike():
    simple = from_garmin(to_garmin(Workout(**BIKE)))
    assert simple["sport"] == "bike"
    assert simple["steps"][0] == {"type": "warmup", "time": "10:00", "power": [150, 160]}
    assert simple["steps"][1]["repeat"] == 5 and simple["steps"][1]["skip_last_recover"] is False
    assert simple["steps"][4]["cadence"] == [80, 90]
    assert simple["duration"]["seconds"] == 69 * 60


def test_round_trip_strength_and_swim():
    s = from_garmin(to_garmin(Workout(**STRENGTH)))["steps"]
    assert s[2]["exercise"] == "CORE/CABLE_CORE_PRESS" and s[2]["sets"] == 3 and s[2]["rest"] == "1:00"
    assert s[2]["exercise_name"] == "Cable Core Press" and s[2]["weight"] == 7.5
    assert "rest" not in s[1]                          # lap-button rest
    sw = from_garmin(to_garmin(Workout(**SWIM)))
    assert sw["steps"][3]["steps"][0]["pace_100m"] == "1:52"          # middle of the range
    single = to_garmin(Workout(name="x", sport="swim", steps=[{"distance": 100, "pace_100m": "2:00"}]))
    assert from_garmin(single)["steps"][0]["pace_100m"] == "2:00"


def test_clean_copy_strips_ids_and_forces_skip_off():
    g = to_garmin(Workout(**BIKE))
    g["workoutId"] = 123
    g["ownerId"] = 9
    steps_of(g)[1]["skipLastRestStep"] = True       # e.g. what Garmin's own copy does
    steps_of(g)[1]["stepId"] = 555
    c = clean_copy(g, "Copy")
    assert "workoutId" not in c and "ownerId" not in c and "stepId" not in steps_of(c)[1]
    assert c["workoutName"] == "Copy"
    assert repeats_skip_flags(c) == [False, False]
    assert repeats_skip_flags(g) == [True, False]   # original untouched
    kept = clean_copy(g, "Copy", keep_skip_last_recover=True)
    assert repeats_skip_flags(kept) == [True, False]


def test_skip_last_recover_reduces_estimate():
    w = {"name": "x", "sport": "bike", "steps": [
        {"repeat": 4, "skip_last_recover": True, "steps": [
            {"time": "1:00", "power": [300, 310]}, {"type": "recover", "time": "1:00"}]}]}
    g = to_garmin(Workout(**w))
    assert steps_of(g)[0]["skipLastRestStep"] is True
    assert g["estimatedDurationInSecs"] == 7 * 60


def test_negative_weight_sentinel_hidden():
    g = to_garmin(Workout(name="x", sport="bike", steps=[{"time": "10:00", "power": [150, 160]}]))
    steps_of(g)[0]["weightValue"] = -1.0             # what Garmin returns on bike steps
    assert "weight" not in from_garmin(g)["steps"][0]
