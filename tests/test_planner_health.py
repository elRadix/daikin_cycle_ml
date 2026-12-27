"""Planner health reports source evidence and genuine learning observations."""
from __future__ import annotations

import json
import os
import subprocess
from copy import deepcopy
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import planner_health as ph
from custom_components.daikin_cycle_ml import steady_room_evidence as steady
from custom_components.daikin_cycle_ml.sensor import DaikinCycleMLLargeSensor
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from tests.test_639_savings import _with_history
from tests.test_652_plan_builder import NOON, _wire
from tests.test_652_planner_card import FILES, FRONT, LANGS, RUNNER, TABS
from tests.test_native_cards_responsive import _playwright

import pytest

H = 3600


async def test_planner_health_payload_uses_real_learning_and_source_evidence(hass: HomeAssistant, monkeypatch) -> None:
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    # The learner has already run at integration setup; preserve its genuine count.
    assert c.day_plan["planner_health"]["learning"]["nights"] == c.house_cooldown["nights"]
    await _wire(hass, c, NOON, monkeypatch)
    c.options = {**c.options, "indoor_temp_sensor": "sensor.room", "room_source": "sensor"}
    hass.states.async_set("sensor.room", "20.4", {"unit_of_measurement": "°C"})
    hass.states.get("sensor.room").last_reported = datetime.fromtimestamp(NOON - 10, UTC)
    c.house_cooldown = {"published": False, "nights": 2, "room_sensor": True, "capacity_kwh_k": None,
                        "windows": [{"private": "never export"}]}
    res = await pb.async_refresh(hass, c, now=NOON)
    health = res["planner_health"]
    assert res["house_waiting"] == "cooldown_learning"
    assert health["learning"] == {"heat_loss_ready": True, "nights": 2, "required_nights": 3,
                                   "room_history": True, "capacity_ready": False}
    assert health["weather"]["entity"] == "weather.home"
    assert health["price"]["kind"] == "entity"
    assert health["pv"]["providers"] == ["forecast_solar"] and health["pv"]["configured"] is True
    assert health["room"]["entity"] == "sensor.room" and health["room"]["status"] == "available"
    assert health["target"]["origin"] == "profile" and health["target"]["status"] == "available"
    assert "private" not in repr(health)
    assert "planner_health" in DaikinCycleMLLargeSensor._unrecorded_attributes


