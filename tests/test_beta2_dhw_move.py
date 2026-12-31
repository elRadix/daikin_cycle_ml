"""beta.2 (#642): Smart hot water move mode. The reheat of the Onecta
schedule moves to the better hour (one run) and the original is written
back after it; the hot-water target goes to the plan's temperature on the
Onecta water heater, else the ESPAltherma target.

Data: prod-1's Onecta schedule response (Comfort 11:00-15:00 Mon-Sat,
Sunday off; diagnostics 2026-12-13), the ESPAltherma v2 hot-water target
and an Onecta water heater whose setpoint cannot be set (state pastes)."""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import control as ctl_mod
from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import control_hold as ch
from custom_components.daikin_cycle_ml.engine import dhw_boost as db
from custom_components.daikin_cycle_ml.engine import dhw_move as dm
from custom_components.daikin_cycle_ml.engine import dhw_schedule as dsch
from homeassistant.core import HomeAssistant
from tests.test_574_blueprints import DCM, HASS, _automation_attrs, _run, _setup, _stop

FIX = Path(__file__).parent / "fixtures" / "states"
RAW = json.loads((FIX / "onecta_dhw_schedule_prod1.json").read_text())["response"]
ESP = json.loads((FIX / "espaltherma_v2_hot_water_target.json").read_text())
HEATER = json.loads((FIX / "onecta_water_heater.json").read_text())
ENT = "water_heater.water_heater"
SID = "scheduleHeatingMode1"
H = 3600.0
DAY = 86400.0
MODEL = {"a": 2.5, "b": 0.06, "t_min": -3.0, "t_max": 10.0, "runs": 12}


@pytest.fixture
def manual_blueprint_time(freezer: Any) -> None:
    """Keep the live /2-minute trigger from racing a manual test trigger."""
    freezer.move_to("2026-12-14 14:01:00+00:00")


def _monday(raw: Any) -> dict[str, Any]:
    return raw[ENT]["schedules"]["heating"][SID]["actions"]["monday"]


# ---------- the schedule edit ----------

def test_move_later_and_earlier_keeps_length_and_the_rest() -> None:
    sch = dm.entity_schedules(RAW)
    assert sch is not None and sch[0] == ENT
    later, why, info = dm.moved(sch[1], mode="heating", sched_id=SID, weekday="monday", from_s=11 * 3600, to_s=13 * 3600)
    assert why is None and info["new_end_s"] == 17 * 3600
    acts = later["heating"][SID]["actions"]
    assert acts["monday"] == {"00:00:00": {"domesticHotWaterTemperature": "turn_off"},
                              "13:00:00": {"domesticHotWaterTemperature": "comfort"},
                              "17:00:00": {"domesticHotWaterTemperature": "turn_off"}}
    assert acts["tuesday"] == _monday(RAW)                         # other days as they were
    assert later["heating"][SID]["name"] == RAW[ENT]["schedules"]["heating"][SID]["name"]
    assert _monday(RAW)["11:00:00"]                                # the response itself is untouched
    earlier, why, _ = dm.moved(sch[1], mode="heating", sched_id=SID, weekday="monday", from_s=11 * 3600, to_s=9 * 3600)
    assert why is None and list(earlier["heating"][SID]["actions"]["monday"]) == ["00:00:00", "09:00:00", "13:00:00"]


