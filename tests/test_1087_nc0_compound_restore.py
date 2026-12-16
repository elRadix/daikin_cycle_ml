"""NC0.4.3 whole-role restore evidence. No command, release or fallback."""

from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    MockWriterCapture,
    MockWriterCatalogue,
    Pairing,
    ReadbackOrigin,
    RestoreVerdict,
    WriterFact,
    WriterFactKind,
    WriterObserver,
    WriterWatch,
    assess_mock_restore,
)
from custom_components.daikin_cycle_ml.engine.native_control_compound_contracts import (
    DhwSlot,
    PowerCap,
)
from custom_components.daikin_cycle_ml.engine.native_control_compound_restore import (
    CompoundHold,
    CompoundReadback,
    MemberReadback,
    MemberWriters,
    assess_mock_compound_restore,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    BindingSnapshot,
    EndpointObservationHeader,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    Quantity,
    QuantityLimits,
    Role,
    Unit,
)
from tests.test_1087_native_backend_contract import BACKEND, HOLD, READBACK, SELECTED
from tests.test_1087_native_backend_contract import NOW as SCALAR_NOW
from tests.test_1087_native_control_compound_contracts import (
    CAP_E,
    CURVE,
    CURVE_E,
    DHW_E,
    EMPTY_WEEK,
    NOW,
    RELAY_E,
    WEEK,
)

PENDING = RestoreVerdict.UNRESOLVED
CANDIDATE = RestoreVerdict.MOCK_RESTORE_CANDIDATE
POLICY = 7
CHANGED_CURVE = replace(CURVE, points=(
    CURVE.points[0], replace(CURVE.points[1], leaving_water=Quantity(41, Unit.CELSIUS)), CURVE.points[2],
))
CURVE_HOLD = replace(CURVE_E, requested=CHANGED_CURVE)
PERCENT_HOLD = replace(CAP_E, prior=PowerCap(Quantity(25, Unit.PERCENT), True),
                       requested=PowerCap(Quantity(25, Unit.PERCENT), False))


def _writers(binding, conflict=None, *, observed=NOW, revision=3):
    watches, captures = [], []
    for observer in WriterObserver:
        facts = ()
        if conflict is not None:
            external = conflict is WriterFactKind.EXTERNAL_TAKEOVER
            if external == (observer is WriterObserver.EXTERNAL_OWNER):
                facts = (WriterFact(conflict, binding.resource),)
        watches.append(WriterWatch(observer.value, observer, 8, observed, facts))
        captures.append(MockWriterCapture(observer.value, observer, binding, revision, POLICY, 8, observed, facts))
    return MemberWriters(MockWriterCatalogue(binding, revision, POLICY, tuple(watches)), tuple(captures))


def _case(record=CAP_E):
    scope = record.binding
    endpoints = scope.ordered_role_endpoints
    hold = CompoundHold(record, "act-1", 6, (8, 13)[:len(endpoints)])
    members = []
    for endpoint, seq in zip(endpoints, hold.issued_sequences, strict=True):
        binding = BindingSnapshot(scope.resource, endpoint, scope.fence, scope.capability_fingerprint, 6)
        members.append(MemberReadback(EndpointObservationHeader(binding, seq + 1, NOW), "sample-2",
                                      "act-1", Pairing.MOCK_CORROBORATED, ReadbackOrigin.MOCK_INDEPENDENT))
    latest = CompoundReadback(record.requested, tuple(members))
    return dict(selected=hold, recorded=replace(hold), latest=latest, reading=replace(latest),
                writers=tuple(_writers(m.header.binding) for m in members), policy_revision=POLICY, now=NOW)


@pytest.mark.parametrize("record", [CURVE_HOLD, CAP_E, PERCENT_HOLD, DHW_E, replace(DHW_E, prior=WEEK, requested=EMPTY_WEEK)])
def test_exact_original_survives_without_inverse_or_dispatch(record):
    case = _case(record)
    assert assess_mock_compound_restore(**case) is CANDIDATE
    assert case["recorded"].evidence.prior == record.prior
    # Loss of the latest reading cannot fall back to the last candidate.
    assert assess_mock_compound_restore(**{**case, "latest": None}) is PENDING
    assert case["recorded"] == case["selected"]


