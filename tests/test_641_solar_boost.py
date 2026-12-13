"""#641 PR 4: the Solar boost's live decision, outcome scoring, adaptive
size, advice score, arbitration with the other blueprints, readiness and
the live flag the blueprint reads; the planner scores the boosts the
control tracker recorded."""
from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import solar_planner as spl
from custom_components.daikin_cycle_ml.engine import advice as adv
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.engine import readiness as rd
from custom_components.daikin_cycle_ml.engine import solar_boost as sb
from custom_components.daikin_cycle_ml.engine import solar_plan as sp
from homeassistant.core import HomeAssistant
from tests.test_639_savings import _now, _with_history
from tests.test_641_solar_plan import _hourly_fake, _setup_energy

H = 3600.0
UTC = dt.timezone.utc
PLAN = {"ok": True, "start": 10 * H, "end": 14 * H, "extra_k": 0.8, "boost_kwh": 2.0, "heat_kwh": 8.0,
        "window_spare_kwh": 5.5}


def test_decide() -> None:
    assert sb.decide(None, now=0.0, defrost=False) == {"want": False, "reason": "no_plan", "boost": None}
    assert sb.decide({"ok": False, "reason": "no_spare"}, now=0.0, defrost=False)["reason"] == "no_spare"
    early = sb.decide(PLAN, now=9 * H, defrost=False)
    assert early["reason"] == "not_yet" and early["boost"]["minutes"] == 240
    on = sb.decide(PLAN, now=11 * H, defrost=False, size_factor=0.5, lang="nl")
    assert on["want"] and on["reason"] is None and on["boost"]["boost_kwh"] == 1.0 and on["boost"]["extra_k"] == 0.4
    assert on["boost"]["text"] == "Zonneboost: +0.4 K, 5.5 kWh zon over tot 14:00." and on["boost"]["minutes"] == 180
    assert sb.decide(PLAN, now=11 * H, defrost=True)["reason"] == "defrost"
    assert sb.decide(PLAN, now=14 * H, defrost=False)["reason"] == "done"
    assert "until 14:00" in sb.decide(PLAN, now=11 * H, defrost=False, lang="xx")["boost"]["text"]


def test_windows_score_and_size() -> None:
    acts = [{"ts": 10 * H, "kind": "hold"}, {"ts": 10.5 * H, "kind": "hold"}, {"ts": 12 * H, "kind": "release"},
            {"ts": 13 * H, "kind": "release"}, {"ts": 20 * H, "kind": "step"}, {"ts": 30 * H, "kind": "hold"}]
    assert sb.windows(acts, 31 * H) == [(10 * H, 12 * H)]              # the open one is still running
    assert sb.windows(acts, 40 * H) == [(10 * H, 12 * H), (30 * H, 30 * H + sb.MAX_HOLD_S)]
    rows = {h * H: {"hp": 1.0, "hp_green": 0.75 if h < 12 else 0.0} for h in range(8, 20)}
    res = sb.score(10 * H + 600, 12 * H, rows, lambda h: 0.6)
    assert res["hp_kwh"] == 2.0 and res["green_kwh"] == 1.5 and res["green_pct"] == 75.0
    assert res["after_kwh"] == 6.0 and res["normal_after_kwh"] == pytest.approx(3.6) and res["payback_kwh"] == -2.4
    assert sb.score(17 * H, 18 * H, rows, lambda h: 0.6) is None              # the evening is not over
    idle = {h * H: {"hp": 0.0, "hp_green": 0.0} for h in range(0, 10)}
    assert sb.score(1 * H, 2 * H, idle, lambda h: 0.0)["green_pct"] is None
    boosts: list[dict[str, Any]] = []
    assert sb.remember(boosts, res) and not sb.remember(boosts, dict(res))
    assert sb.size_factor(boosts) == 1.0
    for k in range(1, 4):
        sb.remember(boosts, {**res, "start": res["start"] + k * 86400.0, "green_pct": 40.0})
    assert sb.size_factor(boosts) == 0.5                                       # median 40 % / 80 %
    for k in range(4, 40):
        sb.remember(boosts, {**res, "start": res["start"] + k * 86400.0, "green_pct": 100.0})
    assert len(boosts) == sb.KEEP_BOOSTS and sb.size_factor(boosts) == 1.0


def test_advice_outcome_and_export() -> None:
    rows = sb.keep_export([[0.0, 9.0]], {10 * H: 1.0, 11 * H: 0.4}, 12 * H)
    assert rows == [[0.0, 9.0], [10 * H, 1.0], [11 * H, 0.4]]
    assert sb.keep_export(rows, {}, 10 * 86400.0) == []
    state = {"solar_export": rows}
    rec = {"slot_ts": 10 * H, "check_ts": 12 * H, "expected": {"kwh": 2.0}}
    assert sb.advice_outcome(rec, state) == {"right": True, "export_kwh": 1.4}
    assert sb.advice_outcome({**rec, "expected": {"kwh": 3.0}}, state)["right"] is False
    assert sb.advice_outcome({**rec, "check_ts": 13 * H}, state) is None       # the last hour is not in yet
    assert sb.advice_outcome({**rec, "slot_ts": None}, state) is None
    assert sb.advice_outcome({**rec, "expected": {}}, state) is None
    assert sb.advice_outcome({**rec, "slot_ts": 50 * H, "check_ts": 51 * H}, state) is None
    # the advice engine scores the role with it
    st: dict[str, Any] = {"solar_export": rows}
    adv.record(st, now=9 * H, automation="automation.sb", blueprint="solar_boost", role="solar_boost",
               data={"action": "Solar boost 10:00-12:00", "expires_h": 3, "expected_kwh": 1.0,
                     "slot_ts": 10 * H, "check_ts": 12 * H})
    assert adv.settle(st, 13 * H) == 2 and st["advice"][0]["outcome"]["right"] is True