async def test_health_does_not_invent_report_times_or_learning(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.health_room", "21", {"unit_of_measurement": "°C"})
    state = hass.states.get("sensor.health_room")
    assert state is not None
    now = dt_util.utcnow().timestamp()
    c = SimpleNamespace(options={"ref_indoor_c": 21}, indoor_temp_entity="sensor.health_room", energy_setup=None)
    house = {"room_c": 21., "target_c": 22., "fit": {}, "cooldown": {"nights": True, "room_sensor": False}}
    result = ph.snapshot(hass, c, house=house, weather={}, source=None, now=now)
    assert result["room"]["reported_ts"] == state.last_reported.timestamp()
    assert result["target"]["origin"] == "profile" and result["target"]["status"] == "partial"
    assert result["target"]["reason"] == "snapshot_mismatch"  # Changed during refresh.
    assert result["target"]["reported_ts"] is None
    assert result["learning"]["nights"] is None and result["learning"]["room_history"] is False
    assert result["learning"]["heat_loss_ready"] is None
    assert result["pv"]["configured"] is None
    c.energy_setup = {"lines": {}}
    result = ph.snapshot(hass, c, house=house, weather={}, source={"kind": "fixed"}, now=1)
    assert result["room"]["reported_ts"] is None  # future relative to the snapshot
    assert result["pv"]["configured"] is False and result["price"]["kind"] == "fixed"


def _case(lang: str) -> dict[str, Any]:
    now = NOON
    start, end = now - H, now + 2 * H
    hours = [start, now, now + H]
    plan = "sensor.daikin_cycle_ml_plan"
    return {"states": {plan: {"state": "unknown", "attributes": {
        "start": start, "end": end, "now": now, "ts": now, "hours": 3,
        "price_kind": "dynamic", "price": [{"ts": t, "v": .10} for t in hours],
        "price_evidence": {"status": "confirmed", "currency": "EUR", "verified_price_ts": hours[1:],
                           "cost_status": "confirmed", "current_status": "confirmed"},
        "t_out": [{"ts": t, "v": 5., "src": "forecast" if i else "measured"} for i, t in enumerate(hours)],
        "solar": [{"ts": t, "kw": 0.} for t in hours], "actions": [],
        "input_freshness": {"weather": {"status": "fresh", "updated_ts": now - 60, "covered_until_ts": end},
                            "pv": {"status": "fresh", "covered_until_ts": end}},
        "planner_health": {"weather": {"entity": "weather.home"}, "price": {"kind": "entity", "entity": "sensor.price"},
                           "pv": {"configured": True, "providers": ["forecast_solar"]},
                           "room": {"entity": "sensor.room", "status": "available", "reported_ts": now - 40, "expires_ts": now + 140},
                           "target": {"origin": "profile", "status": "available"},
                           "learning": {"heat_loss_ready": True, "capacity_ready": True, "room_history": True,
                                        "nights": 4, "required_nights": 3}},
    }}, "sensor.room": {"state": "20.4", "attributes": {"unit_of_measurement": "°C"}}}, "entities": {plan: {"translation_key": "plan", "platform": "daikin_cycle_ml", "device_id": "test"}},
        "config": {"currency": "EUR", "time_zone": "Europe/Brussels"}, "lang": lang, "clock": now}


def _run(cases: dict[str, Any]) -> dict[str, Any]:
    # Same modules and model used by the registered card. Include the health
    # submodule if a standalone checkout has not yet integrated the bundle.
    files = list(dict.fromkeys([*FILES, "dcm-planner-health.js"]))
    runner = RUNNER.replace("const m = M.buildModel(hass, c.cfg || {}, { tab: 'today', hour: 13, clock });",
                            "const m = M.buildModel(hass, c.cfg || {}, { tab: 'today', hour: 13, clock }); "
                            "m.hass=hass; m.settingsAvailable=!!c.settingsAvailable; m.healthOpen=c.healthOpen; res.health=P.health.render(m); "
                            "res.healthModel=P.health.model(m); out.healthText=P.health.text;")
    runner = runner.replace("bands: m.bands.length", "bands: m.bands?.length")
    proc = subprocess.run(["node", "-e", runner], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in files], "cases": cases, "tabs": TABS}))
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_health_available_partial_stale_missing_unknown_all_locales() -> None:
    cases = {lang: _case(lang) for lang in LANGS}
    altered = deepcopy(cases["en"])
    a = next(iter(altered["states"].values()))["attributes"]
    a["price_evidence"]["verified_price_ts"] = [NOON + H]
    a["input_freshness"]["weather"]["status"] = "cached"
    a["solar"][-1]["kw"] = None
    a["planner_health"]["room"]["status"] = "missing"
    a["planner_health"]["target"]["status"] = "missing"
    a["planner_health"]["learning"] = {"heat_loss_ready": False, "capacity_ready": False, "nights": 2,
                                       "room_history": False, "required_nights": 3}
    cases["partial"] = altered
    cases["closed"] = {**altered, "healthOpen": False}
    expired = deepcopy(altered)
    expired["clock"] += 4000
    cases["stale"] = expired
    missing = deepcopy(cases["en"])
    a = next(iter(missing["states"].values()))["attributes"]
    a["price_evidence"]["currency"] = "GBP"
    a["t_out"] = a["solar"] = []
    a["planner_health"]["pv"]["configured"] = False
    a["planner_health"]["learning"]["nights"] = None
    cases["missing"] = missing
    waiting = deepcopy(cases["en"])
    next(iter(waiting["states"].values()))["attributes"] = {}
    waiting["settingsAvailable"] = True
    cases["waiting"] = waiting
    cases["no_entity"] = {**waiting, "states": {}, "entities": {}, "settingsAvailable": False}
    bad_grid = deepcopy(cases["en"])
    a = next(iter(bad_grid["states"].values()))["attributes"]
    a["price"].extend([{"ts": NOON, "v": .10}, {"ts": NOON + 30, "v": .11}])
    a["price_evidence"]["verified_price_ts"].append(NOON + 30)
    a["t_out"] = [{"ts": NOON, "v": 5., "src": "measured"}, {"ts": NOON + 60, "v": 5., "src": "forecast"},
                  {"ts": NOON + H, "v": 6., "src": "forecast"}]
    a["solar"].append({"ts": NOON, "kw": 0.})
    cases["bad_grid"] = bad_grid
    cached_expired = deepcopy(cases["en"])
    a = next(iter(cached_expired["states"].values()))["attributes"]
    a["input_freshness"]["weather"] = {"status": "cached", "covered_until_ts": NOON - 1}
    a["input_freshness"]["pv"] = {"status": "cached"}
    cases["cached_expired"] = cached_expired
    cases["room_expired"] = {**deepcopy(cases["en"]), "clock": NOON + 140}
    no_proof = deepcopy(cases["en"])
    a = next(iter(no_proof["states"].values()))["attributes"]
    a["planner_health"]["room"].pop("expires_ts")
    cases["no_proof"] = no_proof
    result = _run(cases)
    localized = result["healthText"]
    for lang in LANGS:
        text = localized[lang]
        assert set(text) == set(localized["en"]) and all(isinstance(v, str) and v for v in text.values())
        entry = result["cases"][lang]
        assert all(r["status"] == "available" for r in entry["healthModel"]["rows"])
        assert text["title"] in entry["health"] and text["nights"].format(n=4, total=3) in entry["health"]
        assert "data-planner-health-disclosure open" not in entry["health"]
        assert "weather.home" in entry["health"] and "forecast_solar" in entry["health"]
        assert "sensor.room" in entry["health"] and "sensor.price" in entry["health"]
    partial = result["cases"]["partial"]
    assert [r["status"] for r in partial["healthModel"]["rows"]] == ["cached", "partial", "partial", "missing", "missing", "learning", "learning"]
    assert "data-planner-health-disclosure open" in partial["health"]
    assert "data-planner-health-disclosure open" not in result["cases"]["closed"]["health"]
    assert "Qualifying nights: 2 / 3" in partial["health"] and "Room history unavailable" in partial["health"]
    assert "Do not switch off the heat pump" in partial["health"]
    assert all(r["status"] == "stale" for r in result["cases"]["stale"]["healthModel"]["rows"])
    missing = result["cases"]["missing"]
    assert [r["status"] for r in missing["healthModel"]["rows"]][:3] == ["missing", "missing", "optional"]
    assert "Qualifying night count not reported" in missing["health"]
    for key in ("waiting", "no_entity"):
        entry = result["cases"][key]
        assert all(r["status"] == "unknown" for r in entry["healthModel"]["rows"])
        assert "data-planner-health-disclosure open" in entry["health"]
        assert "No plan snapshot yet" in entry["health"] and "Qualifying nights: 0" not in entry["health"]
    assert 'data-tab="settings"' in result["cases"]["waiting"]["health"]
    assert 'data-tab="settings"' not in result["cases"]["no_entity"]["health"]
    grid = result["cases"]["bad_grid"]["healthModel"]["rows"]
    assert [(r["status"], r["count"]) for r in grid[:3]] == [("partial", 1)] * 3
    cache = result["cases"]["cached_expired"]["healthModel"]["rows"]
    assert cache[0]["status"] == "stale" and cache[0]["count"] is None
    assert cache[2]["status"] == "partial" and cache[2]["count"] is None
    assert result["cases"]["en"]["healthModel"]["nextExpiry"] == NOON + 140
    assert result["cases"]["room_expired"]["healthModel"]["rows"][3]["status"] == "unconfirmed"
    assert result["cases"]["room_expired"]["healthModel"]["rows"][4]["status"] == "available"
    assert result["cases"]["no_proof"]["healthModel"]["rows"][3]["status"] == "unknown"


