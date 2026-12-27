"""#641 PR 3: solar forecast learning and the "start early" plan.

Engine: the forecast bias per local hour (scored out of sample, used only
with positive skill), the base load, the battery model, the heat pump's
ramp-up, the boost plan and its rows on the #652 timeline. In Home
Assistant: the planner runs on the prod-1 history (tests/fixtures/db via
test_639) with recorder statistics, a solar forecast and battery SOC
statistics, learns between two refreshes and shows the plan on the
``solar`` sensor, the Planner timeline and diagnostics.
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml import solar_planner as spl
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from custom_components.daikin_cycle_ml.engine import solar_plan as sp
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests.test_639_savings import DAYS, _with_history

H = 3600.0
UTC = dt.timezone.utc


def _now() -> float:
    """UTC noon matches the UTC hourly statistics, independent of the test host."""
    return dt.datetime.fromisoformat(max(DAYS) + "T12:00:00+00:00").timestamp()


def _slot(ts: float) -> int:
    return dt.datetime.fromtimestamp(ts, UTC).hour


def test_forecast_bias_is_learned_and_used_only_with_skill() -> None:
    st = sp.new_state()
    day0 = 1_765_000_800.0 - 1_765_000_800.0 % 86400.0          # a UTC midnight
    noon = 12 * H
    for d in range(sp.MIN_SAMPLES + 3):
        start = day0 + d * 86400.0
        sp.remember(st, {start + noon: 4.0, start + 13 * H: 0.01, start - H: 9.0}, start)
        assert str(int(start - H)) not in st["pending"]                       # an hour that started: kept as is
        # the forecast says 4 kWh, the meter 2: the slot learns a factor of 0.5
        n = sp.learn(st, {start + noon: 2.0, start + 13 * H: 0.0}, start + 14 * H, _slot)
        assert n == 1 and not st["pending"]                                   # the tiny hour taught nothing
        if d == 0:
            assert sp.skill(st) is None
            assert sp.corrected({start + noon: 4.0}, st, _slot) == ({start + noon: 4.0}, False)
    slot = st["slots"]["12"]
    assert slot["n"] == sp.MIN_SAMPLES + 3 and sp.factor(slot) == pytest.approx(0.5)
    assert sp.skill(st) > 0                                    # the correction beat the raw forecast out of sample
    fc, used = sp.corrected({day0 + noon: 6.0, day0 + 9 * H: 1.0}, st, _slot)
    assert used and fc[day0 + noon] == pytest.approx(3.0) and fc[day0 + 9 * H] == 1.0   # unknown slot: as is
    # a factor is clamped and needs its samples
    assert sp.factor({"n": 50, "f": 1.0, "a": 9.0}) == sp.FACTOR_MAX and sp.factor({"n": 1, "f": 1, "a": 1}) == 1.0
    assert sp.factor(None) == 1.0 and sp.factor({"n": 50, "f": 0.0}) == 1.0
    # an hour still running, or not metered, waits; old forecasts are dropped
    sp.remember(st, {day0 + 100 * H: 1.0}, day0 + 99 * H)
    assert sp.learn(st, {}, day0 + 102 * H, _slot) == 0 and str(int(day0 + 100 * H)) in st["pending"]
    sp.remember(st, {}, day0 + 100 * H + sp.KEEP_PENDING_S + 1)
    assert not st["pending"]
    # a forecast that is right needs no correction: no skill, raw is used
    ok = sp.new_state()
    for d in range(sp.MIN_SAMPLES + 1):
        t = day0 + d * 86400.0 + noon
        sp.remember(ok, {t: 3.0}, t - 1)
        sp.learn(ok, {t: 3.0}, t + H, _slot)
    assert sp.skill(ok) is None and sp.corrected({t: 3.0}, ok, _slot)[1] is False      # raw error 0
    assert sp.restore({"v": 0}) == sp.new_state() and sp.restore(None) == sp.new_state()
    back = sp.restore({"v": sp.LEARN_VERSION, "pending": {"1": 2.0}, "slots": {"12": slot, "x": 1}})
    assert back["slots"] == {"12": slot} and back["pending"] == {"1": 2.0}


def test_base_load_battery_and_ramp() -> None:
    def key(ts: float) -> tuple[str, int]:
        d = dt.datetime.fromtimestamp(ts, UTC)
        return ("weekend" if d.weekday() >= 5 else "workday", d.hour)
    mon = dt.datetime(2026, 12, 7, tzinfo=UTC).timestamp()                  # a Monday
    rows = [{"ts": mon + d * 86400.0 + 8 * H, "house": 1.0 + 0.1 * d, "hp": 0.5} for d in range(4)]
    rows += [{"ts": mon + 5 * 86400.0 + 8 * H, "house": 2.0, "hp": 0.0}]   # one Saturday: too few
    prof = sp.base_load(rows, key)
    assert prof["workday"][8] == pytest.approx(0.65) and prof["weekend"][8] is None and prof["workday"][9] is None
    assert sp.base_at(prof, "workday", 8) == pytest.approx(0.65) and sp.base_at(None, "workday", 8) is None
    # battery: no charging, then charge power p90 and capacity from SOC steps (10 kWh battery)
    assert sp.battery_model({0.0: 0.01}, {}, {}) is None
    b_in = {i * H: 2.0 for i in range(12)} | {100 * H: 3.0}
    soc = {i * H: 20.0 + 20.0 * i for i in range(13)} | {200 * H: 50.0, 201 * H: 50.5}   # a flat pair: skipped
    m = sp.battery_model(b_in, {}, soc)
    assert m["max_charge_kw"] == 2.0 and m["capacity_learned_kwh"] == 10.0   # p90: one 3 kW hour is an outlier
    assert m["capacity_learned_kwh"] == 10.0 and m["capacity_src"] == "learned"
    assert m["pairs"] == 12
    cfg = sp.battery_model(b_in, {}, {0.0: 50.0}, configured_kwh=7.5)
    assert cfg["capacity_kwh"] == 7.5 and cfg["capacity_src"] == "configured" and cfg["capacity_learned_kwh"] is None
    assert sp.battery_model(b_in, {}, {})["capacity_src"] is None
    # ramp-up: 80 % of the run's median power after 600 s in each run
    run = [(0.0, 300.0), (300.0, 600.0), (600.0, 1500.0), (900.0, 1600.0), (1200.0, 1600.0), (1500.0, 1600.0)]
    assert sp.ramp_minutes([run, run, run, run[:3], [(0.0, 0.0)] * 6]) == 10.0
    assert sp.ramp_minutes([run, run]) is None


def _plan(**kw: Any) -> dict[str, Any]:
    day = [i * H for i in range(24)]
    pv = {h: (3.0 if 10 <= i < 15 else 0.2) for i, h in enumerate(day)}
    args: dict[str, Any] = {"hours": day, "now": 8 * H + 1800.0, "pv_kwh": pv, "base_kw": lambda h: 0.5,
                            "hp_kw": {h: 0.5 for h in day}, "store_kwh_k": 5.0, "cop": 4.0,
                            "hp_max_kw": 3.0, "ramp_min": 20.0}
    return sp.plan(**(args | kw))


def test_plan_sizes_and_times_the_boost() -> None:
    p = _plan(battery_need_kwh=3.0, battery_max_kw=2.0)
    # 10-15 h: 3 - 0.5 - 0.5 = 2 kWh spare; the battery takes 2 + 1 first (10 h, 11 h)
    assert p["ok"] and p["battery_kwh"] == 3.0 and p["rows"][0]["ts"] == 8 * H and p["rows"][0]["pv"] == 0.1
    assert p["start"] == 11 * H - 20 * 60.0 and p["end"] == 15 * H
    # the house holds 5 kWh/K x 1 K = 5 kWh heat = 1.25 kWh electric at COP 4
    assert p["boost_kwh"] == 1.25 and p["heat_kwh"] == 5.0 and p["extra_k"] == 1.0 and p["window_spare_kwh"] == 7.0
    assert p["base_src"] == "learned" and p["ramp_min"] == 20.0
    # #641: "full by 15:00": the battery fills as late as possible (14 h: 2, 13 h: 1), the boost gets the morning
    by = _plan(battery_need_kwh=3.0, battery_max_kw=2.0, battery_by=15 * H)
    assert by["battery_kwh"] == 3.0 and by["battery_by"] == 15 * H and by["battery_short_kwh"] == 0.0
    assert [r["battery"] for r in by["rows"] if r["battery"]] == [1.0, 2.0] and by["start"] == 10 * H - 20 * 60.0
    assert by["rows"][-1]["battery"] == 0.0                        # after the deadline it holds its target
    # too little sun before the deadline: what is missing is said; a deadline already past: as early as possible
    short = _plan(battery_need_kwh=3.0, battery_max_kw=2.0, battery_by=11 * H)
    assert short["battery_kwh"] == 2.0 and short["battery_short_kwh"] == 1.0
    past = _plan(battery_need_kwh=3.0, battery_max_kw=2.0, battery_by=8 * H)
    assert past["battery_by"] is None and past["battery_kwh"] == 3.0 and past["start"] == p["start"]
    assert p["battery_by"] is None and p["battery_short_kwh"] == 0.0
    # the start never lies before now
    early = _plan(now=9 * H + 3000.0, ramp_min=None)
    assert early["start"] == 10 * H
    late = _plan(now=10 * H + 1800.0)
    assert late["start"] == 10 * H + 1800.0
    # reasons
    assert _plan(pv_kwh={})["reason"] == "no_forecast"
    assert _plan(now=24 * H)["reason"] == "no_forecast"
    assert _plan(pv_kwh={10 * H: 0.5})["reason"] == "no_spare"
    assert _plan(store_kwh_k=None)["reason"] == "no_storage" and _plan(store_kwh_k=0.0)["reason"] == "no_storage"
    small = _plan(store_kwh_k=1.0)                                # 1 kWh heat = 0.25 kWh electric
    assert small["reason"] == "too_small" and not small["ok"]
    # the heat pump's headroom caps the boost: 0.6 kW on top of its normal use
    capped = _plan(hp_max_kw=1.1, store_kwh_k=50.0)
    assert capped["boost_kwh"] == pytest.approx(5 * 0.6)
    # no learned base load: a default, said so
    d = _plan(base_kw=lambda h: None)
    assert d["base_src"] == "default" and d["ok"]
    # two sunny blocks: the bigger one wins
    two = _plan(pv_kwh={9 * H: 2.0, 10 * H: 0.0, 12 * H: 3.0, 13 * H: 3.0})
    assert two["start"] == 12 * H and two["end"] == 14 * H
    first = _plan(pv_kwh={9 * H: 3.0, 10 * H: 3.0, 11 * H: 0.0, 13 * H: 2.0})
    assert first["start"] == 9 * H and first["end"] == 11 * H                # the later, smaller block loses


def test_battery_target_options() -> None:
    tz = dt.timezone.utc
    now = 1_800_000_000.0                                          # 2027-01-15 08:00 UTC
    c = SimpleNamespace(options={})
    assert spl.battery_target(c, now, tz) == (100.0, None)
    c.options = {"battery_target_soc": 150, "battery_target_hour": 17}
    soc, by = spl.battery_target(c, now, tz)
    assert soc == 100.0 and dt.datetime.fromtimestamp(by, tz).hour == 17 and by - now < 86400.0
    c.options = {"battery_target_soc": "70", "battery_target_hour": 30}     # an hour out of range: as early as possible
    assert spl.battery_target(c, now, tz) == (70.0, None)
    assert spl.battery_target(SimpleNamespace(), now, tz) == (100.0, None)


def test_timeline_carries_the_solar_plan() -> None:
    tz = UTC
    day = dt.date(2026, 12, 7)
    hours = dp.day_hours(day, tz)
    p = _plan(hours=hours, now=hours[8] + 1800.0, pv_kwh={h: (3.0 if 10 <= i < 15 else 0.2) for i, h in enumerate(hours)},
              hp_kw={h: 0.5 for h in hours})
    res = dp.build(day=day, tz=tz, now=hours[8] + 1800.0, inp={"solar_plan": p})
    boost = [a for a in res["actions"] if a["kind"] == "solar_boost"]
    assert len(boost) == 1 and boost[0]["green_kwh"] == p["boost_kwh"] and boost[0]["basis"] == "modelled"
    # #641 PR 5: the boost is a planned action now, so it is the next one
    assert len(res["spare"]) == 16 and res["spare"][3]["kw"] == 2.0 and res["next"]["kind"] == "solar_boost"
    none = dp.build(day=day, tz=tz, now=hours[8], inp={"solar_plan": {**p, "ok": False}})
    assert not [a for a in none["actions"] if a["kind"] == "solar_boost"] and none["spare"]
    assert dp.build(day=day, tz=tz, now=hours[8], inp={})["spare"] == []


def _setup_energy(c: Any) -> None:
    c.energy_setup = {"lines": {"import_price": {"status": "found", "number": 0.30},
                                "solar": {"status": "found", "entities": ["sensor.pv"], "forecast_entries": ["x"]},
                                "grid": {"status": "found", "imports": ["sensor.imp"], "exports": ["sensor.exp"]},
                                "battery": {"status": "found", "ins": ["sensor.bat_in"], "outs": ["sensor.bat_out"],
                                            "soc": "sensor.bat_soc"}}}


def _hourly_fake(actual_kwh: float) -> Any:
    async def hourly(hass: HomeAssistant, ids: list[str], start: dt.datetime,
                     end: dt.datetime) -> dict[str, dict[float, float]]:
        hours = [start.timestamp() + i * H for i in range(int((end.timestamp() - start.timestamp()) // H))]
        sunny = {h for h in hours if 10 <= dt.datetime.fromtimestamp(h, UTC).hour < 16}
        return {ids[0]: {h: 0.5 for h in hours}, "sensor.pv": {h: actual_kwh if h in sunny else 0.0 for h in hours},
                "sensor.imp": {h: 0.8 for h in hours},
                "sensor.exp": {h: 0.5 if h in sunny else 0.0 for h in hours},
                "sensor.bat_in": {h: 1.0 if h in sunny else 0.0 for h in hours},
                "sensor.bat_out": dict.fromkeys(hours, 0.0)}
    return hourly


async def test_planner_in_home_assistant(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    _setup_energy(c)
    now = _now() - 4 * H                                           # 08:00 on the fixture's last day
    monkeypatch.setattr(es, "_hourly", _hourly_fake(2.0))

    async def forecast(hass: HomeAssistant, coordinator: Any) -> dict[float, float]:
        base = now - now % H
        return {base + k * H: (4000.0 if 2 <= k < 8 else 100.0) for k in range(-8, 40)}
    monkeypatch.setattr(pb, "solar", forecast)

    async def soc_stats(hass: HomeAssistant, entity: str, days: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [{"start": 0.0, "mean": None}]
        for d in (1, 2, 3):                                      # SOC +10 % per sunny hour (1 kWh charged)
            t0 = now - now % 86400.0 - d * 86400.0
            out += [{"start": h, "mean": 20.0 + 10.0 * i} for i in range(7)
                    if dt.datetime.fromtimestamp(h := t0 + (10 + i) * H, UTC).hour == 10 + i]
        return out
    from custom_components.daikin_cycle_ml import coordinator as co
    monkeypatch.setattr(co, "_room_statistics", soc_stats)
    hass.states.async_set("sensor.bat_soc", "60")
    # three long runs with power samples (written as the detector does: start/end, power_w per sample)
    conn = c.db._require()
    for k in range(3):
        s = now - (k + 1) * 86400.0
        await conn.execute("INSERT INTO cycles (start_ts, end_ts) VALUES (?, ?)", (s, s + 3600.0))
        for j in range(8):
            await conn.execute("INSERT INTO cop_samples (ts, cop, power_w) VALUES (?, 3.0, ?)",
                               (s + j * 300.0, 400.0 if j < 2 else 1500.0))
    c.options = {**c.options, "floor_area_m2": 120, "heating_system": "underfloor", "screed_cm": 6}
    res = await spl.async_refresh(hass, c, now=now)
    assert res["reason"] in (None, "no_spare", "too_small", "no_storage")
    assert res["ramp_min"] == 10.0 and res["battery"]["capacity_src"] == "learned"
    assert res["battery_need_kwh"] == pytest.approx(0.4 * res["battery"]["capacity_kwh"], abs=0.01)
    assert res["battery_target_soc"] == 100.0 and res["plan"]["battery_by"] is None
    # #641: Configure -> Energy: 80 % by 15:00 local: 20 % of the battery, charged as late as possible
    c.options = {**c.options, "battery_target_soc": 80, "battery_target_hour": 15}
    tgt = await spl.async_refresh(hass, c, now=now)
    by = dt.datetime.fromtimestamp(now, dt_util.get_default_time_zone()).replace(hour=15).timestamp()
    assert tgt["battery_target_soc"] == 80.0 and tgt["plan"]["battery_by"] == by
    assert tgt["battery_need_kwh"] == pytest.approx(0.2 * tgt["battery"]["capacity_kwh"], abs=0.01)
    assert all(r["battery"] == 0.0 for r in tgt["plan"]["rows"] if r["ts"] + H > by)
    c.options = {k: v for k, v in c.options.items() if not k.startswith("battery_target")}
    assert res["base_load"]["workday"] or res["base_load"]["weekend"]
    assert res["learning"]["pending"] > 0 and res["learning"]["skill"] is None and res["bias_used"] is False
    assert res["plan"]["rows"] and res["cop"] > 0
    # #1766: the advice of the next hour is stored, so a restart cannot lose what will be scored
    with monkeypatch.context() as patch:
        patch.setattr(sp, "plan", lambda **_: dict(res["plan"], ok=True, start=now + 600, end=now + H, boost_kwh=1.0))
        assert (await spl.async_refresh(hass, c, now=now))["learning"]["advice_right"] is False
    assert sp.restore(await c.db.async_get_model_state(spl.STATE_KEY))["advice"]["slot_ts"] == now + 600
    # a day later the remembered noon hours are over: the slot learns (forecast 4, meter 2)
    res2 = await spl.async_refresh(hass, c, now=now + 86400.0)
    assert res2["learning"]["learned"] >= 6
    stored = await c.db.async_get_model_state(spl.STATE_KEY)
    assert stored["slots"] and stored["v"] == sp.LEARN_VERSION
    c._solar_learning = None                                       # restart: restored from the model state
    res3 = await spl.async_refresh(hass, c, now=now + 86400.0 + H)
    assert res3["learning"]["slots"] == 0 and c._solar_learning["slots"]
    # the sensor, the timeline and diagnostics
    attrs = {d["key"]: d for d in sensor.SENSOR_DEFS}["solar"]["attr_fn"](None, c)
    assert attrs["plan"] is c.solar_plan and "plan" in sensor.DaikinCycleMLLargeSensor._unrecorded_attributes
    assert "next_boost" in attrs and "spare" in sensor.DaikinCycleMLLargeSensor._unrecorded_attributes
    diag = spl.diagnostics(c)
    assert "base_load" not in diag and "rows" not in (diag["plan"] or {}) and diag["base_hours"] >= 1
    tl = await pb.async_refresh(hass, c, now=now + 86400.0 + H)
    assert tl["spare"] and pb.diagnostics(c)["spare_hours"] == len(tl["spare"])
    # a boost on the sensor
    c.solar_plan = {"plan": {"ok": True, "start": 1.0, "end": 2.0, "boost_kwh": 1.0, "heat_kwh": 4.0,
                             "extra_k": 0.5, "window_spare_kwh": 3.0, "rows": []}}
    assert spl.next_boost(c.solar_plan) == {"start": 1.0, "end": 2.0, "boost_kwh": 1.0, "heat_kwh": 4.0,
                                             "extra_k": 0.5, "window_spare_kwh": 3.0}
    assert spl.diagnostics(c)["plan"]["hours"] == 0
    c.solar_plan = {"reason": "no_solar"}
    assert spl.next_boost(c.solar_plan) is None and spl.diagnostics(c)["plan"] is None
    c.solar_plan = None
    assert spl.diagnostics(c) is None and {d["key"]: d for d in sensor.SENSOR_DEFS}["solar"]["attr_fn"](None, c) \
        .get("plan") is None


async def test_planner_without_meters_or_storage(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    c.energy_setup = {"lines": {}}
    res = await spl.async_refresh(hass, c, now=_now())
    # no solar and no forecast: nothing to learn, no database work (the M5 gate found setup tests with a
    # mock database failing on the learning-state write)
    assert res == {"ts": round(_now()), "reason": "no_solar"} and c.solar_plan is res
    assert getattr(c, "_solar_learning", None) is None
    # a forecast without a solar meter: remembered for later, nothing learned, no plan
    monkeypatch.setattr(pb, "solar", lambda hass, coordinator: _async({_now() + H: 3000.0}))
    res = await spl.async_refresh(hass, c, now=_now())
    assert res["reason"] == "no_solar" and "plan" not in res and res["learning"]["learned"] == 0
    assert res["learning"]["pending"] >= 1
    monkeypatch.setattr(pb, "solar", lambda hass, coordinator: _async({}))
    # a solar meter, no forecast, no import / battery meter, no home profile, no COP hours
    c.energy_setup = {"lines": {"solar": {"entities": ["sensor.pv"]}}}
    monkeypatch.setattr(es, "_hourly", _hourly_fake(1.0))
    c.options = {k: v for k, v in c.options.items() if k not in ("floor_area_m2", "heating_system", "screed_cm")}
    conn = c.db._require()
    await conn.execute("DELETE FROM cop_hourly")
    res = await spl.async_refresh(hass, c, now=_now())
    assert res["reason"] == "no_forecast" and "plan" not in res
    monkeypatch.setattr(pb, "solar", lambda hass, coordinator: _async({_now() + 24*H: 4000.0}))
    tomorrow = await spl.async_refresh(hass, c, now=_now())
    assert tomorrow["forecast_kwh"] is None and tomorrow["forecast_hours"] == 0
    monkeypatch.setattr(pb, "solar", lambda hass, coordinator: _async({_now() + H: 0.0}))
    zero = await spl.async_refresh(hass, c, now=_now())
    assert zero["forecast_kwh"] == 0 and zero["forecast_hours"] == 1 < zero["day_hours"]
    monkeypatch.setattr(pb, "solar", lambda hass, coordinator: _async({_now() + H: 3000.0}))
    res = await spl.async_refresh(hass, c, now=_now())
    assert res["base_load"] is None and res["battery"] is None and res["soc"] is None
    assert res["cop"] == spl.DEFAULT_COP and res["store_kwh_k"] is None and res["plan"]["base_src"] == "default"
    # the learned house storage wins over the floor
    c.house_cooldown = {"published": True, "capacity_kwh_k": 7.0}
    assert spl.store_kwh_k(c) == (7.0, "learned")
    c.house_cooldown = None
    c.options = {**c.options, "floor_area_m2": 100, "heating_system": "underfloor", "screed_cm": 6}
    cap, src = spl.store_kwh_k(c)
    assert src == "floor" and cap and cap > 0
    # the house plan's hours win over the learned use
    c.day_plan = {"hp_plan": [{"ts": 0.0, "kw": 1.7}, {"ts": H, "kw": None}]}
    hp = spl._hp_normal(c, {}, [0.0, H], 2 * H, UTC)
    assert hp == {0.0: 1.7, H: 0.0}
    assert spl._num("x") is None and spl._num("nan") is None
    assert await spl._soc(hass, None) == {}


async def _async(v: Any) -> Any:
    return v


async def test_manual_battery_soc_keeps_metering_and_reserves_solar(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#956: the Energy Dashboard and a manual SoC sensor are complementary."""
    from custom_components.daikin_cycle_ml.engine import energy_detect as ed

    c = await _with_history(hass)
    _setup_energy(c)
    now = _now() - 4 * H
    c.options = {**c.options, "battery_target_soc": 60, "floor_area_m2": 120,
                 "heating_system": "underfloor", "screed_cm": 6}
    prefs = {"energy_sources": [
        {"type": "battery", "stat_energy_to": "sensor.bat_in", "stat_energy_from": "sensor.bat_out",
         "stat_soc": "sensor.auto_soc", "capacity": 10.0},
    ]}
    opts = {"energy_battery": "sensor.manual_soc"}

    def detect_battery(prefs: dict[str, Any], opts: dict[str, Any]) -> dict[str, Any]:
        line = ed.detect(prefs, [], model="", overrides=opts, heat_pump_entities=[])["lines"]["battery"]
        c.energy_setup["lines"]["battery"] = line
        return line

    async def forecast(hass: HomeAssistant, coordinator: Any) -> dict[float, float]:
        return {now + k * H: 6000.0 for k in range(10)}

    monkeypatch.setattr(pb, "solar", forecast)
    hourly = _hourly_fake(4.0)
    monkeypatch.setattr(es, "_hourly", hourly)
    hass.states.async_set("sensor.manual_soc", "20")
    hass.states.async_set("sensor.auto_soc", "90")

    line = detect_battery(prefs, opts)
    assert line["soc"] == line["entity"] == "sensor.manual_soc"
    assert line["ins"] == ["sensor.bat_in"] and line["outs"] == ["sensor.bat_out"]
    assert line["capacity_kwh"] == 10.0
    res = await spl.async_refresh(hass, c, now=now)
    assert res["soc"] == 20.0 and res["battery_need_kwh"] == 4.0
    assert res["plan"]["battery_kwh"] == 4.0 and res["plan"]["ok"]
    assert res["plan"]["spare_kwh"] < res["plan"]["pv_kwh"] - 4.0

    for state in ("unavailable", "-1", "101", "inf"):
        hass.states.async_set("sensor.manual_soc", state)
        blocked = await spl.async_refresh(hass, c, now=now)
        assert blocked["reason"] == "battery_unverified" and blocked["battery_need_kwh"] is None
        assert blocked["forecast_kwh"] > 0 and not blocked["plan"]["rows"]
        assert spl.next_boost(blocked) is None
    planner = await pb.async_refresh(hass, c, now=now)
    assert planner["solar_plan_reason"] == "battery_unverified" and not planner["spare"]
    assert all(a["kind"] != "solar_boost" for a in planner["actions"])

    # No charge history: keep a known 4 kWh demand, but do not assume the charge rate.
    async def without_charge(*args: Any) -> dict[str, Any]:
        res = await hourly(*args)
        res.pop("sensor.bat_in")
        return res

    hass.states.async_set("sensor.manual_soc", "20")
    monkeypatch.setattr(es, "_hourly", without_charge)
    blocked = await spl.async_refresh(hass, c, now=now)
    assert blocked["reason"] == "battery_unverified" and blocked["battery_need_kwh"] == 4.0

    detect_battery({}, opts)
    blocked = await spl.async_refresh(hass, c, now=now)
    assert blocked["reason"] == "battery_unverified" and blocked["battery_need_kwh"] is None

    for source, overrides, expected in ((prefs, {}, 90.0), ({}, {}, None),
                                        (prefs, {**opts, "energy_not_used": ["battery"]}, None)):
        detect_battery(source, overrides)
        clear = await spl.async_refresh(hass, c, now=now)
        assert clear["soc"] == expected and clear["battery_need_kwh"] == 0.0
        assert clear["plan"]["rows"] and clear["reason"] != "battery_unverified"

    planner = await pb.async_refresh(hass, c, now=now)
    assert "solar_plan_reason" not in planner


