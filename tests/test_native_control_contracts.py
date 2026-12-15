"""NC0.2 pure foundation tests: shape only, with no adapter or Home Assistant calls."""

from dataclasses import FrozenInstanceError, replace
from math import inf, nan

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    BindingSnapshot,
    EndpointObservationHeader,
    EndpointRef,
    EndpointScalarObservation,
    Fence,
    MonotonicStamp,
    Quantity,
    QuantityLimits,
    ResourceKey,
    Role,
    SelectedEndpointObservation,
    SelectedEndpointScalarObservation,
    Unit,
    binding_matches,
    identity_matches,
    observation_header_matches,
    sample_fresh,
    scalar_observation_matches,
    valid_fence,
    valid_quantity,
    within_window,
)

KEY = ResourceKey("installation-A", "tank-1", "tank")
REF = EndpointRef("p1p2", "registry-1", "entry-1", "device-12", "tank-target", Role.DHW_TARGET)
LIMITS = QuantityLimits(Unit.CELSIUS, 0, 60, 0.1)
STAMP = MonotonicStamp("session-A", 100.1)
BAD_NUMBERS = (True, "1", None, nan, inf, -inf)


@pytest.mark.parametrize("record", [
    KEY, REF, Fence("session-A", 1, 2), Quantity(0, Unit.WATT), LIMITS, STAMP,
])
def test_contract_records_are_immutable(record):
    first_field = next(iter(record.__dataclass_fields__))
    with pytest.raises(FrozenInstanceError):
        setattr(record, first_field, "changed")


def test_exact_route_identity_does_not_infer_alias_or_device_binding():
    assert identity_matches(KEY, REF, replace(KEY), replace(REF))
    alias = replace(REF, registry_id="registry-2", config_entry_id="entry-2")
    assert replace(KEY) == KEY  # The same resource key can group two distinct routes.
    assert not identity_matches(KEY, REF, KEY, alias)
    assert not identity_matches(KEY, REF, KEY, replace(REF, device_id="device-123"))
    assert not identity_matches(KEY, REF, KEY, replace(REF, channel="tank-temperature"))
    assert not identity_matches(KEY, REF, KEY, replace(REF, role=Role.LWT_ABSOLUTE))
    assert not identity_matches(KEY, REF, replace(KEY, mutex_group="curve"), REF)


@pytest.mark.parametrize("part", ["installation_id", "component_id", "mutex_group"])
def test_empty_physical_reference_is_never_an_exact_match(part):
    invalid = replace(KEY, **{part: ""})
    assert not identity_matches(invalid, REF, invalid, REF)
    assert not identity_matches(KEY, REF, invalid, REF)


@pytest.mark.parametrize(("part", "bad"), [
    ("backend", ""), ("registry_id", " bad"), ("config_entry_id", ""),
    ("device_id", "device\n1"), ("channel", None), ("role", "dhw_target"),
])
def test_missing_or_untyped_endpoint_has_no_match_even_if_equal(part, bad):
    invalid = replace(REF, **{part: bad})
    assert not identity_matches(KEY, invalid, KEY, invalid)
    assert not identity_matches(KEY, REF, KEY, invalid)


def test_wrong_shape_cannot_be_a_resource_or_endpoint():
    assert not identity_matches(None, REF, KEY, REF)
    assert not identity_matches(KEY, dict(), KEY, REF)


@pytest.mark.parametrize(("role", "unit"), [
    (Role.LWT_ABSOLUTE, Unit.CELSIUS), (Role.DHW_TARGET, Unit.CELSIUS),
    (Role.LWT_OFFSET, Unit.KELVIN_DELTA), (Role.CAP_VALUE, Unit.WATT),
    (Role.CAP_VALUE, Unit.PERCENT),
])
def test_scalar_shapes_without_enabling_a_role(role, unit):
    for value in (0, 0.3, 10):
        assert valid_quantity(role, Quantity(value, unit), QuantityLimits(unit, 0, 10, 0.1))


