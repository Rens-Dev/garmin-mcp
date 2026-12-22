"""Search and resolve Garmin strength exercises (catalog shipped with python-garminconnect)."""

from __future__ import annotations

import re
import unicodedata

from garminconnect import exercises as catalog

from .units import InputError

# Common names (NL/EN) that do not appear in Garmin's own names.
SYNONYMS: dict[str, list[str]] = {
    "pallof": ["CORE/CABLE_CORE_PRESS"],
    "pallof press": ["CORE/CABLE_CORE_PRESS"],
    "bankdrukken": ["BENCH_PRESS/BARBELL_BENCH_PRESS", "BENCH_PRESS/DUMBBELL_BENCH_PRESS"],
    "opdrukken": ["PUSH_UP/PUSH_UP"],
    "push-up": ["PUSH_UP/PUSH_UP"],
    "optrekken": ["PULL_UP/PULL_UP", "PULL_UP/CHIN_UP"],
    "kniebuiging": ["SQUAT/SQUAT", "SQUAT/BARBELL_BACK_SQUAT"],
    "hurken": ["SQUAT/SQUAT"],
    "uitvalspas": ["LUNGE/LUNGE", "LUNGE/DUMBBELL_LUNGE"],
    "uitvalspassen": ["LUNGE/LUNGE", "LUNGE/DUMBBELL_LUNGE"],
    "rdl": ["DEADLIFT/ROMANIAN_DEADLIFT", "DEADLIFT/DUMBBELL_STRAIGHT_LEG_DEADLIFT"],
    "roeien": ["ROW/BARBELL_ROW", "ROW/DUMBBELL_ROW", "ROW/SEATED_CABLE_ROW"],
    "kuitheffen": ["CALF_RAISE/STANDING_CALF_RAISE"],
    "kuitheffingen": ["CALF_RAISE/STANDING_CALF_RAISE"],
    "planken": ["PLANK/PLANK"],
    "zijplank": ["PLANK/SIDE_PLANK"],
    "brug": ["HIP_RAISE/BARBELL_HIP_THRUST_ON_FLOOR", "HIP_RAISE/HIP_RAISE"],
    "glute bridge": ["HIP_RAISE/HIP_RAISE"],
    "step-up": ["SQUAT/DUMBBELL_STEP_UP", "SQUAT/STEP_UP"],
    "face pull": ["ROW/FACE_PULL"],
    "dead bug": ["HIP_STABILITY/DEAD_BUG"],
}

_BY_CODE = {f"{e['category']}/{e['exercise']}".rstrip("/"): e for e in catalog.EXERCISES}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def code_of(e: dict) -> str:
    return f"{e['category']}/{e['exercise']}" if e["exercise"] else e["category"]


def _entry(e: dict) -> dict:
    return {
        "code": code_of(e),
        "category": e["category"],
        "exercise": e["exercise"] or None,
        "name": e["display_name"],
        "muscles": e["primary_muscles"],
        "equipment": e["equipment"],
    }


def display_name(category: str | None, exercise: str | None) -> str | None:
    if not category:
        return None
    e = _BY_CODE.get(f"{category}/{exercise or ''}".rstrip("/"))
    return e["display_name"] if e else f"{category}/{exercise or ''}".rstrip("/")


def search(query: str, limit: int = 10) -> list[dict]:
    """Rank catalog exercises for a free-text query."""
    q = _norm(query)
    if not q:
        return []
    scores: dict[str, float] = {}
    for syn, codes in SYNONYMS.items():
        if q == _norm(syn) or _norm(syn) in q:
            for i, c in enumerate(codes):
                if c in _BY_CODE:
                    scores[c] = max(scores.get(c, 0), 100 - i)
    tokens = q.split()
    for code, e in _BY_CODE.items():
        name = _norm(e["display_name"])
        hay = f"{name} {_norm(e['category'])} {_norm(e['exercise'])}"
        if name == q:
            s = 90.0
        elif all(t in hay for t in tokens):
            s = 50 + 20 * (q in name) - len(name) / 20
        else:
            hits = sum(t in hay for t in tokens)
            s = 10 * hits / len(tokens) if hits else 0
        if s:
            scores[code] = max(scores.get(code, 0), s)
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])[:limit]
    return [_entry(_BY_CODE[c]) for c, _ in ranked]


def resolve(value: str) -> tuple[str, str]:
    """Exact resolution of 'CATEGORY/EXERCISE' or an exact Garmin display name.

    Returns (category, exercise_name). Raises InputError with suggestions otherwise.
    """
    v = value.strip()
    code = v.upper().replace(" ", "_")
    if code in _BY_CODE:
        e = _BY_CODE[code]
        return e["category"], e["exercise"]
    e = catalog.resolve(v)
    if e:
        return e["category"], e["exercise"]
    sugg = ", ".join(f"{x['code']} ({x['name']})" for x in search(v, 5))
    raise InputError(
        f"Unknown exercise {value!r}. Use search_exercises and pass the code 'CATEGORY/EXERCISE'."
        + (f" Suggestions: {sugg}" if sugg else "")
    )
