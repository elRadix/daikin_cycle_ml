"""Known dual probe topology survives a temporary missing state."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import ATTR_DHW_TANK_TEMP
from custom_components.daikin_cycle_ml.dhw_probe_display import DOCUMENTED_LAYOUT_MODEL
from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.test_910_tank_probe_display import PRIMARY, SECOND


@pytest.mark.parametrize("topology", ["registered", "documented", "single", "foreign", "disabled"])
async def test_missing_peer_is_not_a_measured_empty_tank(hass: Any, topology: str) -> None:
    config = MockConfigEntry(domain="mqtt")
    config.add_to_hass(hass)
    devices, registry = dr.async_get(hass), er.async_get(hass)
    a, b = [
        devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("mqtt", x)})
        for x in ("bridge-a", "bridge-b")
    ]
    registry.async_get_or_create(
        "sensor",
        "mqtt",
        "primary",
        config_entry=config,
        suggested_object_id=PRIMARY.removeprefix("sensor."),
        device_id=a.id,
    )
    if topology in ("registered", "foreign", "disabled"):
        peer = registry.async_get_or_create(
            "sensor",
            "mqtt",
            "secondary",
            config_entry=config,
            suggested_object_id=SECOND.removeprefix("sensor."),
            device_id=(b if topology == "foreign" else a).id,
        )
        if topology == "disabled":
            registry.async_update_entity(peer.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    attrs = {"unit_of_measurement": "°C"}
    if topology == "documented":
        attrs["Unit model"] = DOCUMENTED_LAYOUT_MODEL
    hass.states.async_set(PRIMARY, "19", attrs)
    now = hass.states.get(PRIMARY).last_updated.timestamp() + 1
    snap = SimpleNamespace(
        attrs={ATTR_DHW_TANK_TEMP: 19},
        source_entity_ids=(PRIMARY,),
        last_sample_ts=now,
        last_success_ts=now,
        state="idle",
    )
    coord = SimpleNamespace(data=snap, source_entity=PRIMARY, dhw_present=True)
    tracker = DhwUsage(hass, coord)
    shown = tracker._comfort(now, {})
    if topology in ("registered", "documented"):
        assert shown["second_probe_display"] == {"temp_c": None, "reported_ts": None}
        assert bool(shown.get("tank_layout_r8t_upper")) == (topology == "documented")
    else:
        assert "second_probe_display" not in shown