def test_move_refused_when_it_cannot_be_one_block() -> None:
    sch = dm.entity_schedules(RAW)[1]
    kw = {"mode": "heating", "sched_id": SID, "from_s": 11 * 3600}
    assert dm.moved(sch, weekday="sunday", to_s=13 * 3600, **kw)[1] == "no_block"     # Sunday is off
    assert dm.moved(sch, weekday="monday", to_s=0, **kw)[1] == "overlap"              # onto 00:00
    assert dm.moved(sch, weekday="monday", to_s=21 * 3600, **kw)[1] == "overlap"      # past midnight
    assert dm.moved(sch, weekday="monday", to_s=13 * 3600, mode="heating", sched_id="nope", from_s=11 * 3600)[1] == "no_block"
    ro = copy.deepcopy(sch)
    ro["heating"][SID]["meta"]["isReadOnly"] = True
    assert dm.moved(ro, weekday="monday", to_s=13 * 3600, **kw)[1] == "read_only"
    gone = copy.deepcopy(sch)
    del gone["heating"][SID]["actions"]["monday"]
    assert dm.moved(gone, weekday="monday", to_s=13 * 3600, **kw)[1] == "no_block"
    open_end = copy.deepcopy(sch)
    del open_end["heating"][SID]["actions"]["monday"]["15:00:00"]                   # comfort until midnight
    assert dm.moved(open_end, weekday="monday", to_s=13 * 3600, **kw)[1] == "no_block"
    assert dm.entity_schedules(None) is None and dm.entity_schedules({"x": 1}) is None
    assert dm.block({"10:00": {"t": 45}, "bad": {}, "12:00": {"t": 50}}, 12 * 3600) == ("12:00", None, None, 36000)


# ---------- the live decision ----------

def _boost(day: float, start_h: float, reheat_h: float = 11.0) -> dict[str, Any]:
    return {"start_ts": day + start_h * H, "reheat_ts": day + reheat_h * H, "weekday": "monday",
            "target_c": 51.0, "minutes": 60, "text": "move"}


def test_decide_move_hold_restore_cancel_and_change() -> None:
    day = 1_000_000 * DAY                                           # a Monday midnight in this test
    kw = {"raw": RAW, "mode": "heating", "sched_id": SID, "day_start": day}
    b = _boost(day, 13.0)
    now = day + 8 * H
    res = dm.decide(now=now, read_ts=now - 60, boost=b, held=None, **kw)
    assert res["want"] == "move" and res["entity"] == ENT and res["key"] == f"{ENT}#schedule"
    mv = res["move"]
    assert (mv["from"], mv["to"], mv["end"], mv["until_ts"]) == ("11:00", "13:00", "17:00", day + 17 * H)
    assert mv["schedules"]["heating"][SID]["actions"]["monday"] == _monday(RAW)      # the original to put back
    assert dm.decide(now=now, read_ts=now - 7200, boost=b, held=None, **kw)["reason"] == "stale_read"
    assert dm.decide(now=day + 12.95 * H, read_ts=now, boost=b, held=None, **kw)["reason"] == "too_late"
    assert dm.decide(now=now, read_ts=now, boost=None, held=None, **kw)["reason"] == "no_plan"
    assert dm.decide(now=now, read_ts=now, boost={**b, "weekday": "x"}, held=None, **kw)["reason"] == "no_plan"
    assert dm.decide(now=now, read_ts=now, boost=b, held=None, **{**kw, "raw": None})["reason"] == "no_onecta"
    assert dm.decide(now=now, read_ts=now, boost={**b, "reheat_ts": day + 10 * H}, held=None, **kw)["reason"] == "no_block"
    held = {"normal": mv, "since": now, "ts": now}
    moved_raw = {ENT: {"schedules": res["schedules"]}}
    kw_moved = {**kw, "raw": moved_raw}
    # held: nothing to do while it runs, even when the plan shifts the slot
    assert dm.decide(now=day + 14 * H, read_ts=now, boost={**b, "start_ts": day + 14 * H}, held=held, **kw_moved)["reason"] == "held"
    # the original block has ended: put it back
    back = dm.decide(now=day + 17 * H, read_ts=day + 16 * H, boost=None, held=held, **kw_moved)
    assert back["want"] == "restore" and back["restore"] == mv["schedules"] and back["move"]["to"] == "13:00"
    # the plan dropped the move before it started: put it back
    assert dm.decide(now=day + 9 * H, read_ts=now, boost=None, held=held, **kw_moved)["reason"] == "cancelled"
    # someone changed Monday in the Onecta app (read after the move): theirs, nothing written
    theirs = copy.deepcopy(moved_raw)
    theirs[ENT]["schedules"]["heating"][SID]["actions"]["monday"]["13:00:00"] = {"domesticHotWaterTemperature": "eco"}
    assert dm.decide(now=day + 14 * H, read_ts=day + 13.5 * H, boost=b, held=held, **{**kw, "raw": theirs})["want"] == "drop"
    # the same schedule read back with other metadata or HH:MM keys is not a change
    same = copy.deepcopy(moved_raw)
    acts = same[ENT]["schedules"]["heating"][SID]
    acts["meta"]["extra"] = 1
    acts["actions"]["monday"] = {k[:5]: v for k, v in acts["actions"]["monday"].items()}
    assert dm.decide(now=day + 14 * H, read_ts=day + 13.5 * H, boost=b, held=held, **{**kw, "raw": same})["reason"] == "held"
    assert dm.signature({}, SID, "monday") is None