@pytest.mark.parametrize(("role", "unit"), [
    (Role.HVAC_MODE, Unit.CELSIUS), (Role.CURVE_POINT, Unit.CELSIUS),
    (Role.DHW_BOOST, Unit.WATT), (Role.DHW_SCHEDULE, Unit.CELSIUS),
    (Role.CAP_ENABLE, Unit.PERCENT), (Role.RELAY_DEMAND, Unit.WATT),
    (Role.LWT_ABSOLUTE, Unit.KELVIN_DELTA), (Role.LWT_OFFSET, Unit.CELSIUS),
    (Role.DHW_TARGET, Unit.WATT), (Role.CAP_VALUE, Unit.CELSIUS),
    ("dhw_target", Unit.CELSIUS), (Role.DHW_TARGET, "celsius"),
])
def test_unsupported_scalar_role_or_untyped_tags_do_not_validate(role, unit):
    assert not valid_quantity(role, Quantity(0, unit), QuantityLimits(unit, 0, 10, 0.1))


def test_wrong_quantity_shape_or_limits_unit_are_refused():
    assert not valid_quantity(Role.DHW_TARGET, 1, LIMITS)
    assert not valid_quantity(Role.DHW_TARGET, Quantity(1, Unit.CELSIUS), None)
    assert not valid_quantity(Role.DHW_TARGET, Quantity(1, Unit.CELSIUS), replace(LIMITS, unit=Unit.KELVIN_DELTA))


@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_non_numeric_fields_or_nonfinite_magnitudes_cannot_be_used(bad):
    assert not valid_quantity(Role.DHW_TARGET, Quantity(bad, Unit.CELSIUS), LIMITS)
    for field in ("minimum", "maximum", "step"):
        assert not valid_quantity(Role.DHW_TARGET, Quantity(0, Unit.CELSIUS), replace(LIMITS, **{field: bad}))


def test_inverted_bounds_zero_step_and_exact_unrounded_grid():
    offset = QuantityLimits(Unit.KELVIN_DELTA, -0.3, 0.3, 0.1)
    for value in (-0.3, -0.2, 0, 0.3):
        assert valid_quantity(Role.LWT_OFFSET, Quantity(value, Unit.KELVIN_DELTA), offset)
    for value in (-0.4, -0.25, 0.30000000000000004):
        assert not valid_quantity(Role.LWT_OFFSET, Quantity(value, Unit.KELVIN_DELTA), offset)
    for invalid in (replace(offset, minimum=1), replace(offset, step=0), replace(offset, step=-0.1)):
        assert not valid_quantity(Role.LWT_OFFSET, Quantity(0, Unit.KELVIN_DELTA), invalid)
    extreme = QuantityLimits(Unit.WATT, 0, 1e100, 1e-100)
    assert valid_quantity(Role.CAP_VALUE, Quantity(1e100, Unit.WATT), extreme)


def test_monotonic_expiry_is_exclusive_but_sample_freshness_is_inclusive():
    expires = replace(STAMP, seconds=100.3)
    assert within_window(STAMP, 0.2, replace(STAMP, seconds=100.299))
    assert within_window(STAMP, 0.2, STAMP)
    assert not within_window(STAMP, 0.2, expires)
    assert not within_window(STAMP, 0, STAMP)
    assert not within_window(STAMP, -1, STAMP)
    assert sample_fresh(STAMP, 0.2, expires)
    assert sample_fresh(STAMP, 0, STAMP)
    assert not sample_fresh(STAMP, 0.2, replace(STAMP, seconds=100.3001))
    assert not sample_fresh(STAMP, -1, STAMP)
    assert within_window(MonotonicStamp("session-A", 0), 1, MonotonicStamp("session-A", 0))


@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_monotonic_time_refuses_nonfinite_and_non_numeric_inputs(bad):
    invalid = replace(STAMP, seconds=bad)
    assert not within_window(invalid, 1, STAMP)
    assert not within_window(STAMP, bad, STAMP)
    assert not within_window(STAMP, 1, invalid)
    assert not sample_fresh(invalid, 1, STAMP)
    assert not sample_fresh(STAMP, bad, STAMP)
    assert not sample_fresh(STAMP, 1, invalid)


@pytest.mark.parametrize(("past", "present"), [
    (replace(STAMP, epoch=""), STAMP), (STAMP, replace(STAMP, epoch="")),
    (STAMP, replace(STAMP, epoch="session-B")),
    (replace(STAMP, seconds=-1), STAMP), (STAMP, replace(STAMP, seconds=0)),
    (None, STAMP), (STAMP, 100.1),
])
def test_invalid_or_different_epoch_and_clock_rewind_are_never_valid(past, present):
    assert not within_window(past, 1, present)
    assert not sample_fresh(past, 1, present)