async def test_health_qualified_temperature_source_and_static_target(hass: HomeAssistant) -> None:
    eid, goal = "sensor.health_room", "climate.health_goal"
    hass.states.async_set(eid, "68", {"unit_of_measurement": "°F"})
    hass.states.async_set(goal, "heat", {"temperature": 68., "temperature_unit": "°F"})
    now = max(hass.states.get(eid).last_reported.timestamp(), hass.states.get(goal).last_reported.timestamp())
    c = SimpleNamespace(options={"indoor_temp_sensor": eid, "room_source": "sensor",
                                  "room_setpoint_entity": goal, "ref_indoor_c": 22.},
                        indoor_temp_entity=eid, energy_setup={"lines": {}})
    house = {"room_c": 68., "target_c": 20., "fit": {}, "cooldown": {}}

    def health(at: float = now) -> dict[str, Any]:
        return ph.snapshot(hass, c, house=house, weather={}, source=None, now=at)

    data = health()
    # Legacy plan's uncompensated room scalar cannot be certified by the Celsius observation.
    assert data["room"]["status"] == "partial" and data["room"]["reason"] == "snapshot_mismatch"
    assert data["target"]["status"] == "available"
    assert data["target"]["expires_ts"] == hass.states.get(goal).last_reported.timestamp() + 900 + 180  # until the next plan
    house["room_c"] = 20.
    assert health()["room"]["status"] == "available"
    assert health(now + 181)["room"]["status"] == "unconfirmed"
    assert health(now + 181)["target"]["status"] == "unconfirmed"
    hass.states.async_set(eid, "20", {"unit_of_measurement": "W"})
    assert health()["room"]["status"] == "missing" and health()["room"]["reason"] == "invalid_temperature"
    hass.states.async_set(eid, "20", {"unit_of_measurement": "°C", "restored": True})
    assert health()["room"]["status"] == "missing"
    hass.states.async_set(goal, "unavailable")
    assert health()["target"]["status"] == "missing"  # Never silently bless profile fallback.
    del c.options["room_setpoint_entity"]
    house["target_c"] = 22.
    assert health(now + 3600)["target"]["status"] == "available"
    assert health(now + 3600)["target"]["expires_ts"] is None
    c.options["room_setpoint_c"] = 21.
    house["target_c"] = 21.
    assert health(now + 3600)["target"]["status"] == "available"
    c.options["room_setpoint_c"] = "invalid"
    assert health()["target"]["status"] == "missing"
    c.options["room_source"] = "controller"
    assert health()["room"]["status"] == "unknown"
    c.options["room_source"] = "sensor"
    c.options["indoor_temp_sensor"] = "sensor.other"
    assert health()["room"]["status"] == "unknown"
    c.indoor_temp_entity = None
    del c.options["indoor_temp_sensor"]
    assert health()["room"]["status"] == "missing"


