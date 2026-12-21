"""Fixture and opt-in Home Assistant entity coverage for #656."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import emhass_export as ex
from homeassistant.config_entries import ConfigEntries
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from tests.test_639_savings import _with_history


def _pairs(eta: float = 0.38, watts: float = 1500) -> list[tuple[float, ...]]:
    return [(t, 38, eta * 311.15/(38-t), watts) for t in (0, 4, 8) for _ in range(6)]


def _curve() -> dict[str, float]:
    return dict(zip(ex._CURVE_KEYS, [-10, 15, 45, 28, 25, 55], strict=True))


def test_units_and_carnot_fixture():
    assert ex.heating_curve({}) is None
    curve = ex.heating_curve(_curve())
    assert curve
    assert curve["offset"] - curve["slope"] * -10 == pytest.approx(45)
    assert curve["offset"] - curve["slope"] * 15 == pytest.approx(28)
    assert (curve["min_supply"], curve["max_supply"]) == (28, 45)
    assert ex.heating_curve(_curve() | {"lwt_heating_max": 20}) is None
    assert ex.carnot_fit([(30, 30, 4, 1500), (False, 50, 5, 800), (5, 50, 12, 1500)]) is None
    fit = ex.carnot_fit(_pairs())
    assert fit and fit["carnot_efficiency"] == pytest.approx(.38)
    assert fit["fit_mae_cop"] == pytest.approx(0)
    assert fit["observed_input_high_w"] == 1500
    assert "observed_input_high_w" not in ex.carnot_fit(_pairs(watts=0))
    too_high = [(-30+i, 60, 8, 1500) for i in (0, 4, 8) for _ in range(5)]
    assert ex.carnot_fit(too_high) is None


def test_draw_profile_alignment_missing_day_observed_quiet_and_dst():
    zone = ZoneInfo("Europe/Brussels")
    day = dt.datetime(2026, 12, 7, 23, 45, tzinfo=zone).timestamp()
    learned = {"ready": True, "weekdays": {"tuesday": {"days": 4, "slots": [{"slot": 0, "kwh": 1.5}]}}}
    # Exact local midnight after rounding forward, not UTC date or index 0 from now.
    got = ex.draw_profile(learned, day, zone)
    assert got and got["start_ts"] == day + 900
    assert got["profile"] == [1.5, *([0] * 47)]
    assert ex.draw_profile({}, day, zone) is None
    assert ex.draw_profile({"quiet_weekdays": {"tuesday": 3}}, day, zone)["profile"] == [0] * 48
    learned["weekdays"]["tuesday"]["slots"][0]["kwh"] = float("nan")
    assert ex.draw_profile(learned, day, zone) is None
    for m, d in ((3, 29), (10, 25)):
        when = dt.datetime(2026, m, d, 0, tzinfo=zone).timestamp()
        assert ex.draw_profile({"quiet_weekdays": {"sunday": 3}}, when, zone) is None


async def test_registered_disabled_by_default_then_reads_entry_fixture(hass, monkeypatch):
    coord = await _with_history(hass)
    reg = er.async_get(hass)
    eid = reg.async_get_entity_id("sensor", "daikin_cycle_ml", f"daikin_cycle_ml_{coord.entry.entry_id}_emhass")
    assert eid and reg.async_get(eid).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get(eid) is None
    now = dt_util.utcnow().timestamp()
    conn = coord.db._require()
    await conn.executemany(
        "INSERT INTO cop_samples (ts,outdoor,lwt,cop,power_w,power_stable,mode,source,cop_source,boiler_active,"
        "flow_lmin,thermal_kw,power_basis,power_stability) "
        "VALUES (?,?,?,?,?,1,'heating','interval','computed_power_meter',?,?,?,?,?)",
        [(now - i - 2, *v, 0, 15.0, 4.0, "meter", "similar_endpoints") for i, v in enumerate(_pairs())]
        + [(now - i - 30, *v, 1, 15.0, 4.0, "meter", "similar_endpoints") for i, v in enumerate(_pairs(.65))]
        # #1222: the legacy flag alone (every source sample had it), a power
        # step, power derived from the COP and no water-side heat never qualify.
        + [(now - i - 60, *v, 0, 15.0, 4.0, None, None) for i, v in enumerate(_pairs(.65))]
        + [(now - i - 90, *v, 0, 15.0, 4.0, "meter", "step") for i, v in enumerate(_pairs(.65))]
        + [(now - i - 120, *v, 0, 15.0, 4.0, "from_cop", "unknown") for i, v in enumerate(_pairs(.65))]
        + [(now - i - 150, *v, 0, 0.0, None, "meter", "similar_endpoints") for i, v in enumerate(_pairs(.65))],
    )
    await conn.commit()
    assert (await ex._load_model(coord, now))["carnot_efficiency"] == pytest.approx(.38)
    reg.async_update_entity(eid, disabled_by=None)
    assert await ConfigEntries.async_reload(hass.config_entries, coord.entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(eid)
    assert state.state == "not_configured"
    assert state.attributes["status"] == "partial"
    assert state.attributes["bridge_configured"] is False
    assert "bridge" not in state.attributes
    assert state.attributes["heat_topology"] is None and state.attributes["heat_topology_json"] is None
    assert state.attributes["heat_pump"]["carnot_efficiency"] == pytest.approx(.38)


async def test_ready_draft_uses_fresh_room_and_tank_and_known_units(hass, monkeypatch):
    coord = await _with_history(hass)
    hass.states.async_set("sensor.room", "68", {"unit_of_measurement": "°F"})
    now = dt_util.utcnow().timestamp()
    monkeypatch.setattr(type(coord), "installer_settings", property(lambda _: _curve()))
    coord.indoor_temp_entity = "sensor.room"
    coord.options = {**coord.options, "ref_indoor_c": 20.5, "energy_tank": 200,
                     "plan_coast_k": 1.5, "plan_preheat_k": 0.5}
    coord._heat_loss = {"published": True, "ua_w_k": 160}
    coord.house_cooldown = {"published": True, "capacity_kwh_k": 6}
    coord.heat_arrival = {"outcome": "candidate_improved_all_validation_windows", "candidate_delay_h": 2.5}
    coord.dhw_present = True
    coord.dhw_usage = {"standing_loss_k_per_h": .2, "hp_max_tank_c": 52,
                       "comfort_plan": {"tank_c": 49, "tank_sample_ts": now}}
    payload = ex.export(coord, now, ex.carnot_fit(_pairs()))
    assert payload["status"] == "ready"
    assert payload["house"]["start_temperature"] == 20
    assert payload["house"]["loss_coefficient"] == .16
    assert payload["house"]["heat_arrival_time_constant_h"] == 2.5
    assert payload["tank"]["volume"] == .2
    assert payload["tank"]["start_temperature"] == 49
    assert payload["tank"]["thermal_loss"] == pytest.approx(.0465, abs=.0001)
    assert payload["tank"]["max_supply_temperature"] == 52
    topology = payload["heat_topology"]
    assert json.loads(payload["heat_topology_json"]) == topology
    assert topology["sources"][0]["nominal_power"] == 1500 and len(topology["storage"][0]["max_temperatures"]) == 48
    assert topology["storage"][0]["min_temperatures"] == [19.0] * 48
    assert topology["storage"][0]["max_temperatures"] == [21.0] * 48
    assert topology["storage"][0]["desired_temperatures"] == 20.5
    assert "thermal_inertia" not in topology["storage"][0]
    assert "min_power" not in topology["sources"][0]
    stale = ex.export(coord, now + 3600, ex.carnot_fit(_pairs()))
    assert stale["status"] == "partial"
    assert stale["tank"]["start_temperature"] is None
    hass.states.async_set("sensor.room", "99", {"unit_of_measurement": "°C"})
    assert "room" in ex.export(coord, now, ex.carnot_fit(_pairs()))["missing"]
    coord.dhw_present = False
    assert ex.export(coord, now, None)["tank"]["volume"] is None
    monkeypatch.setattr(coord.data, "is_hybrid", True)
    assert "hybrid_requires_manual_topology" in ex.export(coord, now, None)["missing"]


async def test_model_cache_interval_and_failure_are_safe(hass, monkeypatch):
    coord = await _with_history(hass)
    probe = AsyncMock(side_effect=sqlite3.OperationalError)
    monkeypatch.setattr(ex, "_load_model", probe)
    sensor = ex.EMHASSExportSensor(coord)
    await sensor.async_update()
    assert sensor.native_value == "not_configured"
    assert sensor.extra_state_attributes["status"] == "partial"
    await sensor.async_update()
    assert probe.await_count == 1