@pytest.mark.parametrize(("record", "prior"), [
    (CURVE_HOLD, replace(CURVE, points=CURVE.points[:2])),
    (CURVE_HOLD, replace(CURVE, points=CURVE.points[::-1])),
    (CAP_E, replace(CAP_E.prior, enabled=True)),
    (CAP_E, replace(CAP_E.prior, value=Quantity(10, Unit.WATT))),
    (PERCENT_HOLD, PowerCap(Quantity(25, Unit.WATT), True)),
    (DHW_E, replace(EMPTY_WEEK, days=((),) * 6 + ((DhwSlot(0, 15),),))),
    (DHW_E, replace(EMPTY_WEEK, zone_id="Europe/Paris")),
    (DHW_E, None),
])
def test_recorded_original_cannot_be_substituted(record, prior):
    case = _case(record)
    case["recorded"] = replace(case["recorded"], evidence=replace(record, prior=prior))
    assert assess_mock_compound_restore(**case) is PENDING


@pytest.mark.parametrize(("record", "observed"), [
    (CURVE_HOLD, CURVE),
    (CURVE_HOLD, replace(CHANGED_CURVE, points=CHANGED_CURVE.points[1:])),
    (CAP_E, replace(CAP_E.requested, enabled=False)),
    (CAP_E, replace(CAP_E.requested, enabled=1)),
    (CAP_E, replace(CAP_E.requested, value=CAP_E.prior.value)),
    (PERCENT_HOLD, replace(PERCENT_HOLD.requested, value=Quantity(25, Unit.WATT))),
    (DHW_E, replace(WEEK, days=WEEK.days[1:] + WEEK.days[:1])),
    (DHW_E, replace(WEEK, zone_id="Europe/Paris")),
    (DHW_E, EMPTY_WEEK),
    (DHW_E, None),
])
def test_partial_or_manual_change_never_becomes_a_restore(record, observed):
    case = _case(record)
    case["latest"] = case["reading"] = replace(case["latest"], value=observed)
    assert assess_mock_compound_restore(**case) is PENDING


@pytest.mark.parametrize("record", [RELAY_E, CURVE_E, replace(CAP_E, requested=None)])
def test_demand_noop_or_incomplete_capture_stays_unresolved(record):
    assert assess_mock_compound_restore(**_case(record)) is PENDING


@pytest.mark.parametrize("field", ["backend", "device_id", "config_entry_id", "registry_id", "channel"])
def test_even_consistent_foreign_or_duplicate_cap_routes_fail_closed(field):
    first, switch = CAP_E.binding.ordered_role_endpoints
    changed = getattr(first, field) if field in ("registry_id", "channel") else "foreign"
    scope = replace(CAP_E.binding, ordered_role_endpoints=(first, replace(switch, **{field: changed})))
    assert assess_mock_compound_restore(**_case(replace(CAP_E, binding=scope))) is PENDING


@pytest.mark.parametrize("leg", [0, 1])
@pytest.mark.parametrize("conflict", [
    WriterFactKind.EXTERNAL_TAKEOVER, WriterFactKind.LEGACY_ACTIVE, WriterFactKind.LEGACY_UNRESOLVED,
])
def test_same_value_writer_conflict_on_either_member_vetoes_restore(leg, conflict):
    case = _case()
    writers = list(case["writers"])
    writers[leg] = _writers(writers[leg].catalogue.binding, conflict)
    case["writers"] = tuple(writers)
    expected = RestoreVerdict.PRESERVE_EXTERNAL if conflict is WriterFactKind.EXTERNAL_TAKEOVER else PENDING
    assert assess_mock_compound_restore(**case) is expected


def test_wrong_or_incomplete_writer_selection_and_ownership_reread():
    case = _case()
    first, switch = case["writers"]
    binding = switch.catalogue.binding
    for writers in (
        (), (first,), (first, None), (first, first), (switch, first),
        (first, replace(switch, captures=switch.captures[:1])),
        (first, _writers(binding, observed=CAP_E.issued)),
        (first, _writers(binding, revision=4)),
    ):
        assert assess_mock_compound_restore(**{**case, "writers": writers}) is PENDING