def test_arbitration_readiness_and_roles() -> None:
    assert ct.BLUEPRINT_ROLES["solar_boost"] == "solar_boost" and ct.conflicts("solar_boost", "solar_boost")
    # #683: arbitration on one heat pump (entry) and a hold Home Assistant confirmed on the boost's target
    def one(bp: str, since: int, target: str) -> dict[str, Any]:
        return {"blueprint": bp, "enabled": True, "since": since, "entry_id": "e1", "target": target,
                "targets": {target}, "target_changed_ts": 100.0 if target == "switch.boost" else None}
    inst = {"automation.trim": one("damped_lwt_comfort_trim", 1, "number.offset"),
            "automation.guard": one("mild_weather_turnover_guard", 2, "select.quiet"),
            "automation.dhw": one("smart_hot_water", 3, "switch.boost"),
            "automation.sb": one("solar_boost", 4, "switch.boost")}
    boosting = {"automation.sb": {"hold": {"entity": "switch.boost", "changed_ts": 100.0}}}
    arb = ct.arbitrate(inst, boosting)
    assert {a for a, r in arb.items() if r["reason"] == "deferred"} == {"automation.trim", "automation.guard",
                                                                        "automation.dhw"}
    assert arb["automation.sb"]["allowed"]
    done = ct.arbitrate(inst, {"automation.sb": {}})               # released: nothing held
    assert all(r["allowed"] for r in done.values())
    f = rd.facts(heat_loss=None, room_sensor=None, controls={"onecta": {"lwt_offset": "number.x"}},
                 energy_lines={"solar": {"forecast_entries": ["e"]}}, history_days=20)
    chk = rd.checklist("solar_boost", f)
    assert chk["complete"] and "solar_boost" in rd.GATED
    assert rd.checklist("solar_boost", {**f, "pv_forecast": False})["missing"] == ["pv_forecast"]


class _Snap:
    attrs = {"Defrost operation": "ON"}
    state = "running"
    mode = "heating"
    cycle_start_ts = 0.0
    stooklijn_advies: dict[str, Any] = {}


async def test_live_flag_and_scored_boosts(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    _setup_energy(c)
    now = _now() - 4 * H
    c.solar_plan = {"plan": {**PLAN, "start": now - 60, "end": now + 3 * H}, "size_factor": 0.75, "soc": 64.0}
    flags = bs.live_flags(_Snap(), c)
    assert flags["solar_boost"]["reason"] in ("defrost", "done", "not_yet") and flags["solar_boost"]["soc"] == 64.0
    assert flags["solar_boost"]["boost"]["size_factor"] == 0.75
    c.solar_plan = None
    assert bs.live_flags(_Snap(), c)["solar_boost"]["reason"] == "no_plan"
    # a boost the tracker recorded yesterday 10-12 h is scored from the meters
    monkeypatch.setattr(es, "_hourly", _hourly_fake(2.0))

    async def no_forecast(hass: HomeAssistant, coordinator: Any) -> dict[float, float]:
        return {}
    monkeypatch.setattr(pb, "solar", no_forecast)
    day = now - now % 86400.0 - 86400.0
    t0 = next(day + k * H for k in range(24) if dt.datetime.fromtimestamp(day + k * H).hour == 10)
    tracker = c.control
    tracker.state.setdefault("controllers", {})["automation.sb"] = {
        "role": "solar_boost", "actions": [{"ts": t0, "kind": "hold"}, {"ts": t0 + 2 * H, "kind": "release"},
                                           {"ts": now - 2 * H, "kind": "hold"},       # its evening is not over yet
                                           {"ts": now - H, "kind": "release"}]}
    res = await spl.async_refresh(hass, c, now=now)
    assert res["reason"] == "no_forecast" and len(res["boosts"]) == 1 and res["size_factor"] == 1.0
    b = res["boosts"][0]
    assert b["hp_kwh"] == 1.0 and b["green_kwh"] > 0 and b["green_pct"] is not None
    assert tracker.state["solar_export"] and spl.diagnostics(c)["boosts"] == 1
    stored = await c.db.async_get_model_state(spl.STATE_KEY)
    assert sp.restore(stored)["boosts"][0]["start"] == t0
    # without a tracker the boosts stay as they are
    c.control = None
    assert spl.score_boosts(c, {"boosts": []}, [], {}, now, UTC) == 1.0
