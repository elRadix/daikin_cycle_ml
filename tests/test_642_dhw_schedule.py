"""#642 PR 1: read and judge the hot-water schedule (no writes)."""
from __future__ import annotations

import time
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import dhw_schedule as ds
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from tests.test_574_blueprint_support import _setup

# The shape of daikin_onecta.get_schedule_data as documented by the Onecta
# README and Daikin's cloud API (wrapped values, HH:MM:SS keys). Not from a
# real install: blocked-hw until a user's response is ingested.
ONECTA = {"water_heater.altherma": {"schedule": {"value": {"modes": {"heating": {
    "currentSchedule": {"value": "scheduleWaterTank1"},
    "enabled": {"value": True},
    "meta": {"actionTypes": {"domesticHotWaterTemperature": {"values": ["comfort", "eco", "off"]}}},
    "schedules": {
        "scheduleWaterTank1": {"name": {"value": "User defined"}, "meta": {"isReadOnly": False},
                               "actions": {d: {"05:00:00": {"domesticHotWaterTemperature": "comfort"},
                                               "06:30:00": {"domesticHotWaterTemperature": "eco"}}
                                           for d in ds.WEEKDAYS}},
        "scheduleWaterTank2": {"name": {"value": "Predefined"}, "meta": {"isReadOnly": {"value": True}},
                               "actions": {"monday": {"1300": {"domesticHotWaterTemperature": 48},
                                                      "1500": {"domesticHotWaterTemperature": 55},
                                                      "bad": {"x": 1}},
                                           "holiday": {}}},
        "7": {"name": None, "actions": {}},
        "8": "not a schedule",
    }},
    "cooling": "not a mode"}}}}}


# #642: a real response (Onecta, Altherma tank, 2026-12-12): one entry per
# entity with "schedules" -> mode -> schedule id, no "modes" / "currentSchedule"
# wrapper. Comfort 11:00-15:00 Monday to Saturday, off all Sunday.
_DAY = {"00:00:00": {"domesticHotWaterTemperature": "turn_off"},
        "11:00:00": {"domesticHotWaterTemperature": "comfort"},
        "15:00:00": {"domesticHotWaterTemperature": "turn_off"}}
REAL = {"water_heater.water_heater": {"schedules": {"heating": {"scheduleHeatingMode1": {
    "settable": True,
    "name": {"settable": False, "requiresReboot": False, "value": "User defined"},
    "meta": {"isReadOnly": False, "actionPeriods": list(ds.WEEKDAYS)},
    "actions": {**dict.fromkeys(ds.WEEKDAYS[:6], _DAY),
                "sunday": {t: {"domesticHotWaterTemperature": "turn_off"} for t in _DAY}}}}}}}


def test_real_onecta_response() -> None:
    p = ds.parse_onecta(REAL)
    assert p is not None and set(p) == {"heating"}
    sch = p["heating"]["schedules"]
    assert [(x["id"], x["name"], x["read_only"]) for x in sch] == [("scheduleHeatingMode1", "User defined", False)]
    assert p["heating"]["current"] is None and p["heating"]["undefined"] == []
    r = ds.reheats(p)
    assert [(x["weekday"], x["time_s"]) for x in r] == [(d, 11 * 3600) for d in ds.WEEKDAYS[:6]]
    # a "schedules" key that holds no schedules is not taken for one
    assert ds.parse_onecta({"x": {"schedules": {"heating": {"a": {"name": "n"}}}}}) is None
    assert ds.parse_onecta({"x": {"schedules": {"heating": "off"}}}) is None


def test_parse_onecta() -> None:
    p = ds.parse_onecta(ONECTA)
    assert p is not None and set(p) == {"heating"}
    h = p["heating"]
    assert h["current"] == "scheduleWaterTank1" and h["enabled"] is True and h["undefined"] == ["7"]
    one, two = h["schedules"][0], h["schedules"][1]
    assert one["read_only"] is False and two["read_only"] is True
    assert one["action_types"]["domesticHotWaterTemperature"]["values"][0] == "comfort"
    assert one["days"]["monday"][0] == (5 * 3600, {"domesticHotWaterTemperature": "comfort"})
    assert [t for t, _ in two["days"]["monday"]] == [13 * 3600, 15 * 3600]
    assert ds.parse_onecta({"nothing": 1}) is None and ds.parse_onecta(None) is None