async def _quiet_plan(hass, monkeypatch, freezer):
    """Use the real HA input_number component and real production plan refresh."""
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    freezer.move_to(datetime.fromtimestamp(NOON - 1860, UTC))
    assert await async_setup_component(hass, "input_number", {"input_number": {"comfort_goal": {
        "min": 5, "max": 35, "step": .5, "initial": 21, "unit_of_measurement": "°C"}}})
    await hass.async_block_till_done()
    goal = "input_number.comfort_goal"
    room = "sensor.room"
    assert er.async_get(hass).async_get(goal).platform == "input_number"
    hass.states.async_set(room, "20.4", {"unit_of_measurement": "°C"})
    own = hass.states.get(room).last_reported.timestamp()
    helper_stamp = hass.states.get(goal).last_reported.timestamp()
    freezer.move_to(datetime.fromtimestamp(NOON, UTC))
    await _wire(hass, c, NOON, monkeypatch)
    c.options = {**c.options, "indoor_temp_sensor": room, "room_source": "sensor", "room_setpoint_entity": goal}
    # The _wire helper initializes the room: restore the historical own report.
    hass.states.async_set(room, "20.4", {"unit_of_measurement": "°C"})
    hass.states.get(room).last_reported = datetime.fromtimestamp(own, UTC)
    # A peer report of the same value proves nothing about the selected entity.
    hass.states.async_set("sensor.other_room", "20.4", {"unit_of_measurement": "°C"})
    res = await pb.async_refresh(hass, c, now=NOON)
    assert res["planner_health"]["room"]["status"] == "unconfirmed"
    assert res["planner_health"]["room"]["reported_ts"] == own
    target = res["planner_health"]["target"]
    assert target["status"] == "available" and target["static"] is True
    assert target["static_value_c"] == 21 and target["expires_ts"] is None and target["reported_ts"] == helper_stamp
    assert steady.observation(hass, goal, NOON, target=True) == ("stale", None, helper_stamp)
    assert res.get("house_demand") is None
    # Report the same room fresh, but the strict live estimate still excludes
    # the stale target. Health remains a separate display-only policy.
    hass.states.get(room).last_reported = datetime.fromtimestamp(NOON, UTC)
    res_fresh_room = await pb.async_refresh(hass, c, now=NOON)
    assert res_fresh_room["planner_health"]["room"]["status"] == "available"
    assert res_fresh_room["planner_health"]["target"]["status"] == "available"
    assert res_fresh_room.get("house_demand") is None
    return c, res, goal, room


