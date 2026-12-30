"""Plan error requires a matching meter operating scope."""

from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import emhass_bridge as api
from custom_components.daikin_cycle_ml import emhass_shared as shared
from tests.test_877_emhass_bridge import CFG, T, clock, evidence, iso, packets
from tests.test_emhass_shared import CONFIG
from tests.test_emhass_wizard import meter

ATTRS = {
    "state_class": "total_increasing",
    "device_class": "energy",
    "unit_of_measurement": "kWh",
}


def boundary(hass, freezer, ts, kwh):
    clock(freezer, ts)
    hass.states.async_set("sensor.hp", str(kwh), ATTRS | {"sample_utc": iso(ts)})


@pytest.mark.parametrize("tank_column", [False, True])
async def test_uncertain_space_plan_does_not_score_whole_pump(
    hass, freezer, monkeypatch, tank_column
):
    meter(hass)
    cfg = api.CONNECTION(
        CFG
        | {
            "heating_only_meter": False,
            "counter_id": "hp1",
            "baseline": "sensor.base",
            "witness": "sensor.proof",
        }
    )
    bridge = api.Bridge(hass, "a", cfg)
    run, packet = packets(power=0)
    if tank_column:
        for row in packet["plan"]:
            row["P_deferrable1"] = 1000  # Unbound, could also be another appliance.
    clock(freezer, T - 60)
    monkeypatch.setattr(api, "request", AsyncMock(side_effect=[run, packet, run]))
    await bridge.capture(None)
    evidence(hass, role="base", value=0.8)
    bridge.report(T - 60)
    boundary(hass, freezer, T, 10)
    bridge.report(T)
    # 0.50 kWh consumed by the native tank outside the house-only plan.
    boundary(hass, freezer, T + 1800, 10.5)
    evidence(hass, role="proof", value=0.5)
    out = bridge.report(T + 1800)
    assert out["comparison_scope"] == "unverified"
    assert out["planned_slots"] == 1 and out["paired_slots"] == 0
    assert out["planned_paired_kwh"] is out["observed_paired_kwh"] is None
    assert out["energy_mae_kwh_per_slot"] is out["saved_kwh"] is out["saved_eur"] is None
    assert out["verified_slots"] == 0
    assert out["series"][0]["meter"] == 0.5 and out["series"][0]["exact"]
    assert out["series"][0]["plan"] is None
    assert bridge.latest.slots[0].power_w == 0  # Displayed prospective plan is unchanged.


@pytest.mark.parametrize(("heating_only", "expected"), [(False, 0.5), (True, 0)])
async def test_completes_mapped_pump_or_explicit_room_meter(
    hass, freezer, monkeypatch, heating_only, expected
):
    meter(hass)
    config = deepcopy(CONFIG)
    for store, lower, upper in zip(
        config["heat_topology"]["storage"], (18, 42), (22, 52), strict=True
    ):
        store.update(min_temperatures=lower, max_temperatures=upper)
    mapping = shared.discover(config, dhw=False)
    assert 4 in mapping["other_hp_loads"] and "tank_load" not in mapping
    cfg = api.CONNECTION(
        CFG
        | {
            "heating_only_meter": heating_only,
            "counter_id": "hp1",
            "load_index": 3,
        }
    ) | {"shared": {"mode": "monitor", "mapping": mapping, "digest": shared.fingerprint(config)}}
    bridge = api.Bridge(hass, "a", cfg)
    run, packet = packets(power=0)
    for row in packet["plan"]:
        row.update(
            P_deferrable2=2400,  # Separate electric booster, not on this pump meter.
            P_deferrable3=0,
            P_deferrable4=1000,
            predicted_temp_heater3=20,
            predicted_temp_heater4=48,
            min_temp_heater3=18,
            max_temp_heater3=22,
            min_temp_heater4=42,
            max_temp_heater4=52,
        )
    clock(freezer, T - 60)
    monkeypatch.setattr(api, "request", AsyncMock(side_effect=[config, run, packet, run, config]))
    out = await bridge.update(None)
    assert out["status"] == "captured"
    assert out["comparison_scope"] == ("heating_only" if heating_only else "whole_pump")
    assert out["plan"][0]["heating_watts"] == 0
    assert out["plan"][0]["watts"] == 1000
    boundary(hass, freezer, T, 10)
    bridge.report(T)
    boundary(hass, freezer, T + 1800, 10 + expected)
    out = bridge.report(T + 1800)
    assert out["paired_slots"] == 1 and out["planned_paired_kwh"] == expected
    assert out["observed_paired_kwh"] == expected and out["energy_mae_kwh_per_slot"] == 0


async def test_reviewed_shared_house_topology_does_not_prove_native_dhw_scope(
    hass, freezer, monkeypatch
):
    meter(hass)
    config = deepcopy(CONFIG)
    config["heat_topology"]["flows"].pop()  # Tank is not on the EMHASS pump topology.
    config["heat_topology"]["storage"][0].update(min_temperatures=18, max_temperatures=22)
    mapping = shared.discover(config, dhw=False)
    assert mapping["other_hp_loads"] == []
    cfg = api.CONNECTION(
        CFG | {"heating_only_meter": False, "counter_id": "hp1", "load_index": 3}
    ) | {"shared": {"mode": "monitor", "mapping": mapping, "digest": shared.fingerprint(config)}}
    bridge = api.Bridge(hass, "a", cfg)
    run, packet = packets(power=0)
    for row in packet["plan"]:
        row.update(
            P_deferrable3=0,
            predicted_temp_heater3=20,
            min_temp_heater3=18,
            max_temp_heater3=22,
        )
    clock(freezer, T - 60)
    monkeypatch.setattr(api, "request", AsyncMock(side_effect=[config, run, packet, run, config]))
    assert (await bridge.update(None))["status"] == "captured"
    boundary(hass, freezer, T, 10)
    bridge.report(T)
    boundary(hass, freezer, T + 1800, 10.5)
    out = bridge.report(T + 1800)
    assert out["comparison_scope"] == "unverified"
    assert out["series"][0]["meter"] == 0.5
    assert out["paired_slots"] == 0 and out["energy_mae_kwh_per_slot"] is None


def test_reviewed_tank_mapping_cannot_prove_different_pump_meter(hass):
    config = deepcopy(CONFIG)
    for store, lower, upper in zip(
        config["heat_topology"]["storage"], (18, 42), (22, 52), strict=True
    ):
        store.update(min_temperatures=lower, max_temperatures=upper)
    mapping = shared.discover(config, dhw=False)
    cfg = api.CONNECTION(CFG | {
        "heating_only_meter": False, "counter_id": "hp1", "load_index": 3,
    }) | {"shared": {"mode": "monitor", "mapping": mapping | {"source": "other_pump"}}}
    assert api.Bridge(hass, "a", cfg)._meter_scope(config) == "unverified"