def test_reheats_of_the_active_schedule() -> None:
    p = ds.parse_onecta(ONECTA)
    r = ds.reheats(p)
    assert len(r) == 7 and {x["time_s"] for x in r} == {5 * 3600} and r[0]["source"] == "schedule"
    p["heating"]["current"] = "scheduleWaterTank2"          # numeric setpoints: the rise is the reheat
    assert [x["time_s"] for x in ds.reheats(p)] == [13 * 3600, 15 * 3600]
    assert ds.reheats({"m": {"schedules": [], "current": None}}) == [] and ds.reheats(None) == []
    cold = {"m": {"current": "a", "schedules": [{"id": "a", "days": {"monday": [(3600, {"t": "eco"})]}}]}}
    assert ds.reheats(cold) == []


def test_time_parsing() -> None:
    assert ds.time_s("7:05") == 7 * 3600 + 300 and ds.time_s("0700") == 7 * 3600
    assert ds.time_s("25:00") is None and ds.time_s("x") is None and ds.hhmm(90000) == "01:00"


def _runs() -> list[dict[str, Any]]:
    """Two weeks of 05:00 reheats at the night temperature and a few at noon."""
    out = []
    for day in range(14):
        base = 1_765_000_000 // 86400 * 86400 + day * 86400
        out.append({"start_ts": base + 5 * 3600, "kwh": 2.5, "cop": 2.0 + 0.05 * (day % 3), "outdoor": -1.0 + day % 3})
    for day in (2, 5, 10):
        base = 1_765_000_000 // 86400 * 86400 + day * 86400
        out.append({"start_ts": base + 13 * 3600, "kwh": 2.4, "cop": 3.0, "outdoor": 9.0})
    return out


