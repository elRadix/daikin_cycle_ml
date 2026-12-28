"""Planner tariff source and capacity regressions from rounds 301–320."""
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import tariff_preview as tp
from custom_components.daikin_cycle_ml.engine import energy_detect as ed
from homeassistant.helpers import entity_registry as er
from tests.test_882_tariff_preview import AUTO, NOW, _rows


@pytest.mark.parametrize("phase", ["provider", "cache"])
async def test_auto_tariff_does_not_publish_when_second_provider_appears(hass, monkeypatch, phase):
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    MockConfigEntry(domain="energyzero").add_to_hass(hass)
    c = SimpleNamespace(energy_setup=AUTO)

    async def fetch(*args, **kwargs):
        if phase == "provider":
            MockConfigEntry(domain="energyzero").add_to_hass(hass)
        return {"prices": _rows(900)}

    async def merge(*args, **kwargs):
        if phase == "cache":
            MockConfigEntry(domain="energyzero").add_to_hass(hass)
        return kwargs["live"], None

    monkeypatch.setattr(type(hass.services), "async_call", fetch)
    monkeypatch.setattr(tp.tc, "merge", merge)
    got = await tp.async_preview(hass, c, NOW)
    assert "rate" not in got
    assert getattr(c, "_auto_tariff_feed", None) is None


def test_month_peak_preferred_for_capacity_even_when_demand_registered_first():
    entities = [dict(entity_id="sensor.average", platform="homewizard", translation_key="active_power_average_w"),
                dict(entity_id="sensor.peak", platform="homewizard", translation_key="monthly_power_peak_w")]
    assert ed.p1_peak(entities) == "sensor.peak"


async def test_renamed_month_peak_still_limits_planner(hass):
    registry = er.async_get(hass)
    entity = registry.async_get_or_create("sensor", "homewizard", "meter_peak",
                                         suggested_object_id="renamed_peak", translation_key="monthly_power_peak_w")
    hass.states.async_set(entity.entity_id, "2500", {"unit_of_measurement": "W"})
    c = SimpleNamespace(options={}, energy_setup={"lines": {"p1_peak": {"entity": entity.entity_id}}})
    assert pb.capacity(hass, c) == {"limit_kw": 2.5, "source": "month_peak", "entity": entity.entity_id}


@pytest.mark.parametrize("price", ["inf", "-inf", "-2600"])
async def test_invalid_monthly_demand_is_not_a_capacity_limit(hass, price):
    eid = "sensor.p1_monthly_power_peak_w"
    hass.states.async_set(eid, price, {"unit_of_measurement": "W"})
    c = SimpleNamespace(options={}, energy_setup={"lines": {"p1_peak": {"entity": eid}}})
    assert pb.capacity(hass, c) is None


async def test_disabled_peak_cannot_supply_capacity_from_late_state(hass):
    registry = er.async_get(hass)
    entity = registry.async_get_or_create("sensor", "homewizard", "meter_peak",
                                         suggested_object_id="p1_monthly_power_peak_w",
                                         translation_key="monthly_power_peak_w")
    registry.async_update_entity(entity.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_set(entity.entity_id, "2500", {"unit_of_measurement": "W"})
    c = SimpleNamespace(options={}, energy_setup={"lines": {"p1_peak": {"entity": entity.entity_id}}})
    assert pb.capacity(hass, c) is None


async def test_energy_counter_is_not_monthly_power_limit(hass):
    eid = "sensor.p1_monthly_power_peak_w"
    hass.states.async_set(eid, "2500", {"unit_of_measurement": "kWh"})
    c = SimpleNamespace(options={}, energy_setup={"lines": {"p1_peak": {"entity": eid}}})
    assert pb.capacity(hass, c) is None


async def test_invalid_manual_capacity_option_does_not_override_valid_peak(hass):
    eid = "sensor.p1_monthly_power_peak_w"
    hass.states.async_set(eid, "3500", {"unit_of_measurement": "W"})
    c = SimpleNamespace(options={pb.CONF_CAPACITY_LIMIT_KW: float("inf")},
                        energy_setup={"lines": {"p1_peak": {"entity": eid}}})
    assert pb.capacity(hass, c)["limit_kw"] == 3.5
