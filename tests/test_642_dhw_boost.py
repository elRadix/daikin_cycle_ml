"""#642 PR 2: the hot-water boost plan, the live decision, the controls it
finds and how its advice is scored."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import backtest_runner, blueprint_support as bs
from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import advice as adv
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.engine import dhw_boost as db
from custom_components.daikin_cycle_ml.engine import dhw_schedule as dsch
from custom_components.daikin_cycle_ml.engine import readiness as rd
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from tests.test_574_blueprint_support import _setup

FIX = Path(__file__).parent / "fixtures"
DAY = 86400.0
H = 3600.0
# a cold night (-2 °C) and a mild afternoon (8 °C, 13:00-15:00)
MODEL = {"a": 2.5, "b": 0.06, "t_min": -3.0, "t_max": 10.0, "runs": 12}


def t_at(ts: float) -> float | None:
    h = int(ts % DAY // H)
    return 8.0 if 13 <= h <= 15 else -2.0


DAYS = [(0.0, "monday"), (DAY, "tuesday")]


def test_plan_boosts_in_the_afternoon_before_the_night_reheat() -> None:
    items = [{"weekday": "daily", "time_s": 5 * 3600}]
    res = db.plan(items, days=DAYS, now=8 * H, t_at=t_at, model=MODEL, kwh_heat=2.5, lang="nl")
    b = res["boost"]
    assert res["reason"] is None
    assert b["start"] == "13:00" and b["start_ts"] == 13 * H and b["end_ts"] == 14 * H
    assert b["reheat"] == "05:00" and b["reheat_ts"] == DAY + 5 * H
    assert b["cop"] > b["reheat_cop"] + 0.5 and b["saving_kwh"] > 0.2
    assert b["text"].startswith("Warm water boosten om 13:00")
    # the slot running now still counts; a slot that ends before now does not
    assert db.plan(items, days=DAYS, now=13.25 * H, t_at=t_at, model=MODEL, kwh_heat=2.5)["boost"]["start"] == "13:00"
    later = db.plan(items, days=DAYS, now=16 * H, t_at=t_at, model=MODEL, kwh_heat=2.5)
    assert later == {"boost": None, "reason": "no_gain",       # only cold slots left before 05:00
                     "next_reheat": {"ts": DAY + 5 * H, "time": "05:00"}}   # #652: the tab names it anyway


def test_plan_reasons_and_the_reheat_before() -> None:
    items = [{"weekday": "daily", "time_s": 5 * 3600}]
    few = db.plan(items, days=DAYS, now=0.0, t_at=t_at, model=None, kwh_heat=2)
    assert few["reason"] == "few_runs" and few["next_reheat"] == {"ts": 5 * H, "time": "05:00"}
    assert db.plan([{"weekday": "sunday", "time_s": 0}], days=DAYS, now=0.0, t_at=t_at, model=MODEL,
                   kwh_heat=2) == {"boost": None, "reason": "no_reheats", "next_reheat": None}
    assert db.plan(items, days=DAYS, now=8 * H, t_at=lambda ts: 5.0, model=MODEL, kwh_heat=2)["reason"] == "no_gain"
    assert db.plan(items, days=DAYS, now=8 * H, t_at=lambda ts: None, model=MODEL, kwh_heat=2)["reason"] == "no_gain"
    # the forecast misses the afternoon: no slot, nothing planned
    gaps = db.plan(items, days=DAYS, now=8 * H, model=MODEL, kwh_heat=2,
                   t_at=lambda ts: -2.0 if int(ts % DAY // H) == 5 else None)
    assert gaps["reason"] == "no_gain"
    # a 16:00 reheat in between: the boost for 05:00 must come after it
    two = [{"weekday": "daily", "time_s": 5 * 3600}, {"weekday": "monday", "time_s": 16 * 3600}]
    res = db.plan(two, days=DAYS, now=8 * H, t_at=t_at, model=MODEL, kwh_heat=2.5)
    assert res["boost"]["reheat"] == "16:00" and res["boost"]["start"] == "13:00"
    res = db.plan(two, days=DAYS, now=16.5 * H, t_at=t_at, model=MODEL, kwh_heat=2.5)
    assert res["reason"] == "no_gain"                       # 13:00-15:00 lies before the 16:00 reheat
    assert db._sod(5.0, [(10.0, "monday")]) == -5.0        # before the first day start: that day


def test_decide_guards() -> None:
    plan = {"boost": {"start_ts": 100.0, "end_ts": 200.0, "text": "x"}}
    assert db.decide(None, now=0, tank_c=None, setpoint_c=None) == {"want": False, "reason": "no_plan", "boost": None}
    assert db.decide({"boost": None}, now=0, tank_c=None, setpoint_c=None)["reason"] == "no_plan"
    assert db.decide(plan, now=50, tank_c=30, setpoint_c=50)["reason"] == "not_yet"
    assert db.decide(plan, now=200, tank_c=30, setpoint_c=50)["reason"] == "done"
    assert db.decide(plan, now=150, tank_c=47, setpoint_c=50)["reason"] == "tank_hot"
    assert db.decide(plan, now=150, tank_c=30, setpoint_c=50, defrost=True)["reason"] == "defrost"
    ok = db.decide(plan, now=150, tank_c=46.9, setpoint_c=50)
    assert ok["want"] is True and ok["reason"] is None and ok["boost"]["text"] == "x"
    assert db.decide(plan, now=150, tank_c=None, setpoint_c=50)["want"] is True


def test_dhw_advice_is_scored_on_the_outdoor_temperature() -> None:
    state: dict[str, Any] = {}
    rec = adv.record(state, now=0.0, automation="automation.hw", blueprint="smart_hot_water", role="dhw",
                     data={"action": "Boost", "slot_ts": 13 * H, "check_ts": 29 * H, "expires_h": 30})
    assert rec["slot_ts"] == 13 * H and rec["check_ts"] == 29 * H
    for ts, out in ((13 * H, 8.0), (14 * H, 7.0), (29 * H, -2.0), (40 * H, None)):
        ct.record_room(state, ts, 20.0, 20.5, out)
    assert state["rooms"][0] == [13 * H, 20.0, 20.5, 8.0]
    assert adv._dhw_outcome(rec, state) == {"right": True, "gain_k": 9.5}
    assert adv.settle(state, 31 * H) == 2                  # expired, then scored
    assert rec["outcome"]["right"] is True
    warm = dict(rec, check_ts=14 * H)
    assert adv._dhw_outcome(warm, state)["right"] is False
    assert adv._dhw_outcome({"slot_ts": 13 * H}, state) is None
    assert adv._dhw_outcome({"slot_ts": 100 * H, "check_ts": 29 * H}, state) is None
    assert adv._dhw_outcome({"slot_ts": 13 * H, "check_ts": 100 * H}, state) is None
    old = {"rooms": [[13 * H, 20.0, 20.5]]}                 # samples from before #642 PR 2
    assert adv._dhw_outcome(rec, old) is None


def test_readiness_of_smart_hot_water() -> None:
    f = rd.facts(heat_loss=None, room_sensor=None, controls={"onecta": {"dhw": "water_heater.altherma"}},
                 energy_lines=None, history_days=30)
    check = rd.checklist("smart_hot_water", f)
    assert check is not None and check["complete"] and check["items"][0]["roles"] == ["dhw"]
    assert "smart_hot_water" in rd.GATED and ct.BLUEPRINT_ROLES["smart_hot_water"] == "dhw"


async def test_backtest_check_is_the_hot_water_cop_model(hass: HomeAssistant) -> None:
    entry = await _setup(hass)
    c = entry.runtime_data
    c.dhw_schedule = None
    assert backtest_runner.readiness(hass, c, {})["smart_hot_water"]["backtest"] is False
    c.dhw_schedule = {"cop_model": MODEL}
    assert backtest_runner.readiness(hass, c, {})["smart_hot_water"]["backtest"] is True


async def test_detects_the_hot_water_controls(hass: HomeAssistant) -> None:
    """Entity names from real installs: the P1/P2 bridge dump (EPRA12EAV3,
    prefix bridge0_) and the ESPAltherma v2 hot-water target (state paste)."""
    p1p2 = json.loads((FIX / "p1p2" / "epra12eav3_bridge0.json").read_text())["states"]
    esp = json.loads((FIX / "states" / "espaltherma_v2_hot_water_target.json").read_text())
    reg = er.async_get(hass)
    for eid in [e for e in p1p2 if "dhw_dhw" in e or e.endswith("lwt_deviation_heating")] + [esp["entity_id"]]:
        dom, obj = eid.split(".", 1)
        reg.async_get_or_create(dom, "mqtt", eid, suggested_object_id=obj)
    reg.async_get_or_create("switch", "mqtt", "pw", suggested_object_id="espaltherma_powerful_dhw")
    found = bs.detect_controls(hass)
    assert found["p1p2"]["dhw_boost"] == "switch.bridge0_dhw_dhw_boost"
    assert found["p1p2"]["dhw_setpoint"] == "climate.bridge0_dhw_dhw_setpoint"
    assert found["espaltherma_v2"] == {"dhw_target": "number.espaltherma_hot_water_target",
                                       "dhw_boost": "switch.espaltherma_powerful_dhw"}
    assert "lwt_target" not in found["espaltherma_v2"]       # a hot-water target is not a water target


async def test_boost_plan_and_live_decision(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, freezer: Any) -> None:
    # local noon (US/Pacific in tests): in the evening no daytime slot is left before the 05:00 reheat
    freezer.move_to("2026-12-10 20:00:00+00:00")
    entry = await _setup(hass)
    c = entry.runtime_data
    usage = c.dhw_tank
    now = time.time()
    tomorrow = du.dt_util.start_of_local_day(du.dt_util.utc_from_timestamp(now) + du.timedelta(days=1))
    runs = [{"start_ts": now - 14 * DAY + i * DAY, "kwh": 2.5, "cop": 2.0 + 0.1 * (i % 2) * 10,
             "outdoor": -2.0 + (i % 2) * 10} for i in range(10)]

    async def cycles(conn: Any, since: float, *, until: float | None = None) -> list[dict[str, Any]]:
        assert until is not None
        return runs

    monkeypatch.setattr(du.ds, "dhw_cycles", cycles)
    monkeypatch.setattr(dsch, "reheats", lambda parsed: [{"weekday": "daily", "time_s": 5 * 3600}])
    rows = []
    for h in range(-24, 72):
        ts = now + h * H
        local = du.dt_util.as_local(du.dt_util.utc_from_timestamp(ts)).hour
        rows.append({"ts": ts, "t": 9.0 if 9 <= local <= 20 else -3.0})
    c._weather = {"rows": rows}
    res = await usage.async_judge_schedule(now)
    plan = res["boost_plan"]
    assert plan["reason"] is None and plan["boost"]["reheat_ts"] <= tomorrow.timestamp() + 5 * H + 1
    start = plan["boost"]["start_ts"]
    usage.advice = {"setpoint_c": 50.0}
    hass_attrs = {"DHW tank temp. (R5T)": 30.0}
    assert usage.boost_now(start + 60, hass_attrs, False)["want"] is True
    assert usage.boost_now(start + 60, {"DHW tank temp. (R5T)": 48.0}, False)["reason"] == "tank_hot"
    assert usage.boost_now(start + 60, hass_attrs, True)["reason"] == "defrost"
    c.dhw_schedule = None
    assert usage.boost_now(start, hass_attrs, False)["reason"] == "no_plan"
    # live on the cycle-state sensor for the blueprint
    flags = bs.live_flags(c.data, c)
    assert flags["dhw_boost"]["reason"] == "no_plan"
    c.dhw_tank = None
    assert bs.live_flags(c.data, c)["dhw_boost"] is None
