"""#659: the comfort trim waits for the house, does not reverse early,
holds after hot water / defrost and damps itself after reversals.

The replay (R400) runs the prod-1 pattern of 2026-12-08 (fan coils, Onecta,
outdoor 0-2 °C, hot water 03:00-05:30) on a first-order house with a dead
time, calibrated to that day's steps and room averages: the old logic (fixed
1.5 h cooldown) steps up to +3, overshoots and reverses at least 4 times;
the new logic measures the house's response and reverses at most once.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.engine import trim_response as tr
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from tests.test_574_blueprint_support import _setup as _setup_entry
from tests.test_574_blueprints import DCM, HASS, TRIM, _automation_attrs, _run, _setup, _stop, _vals
from tests.test_574_control import _eid, _refresh

T0 = 1_800_000_000.0 - (1_800_000_000.0 % 86400)
CONTROL = "sensor.dcm_control"
OFFSET = "number.hp_leaving_water_offset"

# ---------- the house: dead time + first-order lag (prod-1, 2026-12-08) ----------
TARGET, DEADBAND, RANGE = 22.0, 0.3, 3
DEAD_H, TAU_H = 2.5, 2.5
DHW = (27.0, 29.5)                     # 03:00-05:30 on day 2 (h from T0)


def _house(new: bool, hours: float = 48.0) -> dict[str, Any]:
    """Run the trim every 10 min against the house model; ``new`` = #659 rules."""
    dt = 600.0
    room, off = 20.6, -3
    hist: list[tuple[float, int]] = []
    actions: list[dict[str, Any]] = []
    rooms: list[list[float]] = []
    state: dict[str, Any] = {}
    last_step = -1e18
    dhw_writes = 0
    for k in range(int(hours * 3600 / dt)):
        t = T0 + k * dt
        in_dhw = DHW[0] <= k * dt / 3600 < DHW[1]
        eff = next((o for ts, o in reversed(hist) if ts <= t - DEAD_H * 3600), -3)
        room += (21.3 + 0.35 * eff - (0.6 if in_dhw else 0.0) - room) * dt / (TAU_H * 3600)
        if k % 3 == 0:
            rooms.append([t, round(room, 2), TARGET])
        tr.note_pause(state, t, in_dhw)
        err = TARGET - room
        want = 1 if err > DEADBAND else (-1 if err < -DEADBAND else 0)
        if want == 0:
            continue
        lo, hi, cool = -RANGE, RANGE, 1.5
        if new:
            r = tr.response({"actions": actions}, rooms, t, state.get("trim_pause"))
            cool = max(cool, r["lag_h"] or 0)
            lo, hi = lo + r["damping_k"], hi - r["damping_k"]
            if r["hold_until"] is not None and t < r["hold_until"]:
                continue
            if r["last_sign"] * want < 0 and not r["reverse_ok"] and abs(err) <= 2 * DEADBAND:
                continue
        elif in_dhw:
            continue                      # both logics never step during hot water itself
        if t - last_step < cool * 3600:
            continue
        nxt = max(lo, min(hi, off + want))
        if nxt == off:
            continue
        dhw_writes += in_dhw
        actions.append({"ts": t, "kind": "step", "old": off, "new": nxt})
        off, last_step = nxt, t
        hist.append((t, off))
    signs = [s for _t, s in tr.steps(actions)]
    tail = [r for _t, r, _g in rooms[len(rooms) // 2:]]
    return {"reversals": sum(1 for i in range(1, len(signs)) if signs[i] != signs[i - 1]),
            "range": (min(a["new"] for a in actions), max(a["new"] for a in actions)),
            "writes": len(actions), "dhw_writes": dhw_writes,
            "out_of_band": sum(1 for r in tail if abs(r - TARGET) > DEADBAND) / len(tail),
            "lag": tr.lag_h(actions, rooms, T0 + hours * 3600)}


def test_replay_prod1_old_logic_hunts_new_logic_does_not() -> None:
    old, new = _house(False), _house(True)
    assert old["reversals"] >= 4 and old["range"][1] == 3          # the issue: up to +3, then back
    assert new["reversals"] <= 1
    assert new["range"][1] - new["range"][0] < old["range"][1] - old["range"][0]
    assert new["writes"] < old["writes"] and new["dhw_writes"] == 0
    assert new["out_of_band"] < old["out_of_band"]                  # and more comfort, not less
    assert new["lag"][0] == DEAD_H + TAU_H                           # the house's response measured


# ---------- engine ----------

def _acts(*rows: tuple[float, float, float]) -> list[dict[str, Any]]:
    return [{"ts": T0 + h * 3600, "kind": "step", "old": o, "new": n} for h, o, n in rows]


def test_steps_trend_and_damping() -> None:
    acts = _acts((0, 0, 1), (1, 1, 1), (2, 1, 2)) + [{"ts": T0, "kind": "sync", "old": 0, "new": 3},
                                                     {"ts": T0, "kind": "step", "old": None, "new": 1}]
    assert tr.steps(acts) == [(T0, 1), (T0 + 7200, 1)]
    rooms = [[T0, 20.0], [T0 + 1800, None], [T0 + 3600, 20.5], [T0 + 5400, 20.75]]
    assert tr.trend_kph(rooms, T0 + 5400) == 0.5
    assert tr.trend_kph(rooms[:1], T0) is None
    assert tr.trend_kph([[T0, 20.0], [T0 + 600, 20.1]], T0 + 600) is None    # under 30 min
    now = T0 + 10 * 3600
    assert tr.damping_k(_acts((0, 0, 1), (2, 1, 2)), now) == 0               # no reversal
    assert tr.damping_k(_acts((0, 0, 1), (2, 1, 0), (4, 0, 1)), now) == 1
    assert tr.damping_k(_acts((0, 0, 1), (1, 1, 0), (2, 0, 1), (3, 1, 0), (4, 0, 1)), now) == 2
    assert tr.damping_k(_acts((0, 0, 1), (2, 1, 0), (4, 0, 1)), now + 30 * 3600) == 0   # a calm day


def test_lag_needs_steps_samples_and_a_fit() -> None:
    rooms = [[T0 + i * 1800, 21.0] for i in range(20)]
    assert tr.lag_h(_acts((0, 0, 1)), rooms, T0 + 36000) == (None, 1)        # one step
    assert tr.lag_h(_acts((0, 0, 1), (2, 1, 2)), rooms[:5], T0 + 36000) == (None, 2)
    assert tr.lag_h(_acts((0, 0, 1), (2, 1, 2)), rooms, T0 + 36000) == (None, 2)   # flat: no fit
    noisy = [[T0 + i * 1800, 21.0 + (0.3 if i % 2 else 0.0)] for i in range(20)]
    assert tr.lag_h(_acts((0, 0, 1), (2, 1, 2)), noisy, T0 + 36000)[0] is None    # no answer to steps
    assert tr._solve3([[1, 2, 3], [2, 4, 6], [1, 1, 1]], [1, 2, 3]) is None
    assert tr._fit([(0.0, 1.0, 20.0), (0.0, 2.0, 21.0), (0.0, 0.0, 19.5), (0.0, 3.0, 20.2)]) == (0.0, 0.0, 0.0)


def test_response_reversal_and_hold() -> None:
    assert tr.response({}, [], T0)["reverse_ok"] is True
    ctrl = {"actions": _acts((0, 0, 1))}
    rising = [[T0 + 3 * 3600, 21.0], [T0 + 4 * 3600, 21.4]]
    r = tr.response(ctrl, rising, T0 + 2 * 3600)
    assert r["reverse_ok"] is False and r["last_sign"] == 1 and r["cooldown_h"] == tr.DEFAULT_LAG_H
    assert tr.response(ctrl, rising, T0 + 4 * 3600)["reverse_ok"] is True     # still rising after the lag
    falling = [[T0 + 3 * 3600, 21.4], [T0 + 4 * 3600, 21.0]]
    assert tr.response(ctrl, falling, T0 + 4 * 3600)["reverse_ok"] is False   # already on its way back
    assert tr.response(ctrl, [], T0 + 4 * 3600)["reverse_ok"] is True        # no trend known
    state: dict[str, Any] = {}
    assert tr.note_pause(state, T0, True) and not tr.note_pause(state, T0 + 60, True)
    p = state["trim_pause"]
    assert tr.response(ctrl, [], T0 + 600, p)["hold_until"] == T0 + 600 + 3 * 3600
    assert tr.note_pause(state, T0 + 3600, False) and not tr.note_pause(state, T0 + 3660, False)
    assert tr.response(ctrl, [], T0 + 3700, p)["hold_until"] == T0 + 3600 + 3 * 3600
    assert tr.response(ctrl, [], T0 + 5 * 3600, p)["hold_until"] is None
    assert tr.normalize("x") == {}
    assert tr.normalize({"since": None, "end": "5", "x": 1}) == {"since": None, "end": 5.0}
    assert ct.normalize({"trim_pause": {"end": 7}})["trim_pause"] == {"end": 7.0}


# ---------- the blueprint ----------

def _ctl_state(hass: HomeAssistant, **resp: Any) -> None:
    now = dt_util.utcnow().timestamp()
    hass.states.async_set(CONTROL, "blueprint", {"controllers": {"automation.bp": {
        "last": {"step": now - 2 * 3600}, "response": resp}}})


def _attrs(**auto: Any) -> dict[str, Any]:
    a = _automation_attrs(automation=auto)
    a["entity_map"]["sensor"]["control"] = CONTROL
    return a


@HASS
async def test_blueprint_waits_for_the_measured_lag(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set(OFFSET, "0")
    freezer.tick(7200)
    _ctl_state(hass, lag_h=4.0, last_sign=1, reverse_ok=True, damping_k=0, hold_until=None)
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 1}, _attrs())
    await _run(hass)
    assert not calls["number.set_value"]             # 2 h after the last step, the house needs 4 h
    _ctl_state(hass, lag_h=0.5, last_sign=1, reverse_ok=True, damping_k=0, hold_until=None)
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [1]     # the 1 h setting is the floor
    await _stop(hass)


@HASS
async def test_blueprint_holds_after_hot_water(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set(OFFSET, "0")
    freezer.tick(7200)
    _ctl_state(hass, hold_until=dt_util.utcnow().timestamp() + 3600)
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 1}, _attrs())
    await _run(hass)
    assert not calls["number.set_value"]
    await _stop(hass)


