"""Multiple battery sources are one energy system, not the first battery."""
from copy import deepcopy

from custom_components.daikin_cycle_ml.engine import energy_detect as ed

PREFS = {"energy_sources": [
    {"type": "battery", "stat_energy_to": "sensor.a_in", "stat_energy_from": "sensor.a_out",
     "stat_soc": "sensor.a_soc", "capacity": 4.0},
    {"type": "battery", "stat_energy_to": "sensor.b_in", "stat_energy_from": "sensor.b_out",
     "stat_soc": "sensor.b_soc", "capacity": 8.0},
]}


def battery(prefs=None, registry=(), overrides=None):
    return ed.detect(PREFS if prefs is None else prefs, registry, overrides=overrides)["lines"]["battery"]


def test_two_batteries_detect_all_capacity_and_no_first_battery_soc():
    line = battery()
    assert line["capacity_kwh"] == 12
    assert line["ins"] == ["sensor.a_in", "sensor.b_in"]
    assert line["outs"] == ["sensor.a_out", "sensor.b_out"]
    assert "soc" not in line
    assert line["soc_aggregation"] == "capacity_weighted"
    assert line["units"] == [
        {"in": "sensor.a_in", "out": "sensor.a_out", "soc": "sensor.a_soc", "capacity_kwh": 4.0},
        {"in": "sensor.b_in", "out": "sensor.b_out", "soc": "sensor.b_soc", "capacity_kwh": 8.0},
    ]


def test_invalid_or_duplicate_bank_sources_never_publish_partial_capacity():
    import math
    for value in (None, 0, -1, True, "8", math.inf, math.nan, 10**1000):
        p = deepcopy(PREFS)
        p["energy_sources"][1]["capacity"] = value
        line = battery(p)
        assert "capacity_kwh" not in line and line["soc_aggregation"] == "unverified"
        assert battery(p, overrides={"energy_battery":"sensor.aggregate"})["soc_aggregation"] == "unverified"
    for value in (None, [], "", "sensor.a_in", "sensor.b_out"):
        p = deepcopy(PREFS)
        p["energy_sources"][1]["stat_energy_to"] = value
        line = battery(p)
        assert "capacity_kwh" not in line and line["soc_aggregation"] == "unverified"
        assert len(line["ins"]) == len(set(line["ins"]))
    p = deepcopy(PREFS)
    p["energy_sources"][1]["capacity"] = 1e308
    p["energy_sources"][0]["capacity"] = 1e308
    assert "capacity_kwh" not in battery(p)
    for value in (None, "sensor.a_soc", "number.not_soc"):
        p = deepcopy(PREFS)
        p["energy_sources"][1]["stat_soc"] = value
        assert battery(p)["soc_aggregation"] == "unverified"
        assert battery(p)["capacity_kwh"] == 12


def test_separate_meter_devices_auto_pair_and_manual_aggregate_override():
    p = deepcopy(PREFS)
    for item in p["energy_sources"]:
        item.pop("stat_soc")
    registry = [{"entity_id": f"sensor.{unit}_{kind}", "device_id": unit,
                 "device_class": "battery" if kind == "soc" else None}
                for unit in ("a", "b") for kind in ("in", "out", "soc")]
    line = battery(p, registry)
    assert line["entities"] == ["sensor.a_soc", "sensor.b_soc"]
    assert line["soc_aggregation"] == "capacity_weighted"
    registry.append({"entity_id":"sensor.a_second_soc", "device_id":"a", "device_class":"battery"})
    assert battery(p, registry)["soc_aggregation"] == "unverified"
    assert battery(p, registry, {"energy_battery":"sensor.a_second_soc"})["soc_aggregation"] == "unverified"
    for mode in ("sensor.a_soc", "sensor.aggregate"):
        line = battery(PREFS, registry, {"energy_battery": mode})
        assert line["soc"] == mode and line["capacity_kwh"] == 12
        assert line["soc_aggregation"] == ("user" if mode == "sensor.aggregate" else "unverified")
    shared = [dict(row, device_id="bank") for row in registry]
    shared.append({"entity_id":"sensor.aggregate","device_id":"bank"})
    assert battery(PREFS, shared, {"energy_battery":"sensor.aggregate"})["soc_aggregation"] == "user"
    # Two explicitly paired sources can legitimately share one gateway.
    assert battery(PREFS, shared)["soc_aggregation"] == "capacity_weighted"
    # The same explicitly selected SoC behind that gateway is not two batteries.
    mirrored = deepcopy(PREFS)
    mirrored["energy_sources"][1]["stat_soc"] = mirrored["energy_sources"][0]["stat_soc"]
    assert battery(mirrored, shared)["soc_aggregation"] == "unverified"


