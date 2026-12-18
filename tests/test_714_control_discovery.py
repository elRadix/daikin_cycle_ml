"""#714: a control map must not quietly combine different heat pumps."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml.const import CONF_P1P2_PREFIX, CONF_SOURCE_TYPE, SOURCE_TYPE_P1P2
from custom_components.daikin_cycle_ml.control import _target
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from tests.test_574_blueprint_support import _reg
from tests.test_1334_adapter_isolation import _device, _role


@pytest.fixture(autouse=True)
def _clear_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bs, "_cache", {})


@pytest.mark.parametrize("configured", ["a_", "sensor.a_", ""])
async def test_selected_missing_bridge_never_inherits_a_different_bridge(
    hass: HomeAssistant, configured: str,
) -> None:
    b = _reg(hass, "climate", "mqtt", "b_lwt_deviation_heating")
    automatic = bs.detect_controls(hass)
    assert automatic["p1p2"] == {"lwt_offset": b}
    assert automatic["backends"] == ["p1p2"]
    bound = bs.detect_controls(hass, configured)
    assert not bound["p1p2"] and "p1p2" not in bound["backends"]
    matched = bs.detect_controls(hass, "b_")
    assert matched["p1p2"] == {"lwt_offset": b}
    c = _reg(hass, "climate", "mqtt", configured.split(".")[-1] + "lwt_deviation_heating")
    assert bs.detect_controls(hass, configured)["p1p2"] == {"lwt_offset": c}


async def test_cache_is_invalidated_by_effective_prefix_source_and_model(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    a_owner, b_owner = (_device(hass, "mqtt", name) for name in ("bridge-a", "bridge-b"))
    a = _role(hass, a_owner, "climate", "a_lwt_deviation_heating")
    b = _role(hass, b_owner, "climate", "b_lwt_deviation_heating")
    a_map = {"lw_setpoint": _role(hass, a_owner, "sensor", "a_lwt_lwt_setpoint")}
    b_map = {"lw_setpoint": _role(hass, b_owner, "sensor", "b_lwt_lwt_setpoint")}
    data: dict[str, Any] = {CONF_SOURCE_TYPE: SOURCE_TYPE_P1P2, CONF_P1P2_PREFIX: "a_", "model": "epra12eav3", "p1p2_map": a_map}
    changing = SimpleNamespace(entry_id="714-a", data=data, options={})
    other = SimpleNamespace(entry_id="714-b", data={**data, CONF_P1P2_PREFIX: "b_", "p1p2_map": b_map}, options={})
    monkeypatch.setattr(bs.time, "monotonic", lambda: 1000)
    original = bs.controls_cached(hass, changing)
    independent = bs.controls_cached(hass, other)
    assert original["p1p2"]["lwt_offset"] == a and independent["p1p2"]["lwt_offset"] == b
    changing.options.update({CONF_P1P2_PREFIX: "b_", "p1p2_map": b_map})
    new = bs.controls_cached(hass, changing)
    assert new["p1p2"]["lwt_offset"] == b and independent is bs.controls_cached(hass, other)
    changing.options.update(model="evlq08cv3", unrelated=1)
    model = bs.controls_cached(hass, changing)
    assert model["p1p2_writes"]["kind"] == "split_hybrid"
    changing.options["unrelated"] = 2
    assert bs.controls_cached(hass, changing) is model
    changing.options[CONF_SOURCE_TYPE] = "auto"
    assert bs.controls_cached(hass, changing) is not model


async def test_onecta_does_not_fill_missing_roles_from_another_device(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain="daikin_onecta")
    entry.add_to_hass(hass)
    dreg = dr.async_get(hass)
    a = dreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("daikin_onecta", "pump-a")}).id
    b = dreg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("daikin_onecta", "pump-b")}).id
    # Deliberately register the other unit first: registry ordering isn't a physical association.
    _reg(hass, "climate", "daikin_onecta", "b_room", "room_temperature", device_id=b)
    _reg(hass, "water_heater", "daikin_onecta", "b_dhw", device_id=b)
    _reg(hass, "sensor", "daikin_onecta", "unknown_mode", "setpointmode")
    offset = _reg(hass, "number", "daikin_onecta", "a_offset", "leaving_water_offset", device_id=a)
    assert bs.detect_controls(hass)["onecta"] == {"lwt_offset": offset}
    room = _reg(hass, "climate", "daikin_onecta", "a_room", "room_temperature", device_id=a)
    _reg(hass, "climate", "daikin_onecta", "a_room_zone2", "room_temperature", device_id=a)
    assert bs.detect_controls(hass)["onecta"] == {"lwt_offset": offset, "room_climate": room}
    _reg(hass, "number", "daikin_onecta", "b_offset", "leaving_water_offset", device_id=b)
    ambiguous = bs.detect_controls(hass)
    assert ambiguous["onecta"] == {} and "onecta" not in ambiguous["backends"]
    # A configured target stays authoritative when auto-discovery abstains.
    assert _target("room_temp_climate_start_stop", {"climate_entity": room}, ambiguous) == room
    assert _target("damped_lwt_comfort_trim", {"backend": "onecta", "offset_entity": offset}, ambiguous) == offset
