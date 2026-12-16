"""Archived controller reports are not requested or active equipment mode."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    BindingSnapshot,
    EndpointObservationHeader,
    EndpointOperatingMode,
    OperatingModeSource,
    ScalarSupport,
    SelectedEndpointObservation,
    SelectedOperatingMode,
    classify_operating_mode,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    OperatingModeStatus as Status,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    ReportedOperatingMode as Mode,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    EndpointRef,
    Fence,
    MonotonicStamp,
    ResourceKey,
    Role,
)

_SOURCE = OperatingModeSource.ESPALTHERMA_INDOOR
# Synthetic selected telemetry route. These are not deployed backend or entity IDs.
_BINDING = BindingSnapshot(
    ResourceKey("fixture-installation", "fixture-indoor", "fixture-observation"),
    EndpointRef("espaltherma", "fixture-registry", "fixture-entry", "fixture-device",
                "reported_indoor_mode", Role.HVAC_MODE),
    Fence("fixture-clock", 1, 2), "a" * 64, 3,
)
_FOREIGN = replace(_BINDING, endpoint=replace(_BINDING.endpoint, device_id="other-device"))
_EPOCH = _BINDING.fence.epoch
_STAMP = MonotonicStamp(_EPOCH, 10)
_NOW = MonotonicStamp(_EPOCH, 11)
_SELECTED = SelectedOperatingMode(SelectedEndpointObservation(_BINDING, 6, _STAMP, 2),
                                 _SOURCE, ScalarSupport.EXPECTED, Mode.HEATING)
_DECLARED = EndpointOperatingMode(EndpointObservationHeader(_BINDING, 6, _STAMP), _SOURCE, Mode.HEATING)
_OM = 'I/U operation mode'
_STATES = Path(__file__).parent / 'fixtures' / 'states'


@pytest.mark.parametrize(('file_name', 'expected_raw', 'expected_mode'), [
    ('espaltherma_v2_etvx12s23.json', 'Heating', Mode.HEATING),
    ('espaltherma_v1_standby.json', 'DHW', Mode.DHW),
])
def test_exact_archived_indoor_report_with_separately_selected_clock_and_binding(
    file_name: str, expected_raw: str, expected_mode: Mode,
) -> None:
    attrs = json.loads((_STATES / file_name).read_text(encoding='utf-8'))['attributes']
    raw = attrs[_OM]
    assert raw == expected_raw
    if expected_mode is Mode.DHW:
        assert attrs['Operation Mode'] == 'Fan Only' and attrs['INV frequency (rps)'] == 0
    mode = {'Heating': Mode.HEATING, 'DHW': Mode.DHW}.get(raw)
    selected = replace(_SELECTED, mode=expected_mode)
    assert classify_operating_mode(selected, replace(_DECLARED, mode=mode), _NOW) is Status.DECLARED_SUPPLIED
    # The source provides no selected indoor mode now. Outdoor and valve values cannot fill it.
    absent = replace(selected, mode=None)
    assert classify_operating_mode(absent, replace(_DECLARED, mode=None), _NOW) is Status.UNAVAILABLE
    assert classify_operating_mode(absent, replace(_DECLARED, mode=mode), _NOW) is Status.INVALID_OR_UNSELECTED


@pytest.mark.parametrize(('support', 'mode', 'expected'), [
    (ScalarSupport.EXPECTED, Mode.UNKNOWN, Status.UNKNOWN),
    (ScalarSupport.EXPECTED, Mode.COOLING, Status.DECLARED_SUPPLIED),
    (ScalarSupport.UNSUPPORTED, None, Status.UNSUPPORTED),
    (ScalarSupport.UNSUPPORTED, Mode.HEATING, Status.INVALID_OR_UNSELECTED),
])
def test_reported_unknown_and_unavailability_are_not_permission(support: ScalarSupport, mode: Mode | None,
                                                             expected: Status) -> None:
    assert classify_operating_mode(replace(_SELECTED, support=support, mode=mode),
                                   replace(_DECLARED, mode=mode), _NOW) is expected


@pytest.mark.parametrize(('selected', 'declared', 'now'), [
    (None, _DECLARED, _NOW), (_SELECTED, None, _NOW),
    (replace(_SELECTED, source='configured'), _DECLARED, _NOW),
    (_SELECTED, replace(_DECLARED, source='outdoor'), _NOW),
    (replace(_SELECTED, support='expected'), _DECLARED, _NOW),
    (replace(_SELECTED, mode='heating'), replace(_DECLARED, mode='heating'), _NOW),
    (_SELECTED, replace(_DECLARED, mode=Mode.DHW), _NOW),
    (_SELECTED, replace(_DECLARED, header=replace(_DECLARED.header, sequence=5)), _NOW),
    (_SELECTED, replace(_DECLARED, header=replace(_DECLARED.header, observed_at=MonotonicStamp(_EPOCH, 11))), _NOW),
    (_SELECTED, replace(_DECLARED, header=replace(_DECLARED.header, binding=_FOREIGN)), _NOW),
    (_SELECTED, _DECLARED, MonotonicStamp('different-epoch', 11)),
    (_SELECTED, _DECLARED, MonotonicStamp(_EPOCH, 13)),
])
def test_wrong_source_route_type_time_or_mode_cannot_replace_selected_report(selected: Any, declared: Any,
                                                                            now: MonotonicStamp) -> None:
    assert classify_operating_mode(selected, declared, now) is Status.INVALID_OR_UNSELECTED



@pytest.mark.parametrize("endpoint", [
    replace(_BINDING.endpoint, backend="p1p2"),
    replace(_BINDING.endpoint, channel="reported_outdoor_mode"),
    replace(_BINDING.endpoint, role=Role.DHW_TARGET),
])
def test_matching_headers_do_not_make_a_semantically_wrong_route_valid(endpoint: EndpointRef) -> None:
    binding = replace(_BINDING, endpoint=endpoint)
    selected = replace(_SELECTED, header=replace(_SELECTED.header, binding=binding))
    declared = replace(_DECLARED, header=replace(_DECLARED.header, binding=binding))
    assert classify_operating_mode(selected, declared, _NOW) is Status.INVALID_OR_UNSELECTED