@HASS
async def test_blueprint_does_not_reverse_early(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set(OFFSET, "1")
    freezer.tick(7200)
    _ctl_state(hass, last_sign=-1, reverse_ok=False)
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 1, "deadband": 0.3},
                         _attrs(room_c=20.5))                    # 0.5 K cold: within 2 x deadband
    await _run(hass)
    assert not calls["number.set_value"]
    hass.states.async_set(DCM, "running", _attrs(room_c=20.2))
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [2]     # 0.8 K cold: far off, it may reverse
    await _stop(hass)


@HASS
async def test_blueprint_damping_narrows_the_range(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set(OFFSET, "2")
    freezer.tick(7200)
    _ctl_state(hass, damping_k=2)
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 1, "max_offset": 3, "min_offset": -3},
                         _attrs(room_c=21.0))                    # on target: only the range moves it
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [1]     # ±3 -> ±1
    await _stop(hass)


# ---------- the integration ----------

async def test_control_sensor_publishes_the_response(hass: HomeAssistant) -> None:
    entry = await _setup_entry(hass)
    tracker = control.tracker_of(entry.runtime_data)
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "kind": "step",
        "entity": "number.hp_offset", "old": 0, "new": 1}, blocking=True)
    snap = entry.runtime_data.data
    snap.mode = "dhw"
    tracker.sample_room()
    assert tracker.state["trim_pause"]["since"] is not None
    tracker.sample_room()                                         # no change: nothing saved
    await _refresh(hass, entry)
    st = hass.states.get(_eid(hass, entry, "control"))
    resp = st.attributes["controllers"]["automation.trim"]["response"]
    assert resp["last_sign"] == 1 and resp["hold_until"] is not None
    assert st.attributes["room_target_mismatch"] is False