FENCE = Fence(STAMP.epoch, 1, 2)
BINDING = BindingSnapshot(KEY, REF, FENCE, "a" * 64, 3)
SELECTED = SelectedEndpointObservation(BINDING, 4, STAMP, 0.2)
HEADER = EndpointObservationHeader(BINDING, 4, STAMP)
MAX_COUNTER = 2**63 - 1


@pytest.mark.parametrize("record", [BINDING, SELECTED, HEADER])
def test_header_records_are_immutable(record):
    with pytest.raises(FrozenInstanceError):
        setattr(record, next(iter(record.__dataclass_fields__)), None)


@pytest.mark.parametrize("fence", [
    None, replace(FENCE, epoch=""), replace(FENCE, epoch="A" * 129),
    replace(FENCE, epoch="A B"), replace(FENCE, generation=-1),
    replace(FENCE, generation=True), replace(FENCE, generation=MAX_COUNTER + 1),
    replace(FENCE, owner_revision=1.0), replace(FENCE, owner_revision=None),
])
def test_invalid_fence_rejected_even_when_both_routes_agree(fence):
    assert not valid_fence(fence)
    malformed = replace(BINDING, fence=fence)
    assert not binding_matches(malformed, malformed)


@pytest.mark.parametrize("binding", [
    None, replace(BINDING, resource=None), replace(BINDING, endpoint=None),
    replace(BINDING, resource=replace(KEY, installation_id="A" * 129)),
    replace(BINDING, endpoint=replace(REF, channel="A" * 129)),
    replace(BINDING, endpoint=replace(REF, config_entry_id="")),
    replace(BINDING, endpoint=replace(REF, role="dhw_target")),
    replace(BINDING, capability_fingerprint=None),
    replace(BINDING, capability_fingerprint="a" * 63),
    replace(BINDING, capability_fingerprint="A" * 64),
    replace(BINDING, source_revision=MAX_COUNTER + 1),
    replace(BINDING, source_revision=True),
])
def test_invalid_binding_rejected_even_when_both_routes_agree(binding):
    assert not binding_matches(binding, binding)
    assert not binding_matches(BINDING, binding)


@pytest.mark.parametrize("binding", [
    replace(BINDING, resource=replace(KEY, component_id="tank-2")),
    replace(BINDING, endpoint=replace(REF, registry_id="alias")),
    replace(BINDING, endpoint=replace(REF, device_id="device-123")),
    replace(BINDING, endpoint=replace(REF, role=Role.LWT_ABSOLUTE)),
    replace(BINDING, endpoint=replace(REF, channel="tank-temperature")),
    replace(BINDING, fence=replace(FENCE, epoch="session-B")),
    replace(BINDING, fence=replace(FENCE, generation=2)),
    replace(BINDING, fence=replace(FENCE, owner_revision=3)),
    replace(BINDING, capability_fingerprint="b" * 64),
    replace(BINDING, source_revision=4),
])
def test_changed_binding_or_revision_is_not_selected(binding):
    assert binding_matches(binding, replace(binding))
    assert not binding_matches(BINDING, binding)
    assert not observation_header_matches(SELECTED, replace(HEADER, binding=binding), STAMP)


@pytest.mark.parametrize("bad", [True, 4.0, "4", None, -1, MAX_COUNTER + 1])
def test_header_sequences_are_bounded_exact_ints_and_match_selected(bad):
    assert not observation_header_matches(replace(SELECTED, sequence=bad), HEADER, STAMP)
    assert not observation_header_matches(SELECTED, replace(HEADER, sequence=bad), STAMP)


@pytest.mark.parametrize("bad", [*BAD_NUMBERS, -1, MAX_COUNTER + 1, pytest.param(10**5000, id="huge-int")])
def test_header_time_fields_reject_invalid_or_out_of_range_values(bad):
    invalid = replace(STAMP, seconds=bad)
    assert not observation_header_matches(replace(SELECTED, max_age_s=bad), HEADER, STAMP)
    assert not observation_header_matches(replace(SELECTED, observed_at=invalid), HEADER, STAMP)
    assert not observation_header_matches(SELECTED, replace(HEADER, observed_at=invalid), STAMP)
    assert not observation_header_matches(SELECTED, HEADER, invalid)