@pytest.mark.parametrize("field", ["selected", "recorded", "latest", "reading", "writers"])
def test_offline_or_inaccessible_keeps_obligation(field):
    case = _case()
    case[field] = None
    assert assess_mock_compound_restore(**case) is PENDING


def test_exact_correlation_and_epoch_are_required():
    case = _case()
    hold = case["recorded"]
    for field in ("selected", "recorded"):
        for bad in (replace(hold, action_id="other"), replace(hold, issued_sequences=(8,)),
                    replace(hold, issued_sequences=(True, 13)), replace(hold, source_revision=7)):
            assert assess_mock_compound_restore(**{**case, field: bad}) is PENDING
    for now in (replace(NOW, epoch="restart"), replace(NOW, seconds=15), CAP_E.issued):
        assert assess_mock_compound_restore(**{**case, "now": now}) is PENDING
    assert assess_mock_compound_restore(**{**case, "policy_revision": POLICY + 1}) is PENDING


def test_no_borrowed_or_stitched_current_member_even_when_both_views_agree():
    case = _case()
    reading = case["reading"]
    first, switch = reading.members
    header = switch.header
    binding = header.binding
    for members in (
        (first,), (first, None), (switch, first), (first, first),
        (first, replace(switch, action_id="other")),
        (first, replace(switch, capture_id="other")),
        (first, replace(switch, pairing=Pairing.UNKNOWN)),
        (first, replace(switch, origin=ReadbackOrigin.ACK)),
        (first, replace(switch, origin=ReadbackOrigin.SIBLING)),
        (first, replace(switch, origin=ReadbackOrigin.OPTIMISTIC)),
        (first, replace(switch, header=replace(header, sequence=13))),
        (first, replace(switch, header=replace(header, sequence=True))),
        (first, replace(switch, header=replace(header, observed_at=CAP_E.issued))),
        (first, replace(switch, header=replace(header, observed_at=replace(NOW, seconds=11.5)))),
        (first, replace(switch, header=replace(header, observed_at=replace(NOW, seconds=13)))),
        (first, replace(switch, header=replace(header, binding=replace(binding, source_revision=7)))),
        (first, replace(switch, header=replace(header, binding=replace(binding, fence=replace(binding.fence, owner_revision=5))))),
    ):
        changed = replace(reading, members=members)
        assert assess_mock_compound_restore(**{**case, "latest": changed, "reading": changed}) is PENDING
    newer = replace(switch, header=replace(header, sequence=15))
    case["latest"] = replace(reading, members=(first, newer))
    assert assess_mock_compound_restore(**case) is PENDING


@pytest.mark.parametrize("unit", [Unit.WATT, Unit.PERCENT])
def test_numeric_cap_with_independent_scalar_readback_still_lacks_the_switch(unit):
    binding = replace(SELECTED, endpoint=replace(SELECTED.endpoint, role=Role.CAP_VALUE))
    backend = replace(BACKEND, binding=binding, limits=QuantityLimits(unit, 0, 100, 1))
    hold = replace(HOLD, binding=binding, original=Quantity(0, unit), held=Quantity(50, unit))
    reading = replace(READBACK, binding=binding, value=hold.held)
    assert assess_mock_restore(binding, backend, hold, reading, now=SCALAR_NOW, max_age_s=20) is PENDING


def test_offset_preserves_signed_delta_and_rejects_an_absolute_temperature():
    hold = replace(HOLD, original=Quantity(-2, Unit.KELVIN_DELTA))
    assert assess_mock_restore(SELECTED, BACKEND, hold, READBACK, now=SCALAR_NOW, max_age_s=20) is CANDIDATE
    absolute = replace(hold, original=Quantity(-2, Unit.CELSIUS))
    assert assess_mock_restore(SELECTED, BACKEND, absolute, READBACK, now=SCALAR_NOW, max_age_s=20) is PENDING