async def test_real_static_local_helper_and_quiet_sensor(hass, monkeypatch, freezer):
    c, res, goal, room = await _quiet_plan(hass, monkeypatch, freezer)
    house = {"room_c": 20.4, "target_c": 21}

    def health():
        return ph.snapshot(hass, c, house=house, weather={}, source=None, now=NOON)

    # No unit assumptions, restored/unavailable values, or suppressed mismatch.
    for value, attrs in (("21", {}), ("21", {"unit_of_measurement": "W"}),
                         ("21", {"unit_of_measurement": "°C", "restored": True}),
                         ("unavailable", {"unit_of_measurement": "°C"}),
                         ("100", {"unit_of_measurement": "°C"})):
        hass.states.async_set(goal, value, attrs)
        target = health()["target"]
        assert target["status"] == "missing" and not target.get("static")
    hass.states.async_set(goal, "22", {"unit_of_measurement": "°C"})
    assert health()["target"]["status"] == "partial"
    hass.states.async_set(goal, "21", {"unit_of_measurement": "°C"})
    hass.states.get(goal).last_reported = datetime.fromtimestamp(NOON + 1, UTC)
    assert health()["target"]["status"] == "unknown"
    hass.states.get(room).last_reported = datetime.fromtimestamp(NOON - 1860, UTC)
    house["room_c"] = 19.0
    assert health()["room"]["reason"] == "snapshot_mismatch" and health()["room"]["status"] == "partial"
    hass.states.async_remove(room)
    assert health()["room"]["status"] == "missing"


async def test_only_a_proven_local_input_number_is_static(hass):
    registry = er.async_get(hass)
    row = registry.async_get_or_create("input_number", "input_number", "local_goal")
    entity = row.entity_id
    hass.states.async_set(entity, "21", {"unit_of_measurement": "°C"})
    now = hass.states.get(entity).last_reported.timestamp() + 1800
    assert ph._input(hass, entity, 21, now, target=True)["status"] == "available"
    # Domain alone, a disabled registry entry, or a foreign replacement cannot
    # exempt an old value from freshness. Recreating the real helper only
    # restores the static setting semantics for a matching valid snapshot.
    registry.async_update_entity(entity, disabled_by=er.RegistryEntryDisabler.USER)
    assert ph._input(hass, entity, 21, now, target=True)["status"] == "unconfirmed"
    registry.async_remove(entity)
    assert ph._input(hass, entity, 21, now, target=True)["status"] == "unconfirmed"
    hass.states.async_remove(entity)
    foreign = registry.async_get_or_create("input_number", "mqtt", "foreign", suggested_object_id=entity.split(".")[1])
    assert foreign.entity_id == entity
    hass.states.async_set(entity, "21", {"unit_of_measurement": "°C"})
    hass.states.get(entity).last_reported = datetime.fromtimestamp(now - 1800, UTC)
    assert ph._input(hass, entity, 21, now, target=True)["status"] == "unconfirmed"
    registry.async_remove(entity)
    hass.states.async_remove(entity)
    recreated = registry.async_get_or_create("input_number", "input_number", "new_local", suggested_object_id=entity.split(".")[1])
    assert recreated.entity_id == entity and recreated.id != row.id
    hass.states.async_set(entity, "21", {"unit_of_measurement": "°C"})
    hass.states.get(entity).last_reported = datetime.fromtimestamp(now - 1800, UTC)
    assert ph._input(hass, entity, 22, now, target=True)["status"] == "partial"
    assert ph._input(hass, entity, 21, now, target=True)["status"] == "available"
    # Even a legitimate static helper does not exempt a room measurement.
    assert ph._input(hass, entity, 21, now)["status"] == "unconfirmed"