async def test_live_and_historical_weighted_soc_requires_complete_fresh_percent_samples(hass, monkeypatch):
    import time

    import pytest

    from custom_components.daikin_cycle_ml import solar_planner as spl

    line = battery()
    async def history(_hass, entity):
        return {0:25., 3600:50., 7200:40., 10800:float("nan")} if entity == "sensor.a_soc" else {0:75., 3600:90., 10800:60.}
    monkeypatch.setattr(spl, "_soc", history)
    hass.states.async_set("sensor.a_soc", "25", {"unit_of_measurement":"%"})
    hass.states.async_set("sensor.b_soc", "75", {"unit_of_measurement":"%"})
    now = time.time()
    hourly, actual = await spl._battery_observations(hass, line, now)
    assert actual == pytest.approx((4*25+8*75)/12)
    assert hourly == pytest.approx({0:actual, 3600:(4*50+8*90)/12})
    assert await spl._battery_observations(hass, line, now+spl.BATTERY_SOC_FRESH_S+1) == ({}, None)
    for state, attrs in (("25", {"unit_of_measurement":"Wh"}), ("unavailable", {"unit_of_measurement":"%"}),
                         ("101", {"unit_of_measurement":"%"}), ("-1", {"unit_of_measurement":"%"}),
                         ("inf", {"unit_of_measurement":"%"}), ("25", {"unit_of_measurement":"%", "restored":True})):
        hass.states.async_set("sensor.a_soc", state, attrs)
        assert await spl._battery_observations(hass, line, time.time()) == ({}, None)
    hass.states.async_remove("sensor.a_soc")
    assert await spl._battery_observations(hass, line, time.time()) == ({}, None)
    manual = battery(overrides={"energy_battery":"sensor.aggregate"})
    assert await spl._battery_observations(hass, manual, time.time()) == ({}, None)
    hass.states.async_set("sensor.aggregate", "50", {"unit_of_measurement":"%"})
    assert (await spl._battery_observations(hass, manual, time.time()))[1] == 50
    assert await spl._battery_observations(hass, battery(overrides={"energy_battery":"sensor.b_soc"}),
                                           time.time()) == ({}, None)


