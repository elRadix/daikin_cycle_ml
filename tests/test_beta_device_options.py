"""Offline regression coverage for Device option saves."""
from __future__ import annotations

from unittest.mock import Mock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import config_flow as cf
from custom_components.daikin_cycle_ml.const import DOMAIN


@pytest.mark.parametrize(
    ("case", "expected_reloads", "expected_target"),
    [
        ("source_only", 1, None),
        ("mixed", 1, "input_number.new_target"),
        ("clear_target", 1, None),
        ("replace_target", 1, "input_number.new_target"),
        ("unchanged", 0, None),
        ("legacy_source", 0, None),
        ("unrelated_step", 0, "input_number.old_target"),
    ],
)
async def test_device_save_keeps_runtime_source_and_room_target_in_sync(
    hass, monkeypatch, case, expected_reloads, expected_target,
):
    old_target = "input_number.old_target" if case in {"clear_target", "replace_target", "unrelated_step"} else None
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"source_type": "monolithic", "individual_prefix": "old"},
        options=dict.fromkeys((
            "power_sensor_entity", "buh_power_sensor_entity", "cop_sensor_entity",
            "indoor_temp_sensor", "room_setpoint_entity",
        )) | {"room_setpoint_entity": old_target},
    )
    entry.add_to_hass(hass)
    schedule = Mock()
    monkeypatch.setattr(hass.config_entries, "async_schedule_reload", schedule)
    if case == "legacy_source":
        # Here we only verify that the new fallback does not schedule an
        # extra reload. Older HA's setup registers its own update listener.
        monkeypatch.setattr(cf, "NEEDS_MANUAL_RELOAD", True)
    source_changed = case in {"source_only", "mixed", "legacy_source"}
    submitted = {
        "source_type": {
            "source_type": "individual" if source_changed else "monolithic",
            "individual_prefix": "new" if source_changed else "old",
        },
        "sensors": {"room_setpoint_entity": expected_target}
        if case in {"mixed", "replace_target"} else {},
    }
    flow = cf.DaikinCycleMLOptionsFlow()
    flow.hass = hass
    flow.handler = entry.entry_id
    flow.flow_id = "fixture"
    if case == "unrelated_step":
        result = flow._save({})
    else:
        result = await flow.async_step_device(submitted)
    await hass.config_entries.options.async_finish_flow(flow, result)
    assert entry.data["source_type"] == submitted["source_type"]["source_type"]
    assert entry.data["individual_prefix"] == submitted["source_type"]["individual_prefix"]
    assert entry.options["room_setpoint_entity"] == expected_target
    assert schedule.call_count == expected_reloads
    if expected_reloads:
        schedule.assert_called_once_with(entry.entry_id)