def _neutral_cases():
    cases = {}
    for lang in LANGS:
        case = _case(lang)
        a = next(iter(case["states"].values()))["attributes"]
        goal = "input_number.comfort_goal"
        a["planner_health"]["target"] = {"entity": goal, "origin": "entity", "status": "available", "static": True,
                                          "static_value_c": 21., "reported_ts": NOON - 1860, "expires_ts": None}
        a["planner_health"]["room"] = {"entity": "sensor.room", "status": "unconfirmed", "reported_ts": NOON - 1860}
        case["states"][goal] = {"state": "21", "attributes": {"unit_of_measurement": "°C"}}
        case["entities"][goal] = {"platform": "input_number"}
        cases[lang] = case
    return cases


def test_quiet_input_display_is_neutral_and_static_helper_is_checked():
    cases = _neutral_cases()
    for name in ("unavailable", "invalid", "restored", "mismatch", "recreated", "overdue", "quiet_missing", "late", "wrong_scope", "no_proof", "deleted_goal", "deleted_room", "invalid_room", "changed_room", "invalid_climate", "valid_climate", "changed_dynamic_goal"):
        cases[name] = deepcopy(cases["en"])
    goal = "input_number.comfort_goal"
    cases["unavailable"]["states"][goal]["state"] = "unavailable"
    cases["invalid"]["states"][goal]["attributes"]["unit_of_measurement"] = "W"
    cases["restored"]["states"][goal]["attributes"]["restored"] = True
    cases["mismatch"]["states"][goal]["state"] = "22"
    cases["recreated"]["entities"][goal]["platform"] = "mqtt"
    cases["overdue"]["clock"] = NOON + 3600
    cases["quiet_missing"]["states"]["sensor.room"] = {"state": "unavailable", "attributes": {}}
    cases["late"]["clock"] = NOON + 1200
    a = next(iter(cases["wrong_scope"]["states"].values()))["attributes"]
    a["planner_health"]["target"]["entity"] = "number.other"
    cases["wrong_scope"]["states"]["number.other"] = {"state": "21", "attributes": {"unit_of_measurement": "°C"}}
    del cases["deleted_goal"]["states"][goal]
    del cases["deleted_room"]["states"]["sensor.room"]
    cases["invalid_room"]["states"]["sensor.room"]["state"] = "nan"
    cases["changed_room"]["states"]["sensor.room"]["state"] = "22"
    for name in ("invalid_climate", "valid_climate", "changed_dynamic_goal"):
        a = next(iter(cases[name]["states"].values()))["attributes"]
        a["planner_health"]["target"] = {"entity": "climate.room", "status": "available",
                                           "reported_ts": NOON - 40, "expires_ts": NOON + 140}
        cases[name]["states"]["climate.room"] = {"state": "heat", "attributes": {"temperature": 70, "temperature_unit": "°F"}}
    cases["invalid_climate"]["states"]["climate.room"]["attributes"]["temperature_unit"] = "W"
    cases["valid_climate"]["states"]["climate.room"]["attributes"].pop("temperature_unit")
    cases["valid_climate"]["config"]["unit_system"] = {"temperature": "°F"}
    cases["changed_dynamic_goal"]["states"]["climate.room"]["attributes"]["temperature"] = 73
    a = next(iter(cases["no_proof"]["states"].values()))["attributes"]
    del a["planner_health"]["target"]["static_value_c"]
    result = _run(cases)
    for lang in LANGS:
        entry = result["cases"][lang]
        text = result["healthText"][lang]
        rows = entry["healthModel"]["rows"]
        assert rows[3]["status"] == "unconfirmed" and rows[4]["status"] == "available"
        assert rows[4]["expires"] is None
        assert text["unconfirmed"] in entry["health"] and text["unconfirmed_help"] in entry["health"]
        assert text["room_help"] not in entry["health"]
        assert text["local_setting"] in entry["health"]
        assert text["unconfirmed_count"].replace("{n}", "1") in entry["health"]
        assert text["summary"].replace("{ok}", "5").replace("{attention}", "0").replace("{cached}", "0") in entry["health"]
        assert "data-planner-health-disclosure open" not in entry["health"]
    for name, status in (("unavailable", "missing"), ("invalid", "missing"), ("restored", "missing"), ("mismatch", "partial"),
                         ("recreated", "partial"), ("overdue", "stale"), ("late", "available"), ("wrong_scope", "unknown"), ("no_proof", "unknown")):
        assert result["cases"][name]["healthModel"]["rows"][4]["status"] == status
    for name in ("quiet_missing", "deleted_room", "invalid_room"):
        assert result["cases"][name]["healthModel"]["rows"][3]["status"] == "missing"
    assert result["cases"]["changed_room"]["healthModel"]["rows"][3]["status"] == "unconfirmed"
    for name in ("deleted_goal", "invalid_climate"):
        assert result["cases"][name]["healthModel"]["rows"][4]["status"] == "missing"
    for name in ("valid_climate", "changed_dynamic_goal"):
        assert result["cases"][name]["healthModel"]["rows"][4]["status"] == "available"


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
async def test_real_health_source_redraw_in_chromium(hass, monkeypatch, freezer, tmp_path):
    c, res, goal, room = await _quiet_plan(hass, monkeypatch, freezer)
    # Use the actual integration's first snapshot, not an invented card payload.
    c.day_plan = res
    c.async_update_listeners()
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    ents = {e.entity_id: {"platform": e.platform, "translation_key": e.translation_key, "device_id": e.device_id}
            for e in er.async_entries_for_config_entry(registry, c.config_entry.entry_id)}
    devices = {d: {"config_entry_id": c.config_entry.entry_id} for d in {e["device_id"] for e in ents.values()} if d}
    ents[goal] = {"platform": "input_number"}
    states = {}
    for eid in (*ents, room):
        state = hass.states.get(eid)
        if state is not None:
            states[eid] = {"entity_id": eid, "state": state.state, "attributes": json.loads(json.dumps(dict(state.attributes), default=str)),
                           "last_updated": state.last_updated.isoformat()}
    plan = next(k for k, v in ents.items() if v.get("translation_key") == "plan")
    assert states[plan]["attributes"]["planner_health"]["room"]["status"] == "unconfirmed"
    payload = {"fixture": {"states": states, "entities": ents, "devices": devices,
                           "config": {"currency": "EUR", "time_zone": "Europe/Brussels"}},
               "clock": NOON, "goal": goal, "room": room, "langs": list(LANGS),
               "files": [str(FRONT / f) for f in ["dcm-setup.js", *FILES]],
               "shots": os.environ.get("DCM_HEALTH_SHOTS") or str(tmp_path)}
    result = subprocess.run(["node", "-e", HEALTH_BROWSER], input=json.dumps(payload), text=True,
                            capture_output=True, timeout=180, check=False)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["cases"] == len(LANGS) * 2


