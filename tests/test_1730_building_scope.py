"""Building forecasts use space heating only, not total heat-pump consumption."""
from custom_components.daikin_cycle_ml.engine import day_forecast as df
from tests.test_547_heat_forecast import _hours, _models


def test_heating_forecast_independent_of_tank_and_cooling():
    kw = dict(elapsed_s=43200, weekday=0, t_in=20., sun_h=0.)
    baseline = df.forecast(_models(), _hours(12), el_so_far=19.2, dhw_el_so_far=0., cooling_el_so_far=0., **kw)
    changed = df.forecast(_models(dhw={"mean": 9., "weekday": {0: 9., 1: 12.}}), _hours(12),
                          el_so_far=32.2, dhw_el_so_far=9., cooling_el_so_far=4., **kw)
    for key, expected in (("heating_today_el_kwh", 38.4), ("heating_tomorrow_el_kwh", 38.4),
                          ("heating_expected_so_far_heat_kwh", 57.6), ("heating_today_heat_kwh", 115.2),
                          ("heating_tomorrow_heat_kwh", 115.2), ("heating_so_far_kwh", 19.2),
                          ("heating_delta_pct", 0.)):
        assert baseline[key] == changed[key] == expected, key
    assert baseline["today_el_kwh"] != changed["today_el_kwh"]
    assert baseline["tomorrow_el_kwh"] != changed["tomorrow_el_kwh"]


def test_contradictory_meter_split_and_civil_days():
    kw = dict(elapsed_s=43200, weekday=0, t_in=20., sun_h=0.)
    f = df.forecast(_models(), _hours(12), el_so_far=4., dhw_el_so_far=3., cooling_el_so_far=2., **kw)
    assert f["heating_so_far_kwh"] is f["heating_delta_pct"] is None
    assert f["actual_so_far_kwh"] == 4.
    for span in (23 * 3600, 25 * 3600):
        a = df.forecast(_models(), _hours(12), el_so_far=19.2, dhw_el_so_far=0., cooling_el_so_far=0.,
                        day_s=span, tomorrow_s=span, **kw)
        assert a["heating_today_el_kwh"] == a["heating_tomorrow_el_kwh"] == round(1.6 * span / 3600, 2)
        assert a["today_el_kwh"] > a["heating_today_el_kwh"]