async def test_full_planner_reserves_both_batteries_before_solar_boost(hass, monkeypatch, freezer):
    import datetime as dt

    from pytest import approx

    from custom_components.daikin_cycle_ml import energy_statistics as es
    from custom_components.daikin_cycle_ml import plan_builder as pb
    from custom_components.daikin_cycle_ml import solar_planner as spl
    from tests.test_641_solar_plan import H, _hourly_fake, _now, _setup_energy, _with_history

    now = _now()-4*H
    freezer.move_to(dt.datetime.fromtimestamp(now, dt.UTC))
    c = await _with_history(hass)
    _setup_energy(c)
    c.options = {**c.options,"battery_target_soc":100,"floor_area_m2":120,"heating_system":"underfloor","screed_cm":6}
    c.energy_setup["lines"]["battery"] = battery()
    hass.states.async_set("sensor.a_soc","25",{"unit_of_measurement":"%"})
    hass.states.async_set("sensor.b_soc","75",{"unit_of_measurement":"%"})
    async def forecast(*_):
        return {now+k*H:6000. for k in range(10)}
    async def hourly(*args):
        source = await _hourly_fake(4.)(*args)
        return source | {"sensor.a_in":source["sensor.bat_in"],"sensor.b_in":source["sensor.bat_in"],
                         "sensor.a_out":source["sensor.bat_out"],"sensor.b_out":source["sensor.bat_out"]}
    monkeypatch.setattr(pb,"solar",forecast)
    monkeypatch.setattr(es,"_hourly",hourly)
    out = await spl.async_refresh(hass,c,now=now)
    assert out["battery"]["capacity_kwh"] == 12 and out["soc"] == approx(58.3333333)
    assert out["battery_need_kwh"] == 5 and out["plan"]["battery_kwh"] == 5
    assert out["plan"]["ok"]

    async def missing_a(*args):
        source = await hourly(*args)
        source.pop("sensor.a_in")
        source.pop("sensor.a_out")
        return source

    monkeypatch.setattr(es,"_hourly",missing_a)
    out = await spl.async_refresh(hass,c,now=now)
    assert out["soc"] == approx(58.3333333) and out["battery_need_kwh"] == 5
    assert out["reason"] == "battery_unverified" and not out["plan"]["rows"]
    assert out["battery"] is None
    assert all(value is None for hours in out["base_load"].values() for value in hours)
    assert spl.next_boost(out) is None
    monkeypatch.setattr(es,"_hourly",hourly)
    hass.states.async_set("sensor.b_soc","75",{"unit_of_measurement":"kWh"})
    out = await spl.async_refresh(hass,c,now=now)
    assert out["reason"] == "battery_unverified" and out["battery_need_kwh"] is None
    assert not out["plan"]["rows"] and spl.next_boost(out) is None
    plan = await pb.async_refresh(hass,c,now=now)
    assert not plan["spare"] and all(a["kind"] != "solar_boost" for a in plan["actions"])
    c.energy_setup["lines"]["battery"] = battery(overrides={"energy_battery":"sensor.aggregate"})
    hass.states.async_set("sensor.aggregate","50",{"unit_of_measurement":"%"})
    out = await spl.async_refresh(hass,c,now=now)
    assert out["battery_need_kwh"] == 6 and out["plan"]["battery_kwh"] == 6


async def test_bank_rate_uses_only_complete_valid_charge_and_discharge_intervals(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import solar_tracker as tracker
    from custom_components.daikin_cycle_ml.engine import solar_plan as engine

    meters = {"solar":["pv"],"b_in":["a_in","b_in"],"b_out":["a_out","b_out"]}
    raw = {"pv":{0:2.,1:3.,2:4.,3:5.}, "a_in":{0:2.,1:1.,2:3.,3:4.},
           "b_in":{0:1.,1:2.,3:4.},"a_out":{0:0.,1:-1.,2:0.,3:0.},
           "b_out":{0:0.,2:0.,3:float("inf")}}
    async def stats(*_):
        return raw
    monkeypatch.setattr(tracker,"_stats",stats)
    complete = await tracker._series(hass,meters,0,4,complete_bank=True)
    assert complete["b_in"] == {0:3.} and complete["b_out"] == {0:0.}
    assert complete["solar"] == raw["pv"]
    model = engine.battery_model(complete["b_in"],complete["b_out"],{},12)
    assert model["max_charge_kw"] == 3
    # Old single-battery/reporting caller has no changed semantics.
    single = await tracker._series(hass,meters,0,4)
    assert single["b_in"][2] == 3 and single["b_in"][3] == 8
    empty = await tracker._series(hass,{"solar":["pv"],"b_in":[],"b_out":[]},0,4,complete_bank=True)
    assert empty["solar"] == raw["pv"] and empty["b_in"] == empty["b_out"] == {}
