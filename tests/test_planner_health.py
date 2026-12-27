"""Planner health reports source evidence and genuine learning observations."""
from __future__ import annotations

import json
import subprocess
from copy import deepcopy
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import planner_health as ph
from custom_components.daikin_cycle_ml.sensor import DaikinCycleMLLargeSensor
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests.test_639_savings import _with_history
from tests.test_652_plan_builder import NOON, _wire
from tests.test_652_planner_card import FILES, FRONT, LANGS, RUNNER, TABS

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
    }}}, "entities": {plan: {"translation_key": "plan", "platform": "daikin_cycle_ml", "device_id": "test"}},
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
    assert result["cases"]["room_expired"]["healthModel"]["rows"][3]["status"] == "stale"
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
    assert health(now + 181)["room"]["status"] == "stale"
    assert health(now + 181)["target"]["status"] == "stale"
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