def test_pattern_and_cop_model() -> None:
    runs = _runs()
    pat = ds.pattern(runs, lambda ts: int(ts // 86400 + 3) % 7, lambda ts: int(ts % 86400))
    assert {p["time_s"] for p in pat} == {5 * 3600} and all(p["n"] == 2 for p in pat)
    spread = [{"start_ts": i * 86400.0 + 5 * 3600, "kwh": 2} for i in range(3)]
    any_day = ds.pattern(spread, lambda ts: int(ts // 86400) % 7, lambda ts: int(ts % 86400))
    assert any_day == [{"weekday": "daily", "time_s": 5 * 3600, "source": "runs", "n": 3, "kwh": 2.0}]
    m = ds.cop_model(runs)
    assert m is not None and m["b"] > 0.05 and m["runs"] == 17
    assert ds.cop_at(m, 9.0) > ds.cop_at(m, -1.0) + 0.5
    assert ds.cop_at(m, 40.0) == ds.cop_at(m, 12.0)           # no far extrapolation
    assert ds.cop_model(runs[:3]) is None
    flat = ds.cop_model([{"outdoor": 5.0, "cop": 3.0, "kwh": 1}] * 5)
    assert flat is not None and flat["b"] == 0.0


def test_judge_moves_the_night_reheat_to_the_afternoon() -> None:
    m = ds.cop_model(_runs())
    temp = {5: -2.0, 14: 8.0}

    def t_at(ts: float) -> float | None:
        h = int(ts % 86400 // 3600)
        return temp.get(h, 2.0)

    res = ds.judge([{"weekday": "daily", "time_s": 5 * 3600}], day_start=0.0, t_at=t_at, model=m,
                   kwh_heat=2.5, lang="nl")
    r = res[0]
    assert r["best_time"] == "14:00" and r["best_cop"] > r["cop"] + 0.5 and r["saving_kwh"] > 0.2
    assert r["advice"].startswith("Je warmwateropwarming om 05:00")
    same = ds.judge([{"weekday": "daily", "time_s": 14 * 3600}], day_start=0.0, t_at=t_at, model=m, kwh_heat=2.5)
    assert same[0]["advice"] is None and same[0]["saving_kwh"] == 0.0
    assert ds.judge([{"time_s": 0}], day_start=0.0, t_at=lambda ts: None, model=m, kwh_heat=2) == []
    assert ds.judge([{"time_s": 0}], day_start=0.0, t_at=t_at, model=None, kwh_heat=2) == []


async def _with_onecta(hass: HomeAssistant, response: Any) -> None:
    async def handler(call: ServiceCall) -> Any:
        if isinstance(response, Exception):
            raise response
        return response

    hass.services.async_register("daikin_onecta", "get_schedule_data", handler,
                                 supports_response=SupportsResponse.ONLY)


async def test_judge_from_the_onecta_schedule(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    c = entry.runtime_data
    usage = c.dhw_tank
    assert (await usage.async_judge_schedule())["reason"] == "no_reheats"    # no Onecta, no runs
    await _with_onecta(hass, ONECTA)
    assert await usage._read_onecta() is None                              # no Onecta water heater
    tank = er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "tank-1", suggested_object_id="altherma")
    hass.states.async_set(tank.entity_id, "auto")
    now = time.time()
    c._weather = {"rows": [{"ts": now + h * 3600, "t": 8.0 if 11 <= (h % 24) <= 16 else -2.0} for h in range(-24, 72)]}
    res = await usage.async_judge_schedule(now)
    assert res["source"] == "schedule" and len(res["reheats"]) == 7
    assert res["reason"] == "few_runs" and res["next_day"] == []          # no COP model yet
    diag = await du.diagnostics(c)
    assert diag is not None and diag["onecta_schedule_raw"] == ONECTA and diag["schedule"]["source"] == "schedule"
    # the real response (#642): Monday to Saturday at 11:00
    await _with_onecta(hass, {tank.entity_id: REAL["water_heater.water_heater"]})
    res = await usage.async_judge_schedule(now)
    assert res["source"] == "schedule" and [x["time_s"] for x in res["reheats"]] == [11 * 3600] * 6


async def test_judge_from_runs_with_a_forecast(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    c = entry.runtime_data
    usage = c.dhw_tank
    now = time.time()
    starts = [now - 86400 * 14 + (r["start_ts"] - _runs()[0]["start_ts"]) for r in _runs()]
    # dhw_cycles always returns end_ts; the interval now works the advice out too (#1526)
    runs = [{**r, "start_ts": ts, "end_ts": ts + 3600} for r, ts in zip(_runs(), starts, strict=True)]

    async def cycles(conn: Any, since: float, **_: Any) -> list[dict[str, Any]]:
        return runs

    monkeypatch.setattr(du.ds, "dhw_cycles", cycles)
    c._weather = {"rows": [{"ts": now + h * 3600, "t": 8.0} for h in range(-24, 72)]}
    res = await usage.async_judge_schedule(now)
    assert res["source"] == "runs" and res["cop_model"] is not None
    assert res["heat_kwh"] > 0                                          # measured; a schedule has times only
    assert res["reason"] in (None, "no_forecast")
    c._weather = None
    res = await usage.async_judge_schedule(now)
    assert res["reason"] == "no_forecast" and res["advice"] is None
    usage.schedule_ts = 0.0
    await usage._on_interval()                                          # judged again after 6 h
    first = usage.schedule_ts
    assert first > 0
    await usage._on_interval()                                          # not yet due
    assert usage.schedule_ts == first


async def test_onecta_failure_is_kept_for_diagnostics(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    usage = entry.runtime_data.dhw_tank
    await _with_onecta(hass, HomeAssistantError("cloud unreachable"))
    tank = er.async_get(hass).async_get_or_create("water_heater", "daikin_onecta", "tank-1")
    hass.states.async_set(tank.entity_id, "auto")
    assert await usage._read_onecta() is None and usage.schedule_error == "cloud unreachable"
    await _with_onecta(hass, {tank.entity_id: REAL["water_heater.water_heater"]})
    assert await usage._read_onecta() and usage.schedule_error is None
    await _with_onecta(hass, {"other": {}})
    assert await usage._read_onecta() is None


async def test_dhw_cycles_query(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    conn = entry.runtime_data.db._require()
    await conn.execute("INSERT INTO cycles (start_ts, end_ts, duration_s, mode, thermal_kw_avg, cop_avg, outdoor_temp) "
                       "VALUES (100, 3700, 3600, 'dhw', 2.5, 2.4, 3.0), (5000, 5100, 100, 'dhw', NULL, NULL, NULL)")
    rows = await du.ds.dhw_cycles(conn, 0)
    # #651 ph3: end_ts (start + duration) for the tank temperature at the end of a run
    assert rows[0] == {"start_ts": 100.0, "end_ts": 3700.0, "kwh": 2.5, "cop": 2.4, "outdoor": 3.0, "compressor_only": True}
    assert rows[1]["kwh"] is None and rows[1]["end_ts"] == 5100.0


def test_legionella_status() -> None:
    """#642 PR1: the last time the tank was at 60 °C or more, against the
    disinfection setting the P1/P2 bridge reads ([2-00]..[2-04])."""
    day = 86400.0
    now = 100 * day
    assert ds.legionella(now - 3 * day, now - 30 * day, now) == {
        "last_hot_ts": now - 3 * day, "days_since": 3.0, "status": "ok", "scheduled": None}
    assert ds.legionella(now - 12 * day, now - 30 * day, now)["status"] == "overdue"
    assert ds.legionella(None, now - 30 * day, now)["status"] == "overdue"          # never hot in a month
    assert ds.legionella(None, now - 3 * day, now)["status"] == "no_data"           # too short a series
    assert ds.legionella(None, None, now)["status"] == "no_data"
    fields = {"2-00": {"value": 5}, "2-01": {"value": 0}, "2-02": {"value": 23}, "2-03": {"value": 60}, "1-00": {"value": -7}}
    off = ds.legionella(None, now - 30 * day, now, fields)
    assert off["status"] == "off" and off["scheduled"] == {"interval": 5, "enabled": 0, "start_hour": 23, "target_c": 60}


async def test_legionella_from_the_tank_series(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    usage = entry.runtime_data.dhw_tank
    now = time.time()
    await du.ds.insert(usage._conn(), [(now - 20 * 86400, 48.0, 0), (now - 2 * 86400, 61.0, 5), (now - 86400, 50.0, 0)])
    assert await du.ds.last_at_or_above(usage._conn(), 60.0) == float(int(now - 2 * 86400))
    leg = (await usage.async_judge_schedule(now))["legionella"]
    assert leg["status"] == "ok" and leg["days_since"] == 2.0


async def test_cycle_cutoff_keeps_recovery_and_cop_advice_as_of_now(hass: HomeAssistant) -> None:
    """Both recorded and calculated ends must be at/before the learning cutoff."""
    entry = await _setup(hass, options={"energy_tank":230})
    c = entry.runtime_data
    usage = c.dhw_tank
    conn = c.db._require()
    now = time.time()
    sql = ("INSERT INTO cycles (start_ts,end_ts,duration_s,mode,thermal_kw_avg,cop_avg,outdoor_temp) "
           "VALUES (?,?,?,'dhw',?,?,?)")
    past = [(now-(i+1)*86400, now-(i+1)*86400+3600, 3600, 3., 3., 5.) for i in range(7)]
    await conn.executemany(sql, past)
    await conn.commit()
    await usage._load_runs(now)
    cached = usage._runs.copy()
    schedule = await usage.async_judge_schedule(now)
    advice = await usage.async_advise(now, [])
    assert len(cached) == 7 and advice["cop"] == 3.
    assert schedule["learned_kw"] == 3. and schedule["cop_model"]["runs"] == 7
    # One future start, one future recorded end, one future calculated end.
    future = [(now+60, now+3660, 3600, 8., 7., 15.),
              (now-3600, now+60, 1800, 8., 7., 15.),
              (now-1800, now-60, 3600, 8., 7., 15.)]
    await conn.executemany(sql, future)
    await conn.commit()
    await usage._load_runs(now)
    assert usage._runs == cached
    updated = await usage.async_judge_schedule(now)
    assert await usage.async_advise(now, [(now+60, 61., du.dt_.HEATING)]) == advice
    for key in ("reheats", "cop_model", "cop_check", "learned_kw", "heat_kwh", "learned_cop"):
        assert updated[key] == schedule[key]
    # Positive witness — after the cutoff advances, these real rows become available.
    await usage._load_runs(now+7200)
    assert len(usage._runs) > len(cached)
    assert (await usage.async_advise(now+7200, []))["cop"] > advice["cop"]


async def test_cached_future_learning_discarded_on_clock_rollback(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass, options={"energy_tank":230})
    c = entry.runtime_data
    usage = c.dhw_tank
    now = time.time()
    future = now + 3600
    usage.cache = [(now-120, 48., du.dt_.OBSERVED), (future, 60., du.dt_.OBSERVED | du.dt_.HEATING)]
    usage.profile_ts = future
    usage.profile = {"ready":True}
    usage.advice = {"advice":{"setpoint_c":55.}}
    usage.schedule_ts = future
    c.dhw_schedule = {"learned_kw":8.}
    usage._runs_ts = future
    usage._runs = [{"start_ts":now-1800,"end_ts":now-60,"kwh":9.,"compressor_only":True}]
    observed_sizes = []
    real_usage = du.dt_.usage

    def capture(*args, **kwargs):
        observed_sizes.append(kwargs.get("size"))
        return real_usage(*args, **kwargs)

    monkeypatch.setattr(du.dt_, "usage", capture)
    usage.refresh(now)
    assert observed_sizes == [None]  # stale run cannot size even an otherwise valid draw
    assert usage.profile == {} and usage.advice == {} and c.dhw_schedule == {}
    assert usage.profile_ts == usage.schedule_ts == 0.
    assert c.dhw_usage["observed_reheats"] == []
    assert len(usage.cache) == 2 and len(usage._runs) == 1  # raw data is not deleted
    # The cache will not reconcile before the exact cycle cutoff is queried again.
    await usage._load_runs(now)
    assert usage._runs_ts == now and not usage._runs


@pytest.mark.parametrize("future_runs", [True, False])
async def test_interval_requeries_after_wall_clock_rollback(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, future_runs: bool) -> None:
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    entry = await _setup(hass, options={"energy_tank":230})
    c = entry.runtime_data
    usage = c.dhw_tank
    now = time.time()
    future = now + 3600
    conn = c.db._require()
    await conn.execute("INSERT INTO cycles (start_ts,end_ts,duration_s,mode,thermal_kw_avg,cop_avg,outdoor_temp) VALUES (?,?,?,'dhw',?,?,?)",
                       (now-600, future-60, 1200, 3., 3., 5.))
    await conn.commit()
    await usage._load_runs(future)
    assert len(usage._runs) == 1
    if not future_runs:
        await usage._load_runs(now)
    usage.cache = [(now-120, 48., du.dt_.OBSERVED)]
    usage.profile_ts = usage.schedule_ts = future
    usage.profile = {"ready":True}
    c.dhw_schedule = {"learned_kw":8.}
    monkeypatch.setattr(du, "time", SimpleNamespace(time=lambda: now))
    for obj, attr in [(usage, "async_sample"), (usage.room, "async_update"),
                      (usage.one_off, "async_tick"), (usage.week.once, "async_tick"),
                      (usage.follow, "async_tick"), (usage.sources, "async_update"),
                      (usage.repair, "async_run"), (usage, "_maybe_backfill"), (usage.prefill, "async_run")]:
        monkeypatch.setattr(obj, attr, AsyncMock(return_value=False))
    judge = AsyncMock()
    learn = AsyncMock()
    monkeypatch.setattr(usage, "async_judge_schedule", judge)
    monkeypatch.setattr(usage, "async_learn", learn)
    monkeypatch.setattr(usage, "_readvise", AsyncMock())
    await usage._on_interval()
    assert usage._runs_ts == now and usage._runs == []
    judge.assert_awaited_once()
    learn.assert_awaited_once()


async def test_rollback_after_schedule_refit_preserves_earlier_profile(hass: HomeAssistant) -> None:
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    usage = c.dhw_tank
    now = time.time()
    usage.cache = [(now - 120, 48., du.dt_.OBSERVED)]
    usage.profile_ts = now - 60
    profile = usage.profile
    usage.schedule_ts = now + 60
    usage.advice = await usage.async_advise(now + 60, usage.cache)
    assert usage.advice["as_of"] > now
    usage.refresh(now)
    assert usage.profile is profile and usage.profile_ts == now - 60
    assert usage.advice == {} and usage._advised_with is None
    assert usage.schedule_ts == 0.
    await usage._readvise(now)
    assert usage.advice["as_of"] == now
