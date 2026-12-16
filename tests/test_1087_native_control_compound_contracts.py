"""NC0 whole-role shape consistency through its sole pure entry point."""

from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_compound_contracts import (
    CompoundBinding,
    CompoundDisposition,
    CompoundEvidence,
    CurvePoint,
    CurvePoints,
    DhwSchedule,
    DhwSlot,
    PowerCap,
    RelayDemand,
    compound_evidence_matches,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    EndpointRef,
    Fence,
    MonotonicStamp,
    Quantity,
    ResourceKey,
    Role,
    Unit,
)

EPOCH = "test-epoch"
NOW = MonotonicStamp(EPOCH, 12)
CURVE = CurvePoints(tuple(
    CurvePoint(Quantity(outdoor, Unit.CELSIUS), Quantity(water, Unit.CELSIUS))
    for outdoor, water in ((-10, 52), (0, 40), (15, 27))
))
CAP = PowerCap(Quantity(0, Unit.WATT), False)
EMPTY_WEEK = DhwSchedule("Europe/Brussels", ((),) * 7)
WEEK = replace(EMPTY_WEEK, days=((DhwSlot(0, 15), DhwSlot(15, 30)),) + ((),) * 6)
RELAY = RelayDemand(False)


def _record(prior, requested, *roles):
    endpoints = tuple(
        EndpointRef("fake", f"registry-{role.value}", "entry", "device", role.value, role) for role in roles
    )
    binding = CompoundBinding("selection", ResourceKey("installation", "component", "mutex"),
                              Fence(EPOCH, 2, 4), 3, "a" * 64, endpoints)
    return CompoundEvidence(1, binding, 5, prior, requested, MonotonicStamp(EPOCH, 10), 8, MonotonicStamp(EPOCH, 11), 4)


CURVE_E = _record(CURVE, CURVE, Role.CURVE_POINT)
CAP_E = _record(CAP, PowerCap(Quantity(1000, Unit.WATT), True), Role.CAP_VALUE, Role.CAP_ENABLE)
DHW_E = _record(EMPTY_WEEK, WEEK, Role.DHW_SCHEDULE)
RELAY_E = _record(RELAY, RelayDemand(True), Role.RELAY_DEMAND)
EXACT = CompoundDisposition.EXACT_CONTEXT_MATCH
DIFFERENT = CompoundDisposition.DIFFERENT
INVALID = CompoundDisposition.INVALID
INCOMPLETE = CompoundDisposition.INCOMPLETE


@pytest.mark.parametrize("record", [CURVE_E, CAP_E, DHW_E, RELAY_E])
def test_exact_complete_prior_and_request_include_zero_false_empty(record):
    assert compound_evidence_matches(record, replace(record), NOW) is EXACT


@pytest.mark.parametrize(("record", "changed"), [
    (CURVE_E, replace(CURVE_E, prior=replace(CURVE, points=CURVE.points[:2]))),
    (CAP_E, replace(CAP_E, requested=replace(CAP_E.requested, enabled=False))),
    (CAP_E, replace(CAP_E, prior=replace(CAP, value=Quantity(1, Unit.WATT)))),
    (DHW_E, replace(DHW_E, prior=WEEK)),
    (DHW_E, replace(DHW_E, prior=replace(EMPTY_WEEK, zone_id="Europe/Paris"),
                    requested=replace(WEEK, zone_id="Europe/Paris"))),
    (RELAY_E, replace(RELAY_E, prior=RelayDemand(True))),
    (RELAY_E, replace(RELAY_E, revision=6)),
    (RELAY_E, replace(RELAY_E, observed_at=MonotonicStamp(EPOCH, 11))),
    (RELAY_E, replace(RELAY_E, max_age_s=9)),
    (RELAY_E, replace(RELAY_E, issued=MonotonicStamp(EPOCH, 12))),
    (RELAY_E, replace(RELAY_E, ttl_s=5)),
    (RELAY_E, replace(RELAY_E, binding=replace(RELAY_E.binding, profile_revision=8))),
    (RELAY_E, replace(RELAY_E, binding=replace(RELAY_E.binding, selection_id="other"))),
    (RELAY_E, replace(RELAY_E, binding=replace(RELAY_E.binding, capability_fingerprint="b" * 64))),
    (RELAY_E, replace(RELAY_E, binding=replace(RELAY_E.binding, fence=Fence(EPOCH, 3, 5)))),
    (RELAY_E, replace(RELAY_E, binding=replace(RELAY_E.binding, resource=ResourceKey("other", "component", "mutex")))),
    (RELAY_E, replace(RELAY_E, binding=replace(RELAY_E.binding, ordered_role_endpoints=(
        replace(RELAY_E.binding.ordered_role_endpoints[0], channel="other"),)))),
])
def test_independently_selected_complete_values_and_route_are_exact(record, changed):
    assert compound_evidence_matches(record, changed, NOW) is DIFFERENT


@pytest.mark.parametrize("missing", [None, replace(CAP_E, prior=None), replace(CAP_E, requested=None)])
def test_missing_does_not_equal_explicit_zero_false_or_empty(missing):
    assert compound_evidence_matches(CAP_E, missing, NOW) is INCOMPLETE


