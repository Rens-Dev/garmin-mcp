"""Parsing and formatting of times, distances and paces."""

from __future__ import annotations

import re


class InputError(ValueError):
    """Invalid user/model input, with a message meant for the model."""


def parse_time(value: str | int | float) -> int:
    """'10:00' -> 600, '1:05:00' -> 3900, 90 -> 90, '90s' -> 90, '10min' -> 600."""
    if isinstance(value, bool):
        raise InputError(f"Invalid time: {value!r}")
    if isinstance(value, int | float):
        if value <= 0:
            raise InputError(f"Time must be positive: {value!r}")
        return int(round(value))
    s = value.strip().lower()
    if re.fullmatch(r"\d+'", s):  # 2' = 2 minutes
        s = s[:-1] + ":00"
    s = s.replace("'", ":").replace('"', "")
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(s|sec|min|m|h|u)", s)
    if m:
        n = float(m.group(1).replace(",", "."))
        mult = {"s": 1, "sec": 1, "min": 60, "m": 60, "h": 3600, "u": 3600}[m.group(2)]
        secs = int(round(n * mult))
    elif re.fullmatch(r"\d+", s):
        secs = int(s)
    else:
        parts = s.rstrip(":").split(":")
        if not 2 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
            raise InputError(
                f"Invalid time {value!r}. Use 'm:ss' (e.g. '2:00'), 'h:mm:ss' or seconds."
            )
        nums = [int(p) for p in parts]
        if any(n >= 60 for n in nums[1:]):
            raise InputError(f"Invalid time {value!r}: seconds and minutes must be < 60.")
        secs = nums[0] * 60 + nums[1] if len(nums) == 2 else nums[0] * 3600 + nums[1] * 60 + nums[2]
    if secs <= 0:
        raise InputError(f"Time must be positive: {value!r}")
    return secs


def format_time(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def parse_distance(value: str | int | float) -> float:
    """Meters. 400 -> 400, '400m' -> 400, '5km' -> 5000, '1,5 km' -> 1500."""
    if isinstance(value, bool):
        raise InputError(f"Invalid distance: {value!r}")
    if isinstance(value, int | float):
        meters = float(value)
    else:
        s = value.strip().lower().replace(",", ".")
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(m|km)?", s)
        if not m:
            raise InputError(f"Invalid distance {value!r}. Use meters (400) or '5km'.")
        meters = float(m.group(1)) * (1000 if m.group(2) == "km" else 1)
    if meters <= 0:
        raise InputError(f"Distance must be positive: {value!r}")
    return meters


def format_distance(meters: float | None) -> str | None:
    if meters is None:
        return None
    if meters >= 1000 and meters % 100 == 0:
        km = meters / 1000
        return f"{km:g}km"
    return f"{meters:g}m"


def pace_to_seconds(value: str) -> int:
    """'4:30' -> 270 (seconds per unit)."""
    try:
        return parse_time(value)
    except InputError as e:
        raise InputError(f"Invalid pace {value!r}: use 'm:ss', e.g. '4:30'.") from e


def pace_range_to_mps(pace: list[str] | tuple[str, str], per_meters: float) -> tuple[float, float]:
    """Pace range ('4:30','4:50' per km) -> (slow m/s, fast m/s); Garmin wants slower first."""
    speeds = sorted(per_meters / pace_to_seconds(p) for p in pace)
    return speeds[0], speeds[1]


def mps_to_pace(mps: float | None, per_meters: float) -> str | None:
    if not mps:
        return None
    return format_time(per_meters / mps)