def test_only_independently_selected_sequence_is_accepted():
    assert not observation_header_matches(None, HEADER, STAMP)
    assert not observation_header_matches(HEADER, HEADER, STAMP)
    assert not observation_header_matches(SELECTED, SELECTED, STAMP)
    assert not observation_header_matches(SELECTED, replace(HEADER, sequence=3), STAMP)
    assert not observation_header_matches(SELECTED, replace(HEADER, sequence=5), STAMP)
    assert observation_header_matches(SELECTED, HEADER, STAMP)


def test_matching_clock_epoch_and_inclusive_freshness_without_wall_clock():
    edge = replace(STAMP, seconds=100.3)
    assert observation_header_matches(SELECTED, HEADER, edge)
    assert not observation_header_matches(SELECTED, HEADER, replace(STAMP, seconds=100.3001))
    assert not observation_header_matches(SELECTED, HEADER, replace(STAMP, seconds=100.0))
    assert observation_header_matches(replace(SELECTED, max_age_s=0), HEADER, STAMP)
    assert not observation_header_matches(replace(SELECTED, max_age_s=0), HEADER, edge)
    for wrong in (None, replace(STAMP, epoch=None), replace(STAMP, epoch="session-B"),
                  replace(STAMP, epoch="other"), replace(STAMP, epoch="A" * 129)):
        assert not observation_header_matches(SELECTED, HEADER, wrong)
        assert not observation_header_matches(SELECTED, replace(HEADER, observed_at=wrong), STAMP)
    other_epoch = replace(STAMP, epoch="session-B")
    assert not observation_header_matches(SELECTED, replace(HEADER, observed_at=other_epoch), other_epoch)


def test_header_identifier_and_numeric_limits_without_changing_old_helpers():
    epoch = "a" * 128
    stamp = MonotonicStamp(epoch, MAX_COUNTER)
    fence = Fence(epoch, 0, MAX_COUNTER)
    binding = replace(BINDING, resource=replace(KEY, component_id="a" * 128),
                      fence=fence, source_revision=MAX_COUNTER)
    assert valid_fence(fence)
    assert observation_header_matches(SelectedEndpointObservation(binding, MAX_COUNTER, stamp, MAX_COUNTER),
                                      EndpointObservationHeader(binding, MAX_COUNTER, stamp), stamp)
    long_resource = replace(KEY, component_id="a" * 129)
    assert identity_matches(long_resource, REF, long_resource, REF)
    assert sample_fresh(MonotonicStamp(epoch, 0), MAX_COUNTER + 1,
                        MonotonicStamp(epoch, MAX_COUNTER + 1))



def test_same_sequence_cannot_be_restamped_to_look_fresh():
    now = replace(STAMP, seconds=10)
    stale = replace(STAMP, seconds=6.99)
    anchor = SelectedEndpointObservation(BINDING, 29, stale, 3)
    genuine = EndpointObservationHeader(BINDING, 29, stale)
    assert not observation_header_matches(anchor, genuine, now)
    assert not observation_header_matches(anchor, replace(genuine, observed_at=now), now)

    boundary = replace(STAMP, seconds=7)
    anchor = replace(anchor, observed_at=boundary)
    assert not observation_header_matches(anchor, replace(genuine, observed_at=now), now)
    assert observation_header_matches(anchor, replace(genuine, observed_at=boundary), now)
    assert observation_header_matches(anchor, replace(genuine, observed_at=replace(boundary, seconds=7.0)), now)


SCALAR = EndpointScalarObservation(HEADER, Quantity(50, Unit.CELSIUS))
SELECTED_SCALAR = SelectedEndpointScalarObservation(SELECTED, SCALAR.value, LIMITS)


@pytest.mark.parametrize("record", [SCALAR, SELECTED_SCALAR])
def test_scalar_observation_records_are_immutable(record):
    with pytest.raises(FrozenInstanceError):
        record.header = None


def test_same_header_accepts_only_the_independently_selected_value():
    assert not scalar_observation_matches(None, SCALAR, STAMP)
    assert not scalar_observation_matches(SCALAR, SCALAR, STAMP)
    assert not scalar_observation_matches(SELECTED_SCALAR, SELECTED_SCALAR, STAMP)
    assert scalar_observation_matches(SELECTED_SCALAR, SCALAR, STAMP)
    assert scalar_observation_matches(SELECTED_SCALAR, replace(SCALAR, value=Quantity(50.0, Unit.CELSIUS)), STAMP)
    assert not scalar_observation_matches(SELECTED_SCALAR, replace(SCALAR, value=Quantity(49, Unit.CELSIUS)), STAMP)


