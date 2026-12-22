# Workout format

You normally just ask Claude for a workout. This is what it sends to `create_workout`.

```json
{
  "name": "Intervals 5 x 2 min",
  "sport": "bike",
  "date": "2027-03-10",
  "steps": [
    {"type": "warmup", "time": "10:00", "power": [150, 160]},
    {"repeat": 5, "steps": [
      {"type": "interval", "time": "2:00", "power": [285, 295]},
      {"type": "recover",  "time": "2:00", "power": [140, 150]}
    ]},
    {"type": "cooldown", "time": "10:00", "power": [140, 150], "cadence": [80, 90]}
  ]
}
```

- **Step types:** `warmup`, `interval`, `main`, `recover`, `rest`, `cooldown`, `other`.
- **End of a step:** `time` (`"2:00"`, `"1:05:00"` or seconds), `distance` (meters or `"5km"`) or `lap: true`. With none of these, the lap button ends the step.
- **Notes:** `note` on a step, `description` on the workout.
- **Repeats:** `{"repeat": N, "steps": [...], "skip_last_recover": false}`.

| Sport | Targets |
|---|---|
| `run` | `hr: [140, 150]` or `hr_zone: 2`, `pace: ["4:30", "4:40"]` (min/km), `cadence` |
| `bike` | `power: [W, W]` or `power_zone`, `cadence`, `hr` or `hr_zone` |
| `swim` | `distance`, `pace_100m: "2:00"`, `stroke` (`free`, `back`, `breast`, `fly`, `im`, `drill`, `any`, `mixed`), `pool_length` (25 by default) |
| `strength` | `exercise: "CORE/CABLE_CORE_PRESS"`, `reps` or `time`, `weight` (kg), `sets`, `rest` |

A step takes at most two targets. Unknown fields are refused, so a typo never gets lost silently.

## Defaults

- **Swimming:** an open rest (lap button) goes between warm-up, main set and cool-down. Turn it off with `"swim_section_rest": false`.
- **Skip last recover** is off, also in copies made with `duplicate_workout`.
- **Strength:** rest between sets ends with the lap button, unless you give a `rest` time.
- **Time zone:** Europe/Brussels. Set `GARMIN_MCP_TZ` (for example `America/New_York`) in the server's environment to change it.
- **Estimated duration:** timed steps count exactly, reps about 3 seconds each, distances only with a pace. Lap-button steps are listed as open steps.

## Correcting strength sets

`get_activity` returns the sets with an `index`. `update_strength_sets` takes the complete new list: keep the `index` on rows you keep, leave out rows to delete, and add new rows without an `index`. It shows the differences first and only writes after you say yes.