HEALTH_BROWSER = r"""
const { chromium } = require('playwright'), fs = require('fs'), assert = require('node:assert/strict');
const D = JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{
  const b = await chromium.launch(process.env.DCM_TEST_CHROMIUM ? {executablePath:process.env.DCM_TEST_CHROMIUM} : {});
  let cases=0;
  try {
    fs.mkdirSync(D.shots,{recursive:true});
    for(const lang of D.langs) for(const [width,dark] of [[390,false],[900,true]]) {
      const p=await b.newPage({viewport:{width,height:1100},colorScheme:dark?'dark':'light'});
      const errors=[]; p.on('pageerror', e=>errors.push(e.message));
      await p.clock.setFixedTime(new Date(D.clock*1000));
      await p.setContent('<style>body{margin:0;padding:8px;font:14px Arial,sans-serif}ha-card{display:block}</style><div id="card"></div>');
      await p.evaluate(dark=>{
        const theme=dark?["#18262f","#edf4f8","#bacbd6","#253b48","#465d6c","#75d3ff"]:
          ["#ffffff","#192e3d","#455f73","#eef5fa","#cfdce6","#00699a"];
        ["card-background-color","primary-text-color","secondary-text-color","secondary-background-color","divider-color","primary-color"]
          .forEach((key,i)=>document.body.style.setProperty("--"+key,theme[i]));
        customElements.define('ha-card',class extends HTMLElement{});
        customElements.define('ha-form',class extends HTMLElement{});
      },dark);
      for(const f of D.files) await p.addScriptTag({content:fs.readFileSync(f,'utf8')});
      const data=await p.evaluate(({D,lang})=>{
        const el=window.el=document.createElement('daikin-planner-card');el.setConfig({default_tab:'plan',language:lang}); // #1828: the details page of Today
        document.getElementById('card').appendChild(el);
        window.writes=[];
        el.hass={...D.fixture,language:lang,locale:{language:lang},user:{is_admin:false},
          callWS:async()=>({}), callService:()=>writes.push('write')};
        const health=el.shadowRoot.querySelector('[data-planner-health-disclosure]');
        const room=health.querySelector('[data-health-kind="room"]');
        const goal=health.querySelector('[data-health-kind="target"]');
        const sig=el._sig;
        const other=Object.fromEntries(Array.from({length:1000},(_,i)=>['sensor.unrelated_'+i,{state:'42',attributes:{}}]));
        el.hass={...el.hass,states:{...el.hass.states,...other}};
        const unchanged=el._sig===sig;
        health.open=true;
        return {room:room.dataset.healthStatus,goal:goal.dataset.healthStatus,unchanged,lang:el._m.lang,
          text:health.textContent,words:window.DaikinPlannerCardParts.health.text[lang],writes:writes.length};
      },{D,lang});
      assert.equal(data.lang,lang);assert.equal(data.room,'unconfirmed');assert.equal(data.goal,'available');
      assert(data.unchanged);assert(data.text.includes(data.words.unconfirmed_help));assert(data.text.includes(data.words.local_setting));
      assert(!data.text.includes(data.words.room_help));assert(!/undefined|NaN|\[object Object\]/.test(data.text));
      assert.equal(data.writes,0);
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+1),`${lang}-${width} horizontal overflow`);
      await p.screenshot({path:D.shots+`/health-${lang}-${width}.png`,fullPage:true});
      const statuses=await p.evaluate(({goal,room})=>{
        const row=kind=>el.shadowRoot.querySelector(`[data-health-kind="${kind}"]`).dataset.healthStatus;
        const initial=el.hass.states[goal];
        const update=(id,state)=>{el.hass={...el.hass,states:{...el.hass.states,[id]:state}};};
        update(goal,{...initial,state:'22'});const changed=row('target');
        update(goal,{...initial,state:'unavailable'});const missing=row('target');
        update(goal,initial);const restored=row('target');
        const roomInitial=el.hass.states[room];
        update(room,{...roomInitial,state:'unavailable'});const roomMissing=row('room');
        update(room,{...roomInitial,state:'22'});const roomChanged=row('room');
        update(room,{...roomInitial,state:'Infinity'});const roomInvalid=row('room');
        update(room,roomInitial);
        const remove=id=>{const states={...el.hass.states};delete states[id];el.hass={...el.hass,states};};
        remove(room);const roomDeleted=row('room');
        update(room,roomInitial);remove(goal);const goalDeleted=row('target');
        return [changed,missing,restored,roomMissing,roomChanged,roomInvalid,roomDeleted,goalDeleted,writes.length];
      },D);
      assert.deepEqual(statuses,['partial','missing','available','missing','unconfirmed','missing','missing','missing',0]);assert.deepEqual(errors,[]);
      cases++;await p.close();
    }
  } finally {await b.close();}
  console.log(JSON.stringify({cases}));
})().catch(err=>{console.error(err);process.exit(1);});
"""