async def test_heating_observations_require_complete_local_day_and_survive_restart(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import AsyncMock

    from custom_components.daikin_cycle_ml import coordinator as cmod
    from tests.test_508_period_reports_coordinator import _coord

    now = datetime(2026, 12, 21, 12, tzinfo=UTC).timestamp()
    monkeypatch.setattr(cmod.time, "time", lambda: now)
    day = cmod._forecast_day(None, now)
    elapsed = now - day.today
    c = _coord()
    c._expect_models = _models()
    c._forecast_acc(day).update(el=9., dhw=2., cooling=1., heat_sh_kwh=12.4, heat_sh_s=elapsed, heat_el_s=elapsed)
    c._forecast_hours = _hours(12)
    c._forecast_from_midnight = True
    fc = c.heat_forecast
    assert fc["heating_thermal_so_far_kwh"] == 12.4
    assert fc["heating_thermal_coverage_pct"] == 100.
    assert fc["building_heating_so_far_kwh"] == 6.
    assert fc["heating_electricity_coverage_pct"] == 100.
    assert fc["building_heating_delta_pct"] == fc["heating_delta_pct"]
    payload = {"start": day.today, "zone": day.zone_key, "hours": c._forecast_hours,
               "totals": dict(c._forecast_totals), "from_midnight": True}
    for old in (False, True):
        saved = dict(payload, totals={k: v for k, v in payload["totals"].items()
                                     if not (old and k in ("heat_sh_kwh", "heat_sh_s", "heat_el_s"))})
        restored = _coord()
        restored._expect_models = _models()
        restored.db = AsyncMock()
        restored.db.async_get_model_state.side_effect = lambda key, saved=saved: saved if key == "forecast_acc" else None
        await restored._restore_forecast_acc(now)
        result = restored.heat_forecast
        assert result["heating_so_far_kwh"] == 6.
        assert result["building_heating_so_far_kwh"] == (None if old else 6.)
        assert result["heating_thermal_so_far_kwh"] == (None if old else 12.4)
    # #1736: a restart leaves a hole; the measured part stays visible, a verdict does not
    c._forecast_totals.update(heat_el_s=elapsed * .91, heat_sh_s=elapsed * .95)
    holed = c.heat_forecast
    assert holed["building_heating_so_far_kwh"] == 6. and holed["heating_thermal_so_far_kwh"] == 12.4
    assert holed["heating_electricity_coverage_pct"] == 91. and holed["building_heating_delta_pct"] is None
    c._forecast_totals.update(heat_el_s=elapsed * .89, heat_sh_s=elapsed * .89)
    # #1879: the electricity stays visible with its coverage, only the heat needs 90 %
    assert c.heat_forecast["building_heating_so_far_kwh"] == 6. and c.heat_forecast["heating_thermal_so_far_kwh"] is None
    c._forecast_totals.update(heat_el_s=elapsed / 2, heat_sh_s=0.)
    partial = c.heat_forecast
    assert partial["building_heating_so_far_kwh"] == 6. and partial["building_heating_delta_pct"] is None
    assert partial["heating_electricity_coverage_pct"] == 50.
    assert partial["heating_thermal_so_far_kwh"] is None and partial["heating_thermal_coverage_pct"] == 0.
    c._forecast_totals.update(heat_el_s=0.)             # nothing measured is unknown, not zero
    assert c.heat_forecast["building_heating_so_far_kwh"] is None
    c._forecast_totals.update(heat_el_s=elapsed, heat_sh_s=elapsed, heat_sh_kwh=0., el=3., dhw=2., cooling=1.)
    confirmed_zero = c.heat_forecast
    assert confirmed_zero["building_heating_so_far_kwh"] == confirmed_zero["heating_thermal_so_far_kwh"] == 0.
    c._forecast_from_midnight = False
    assert c.heat_forecast["building_heating_so_far_kwh"] is c.heat_forecast["heating_thermal_so_far_kwh"] is None
    # No previous day leakage even between midnight and the next sample.
    tomorrow = day.tomorrow + 5
    assert c._heat_forecast_at(tomorrow, cmod._forecast_day(None, tomorrow))["heating_thermal_so_far_kwh"] is None


def test_live_view_nonspace_modes_never_present_tank_or_cooling_heat():
    import json
    import subprocess

    from tests import test_495_building_live as bl

    cases = {}
    for lang in bl.LANGS:
        for mode in ("dhw_active", "cooling_active", "unknown"):
            case = bl._live(lang, pv=2000)
            balance = next(k for k, v in case["entities"].items() if v["translation_key"] == "building_heat_balance")
            if mode != "unknown":
                eid = next((k for k, v in case["entities"].items() if v["translation_key"] == mode), "binary_sensor.daikin_cycle_ml_" + mode)
                case["entities"][eid] = {"platform": "daikin_cycle_ml", "translation_key": mode,
                                         "device_id": case["entities"][balance]["device_id"]}
                case["states"][eid] = {"entity_id": eid, "state": "on", "attributes": {}}
            else:
                case["states"][balance]["attributes"].update(mode="unknown", heat_pump_kw=None)
                for key in list(case["entities"]):
                    if case["entities"][key]["translation_key"] in ("heating_active", "defrost_active"):
                        case["states"][key]["state"] = "off"
            cases[lang + "_" + mode] = case
    runner = bl.RUNNER.replace(", ua: m.ua", ", scope: {heat:L.heat,el:L.el}, ua: m.ua")
    result = subprocess.run(["node", "-e", runner], capture_output=True, text=True, timeout=30, check=False,
                            input=json.dumps({"files": [str(bl.FRONT / f) for f in reversed(bl.FILES)],
                                              "cases": cases, "keys": ["hp", "sup", "ret", "pv"]}))
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    for key, case in out["cases"].items():
        lang, mode = key.split("_", 1)
        assert case["scope"]["heat"] == (None if mode == "unknown" else 0)
        assert case["live"]["rps"] is case["live"]["dt"] is case["live"]["share"] is None
        assert case["scope"]["el"] == (None if mode == "unknown" else 0)
        assert case["pops"]["hp"] == out["T"][lang]["p_unknown_scope" if mode == "unknown" else "p_non_space"]
        assert case["pops"]["sup"] == case["pops"]["ret"] == case["pops"]["hp"]


def test_tick_clips_observation_to_local_midnight_and_separates_modes(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from custom_components.daikin_cycle_ml import coordinator as cmod
    from custom_components.daikin_cycle_ml.const import (
        ATTR_3WAY_VALVE,
        ATTR_BUH_STEP1,
        ATTR_FLOW_SENSOR,
        ATTR_IU_OPERATION_MODE,
        ATTR_OPERATION_MODE,
    )
    from tests.test_495_building_day import HEAT
    from tests.test_508_period_reports_coordinator import _coord

    now = datetime(2026, 12, 22, 0, 0, 30, tzinfo=UTC).timestamp()
    c = _coord()
    c.hass = SimpleNamespace(config=SimpleNamespace(time_zone="UTC"), states={})
    c.detector = SimpleNamespace(state="running")
    c._last_energy_tick_ts = now - 60
    monkeypatch.setattr(cmod, "_compute_thermal_power_live", lambda **kw: (4.8, "fixture"))
    c._tick_building(HEAT, 60., forecast_now=now)
    c._tick_energy(HEAT, now, "heating", 1600., 3.)
    acc = c._forecast_totals
    assert acc["heat_sh_s"] == acc["heat_el_s"] == 30.
    delivered = acc["heat_sh_kwh"]
    assert delivered > 0
    for view, mode in (({**HEAT, ATTR_3WAY_VALVE: "ON"}, "dhw"),
                       ({**HEAT, ATTR_OPERATION_MODE: "Cooling", ATTR_IU_OPERATION_MODE: "Cooling"}, "cooling")):
        now += 60
        c._tick_building(view, 60., forecast_now=now)
        c._tick_energy(view, now, mode, 1600., 3.)
        assert acc["heat_sh_kwh"] == delivered
    assert acc["heat_sh_s"] == acc["heat_el_s"] == 150.
    # Active heating without electrical evidence: observed heat remains distinct.
    now += 60
    c._tick_building(HEAT, 60., forecast_now=now)
    c._tick_energy(HEAT, now, "heating", None, None)
    assert acc["heat_sh_s"] == 210. and acc["heat_el_s"] == 150.
    # Known stopped circulation contributes an observed zero, not missing energy.
    c.detector.state = "idle"
    now += 60
    c._tick_energy({**HEAT, ATTR_FLOW_SENSOR: 0.}, now, "unknown", None, None)
    assert acc["heat_el_s"] == 210.
    now += 60
    c._tick_energy(HEAT, now, "heating", None, None)
    assert acc["heat_el_s"] == 270.
    # A backup heater consumes electricity even with compressor idle.
    now += 60
    c._tick_energy({**HEAT, ATTR_BUH_STEP1: "ON"}, now, "heating", 1500., None)
    assert acc["heat_el_s"] == 330.
    assert acc["el"] > acc["dhw"] + acc["cooling"]
    now += 60
    c.detector.state = "running"
    c._tick_energy(HEAT, now, "unknown", None, None)
    assert acc["heat_el_s"] == 330.
    now += 60
    c.detector.state = "unknown"
    c._tick_energy(HEAT, now, "heating", None, None)
    assert acc["heat_el_s"] == 330.
    # A legacy day missing coverage never starts inventing a replacement halfway through it.
    del acc["heat_sh_kwh"], acc["heat_sh_s"]
    c._tick_building(HEAT, 60., forecast_now=now)
    assert "heat_sh_kwh" not in acc and "heat_sh_s" not in acc
    # Zero derived power with a running compressor is not a measured zero.
    c.detector.state = "running"
    now += 60
    monkeypatch.setattr(cmod, "_compute_thermal_power_live", lambda **kw: (0.0, "fixture"))
    c._tick_energy(HEAT, now, "heating", None, 3.0)
    assert acc["heat_el_s"] == 330.
