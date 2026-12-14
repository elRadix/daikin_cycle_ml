"""Verify prospective external-plan comparison, not savings or execution."""
from dataclasses import replace
from datetime import datetime

import pytest

from custom_components.daikin_cycle_ml.engine.emhass_plan_compare import (
    MAX_HORIZON_S, MAX_SLOTS, Comparison, Outcome, Plan, Scope, Slot, compare,
)

SCOPE = Scope("unit-a", 1, "verified-mapping-v1")
PLAN = Plan(SCOPE, 0, 60, True, (Slot(60, 1860, 1000, 20), Slot(1860, 3660, 0, 20.5)))
FIRST = Outcome(SCOPE, 60, 1860, 0.4, True, True, 21, True)
SECOND = Outcome(SCOPE, 1860, 3660, 0.0, True, True)


def test_paired_energy_and_temperature_agreement_no_attribution():
    result = compare(PLAN, [FIRST, SECOND], as_of=3660)
    assert (result.reason, result.planned_slots, result.paired_slots, result.temperature_pairs) == (None, 2, 2, 1)
    assert result.planned_paired_kwh == 0.5
    assert result.observed_paired_kwh == 0.4
    assert result.energy_mae_kwh_per_slot == pytest.approx(0.05)
    assert result.temperature_mae_c == 1
    assert not hasattr(result, "savings")
    assert not hasattr(result, "actuator_writes")


@pytest.mark.parametrize(("updates", "reason"), [
    ({"verified_run": False}, "unverified_optimizer_run"),
    ({"scope": Scope("", 0, "x")}, "unverified_scope"),
    ({"scope": Scope("a", True, "x")}, "unverified_scope"),
    ({"scope": Scope("a", -1, "x")}, "unverified_scope"),
    ({"scope": Scope("a", 0, "")}, "unverified_scope"),
    ({"generated_ts": 61}, "invalid_plan_capture"),
    ({"generated_ts": float("inf")}, "invalid_plan_capture"),
    ({"captured_ts": 4000}, "invalid_plan_capture"),
    ({"slots": ()}, "unbounded_comparison"),
    ({"slots": PLAN.slots * MAX_SLOTS}, "unbounded_comparison"),
    ({"slots": tuple(reversed(PLAN.slots))}, "invalid_plan_grid"),
    ({"slots": (Slot(60, 1860, 100), Slot(1800, 3600, 100))}, "invalid_plan_grid"),
    ({"slots": (Slot(60, 60, 100),)}, "invalid_plan_grid"),
    ({"slots": (Slot(60, 3661, 100),)}, "invalid_plan_grid"),
    ({"slots": (Slot(60, 1860, float("nan")),)}, "invalid_plan_grid"),
    ({"slots": (Slot(60, 1860, -1),)}, "invalid_plan_grid"),
    ({"slots": (Slot(60, 1860, 1_000_001),)}, "invalid_plan_grid"),
    ({"slots": (Slot(60, 1860, 100), Slot(MAX_HORIZON_S+60, MAX_HORIZON_S+1860, 100))}, "invalid_plan_grid"),
    ({"generated_ts": -MAX_HORIZON_S}, "invalid_plan_grid"),
    ({"captured_ts": 1861}, "no_completed_preissued_slots"),
])
def test_bad_unverified_or_late_plan(updates, reason):
    assert compare(replace(PLAN, **updates), [FIRST], as_of=3660).reason == reason


@pytest.mark.parametrize("outcomes", [
    [],
    [FIRST, FIRST],
    [replace(FIRST, end=1859)],
    [replace(FIRST, start=61)],
    [replace(FIRST, scope=replace(SCOPE, entry="unit-b"))],
    [replace(FIRST, scope=replace(SCOPE, load_index=0))],
    [replace(FIRST, scope=replace(SCOPE, load_index=True))],
    [replace(FIRST, scope=replace(SCOPE, revision="changed-meter"))],
    [replace(FIRST, dedicated_meter=False)],
    [replace(FIRST, measurements_complete=False)],
    [replace(FIRST, energy_kwh=float("nan"))],
    [replace(FIRST, energy_kwh=True)],
    [replace(FIRST, energy_kwh=-0.1)],
    [replace(FIRST, energy_kwh=1001)],
    [replace(FIRST, start=float("nan"))],
    [replace(FIRST, end=float("inf"))],
])
def test_unqualified_meter_data_remain_unknown(outcomes):
    assert compare(PLAN, outcomes, as_of=3660) == Comparison("no_paired_meter_outcomes", planned_slots=2)


@pytest.mark.parametrize(("pred", "actual", "measured"), [
    (20, 21, False), (None, 21, True), (20, None, True),
    (20, float("inf"), True), (float("nan"), 21, True), (201, 21, True), (20, -101, True),
])
def test_temperature_requires_independent_endpoint(pred, actual, measured):
    plan = replace(PLAN, slots=(replace(PLAN.slots[0], predicted_end_c=pred),))
    result = compare(plan, [replace(FIRST, end_temperature_c=actual, measured_temperature=measured)], as_of=1860)
    assert result.paired_slots == 1
    assert result.temperature_pairs == 0
    assert result.temperature_mae_c is None


def test_repeated_local_clock_does_not_match_cross_offset_outcomes():
    def parse(value):
        return datetime.fromisoformat(value).timestamp()
    a = parse("2026-10-25T02:30:00+02:00")
    b = parse("2026-10-25T02:30:00+01:00")
    plan = Plan(SCOPE, a-120, a-60, True, (Slot(a, a+900, 2000), Slot(b, b+900, 1000)))
    result = compare(plan, [Outcome(SCOPE, b, b+900, 0.3, True, True)], as_of=b+900)
    assert (result.planned_slots, result.paired_slots, result.planned_paired_kwh) == (2, 1, 0.25)
    assert compare(plan, [Outcome(SCOPE, b, b+900, 0.3, True, True)], as_of=b+899).paired_slots == 0


def test_oversized_outcome_set_and_invalid_evaluation_time_rejected():
    assert compare(PLAN, [FIRST] * (MAX_SLOTS + 1), as_of=3660).reason == "unbounded_comparison"
    assert compare(PLAN, [FIRST], as_of=float("nan")).reason == "invalid_plan_capture"
