"""Read-only comparison of a pre-issued EMHASS plan with paired observations."""

from collections import Counter
from dataclasses import dataclass
import math
from typing import Sequence, TypeGuard

MAX_SLOTS = 576
MAX_SLOT_S = 3600
MAX_HORIZON_S = 172800


@dataclass(frozen=True)
class Scope:
    """An explicitly mapped entry, deferrable-load index, and source revision."""

    entry: str
    load_index: int
    revision: str


@dataclass(frozen=True)
class Slot:
    start: float
    end: float
    power_w: float
    predicted_end_c: float | None = None  # optional, semantics verified by producer


@dataclass(frozen=True)
class Plan:
    scope: Scope
    generated_ts: float
    captured_ts: float  # from trusted local capture, never HA state last_updated
    verified_run: bool  # corroborated actual upstream run, not example/latest-only
    slots: tuple[Slot, ...]


@dataclass(frozen=True)
class Outcome:
    scope: Scope
    start: float
    end: float
    energy_kwh: float
    dedicated_meter: bool  # correct measurement scope, not own accumulator
    measurements_complete: bool  # verified offsets, meter continuity and coverage
    end_temperature_c: float | None = None
    measured_temperature: bool = False


@dataclass(frozen=True)
class Comparison:
    reason: str | None
    planned_slots: int = 0
    paired_slots: int = 0
    temperature_pairs: int = 0
    planned_paired_kwh: float | None = None
    observed_paired_kwh: float | None = None
    energy_mae_kwh_per_slot: float | None = None
    temperature_mae_c: float | None = None


def _finite(value: object) -> TypeGuard[float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and -math.inf < value < math.inf


def compare(plan: Plan, outcomes: Sequence[Outcome], *, as_of: float) -> Comparison:
    """Compare exact UTC intervals without extrapolation, execution, or savings.

    Producers identify the same, revisioned resource on both sides. A plan must
    be verified and captured before each compared interval; rolled/reissued
    plans are separate, never stitched here. Only completed slots are measured.
    """
    if plan.verified_run is not True:
        return Comparison("unverified_optimizer_run")
    if (not plan.scope.entry.strip() or not plan.scope.revision.strip()
            or type(plan.scope.load_index) is not int or plan.scope.load_index < 0):
        return Comparison("unverified_scope")
    if (not all(_finite(t) for t in (plan.generated_ts, plan.captured_ts, as_of))
            or not plan.generated_ts <= plan.captured_ts <= as_of):
        return Comparison("invalid_plan_capture")
    if not 0 < len(plan.slots) <= MAX_SLOTS or len(outcomes) > MAX_SLOTS:
        return Comparison("unbounded_comparison")
    previous_end = -math.inf
    for slot in plan.slots:
        if (not all(_finite(v) for v in (slot.start, slot.end, slot.power_w))
                or slot.start < previous_end or not 0 < slot.end - slot.start <= MAX_SLOT_S
                or not 0 <= slot.power_w <= 1_000_000):
            return Comparison("invalid_plan_grid")
        previous_end = slot.end
    if (plan.slots[-1].end - plan.slots[0].start > MAX_HORIZON_S
            or plan.slots[-1].end - plan.generated_ts > MAX_HORIZON_S):
        return Comparison("invalid_plan_grid")
    eligible = [slot for slot in plan.slots if plan.captured_ts <= slot.start and slot.end <= as_of]
    if not eligible:
        return Comparison("no_completed_preissued_slots")
    measurements = [row for row in outcomes
                    if type(row.scope.load_index) is int and row.scope == plan.scope
                    and _finite(row.start) and _finite(row.end)]
    counts = Counter((row.start, row.end) for row in measurements)
    by_interval = {(row.start, row.end): row for row in measurements}
    expected: list[float] = []
    observed: list[float] = []
    temp_errors: list[float] = []
    for slot in eligible:
        key = (slot.start, slot.end)
        if counts[key] != 1:
            continue
        row = by_interval[key]
        if (row.dedicated_meter is not True or row.measurements_complete is not True
                or not _finite(row.energy_kwh) or not 0 <= row.energy_kwh <= 1000):
            continue
        expected.append(slot.power_w * (slot.end - slot.start) / 3_600_000)
        observed.append(row.energy_kwh)
        if (row.measured_temperature is True and slot.predicted_end_c is not None
                and row.end_temperature_c is not None and _finite(slot.predicted_end_c)
                and _finite(row.end_temperature_c)
                and -100 <= slot.predicted_end_c <= 200 and -100 <= row.end_temperature_c <= 200):
            temp_errors.append(abs(row.end_temperature_c - slot.predicted_end_c))
    if not observed:
        return Comparison("no_paired_meter_outcomes", planned_slots=len(eligible))
    return Comparison(
        None, planned_slots=len(eligible), paired_slots=len(observed), temperature_pairs=len(temp_errors),
        planned_paired_kwh=sum(expected), observed_paired_kwh=sum(observed),
        energy_mae_kwh_per_slot=sum(abs(a - b) for a, b in zip(expected, observed, strict=True)) / len(observed),
        temperature_mae_c=sum(temp_errors) / len(temp_errors) if temp_errors else None,
    )