async def test_room_target_mismatch(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup_entry(hass)
    tracker = control.tracker_of(entry.runtime_data)
    coord = entry.runtime_data
    assert tracker._room_target_mismatch() is False                # no room sensor
    coord.indoor_temp_entity = "sensor.house_avg"
    hass.states.async_set("sensor.house_avg", "21.0", {"entity_id": ["sensor.a", "sensor.b"]})
    monkeypatch.setattr(bs, "live_flags", lambda s, c: {"room_setpoint_source": "controller"})
    assert tracker._room_target_mismatch() is True
    monkeypatch.setattr(bs, "live_flags", lambda s, c: {"room_setpoint_source": "profile"})
    assert tracker._room_target_mismatch() is False
    reg = er.async_get(hass)
    reg.async_get_or_create("sensor", "min_max", "avg1", suggested_object_id="min_max_avg")
    coord.indoor_temp_entity = "sensor.min_max_avg"
    hass.states.async_set("sensor.min_max_avg", "21.0")
    monkeypatch.setattr(bs, "live_flags", lambda s, c: {"room_setpoint_source": "entity"})
    assert tracker._room_target_mismatch() is True
    hass.states.async_set("sensor.single", "21.0")
    coord.indoor_temp_entity = "sensor.single"
    assert tracker._room_target_mismatch() is False
    coord.data = None
    assert tracker._room_target_mismatch() is False


async def test_room_note_in_configure(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """#659: Configure -> Device says so when an averaged room temperature
    meets one room's setpoint, in the language of Home Assistant."""
    entry = await _setup_entry(hass)
    tracker = control.tracker_of(entry.runtime_data)
    assert tracker.room_note("en") == ""
    monkeypatch.setattr(tracker, "_room_target_mismatch", lambda: True)
    assert tracker.room_note("nl").startswith("\u26a0\ufe0f De binnentemperatuursensor is een gemiddelde")
    # #1416: German has its own note now (region suffix ignored); a language
    # without a table still falls back to English.
    assert tracker.room_note("de-CH") == "\u26a0\ufe0f " + control.ROOM_NOTE["de"]
    assert tracker.room_note("es-ES") == "\u26a0\ufe0f " + control.ROOM_NOTE["en"]
    assert tracker.room_note("") == tracker.room_note("en")
    hass.config.language = "fr"
    from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
    # another suite patches OptionsFlow.config_entry: pin it to this entry
    monkeypatch.setattr(DaikinCycleMLOptionsFlow, "config_entry", property(lambda self: entry), raising=False)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], user_input={"next_step_id": "device"})
    assert r["step_id"] == "device"
    assert r["description_placeholders"]["room_note"].startswith("\u26a0\ufe0f Le capteur de température intérieure")
    monkeypatch.setattr(control, "tracker_of", lambda coord: None)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], user_input={"next_step_id": "device"})
    assert r["description_placeholders"]["room_note"] == ""
