"""#1651: without P1/P2, the only Onecta unit is connected by itself, ESPAltherma v2 is its backup."""
from __future__ import annotations

from homeassistant.helpers import device_registry as dr

from custom_components.daikin_cycle_ml import native_autoconnect
from custom_components.daikin_cycle_ml.native_profiles import ORDER, priority
from tests.test_1334_adapter_isolation import _device, _role
from tests.test_1561_auto_and_model import other_source, runtime, saved


def onecta(hass, name="cloud"):
    """One Daikin heat pump in Onecta: its main zone."""
    unit = _device(hass, "daikin_onecta", name)
    climate = _role(hass, unit, "climate", f"{name}_climateControlMainZone_leavingWaterOffset",
                    "leaving_water_offset", state="heat")
    return unit, climate


def test_onecta_comes_first_and_espaltherma_is_its_backup():
    assert ORDER.default == "p1p2,onecta,espaltherma_v2"
    assert priority({})[1:] == ["onecta", "espaltherma_v2"]


async def test_the_only_onecta_unit_is_connected_by_itself(hass, monkeypatch):
    s = await other_source(hass, monkeypatch, "31.0")
    (config, device), climate = onecta(hass)
    assert native_autoconnect.onecta_unit(hass) == device.id
    assert device.id in native_autoconnect.known_devices(hass, s.entry, {})
    unit = (config, device)
    tank = _role(hass, unit, "water_heater", "cloud_domesticHotWaterTank", None, state="heat_pump",
                 operation_list=["heat_pump", "performance"], supported_features=2)
    powerful = s.role(s.device("ESPAltherma", "ESP32"), "binary_sensor", "espaltherma_powerful_dhw_operation_onoff",
                      "powerful", "off")
    assert await native_autoconnect.connect(runtime(hass, s))
    links = await saved(hass, s.entry)
    # Heating on/off and hot water both have a controller, without the user choosing.
    space, boost = links["onecta-space_heating"], links["onecta-hot_water_boost"]
    assert (space["target"], space["feedback"], space["auto"]) == (climate, s.bit, True)
    assert (boost["target"], boost["feedback"], boost["auto"]) == (tank, powerful, True)


async def test_its_tank_belongs_to_the_unit(hass):
    (config, device), _ = onecta(hass)
    tank = dr.async_get(hass).async_get_or_create(config_entry_id=config.entry_id,
                                                  identifiers={("daikin_onecta", "tank")},
                                                  via_device=("daikin_onecta", "cloud"))
    _role(hass, (config, tank), "water_heater", "cloud_domesticHotWaterTank", None, state="heat_pump")
    assert native_autoconnect.onecta_unit(hass) == device.id


async def test_two_onecta_units_leave_the_choice_to_the_user(hass, monkeypatch):
    s = await other_source(hass, monkeypatch, "31.0")
    onecta(hass)
    onecta(hass, "second")
    assert native_autoconnect.onecta_unit(hass) is None
    await native_autoconnect.connect(runtime(hass, s))
    assert "onecta-space_heating" not in await saved(hass, s.entry)


async def test_a_control_outside_the_unit_leaves_the_choice_to_the_user(hass):
    onecta(hass)
    _role(hass, _device(hass, "daikin_onecta", "elsewhere"), "water_heater", "elsewhere_tank", None,
          state="heat_pump")
    assert native_autoconnect.onecta_unit(hass) is None


async def test_without_onecta_nothing_changes(hass):
    assert native_autoconnect.onecta_unit(hass) is None


async def test_a_unit_with_only_a_tank_counts(hass):
    config, device = _device(hass, "daikin_onecta", "water_only")
    _role(hass, (config, device), "water_heater", "water_only_domesticHotWaterTank", None, state="heat_pump")
    assert native_autoconnect.onecta_unit(hass) == device.id


async def test_without_its_own_source_dcm_knows_no_device(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import blueprint_support

    onecta(hass)
    monkeypatch.setattr(blueprint_support, "installation_source_identity", lambda hass, entry: None)
    assert native_autoconnect.known_devices(hass, object(), {}) == set()
