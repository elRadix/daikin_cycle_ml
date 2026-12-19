"""#651 phase 3: the tank temperature the learned pattern needs, against
the setpoint (ESPAltherma ``DHW setpoint`` in v1 and v2, else the Onecta
water heater, else the highest reheat), with the saving and the reheats of
the schedule. The setpoint states are real (tests/fixtures/states,
tests/fixtures/states/onecta_water_heater.json)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import dhw_advice as da
from custom_components.daikin_cycle_ml.engine import dhw_tank as dt
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from tests.test_574_blueprint_support import _setup
from tests.test_651_dhw_profile import MON, _learn, _weeks
from tests.test_651_dhw_tank import _coord

FIX = Path(__file__).parent / "fixtures"
V1 = json.loads((FIX / "states" / "espaltherma_v1_standby.json").read_text(encoding="utf-8"))
V2 = json.loads((FIX / "states" / "espaltherma_v2_etvx12s23.json").read_text(encoding="utf-8"))
ONECTA = json.loads((FIX / "states" / "onecta_water_heater.json").read_text(encoding="utf-8"))
# the phase 1 day: 0.3 K/h standing loss at about 47 °C, the heat pump reaches 50 °C
LOSS = {"standing_loss_k_per_h": 0.3, "standing_loss_kwh_day": round(dt.kwh(0.3, 180) * 24, 2),
        "standing_loss_tank_c": 47.0, "hp_max_tank_c": 50.0}


@pytest.fixture(scope="module")
def prof() -> dict[str, Any]:
    return _learn(_weeks(3), "2026-11-23")


def _advise(prof: dict[str, Any], **kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = {"litres": 180.0, "setpoint_c": 54.0, "loss": LOSS, "reheats": {"daily": [2 * 3600, 18 * 3600]},
                            "last_reheat_s": None, "cop": 2.8, "cop_per_k": da.COP_PER_K, "price": 0.30}
    return da.advise(prof, **{**args, **kw})


def test_a_lower_setpoint_covers_the_showers(prof: dict[str, Any]) -> None:
    r = _advise(prof)
    mon = next(d for d in r["days"] if d["weekday"] == "monday")
    shower = mon["events"][0]
    # 1.26 kWh x 1.2 / 0.209 kWh/K = 7.2 K + 0.3 K/h x 5 h since the 02:00 reheat = 8.7 K over 40 °C
    assert shower["time"] == "07:00" and shower["reheat"] == "02:00" and shower["hours"] == 5.0
    assert 49.0 < shower["needed_c"] < 50.0                      # 1.36 kWh of a 0.5 K series: 7.8 K + 1.5 K
    assert r["needed_c"] == 50.0 and r["diff_k"] == 4.0 and r["reason"] is None
    assert r["late_reheats"] == []                               # the 19:00 dishes are not the reheat's main draw
    a = r["advice"]
    assert a["kind"] == "lower" and a["setpoint_c"] == 50.0 and a["from_c"] == 54.0
    assert 0.5 < a["kwh_week"] < 3.0 and a["eur_month"] == round(a["kwh_week"] * 0.30 * 52 / 12, 2)
    assert 0 < a["loss_kwh_week"] < 7 * LOSS["standing_loss_kwh_day"]
    t = da.text(r, "en")
    assert t.startswith("A 50 °C tank covers your hot water (the worst day: monday 07:00).") and "Your 54 °C setpoint costs about" in t
    assert ": about €" in t and "a month" in t


def test_raise_ok_and_reasons(prof: dict[str, Any]) -> None:
    low = _advise(prof, setpoint_c=46.0)
    assert low["advice"] == {"kind": "raise", "setpoint_c": 50.0, "from_c": 46.0}
    assert "may run short: raise it to 50 °C" in da.text(low, "en")
    assert _advise(prof, setpoint_c=51.0)["reason"] == "setpoint_ok" and da.text(_advise(prof, setpoint_c=51.0), "nl")
    none = _advise(prof, setpoint_c=None)
    assert none["reason"] == "no_setpoint" and none["needed_c"] == 50.0
    assert _advise({"ready": False, "reason": "no_draws"})["reason"] == "no_draws"
    assert _advise({"ready": False})["reason"] == "few_days"
    rare = {"ready": True, "weekdays": {"monday": {"slots": [{"slot": 14, "time": "07:00", "kwh": 0.3, "p": 0.3, "kwh_draw": 1.0}]}}}
    assert _advise(rare)["reason"] == "no_pattern" and da.text(_advise(rare), "en") is None
    no_cop = _advise(prof, cop=None, price=None, loss={})
    assert no_cop["advice"]["kwh_week"] is None and no_cop["advice"]["eur_month"] is None
    assert "setpoint costs" not in da.text(no_cop, "en")
    no_price = _advise(prof, price=None)
    assert no_price["advice"]["eur_month"] is None and "€" not in da.text(no_price, "en")


def test_a_late_reheat_is_named(prof: dict[str, Any]) -> None:
    """The Onecta schedule of the reporter: comfort at 12:00 every day."""
    r = _advise(prof, reheats={"monday": [12 * 3600], "daily": [12 * 3600]})
    late = r["late_reheats"][0]
    assert late == {"weekday": "monday", "time": "07:00", "reheat": "12:00", "hours": 19.0}
    assert r["needed_c"] > 50 and r["reason"] == "insufficient_capacity" and r["advice"] is None
    assert "The 12:00 reheat comes 19 h before the 07:00 draw on monday: move it closer." in da.text(r, "en")
    assert "De opwarming van 12:00 komt 19 u vóór het tappen van 07:00 op maandag" in da.text(r, "nl")
    assert "le lundi" in da.text(r, "fr") and "di lunedì" in da.text(r, "it")
    # #1416: German names the weekday too; a language without a table falls back to English.
    assert "am Montag" in da.text(r, "de") and da.text(r, "es") == da.text(r, "en")


def test_reheat_from_the_series_and_none() -> None:
    assert da._reheat_before(7 * 3600, [], 3 * 3600) == (3 * 3600, 4.0)
    assert da._reheat_before(1 * 3600, [22 * 3600], None) == (22 * 3600, 3.0)       # over midnight
    assert da._reheat_before(7 * 3600, [], None) == (None, 0.0)
    p = {"ready": True, "weekdays": {"monday": {"slots": [{"slot": 14, "time": "07:00", "kwh": 1, "p": 1, "kwh_draw": 1.0},
                                                          {"slot": 15, "time": "07:30", "kwh": 1, "p": 0.8, "kwh_draw": 0.5}]}}}
    r = _advise(p, reheats={}, last_reheat_s=None)
    ev = r["days"][0]["events"][0]
    assert ev["reheat"] is None and ev["kwh"] == 1.5 and ev["p"] == 0.8 and r["late_reheats"] == []


def test_cop_slope() -> None:
    runs = [{"tank_end_c": 45 + i, "cop": 3.5 - 0.08 * i} for i in range(10)]
    per_k, basis = da.cop_slope(runs)
    assert basis == "measured" and abs(per_k - 0.08 / 3.14) < 0.001
    assert da.cop_slope(runs[:5]) == (da.COP_PER_K, "estimate")                     # too few
    assert da.cop_slope([{"tank_end_c": 50, "cop": 3.0}] * 10) == (da.COP_PER_K, "estimate")   # no spread
    rising = [{"tank_end_c": 45 + i, "cop": 3.0 + 0.05 * i} for i in range(10)]
    assert da.cop_slope(rising) == (da.COP_PER_K, "estimate")
    assert da.cop_slope([{"tank_end_c": None, "cop": 3}, {"tank_end_c": 50, "cop": 12}]) == (da.COP_PER_K, "estimate")


def test_needed_without_cap_and_loss() -> None:
    assert da.needed_c(0.5, 180, loss_k_per_h=None, hours=10, cap_c=None) == 45.0      # the floor
    assert da.needed_c(3.0, 180, loss_k_per_h=0.5, hours=4, cap_c=None) == 59.2


async def test_setpoint_sources(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    usage = _coord(entry).dhw_tank
    usage.coordinator.data = SimpleNamespace(attrs=V2["attributes"])
    assert usage.setpoint() == (54.0, "espaltherma")
    usage.coordinator.data = SimpleNamespace(attrs=V1["attributes"])
    assert usage.setpoint() == (42.0, "espaltherma")
    usage.coordinator.data = SimpleNamespace(attrs={})
    usage.coordinator.dhw_usage = {"hp_max_tank_c": 51.5}
    assert usage.setpoint() == (51.5, "observed")
    ent = er.async_get(hass).async_get_or_create("water_heater", ONECTA["platform"], "tank1")
    hass.states.async_set(ent.entity_id, ONECTA["state"], ONECTA["attributes"])
    assert usage.setpoint() == (42.0, "onecta")
    hass.states.async_remove(ent.entity_id)
    usage.coordinator.dhw_usage = {"hp_max_tank_c": True}
    assert usage.setpoint() == (None, None)


async def test_price_now(hass: HomeAssistant) -> None:
    c = SimpleNamespace(energy_setup={"lines": {"import_price": {"number": 0.25}}})
    assert du._price(hass, c) == 0.25
    c.energy_setup = {"lines": {"import_price": {"entity": "sensor.price"}}}
    assert du._price(hass, c) is None
    hass.states.async_set("sensor.price", "0.31")
    assert du._price(hass, c) == 0.31
    hass.states.async_set("sensor.price", "unavailable")
    assert du._price(hass, c) is None
    assert du._price(hass, SimpleNamespace()) is None


async def test_advice_end_to_end(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass)
    c = _coord(entry)
    usage = c.dhw_tank
    now = MON + 21 * 86400 + 12 * 3600
    samples = _weeks(3)
    conn = usage._conn()
    await ds.insert(conn, samples)
    for i in range(21):                                             # the 02:00 reheats, COP 2.8
        start = MON + i * 86400 + 2 * 3600
        await conn.execute("INSERT INTO cycles (start_ts, end_ts, duration_s, mode, thermal_kw_avg, cop_avg, outdoor_temp) "
                           "VALUES (?, ?, 3600, 'dhw', 1.3, 2.8, 5.0)", (start, start + 3600))
    await conn.commit()
    c.data = SimpleNamespace(attrs=V2["attributes"])               # DHW setpoint 54
    c.dhw_usage = {**LOSS}
    c.dhw_schedule = {"reheats": [{"weekday": "daily", "time_s": h * 3600} for h in (2, 18)]}
    c.energy_setup = {"lines": {"import_price": {"number": 0.3}}}
    await usage.async_learn(now)
    adv = usage.advice
    assert adv["setpoint_source"] == "espaltherma" and adv["setpoint_c"] == 54.0
    assert adv["cop"] == 2.8 and adv["cop_basis"] == "estimate" and adv["advice"]["kind"] == "lower"
    assert adv["text"].startswith("A 50 °C tank covers") and adv["late_reheats"] == []
    usage.cache = await ds.fetch(conn, now - du.WEEK_S)
    usage.refresh(now)
    diag = await du.diagnostics(c)
    assert diag["summary"]["setpoint_advice"]["needed_c"] == 50.0 and "days" not in diag["summary"]["setpoint_advice"]
    from custom_components.daikin_cycle_ml import sensor
    assert "setpoint_advice" in sensor.DaikinCycleMLLargeSensor._unrecorded_attributes
