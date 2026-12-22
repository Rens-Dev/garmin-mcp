# garmin-mcp

Plan workouts and fix your training log in Garmin Connect, by asking Claude.

An MCP server that creates structured workouts (run, bike, pool swim, strength), puts them on your Garmin calendar, reads your activities, corrects strength sets and uploads FIT, GPX or TCX files.

> *"Make a bike workout with 5 × 2 minutes at 290 W and put it on Thursday."*

**Unofficial.** Garmin has no public API for this, so it uses the private endpoints of Garmin Connect, through [python-garminconnect](https://github.com/cyberjunky/python-garminconnect). It can break without warning, it may conflict with Garmin's terms, and too many failed logins can lock your account for a while. Use it at your own risk, for your own account.

## Setup

macOS, with [uv](https://docs.astral.sh/uv/) (`brew install uv`).

```sh
git clone https://github.com/Rens-Dev/garmin-mcp && cd garmin-mcp
uv sync
uv run garmin-mcp login
```

You type your password and MFA code in Terminal. The password isn't stored; the tokens go to your macOS Keychain.

**Claude Code**
```sh
claude mcp add garmin -- uv --directory "$PWD" run garmin-mcp serve
```

**Claude Desktop:** add this to `claude_desktop_config.json`, with your own paths (`which uv`):
```json
{"mcpServers": {"garmin": {"command": "/opt/homebrew/bin/uv",
  "args": ["--directory", "/path/to/garmin-mcp", "run", "garmin-mcp", "serve"]}}}
```

**Claude on the web and your phone:** [host it on a Mac that's always on](docs/hosting.md).

## Tools

| Tool | What it does |
|---|---|
| `auth_status` | Are you logged in, and until when |
| `search_exercises` | Find Garmin's code for a strength exercise |
| `list_workouts`, `get_workout` | Read workouts |
| `create_workout`, `duplicate_workout` | Make or copy a workout, and schedule it |
| `update_workout`, `delete_workout` | Change or delete a workout |
| `list_calendar` | Planned workouts and activities |
| `schedule_workout`, `reschedule_workout`, `unschedule_workout` | Manage the calendar |
| `list_activities`, `get_activity` | Read activities, with laps or sets |
| `update_strength_sets` | Correct exercise, reps, weight, time and rest |
| `upload_activity` | Upload a FIT, GPX or TCX file |

Every tool that writes has a `dry_run` preview. Deleting, overwriting and unscheduling do nothing without `confirm: true`, which Claude is told to set only after you say yes.

The [workout format](docs/workouts.md) explains steps, targets and defaults.

## Limits

- Kilograms, meters and kilometers only. The time zone is Europe/Brussels unless you set `GARMIN_MCP_TZ`.
- No walking, hiking or multisport workouts.
- **Beta.** Tried on a real account: creating bike, swim and strength workouts, copying, deleting, correcting sets and uploading a GPX file. Covered by code but not yet tried live: run workouts, `update_workout`, the separate schedule, reschedule and unschedule tools, and FIT and TCX uploads.

---

[MIT](LICENSE) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · Not affiliated with Garmin. Garmin and Garmin Connect are trademarks of Garmin Ltd. or its subsidiaries.