@pytest.mark.parametrize("bad", [
    object(),
    replace(CAP_E, schema_version=True), replace(CAP_E, schema_version=2),
    replace(CAP_E, revision=-1),
    replace(CAP_E, binding=None),
    replace(CAP_E, binding=replace(CAP_E.binding, selection_id="")),
    replace(CAP_E, binding=replace(CAP_E.binding, resource=ResourceKey("", "component", "mutex"))),
    replace(CAP_E, binding=replace(CAP_E.binding, fence=Fence(EPOCH, True, 4))),
    replace(CAP_E, binding=replace(CAP_E.binding, profile_revision=2**63)),
    replace(CAP_E, binding=replace(CAP_E.binding, capability_fingerprint=None)),
    replace(CAP_E, binding=replace(CAP_E.binding, capability_fingerprint="f")),
    replace(CAP_E, binding=replace(CAP_E.binding, capability_fingerprint="G" * 64)),
    replace(CAP_E, binding=replace(CAP_E.binding, ordered_role_endpoints=[])),
    replace(CAP_E, binding=replace(CAP_E.binding, ordered_role_endpoints=())),
    replace(CAP_E, binding=replace(CAP_E.binding, ordered_role_endpoints=(None,))),
    replace(CAP_E, binding=replace(CAP_E.binding, ordered_role_endpoints=CAP_E.binding.ordered_role_endpoints[::-1])),
    replace(CAP_E, binding=replace(CAP_E.binding, ordered_role_endpoints=CAP_E.binding.ordered_role_endpoints[:1])),
    replace(CAP_E, observed_at=MonotonicStamp("old", 10)),
    replace(CAP_E, issued=MonotonicStamp("old", 11)),
    replace(CAP_E, observed_at=MonotonicStamp(EPOCH, 12)),
    replace(CAP_E, max_age_s=1), replace(CAP_E, max_age_s=float("inf")),
    replace(CAP_E, ttl_s=True), replace(CAP_E, ttl_s=1),
    replace(CAP_E, requested=PowerCap(Quantity(0, Unit.WATT), 0)),
    replace(CAP_E, requested=PowerCap(Quantity(True, Unit.WATT), False)),
    replace(CAP_E, requested=PowerCap(Quantity(-1, Unit.WATT), True)),
    replace(CAP_E, requested=PowerCap(Quantity(0, Unit.PERCENT), False)),
    _record(PowerCap(Quantity(100, Unit.PERCENT), False), PowerCap(Quantity(101, Unit.PERCENT), True),
            Role.CAP_VALUE, Role.CAP_ENABLE),
    replace(CURVE_E, prior=CurvePoints(list(CURVE.points))),
    replace(CURVE_E, prior=CurvePoints(CURVE.points[:1])),
    replace(CURVE_E, prior=CurvePoints((CURVE.points[0], 0))),
    replace(CURVE_E, prior=CurvePoints((CURVE.points[0], CURVE.points[0]))),
    replace(CURVE_E, prior=CurvePoints(CURVE.points[::-1])),
    replace(CURVE_E, prior=CurvePoints((replace(CURVE.points[0], outdoor=Quantity(0, Unit.KELVIN_DELTA)), *CURVE.points[1:]))),
    replace(CURVE_E, prior=CurvePoints((replace(CURVE.points[0], leaving_water=Quantity(30, Unit.KELVIN_DELTA)), *CURVE.points[1:]))),
    replace(CURVE_E, requested=RELAY),
    replace(DHW_E, prior=DhwSchedule("Europe/Paris", ((),) * 7)),
    replace(DHW_E, prior=DhwSchedule("bad zone", ((),) * 7)),
    replace(DHW_E, prior=DhwSchedule("UTC", ((),) * 6)),
    replace(DHW_E, requested=replace(WEEK, days=list(WEEK.days))),
    replace(DHW_E, requested=replace(WEEK, days=([],) + ((),) * 6)),
    replace(DHW_E, requested=replace(WEEK, days=(
        tuple(DhwSlot(n, n + 15) for n in range(0, 57 * 15, 15)),) + ((),) * 6)),
    replace(DHW_E, requested=replace(WEEK, days=((None,),) + ((),) * 6)),
    replace(DHW_E, requested=replace(WEEK, days=((DhwSlot(False, 15),),) + ((),) * 6)),
    replace(DHW_E, requested=replace(WEEK, days=((DhwSlot(0, 15.0),),) + ((),) * 6)),
    replace(DHW_E, requested=replace(WEEK, days=((DhwSlot(1425, 15),),) + ((),) * 6)),
    replace(DHW_E, requested=replace(WEEK, days=((DhwSlot(0, 30), DhwSlot(15, 45)),) + ((),) * 6)),
    replace(DHW_E, requested=replace(WEEK, days=((DhwSlot(1, 15),),) + ((),) * 6)),
    replace(DHW_E, requested=replace(WEEK, days=((DhwSlot(0, 16),),) + ((),) * 6)),
    replace(RELAY_E, prior=RelayDemand(0)), replace(RELAY_E, requested=RelayDemand(None)),
    _record(RELAY, RELAY, Role.HVAC_MODE),
])
def test_invalid_shapes_fail_even_when_selected_and_declared_agree(bad):
    assert compound_evidence_matches(bad, bad, NOW) is INVALID


@pytest.mark.parametrize("now", [MonotonicStamp("old", 12), MonotonicStamp(EPOCH, True), MonotonicStamp(EPOCH, 15)])
def test_wrong_epoch_invalid_clock_or_exact_expiry_denies(now):
    assert compound_evidence_matches(CAP_E, CAP_E, now) is INVALID


def test_percent_and_full_day_slots_are_distinct_valid_shapes():
    cap = _record(PowerCap(Quantity(0, Unit.PERCENT), False), PowerCap(Quantity(100, Unit.PERCENT), True),
                  Role.CAP_VALUE, Role.CAP_ENABLE)
    schedule = replace(DHW_E, requested=replace(WEEK, days=((DhwSlot(0, 1440),),) + ((),) * 6))
    assert compound_evidence_matches(cap, cap, NOW) is EXACT
    assert compound_evidence_matches(CAP_E, cap, NOW) is DIFFERENT
    assert compound_evidence_matches(schedule, schedule, NOW) is EXACT