# ---------- the plan: later is allowed, temperature from the standing loss ----------

def _t_warm_afternoon(ts: float) -> float:
    return 9.0 if 13 <= int(ts % DAY // H) <= 15 else 1.0


def test_move_plan_goes_later_boost_plan_only_earlier() -> None:
    items = [{"weekday": "monday", "time_s": 11 * 3600}]
    days = [(0.0, "monday"), (DAY, "tuesday")]
    kw = {"days": days, "now": 7 * H, "t_at": _t_warm_afternoon, "model": MODEL, "kwh_heat": 4.0,
          "setpoint_c": 48.0, "loss_k_per_h": 0.6, "max_c": 51.0}
    mv = db.plan(items, move=True, **kw)["boost"]
    assert mv["kind"] == "move" and mv["start"] == "13:00" and mv["weekday"] == "monday"
    assert mv["target_c"] == 48.0                        # later than the reheat: no extra loss to cover
    assert "one run" in mv["text"]
    bo = db.plan(items, **kw)
    assert bo["boost"] is None and bo["reason"] == "no_gain"   # a boost must end before 11:00: no warmer hour
    early = db.plan(items, move=True, **{**kw, "t_at": lambda ts: 9.0 if int(ts % DAY // H) == 9 else 1.0})["boost"]
    assert early["start"] == "09:00" and early["target_c"] == 50.0   # 48 + 0.6 K/h x 2 h, up
    assert db.target_temp(None, 1.0, 2.0, 60.0) is None
    assert db.target_temp(63.0, 1.0, 0.0, 60.0) == 60.0
    assert db.target_temp(53.0, 0.5, 1.0, 52.0) == 52.0
    assert db.target_temp(55.0, 3.0, 4.0, 60.0) == 60.0 and db.target_temp(48.0, None, 3.0, None) == 48.0
    # a move stays on the reheat's own day and needs 15 minutes to write the schedule
    late = [{"weekday": "monday", "time_s": 16 * 3600}]
    assert db.plan(late, move=True, **{**kw, "now": 12.9 * H})["boost"]["start"] == "13:30"   # 13:00 is too close
    assert db.plan(items, move=True, **{**kw, "now": 12.9 * H})["reason"] == "no_reheats"   # 11:00 has passed


# ---------- the fail-safe puts a moved schedule back ----------

def test_restore_call_and_view_of_a_held_schedule() -> None:
    normal = {"schedules": {"heating": {SID: {}}}, "from": "11:00", "to": "13:00", "weekday": "monday",
              "until_ts": 5.0, "start_ts": 1.0}
    assert ch.restore_call(f"{ENT}#schedule", normal) == (
        "daikin_onecta", "set_schedule_data", {"entity_id": ENT, "schedules": {"heating": {SID: {}}}})
    assert ch.restore_call(f"{ENT}#schedule", "11:00") is None
    state: dict[str, Any] = {}
    assert ch.register(state, now=0.0, automation="automation.shw", blueprint="smart_hot_water", kind="hold",
                       entity=f"{ENT}#schedule", old="11:00", new="13:00", restore=normal) == "held"
    row = ch.view(state, 10.0)["held"][0]
    assert row["normal"] == {"weekday": "monday", "from": "11:00", "to": "13:00", "until_ts": 5.0}
    assert ch.normalize(state["held"])[f"{ENT}#schedule"]["normal"] == normal


async def test_failsafe_writes_the_original_schedule(hass: HomeAssistant) -> None:
    calls: list[dict[str, Any]] = []

    async def handler(call: Any) -> None:
        calls.append(dict(call.data))

    hass.services.async_register("daikin_onecta", "set_schedule_data", handler)
    orig = {"heating": RAW[ENT]["schedules"]["heating"]}
    state: dict[str, Any] = {}
    ch.register(state, now=0.0, automation="automation.shw", blueprint="smart_hot_water", kind="hold",
                entity=f"{ENT}#schedule", old="11:00", new="13:00",
                restore={"schedules": orig, "from": "11:00", "to": "13:00"})
    out = await ctl_mod.async_restore(hass, state, [f"{ENT}#schedule"], "disabled")
    assert out and out[0]["ok"] is True and not state["held"]
    assert calls == [{"entity_id": ENT, "schedules": orig}]


# ---------- the integration: plan from the original, live decision ----------

async def test_usage_plans_from_the_original_and_decides(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
                                                         freezer: Any) -> None:
    from tests.test_574_blueprint_support import _setup as _entry

    freezer.move_to("2026-12-14 14:00:00+00:00")         # a Monday, 06:00 local (US/Pacific in tests)
    entry = await _entry(hass)
    c = entry.runtime_data
    usage = c.dhw_tank
    now = time.time()

    async def cycles(conn: Any, since: float, *, until: float | None = None) -> list[dict[str, Any]]:
        assert until is not None
        return [{"start_ts": now - (i + 1) * DAY, "kwh": 2.5, "cop": 2.0 + (i % 2), "outdoor": -2.0 + (i % 2) * 10}
                for i in range(10)]

    async def read() -> Any:
        return RAW

    monkeypatch.setattr(du.ds, "dhw_cycles", cycles)
    monkeypatch.setattr(usage, "_read_onecta", read)
    rows = []
    for h in range(-24, 72):
        ts = now + h * H
        local = du.dt_util.as_local(du.dt_util.utc_from_timestamp(ts)).hour
        rows.append({"ts": ts, "t": 9.0 if 13 <= local <= 15 else 1.0})
    c._weather = {"rows": rows}
    c.dhw_usage = {**(c.dhw_usage or {}), "standing_loss_k_per_h": 0.5, "hp_max_tank_c": 53.0}
    res = await usage.async_judge_schedule(now)
    # The unwrapped API alone cannot attest which schedule is active.
    assert usage.move_now(now, {}, False, {})["want"] is None
    monkeypatch.setattr(usage, "_selected_schedule", lambda: "User defined")
    res = await usage.async_judge_schedule(now)
    mp = res["move_plan"]["boost"]
    assert mp["kind"] == "move" and mp["reheat"] == "11:00" and mp["start"] == "13:00" and mp["weekday"] == "monday"
    assert res["current"]["name"] == "User defined"
    out = usage.move_now(now, {}, False, {})
    assert out["want"] == "move" and out["move"]["to"] == "13:00" and out["plan"]["start"] == "13:00"
    assert out["temp"]["want"] is False                   # nothing held yet
    # the blueprint wrote it: held; Onecta now returns the moved schedule
    held = {dm.key(ENT): {"normal": out["move"], "since": now, "ts": now, "automation": "automation.shw"}}
    c.control = type("C", (), {"state": {"held": held}})()
    moved_raw = {ENT: {"schedules": out["schedules"]}}

    async def read_moved() -> Any:
        return moved_raw

    monkeypatch.setattr(usage, "_read_onecta", read_moved)
    again = await usage.async_judge_schedule(now + 600)
    assert again["move_plan"]["boost"]["reheat"] == "11:00"            # planned from the original, not 13:00
    assert again["current"]["days"]["monday"][1] == {"time": "13:00", "action": "comfort"}   # the card shows it moved
    slot = out["move"]["start_ts"]
    live = usage.move_now(slot + 60, {"DHW tank temp. (R5T)": 30.0}, False, held)
    assert live["reason"] == "held" and live["temp"]["want"] is True and live["temp"]["target_c"] == mp["target_c"]
    assert usage.move_now(slot + 60, {"DHW tank temp. (R5T)": 60.0}, False, held)["temp"]["reason"] == "tank_hot"
    end = usage.move_now(out["move"]["until_ts"] + 1, {}, False, held)
    assert end["want"] == "restore" and end["restore"]["heating"][SID]["actions"]["monday"] == _monday(RAW)
    # a move an hour ahead with an old read: read Onecta again first
    usage.schedule_ts = now - 3 * H
    assert usage.move_due_soon(slot - 1800) is True and usage.move_due_soon(slot - 3 * H) is False
    c.dhw_schedule = None
    assert usage.move_due_soon(now) is False and usage.move_now(now, {}, False, {})["reason"] == "no_onecta"


# ---------- the blueprint ----------

ME = "automation.bp"
CTRL = "sensor.dcm_control"


def _bp_attrs(move: dict[str, Any] | None, controls: dict[str, Any]) -> dict[str, Any]:
    a = _automation_attrs(automation={"dhw_boost": None, "dhw_move": copy.deepcopy(move)})
    a["dhw_schedule_write"] = bs.split_schedule_write(a["automation"])      # as the cycle-state sensor does
    assert "actions" not in json.dumps(a["automation"])                      # no Daikin schedule in the recorded attribute
    a["controls"] = {"backends": [], "onecta": {}, "p1p2": {}, "espaltherma_v2": {}, **controls}
    a["entity_map"]["sensor"]["control"] = CTRL
    return a


async def _ctrl(hass: HomeAssistant, held: list[dict[str, Any]] | None = None) -> None:
    hass.states.async_set(CTRL, "ok", {"held": held or [], "advice": [], "act_gate": {ME: {"allowed": True}}})


def _move_attr(want: str | None, *, temp: bool = False, reason: str | None = None) -> dict[str, Any]:
    day = 1_000_000 * DAY
    res = dm.decide(now=day + 8 * H, raw=RAW, read_ts=day + 8 * H, mode="heating", sched_id=SID,
                    boost=_boost(day, 13.0), day_start=day, held=None)
    out = {**res, "want": want, "reason": reason, "temp": {"want": temp, "target_c": 54.0, "reason": None},
           "plan": {"start": "13:00", "reheat": "11:00", "text": "Move the 11:00 reheat to 13:00.", "saving_kwh": 0.4}}
    if want in ("restore", "drop"):
        out.update(active=True, restore=res["move"]["schedules"], schedules=None)
    return out


@pytest.mark.usefixtures("manual_blueprint_time")
@HASS
async def test_blueprint_moves_raises_the_target_and_puts_both_back(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(ENT, "heat_pump", HEATER["attributes"])          # Onecta online, setpoint not settable
    hass.states.async_set(ESP["entity_id"], ESP["state"], ESP["attributes"])
    controls = {"onecta": {"dhw": ENT}, "espaltherma_v2": {"dhw_target": ESP["entity_id"]}}
    calls = await _setup(hass, tmp_path, "smart_hot_water.yaml", {"run_mode": "act"},
                         _bp_attrs(_move_attr("move"), controls))
    await _run(hass)
    assert not calls["daikin_onecta.set_schedule_data"]                    # no readiness sensor yet
    await _ctrl(hass)
    await _run(hass)
    w = calls["daikin_onecta.set_schedule_data"]
    assert len(w) == 1 and w[0].data["entity_id"] == [ENT]
    assert w[0].data["schedules"]["heating"][SID]["actions"]["monday"]["13:00:00"] == {"domesticHotWaterTemperature": "comfort"}
    rep = [dict(x.data) for x in calls["daikin_cycle_ml.report_action"]]
    assert rep[-1]["kind"] == "hold" and rep[-1]["entity"] == f"{ENT}#schedule"
    assert (rep[-1]["old"], rep[-1]["new"]) == ("11:00", "13:00")
    assert rep[-1]["restore"]["schedules"]["heating"][SID]["actions"]["monday"] == _monday(RAW)
    assert not calls["number.set_value"] and not calls["water_heater.set_temperature"]
    # the moved reheat runs: the Onecta setpoint cannot be set, so the ESPAltherma target goes to 54
    hass.states.async_set(DCM, "running", _bp_attrs(_move_attr(None, temp=True, reason="held"), controls))
    await _run(hass)
    assert [x.data["value"] for x in calls["number.set_value"]] == [54.0]
    assert not calls["water_heater.set_temperature"]
    t_rep = [dict(x.data) for x in calls["daikin_cycle_ml.report_action"]][-1]
    assert t_rep["entity"] == ESP["entity_id"] and t_rep["restore"] == 51.0 and t_rep["new"] == 54.0
    # held: re-sent (ESPAltherma lets a held target go); then the tank is hot: back to 51
    await _ctrl(hass, held=[{"entity": ESP["entity_id"], "automation": ME, "blueprint": "smart_hot_water",
                            "kind": "hold", "normal": 51.0, "value": 54.0}])
    hass.states.async_set(ESP["entity_id"], "54", ESP["attributes"])
    await _run(hass)
    assert [x.data["value"] for x in calls["number.set_value"]] == [54.0, 54.0]
    hass.states.async_set(DCM, "running", _bp_attrs(_move_attr(None, temp=False, reason="held"), controls))
    await _run(hass)
    assert [x.data["value"] for x in calls["number.set_value"]][-1] == 51.0
    # the original block has ended: the schedule goes back even without a readiness sensor
    hass.states.async_remove(CTRL)
    hass.states.async_set(DCM, "running", _bp_attrs(_move_attr("restore", reason="ended"), controls))
    await _run(hass)
    assert len(w) == 2
    back = w[-1].data["schedules"]
    assert back["heating"][SID]["actions"]["monday"] == _monday(RAW)
    releases = [x.data for x in calls["daikin_cycle_ml.report_action"]
                if x.data["kind"] == "release" and x.data["entity"] == f"{ENT}#schedule"]
    assert len(releases) == 1 and "ended" in releases[0]["reason"]
    await _stop(hass)


@pytest.mark.usefixtures("manual_blueprint_time")
@HASS
async def test_blueprint_onecta_setpoint_advise_and_drop(hass: HomeAssistant, tmp_path: Path) -> None:
    settable = {**HEATER["attributes"], "supported_features": 11}          # target temperature supported
    hass.states.async_set(ENT, "heat_pump", settable)
    hass.states.async_set(ESP["entity_id"], ESP["state"], ESP["attributes"])
    await _ctrl(hass)
    controls = {"onecta": {"dhw": ENT}, "espaltherma_v2": {"dhw_target": ESP["entity_id"]}}
    calls = await _setup(hass, tmp_path, "smart_hot_water.yaml", {"run_mode": "act"},
                         _bp_attrs(_move_attr(None, temp=True, reason="held"), controls))
    await _run(hass)
    assert [x.data["temperature"] for x in calls["water_heater.set_temperature"]] == [54.0]   # Onecta first
    assert not calls["number.set_value"]
    # someone changed the moved schedule in the app: released, nothing written
    hass.states.async_set(DCM, "running", _bp_attrs(_move_attr("drop", reason="changed"), controls))
    await _run(hass)
    assert not calls["daikin_onecta.set_schedule_data"]
    rel = [dict(x.data) for x in calls["daikin_cycle_ml.report_action"]][-1]
    assert rel["kind"] == "release" and "Onecta app" in rel["reason"]
    await _stop(hass)


@pytest.mark.usefixtures("manual_blueprint_time")
@HASS
async def test_blueprint_onecta_down_never_moves(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(ENT, "unavailable", {})
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, "smart_hot_water.yaml", {"run_mode": "act"},
                         _bp_attrs(_move_attr("move"), {"onecta": {"dhw": ENT}}))
    await _run(hass)
    assert not calls["daikin_onecta.set_schedule_data"]                    # Onecta down: the schedule stays
    await _stop(hass)


@pytest.mark.usefixtures("manual_blueprint_time")
@HASS
async def test_blueprint_advise_writes_nothing(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.states.async_set(ENT, "heat_pump", HEATER["attributes"])
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, "smart_hot_water.yaml", {"run_mode": "advise"},
                         _bp_attrs(_move_attr("move"), {"onecta": {"dhw": ENT}}))
    await _run(hass)
    assert not calls["daikin_onecta.set_schedule_data"]
    adv = [dict(x.data) for x in calls["daikin_cycle_ml.report_action"]]
    assert adv and adv[-1]["kind"] == "advice" and adv[-1]["action"] == "Move the 11:00 hot-water reheat to 13:00"
    assert "one run" in adv[-1]["comfort"]
    await _stop(hass)


def test_schedule_card_reheats_unchanged() -> None:
    assert [r["time_s"] for r in dsch.reheats(dsch.parse_onecta(RAW)) if r["weekday"] == "monday"] == [11 * 3600]


@pytest.mark.parametrize(("run_mode", "allowed", "blocked", "expected"), [
    ("act", False, False, []), ("act", True, True, []),
    ("act", True, False, [54.0]), ("advise", True, False, []),
])
@pytest.mark.usefixtures("manual_blueprint_time")
@HASS
async def test_watchdog_only_refreshes_owned_value_in_act(
    hass: HomeAssistant, tmp_path: Path, run_mode: str, allowed: bool, blocked: bool, expected: list[float],
) -> None:
    e = ESP["entity_id"]
    hass.states.async_set(e, "54", ESP["attributes"])
    hold = {"entity": e, "automation": ME, "blueprint": "smart_hot_water", "kind": "hold", "normal": 51.0, "value": 54.0}
    controls = {"espaltherma_v2": {"dhw_target": e}}
    move = _move_attr(None, temp=True, reason="held")
    move["temp"]["target_c"] = 58.0
    attrs = _bp_attrs(move, controls)
    attrs["automation"]["blocked"] = [ME] if blocked else []
    hass.states.async_set(CTRL, "ok", {"held": [hold], "act_gate": {ME: {"allowed": allowed}}})
    calls = await _setup(hass, tmp_path, "smart_hot_water.yaml", {"run_mode": run_mode}, attrs)
    await _run(hass)
    assert [x.data["value"] for x in calls["number.set_value"]] == expected
    await _stop(hass)


@pytest.mark.parametrize("initial", ["esp", "onecta"])
@pytest.mark.usefixtures("manual_blueprint_time")
@HASS
async def test_secondary_target_hold_stays_with_its_provider(hass: HomeAssistant, tmp_path: Path, initial: str) -> None:
    e = ESP["entity_id"]
    controls = {"onecta": {"dhw": ENT}, "espaltherma_v2": {"dhw_target": e}}
    onecta = {**HEATER["attributes"], "temperature": 51.0, "supported_features": 11}
    hass.states.async_set(e, "51", ESP["attributes"])
    hass.states.async_set(ENT, "heat_pump" if initial == "onecta" else "unavailable", onecta)
    await _ctrl(hass)
    calls = await _setup(hass, tmp_path, "smart_hot_water.yaml", {"run_mode": "act"},
                         _bp_attrs(_move_attr(None, temp=True, reason="held"), controls))
    await _run(hass)
    entity = ENT if initial == "onecta" else e
    esp_calls, onecta_calls = calls["number.set_value"], calls["water_heater.set_temperature"]
    assert len(esp_calls) == (initial == "esp") and len(onecta_calls) == (initial == "onecta")
    await _ctrl(hass, held=[{"entity": entity, "automation": ME, "blueprint": "smart_hot_water",
                            "kind": "hold", "normal": 51.0, "value": 54.0}])
    hass.states.async_set(ENT, "unavailable" if initial == "onecta" else "heat_pump", onecta)
    await _run(hass)
    assert len(esp_calls) == (2 if initial == "esp" else 0)
    assert len(onecta_calls) == (1 if initial == "onecta" else 0)
    hass.states.async_set(DCM, "running", _bp_attrs(_move_attr(None, temp=False, reason="held"), controls))
    await _run(hass)
    if initial == "onecta":
        assert len(onecta_calls) == 1       # don't call the offline heater or switch to ESP
        hass.states.async_set(ENT, "heat_pump", onecta)
        await _run(hass)
        assert [x.data["temperature"] for x in onecta_calls] == [54.0, 51.0]
        assert not esp_calls
    else:
        assert [x.data["value"] for x in esp_calls] == [54.0, 54.0, 51.0]
        assert not onecta_calls
    await _stop(hass)