def test_scalar_observation_composes_header_check_first():
    other_binding = replace(BINDING, fence=replace(FENCE, owner_revision=FENCE.owner_revision + 1))
    other_header = replace(HEADER, binding=other_binding)
    for header in (None, replace(HEADER, sequence=HEADER.sequence + 1), other_header,
                   replace(HEADER, observed_at=replace(STAMP, seconds=100.2))):
        assert not scalar_observation_matches(SELECTED_SCALAR, replace(SCALAR, header=header), STAMP)
    assert not scalar_observation_matches(SELECTED_SCALAR, SCALAR, replace(STAMP, seconds=100.3001))


@pytest.mark.parametrize("value", [None, 50, Quantity(50, Unit.KELVIN_DELTA), Quantity(50, "celsius")])
def test_scalar_observation_validates_the_types_and_units_on_both_records(value):
    assert not scalar_observation_matches(replace(SELECTED_SCALAR, value=value), SCALAR, STAMP)
    assert not scalar_observation_matches(SELECTED_SCALAR, replace(SCALAR, value=value), STAMP)


@pytest.mark.parametrize("bad", [*BAD_NUMBERS, -MAX_COUNTER - 1, MAX_COUNTER + 1,
                                 pytest.param(10**5000, id="huge-int")])
def test_scalar_observation_bounds_all_numbers_before_quantity_math(bad):
    value = replace(SCALAR.value, magnitude=bad)
    assert not scalar_observation_matches(replace(SELECTED_SCALAR, value=value), SCALAR, STAMP)
    assert not scalar_observation_matches(SELECTED_SCALAR, replace(SCALAR, value=value), STAMP)
    for key in ("minimum", "maximum", "step"):
        limits = replace(LIMITS, **{key: bad})
        assert not scalar_observation_matches(replace(SELECTED_SCALAR, limits=limits), SCALAR, STAMP)


@pytest.mark.parametrize("limits", [None, replace(LIMITS, minimum=51), replace(LIMITS, step=0),
                                    replace(LIMITS, step=3), replace(LIMITS, unit=Unit.KELVIN_DELTA)])
def test_comparison_never_overrides_selected_limits(limits):
    assert not scalar_observation_matches(replace(SELECTED_SCALAR, limits=limits), SCALAR, STAMP)


def test_exact_scalar_zero_and_grid_preserve_the_existing_quantity_semantics():
    zero = Quantity(0, Unit.CELSIUS)
    selected = replace(SELECTED_SCALAR, value=zero)
    declared = replace(SCALAR, value=zero)
    assert scalar_observation_matches(selected, declared, STAMP)
    assert not scalar_observation_matches(selected, replace(declared, value=replace(zero, magnitude=False)), STAMP)
    assert not scalar_observation_matches(replace(selected, limits=replace(LIMITS, minimum=1)), declared, STAMP)
    off_grid = Quantity(49.95, Unit.CELSIUS)
    assert not scalar_observation_matches(selected, replace(declared, value=off_grid), STAMP)
    assert not scalar_observation_matches(replace(selected, value=off_grid), replace(declared, value=off_grid), STAMP)


def test_scalar_role_controls_representation_and_does_not_infer_telemetry_meaning():
    lwt_offset = replace(BINDING, endpoint=replace(REF, role=Role.LWT_OFFSET))
    limits = QuantityLimits(Unit.KELVIN_DELTA, -MAX_COUNTER, MAX_COUNTER, 1)
    q = Quantity(-MAX_COUNTER, Unit.KELVIN_DELTA)
    selected = SelectedEndpointScalarObservation(replace(SELECTED, binding=lwt_offset), q, limits)
    declared = EndpointScalarObservation(replace(HEADER, binding=lwt_offset), q)
    assert scalar_observation_matches(selected, declared, STAMP)
    wrong = Quantity(q.magnitude, Unit.CELSIUS)
    assert not scalar_observation_matches(selected, replace(declared, value=wrong), STAMP)
    relay = replace(lwt_offset, endpoint=replace(REF, role=Role.RELAY_DEMAND))
    assert not scalar_observation_matches(replace(selected, header=replace(SELECTED, binding=relay)),
                                          replace(declared, header=replace(HEADER, binding=relay)), STAMP)
