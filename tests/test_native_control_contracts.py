"""NC0.2 pure foundation tests: shape only, with no adapter or Home Assistant calls."""

from dataclasses import FrozenInstanceError, replace
from math import inf, nan

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    EndpointRef,
    Fence,
    MonotonicStamp,
    Quantity,
    QuantityLimits,
    ResourceKey,
    Role,
    Unit,
    identity_matches,
    sample_fresh,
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
