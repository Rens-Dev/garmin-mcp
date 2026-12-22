"""Demo via the real MCP server (stdio).

  uv run python scripts/demo.py create            # dry run, create, schedule (+30 days), read back
  uv run python scripts/demo.py delete <workout_id>   # preview only
  uv run python scripts/demo.py delete <workout_id> --confirm   # after the user said yes
"""

import asyncio
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StdioTransport

PROJECT = str(Path(__file__).resolve().parents[1])
DEMO = {
    "name": "TEST garmin-mcp demo (safe to delete)",
    "sport": "bike",
    "description": "Test workout from the garmin-mcp demo",
    "steps": [
        {"type": "warmup", "time": "10:00", "power": [150, 170]},
        {"repeat": 3, "steps": [
            {"type": "interval", "time": "2:00", "power": [280, 300], "note": "hard"},
            {"type": "recover", "time": "2:00", "power": [140, 160]},
        ]},
        {"type": "cooldown", "time": "5:00", "power": [140, 160], "cadence": [85, 95]},
    ],
}


def show(title, r):
    print(f"\n=== {title} ===")
    if r.is_error:
        print("ERROR:", r.content[0].text)
        sys.exit(1)
    print(json.dumps(r.data, ensure_ascii=False, indent=2))


async def main():
    t = StdioTransport(command="uv", args=["--directory", PROJECT, "run", "garmin-mcp", "serve"])
    async with Client(t) as c:
        call = lambda n, a: c.call_tool(n, a, raise_on_error=False)  # noqa: E731
        if sys.argv[1] == "create":
            day = (date.today() + timedelta(days=30)).isoformat()
            w = {**DEMO, "date": day}
            show("auth_status", await call("auth_status", {"check_online": True}))
            show("1. dry run", await call("create_workout", {"workout": w, "dry_run": True}))
            created = await call("create_workout", {"workout": w})
            show("2. created + scheduled + read back", created)
            wid = created.data["workout_id"]
            show("3. get_workout", await call("get_workout", {"workout_id": wid}))
            show("4. list_calendar", await call("list_calendar", {"start_date": day, "end_date": day}))
        elif sys.argv[1] == "delete":
            wid = int(sys.argv[2])
            confirm = "--confirm" in sys.argv
            show("delete_workout" + (" (confirm)" if confirm else " (preview)"),
                 await call("delete_workout", {"workout_id": wid, "confirm": confirm}))


asyncio.run(main())
