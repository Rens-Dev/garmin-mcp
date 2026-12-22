"""The simple workout schema a model fills in. The server translates it to Garmin JSON."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .constants import SPORT_ALIASES, STEP_ALIASES

Range = Annotated[list[int], Field(min_length=2, max_length=2)]
PaceRange = Annotated[list[str], Field(min_length=2, max_length=2)]
TimeValue = str | int
DistanceValue = str | float


class Step(BaseModel):
    """One step. Give at most one of `time`, `distance`, `lap`; none means lap button."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["warmup", "interval", "main", "recover", "rest", "cooldown", "other"] = Field(
        "interval", description="Step type ('main' = Garmin's main-set step). Strength exercises use 'interval' (default)."
    )
    time: TimeValue | None = Field(None, description="Fixed duration: 'm:ss', 'h:mm:ss' or seconds. E.g. '10:00'.")
    distance: DistanceValue | None = Field(None, description="Fixed distance: meters (400) or '5km'.")
    lap: bool = Field(False, description="End the step with the lap button (open duration).")
    note: str | None = Field(None, description="Note shown on the watch for this step.")

    # run / bike
    hr: Range | None = Field(None, description="Heart rate range in bpm, e.g. [140, 150]. Run or bike.")
    hr_zone: int | None = Field(None, ge=1, le=5, description="Heart rate zone 1-5 (instead of hr).")
    pace: PaceRange | None = Field(None, description="Run pace range in min/km, e.g. ['4:30', '4:50'].")
    power: Range | None = Field(None, description="Bike power range in watts, e.g. [315, 325].")
    power_zone: int | None = Field(None, ge=1, le=7, description="Power zone 1-7 (instead of power).")
    cadence: Range | None = Field(None, description="Cadence range in rpm (bike) or spm (run), e.g. [80, 90].")

    # swim
    pace_100m: str | PaceRange | None = Field(
        None, description="Swim pace per 100 m: '2:20', or a range ['2:15', '2:25'] (Garmin stores the middle)."
    )
    stroke: Literal["any", "free", "back", "breast", "fly", "im", "drill", "mixed"] | None = Field(
        None, description="Swim stroke."
    )

    # strength
    exercise: str | None = Field(
        None,
        description="Strength exercise as 'CATEGORY/EXERCISE' code from search_exercises, e.g. 'CORE/CABLE_CORE_PRESS'.",
    )
    reps: int | None = Field(None, ge=1, description="Strength: reps per set (instead of time).")
    weight: float | None = Field(None, ge=0, description="Strength: weight in kg.")
    sets: int | None = Field(
        None, ge=1, description="Strength: number of sets. The server builds the sets with rest in between."
    )
    rest: TimeValue | None = Field(
        None, description="Strength: rest between sets ('1:30'). Omitted = rest ends with the lap button."
    )

    @field_validator("type", mode="before")
    @classmethod
    def _alias_type(cls, v: object) -> object:
        return STEP_ALIASES.get(v.lower(), v.lower()) if isinstance(v, str) else v


class Repeat(BaseModel):
    """Repeat a list of steps N times."""

    model_config = ConfigDict(extra="forbid")

    repeat: int = Field(..., ge=1, description="Number of repetitions.")
    steps: list[Repeat | Step] = Field(..., min_length=1)
    skip_last_recover: bool = Field(
        False, description="Skip the last recover/rest step of the final repetition. Off by default."
    )


Repeat.model_rebuild()

Item = Repeat | Step


class Workout(BaseModel):
    """A workout in simple form."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=80)
    sport: Literal["run", "bike", "swim", "strength"]
    description: str | None = Field(None, description="Workout-level note.")
    date: str | None = Field(None, description="Optional: schedule on this date (YYYY-MM-DD).")
    pool_length: int = Field(25, description="Swim: pool length in meters.")
    swim_section_rest: bool = Field(
        True,
        description="Swim: insert an open rest (lap button) between warm-up, main set and cool-down. On by default.",
    )
    steps: list[Item] = Field(..., min_length=1)

    @field_validator("sport", mode="before")
    @classmethod
    def _alias_sport(cls, v: object) -> object:
        return SPORT_ALIASES.get(v.lower(), v.lower()) if isinstance(v, str) else v