def test_battery_allocation_cannot_use_nonfinite_capacity_or_charge_power() -> None:
    line = {"status": "found", "capacity_kwh": 10.0}
    assert spl._battery_need(line, None, None, 0) == (0.0, True)
    for capacity in (float("inf"), 0.0, -1.0):
        assert spl._battery_need(line, {"capacity_kwh": capacity}, 20, 60) == (None, False)
    for power in (float("inf"), 0.0, -1.0):
        assert spl._battery_need(line, {"max_charge_kw": power}, 20, 60) == (4.0, False)


@pytest.mark.parametrize("zone", ["Europe/Brussels", "Asia/Kolkata", "Asia/Kathmandu"])
async def test_live_solar_uses_complete_local_slots(hass, monkeypatch, zone):
    from unittest.mock import AsyncMock, Mock
    from zoneinfo import ZoneInfo
    from custom_components.daikin_cycle_ml import pv_forecast_cache as pvc

    tz = ZoneInfo(zone)
    c = await _with_history(hass)
    _setup_energy(c)
    c.energy_setup["lines"].pop("battery")
    monkeypatch.setattr(es, "_hourly", _hourly_fake(1.0))
    c.options = {**c.options, "floor_area_m2": 120, "heating_system": "underfloor", "screed_cm": 6}
    day = dt.date(2026, 12, 22)
    hours = dp.day_hours(day, tz)
    now = hours[7]
    utc0 = hours[0] - hours[0] % H
    raw = {utc0 + i * H: 3000.0 for i in range(-1, 26)}
    missing = utc0 + 13 * H
    del raw[missing]
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    MockConfigEntry(domain="pv", entry_id="x").add_to_hass(hass)
    reader = AsyncMock(return_value={"x": {dt.datetime.fromtimestamp(ts, UTC).isoformat(): val
                                          for ts, val in raw.items()}})
    monkeypatch.setattr(pvc, "async_solar_forecast_by_entry", reader)
    corrected = Mock(wraps=sp.corrected)
    monkeypatch.setattr(sp, "corrected", corrected)
    with monkeypatch.context() as scoped:
        scoped.setattr(dt_util, "get_default_time_zone", lambda: tz)
        out = await spl.async_refresh(hass, c, now=now)
    expected = [h for h in hours if not (h < missing + H and h + H > missing)]
    assert out["forecast_hours"] == len(expected)
    assert out["forecast_kwh"] == 3.0 * len(expected)
    assert [r["ts"] for r in out["plan"]["rows"]] == [h for h in expected if h >= now]
    assert out["plan"]["ok"], out["reason"]
    reader.assert_awaited_once_with(hass, ["x"])
    state = await c.db.async_get_model_state(spl.STATE_KEY)
    assert state["pending"]
    assert all(int(ts) % H == 0 for ts in state["pending"])
    if hours[0] % H:
        assert out["bias_used"] is False
        corrected.assert_not_called()
    else:
        assert list(corrected.call_args_list[0].args[0]) == expected and corrected.call_count == 2   # today, tomorrow
