"""#646 §4 + §5: backtest on the own history and the readiness checklist."""
from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import backtest_runner as br
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml.control import control_summary
from custom_components.daikin_cycle_ml.engine import backtest as bt
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from custom_components.daikin_cycle_ml.engine import readiness as rd
from homeassistant.core import HomeAssistant
from tests.test_639_savings import _now, _with_history

H = 3600.0
S = ct.suggestions({}, 12.0)


def _hours(rooms: list[float | None], t_out: list[float] | None = None, el: float = 1.0,
           lwt: float | None = 35.0) -> list[dict[str, Any]]:
    return [{"ts": i * H, "day": f"2026-12-{1 + i // 24:02d}", "t_out": (t_out or [5.0] * len(rooms))[i],
             "lwt": lwt, "cop": 4.0, "run": 1.0, "el": el, "room": r} for i, r in enumerate(rooms)]


# ---------- readiness ----------

def test_control_roles_and_checklist() -> None:
    controls = {"onecta": {"lwt_offset": "number.x", "room_climate": ""}, "p1p2": {},
                "espaltherma_v2": {"lwt_target": "number.esp"}, "backends": ["onecta"]}
    assert rd.control_roles(controls) == {"lwt_offset", "lwt_target"}
    assert rd.control_roles(None) == set()
    lines = {"solar": {"forecast_entries": ["e1"]}, "import_price": {"status": "found"}}
    f = rd.facts(heat_loss={"published": True}, room_sensor="sensor.room", controls=controls,
                 energy_lines=lines, history_days=20)
    trim = rd.checklist("damped_lwt_comfort_trim", f)
    assert trim is not None and trim["complete"] and trim["ready"] == trim["of"] == 4
    ctrl = next(i for i in trim["items"] if i["key"] == "control_entity")
    assert ctrl["roles"] == ["lwt_offset", "lwt_target"] and ctrl["where"] == "control_backend"
    assert f["pv_forecast"] and f["prices"]
    new = rd.facts(heat_loss=None, room_sensor=None, controls=None, energy_lines=None, history_days=3,
                   home_profile={"floor_area_m2": 120})
    guard = rd.checklist("mild_weather_turnover_guard", new)
    assert guard is not None and guard["ready"] == 0 and guard["missing"] == ["control_entity", "heat_loss", "history"]
    hl = next(i for i in guard["items"] if i["key"] == "heat_loss")
    assert hl["fallback"] == "home_profile"
    hist = next(i for i in guard["items"] if i["key"] == "history")
    assert (hist["days"], hist["need"]) == (3, rd.MIN_HISTORY_DAYS)
    assert rd.facts(heat_loss=None, room_sensor=None, controls=None, energy_lines=None,
                    history_days=0)["heat_loss_fallback"] == "datasheet"
    ctrl_new = next(i for i in guard["items"] if i["key"] == "control_entity")
    assert ctrl_new["roles"] == list(rd.NEEDS["mild_weather_turnover_guard"][1])   # what to look for
    assert rd.checklist("unknown", f) is None
    assert set(rd.all_checklists(f)) == set(rd.NEEDS)
    assert set(rd.all_checklists(f, ["learning_phase_guard", "nope"])) == {"learning_phase_guard"}


def test_act_gate() -> None:
    assert rd.act_allowed(None, False, 3, False) == {
        "allowed": False, "reasons": ["readiness", "backtest", "advise_days", "shadow_score"],
        "advise_days": 3, "need_days": rd.MIN_ADVISE_DAYS}
    assert rd.act_allowed({"complete": True}, True, 14, True)["allowed"]


# ---------- backtest engine ----------

@pytest.mark.parametrize(("rooms", "writes"), [
    ([21.3], 0), ([21.31, 20.7], 1), ([21.31, 20.69], 2),
])
def test_start_stop_does_not_switch_at_exact_hysteresis(rooms: list[float | None], writes: int) -> None:
    result = bt.start_stop(_hours(rooms), {**S, "hysteresis_k": 0.3}, 21.0, 0.15)
    assert result["writes"] == writes


def test_hours_of_spreads_the_day() -> None:
    hourly = [{"ts": 0.0, "day": "d1", "t_out": 5.0, "lwt": 35.0, "cop": 4.0, "n": 120},
              {"ts": H, "day": "d1", "t_out": 4.0, "lwt": 36.0, "cop": 3.8, "n": 60},
              {"ts": 2 * H, "day": "d2", "t_out": 3.0, "lwt": 37.0, "cop": 3.5, "n": 0}]
    hrs = bt.hours_of({"d1": {"heat_el": 3.0, "t_in": 20.5}, "d2": {"t_in": 20.0}}, hourly, {H: 21.2})
    assert [h["el"] for h in hrs] == [pytest.approx(2.0), pytest.approx(1.0), 0.0]
    assert [h["room"] for h in hrs] == [20.5, 21.2, 20.0] and hrs[1]["run"] == 0.5


def test_trim_judges_the_room_it_makes() -> None:
    # room 22, target 21, water 35, outside 5: a 1 K step moves the room
    # (22 - 5) / (35 - 22) = 1.31 K, past the deadband the other way, so it
    # steps down at 0 h, back at 6 h (a reversal waits two cooldowns), down
    # at 12 h and back at 18 h; the range narrows to +-1 K
    res = bt.trim(_hours([22.0] * 24), S, 21.0)
    assert (res["writes"], res["reversals"]) == (4, 3) and res["room_per_k"] == pytest.approx(-1.31, abs=0.01)
    assert res["kwh_saved"] > 0 and res["pct"] > 0 and res["reason"] is None and res["cold_hours"] == 0
    assert -1.31 < res["room_effect_k"] < 0 and res["days"] == 1
    # a stiff house (big lift): one step brings the room into the deadband and it stays there
    stiff = bt.trim(_hours([21.5] * 24, t_out=[15.0] * 24, lwt=50.0), S, 21.0)
    assert (stiff["writes"], stiff["reversals"]) == (1, 0)
    cold = bt.trim(_hours([19.0] * 6 + [None]), S, 21.0)
    # warmer water costs; two steps up (0 h, 3 h) lift the room by 0.9 + 0.9 K: cold until 3 h
    assert cold["kwh_saved"] < 0 and cold["cold_hours"] == 4 and cold["writes"] == 2
    # the water may not drop below the minimum: no trim at 25 °C
    floor = bt.trim(_hours([23.0] * 6, lwt=25.0), S, 21.0)
    assert floor["kwh_saved"] == 0 and floor["room_effect_k"] == 0
    hot = bt.trim(_hours([19.0] * 6, lwt=50.0), S, 21.0)                # nor above the maximum
    assert hot["kwh_saved"] == 0
    nolwt = bt.trim(_hours([22.0] * 3, lwt=None), S, 21.0)
    assert nolwt["room_effect_k"] is None and nolwt["writes"] == 1
    flat = bt.trim(_hours([22.0] * 3, lwt=22.5), S, 21.0)               # no emitter lift
    assert flat["room_per_k"] is None and flat["room_effect_k"] == 0
    assert bt.trim(_hours([None] * 3), S, 21.0)["reason"] == "no_room"
    stalled = bt.trim(_hours([22.0], t_out=[34.5]), S, 21.0)           # no lift: no Carnot figure
    assert stalled["kwh_saved"] == 0


def test_turnover_guard_on_mild_hours() -> None:
    t_out = [10.0, 12.5, 13.0, 13.0, 11.0, 11.5, 14.0]
    res = bt.turnover_guard(_hours([21.0, 21.0, 20.2, 21.0, 21.0, 21.0, 21.0], t_out), S, 21.0, 0.2)
    # off at 12.5 (12 + 0.2), on at 11.0 after the hold, off again at 14
    assert res["writes"] == 3 and res["kwh_saved"] == 0.0 and res["cold_hours"] == 1
    assert res["turnover_c"] == 12.0 and res["turnover_learned"] is True
    held = bt.turnover_guard(_hours([21.0] * 3, [13.0, 11.0, None]), {**S, "guard_min_hold_min": 90}, 21.0, 0.2)
    assert held["writes"] == 1                                          # too soon to start again


def test_start_stop_counts_only_the_overshoot() -> None:
    rooms = [21.0, 21.5, 21.6, None, 20.5, 21.4]
    res = bt.start_stop(_hours(rooms), S, 21.0, 0.2)
    # off at 21.5 (after the minimum on time from the start), on at 20.5 after 45 min
    assert res["writes"] == 3
    assert res["kwh_saved"] == pytest.approx(0.2 * 0.5 / 4 + 0.2 * 0.6 / 4 + 0.2 * 0.4 / 4, abs=0.006)
    assert bt.start_stop(_hours([None]), S, 21.0, 0.2)["reason"] == "no_room"
    assert bt.start_stop(_hours([21.0]), S, 21.0, None)["reason"] == "no_heat_loss"
    nocop = _hours([22.0, 22.0])
    nocop[1]["cop"] = None
    assert bt.start_stop(nocop, S, 21.0, 0.2)["kwh_saved"] == pytest.approx(0.05)


def test_run_reasons() -> None:
    hrs = _hours([22.0] * 3)
    assert bt.run("damped_lwt_comfort_trim", [], S, target=21.0, ua_kw_k=None)["reason"] == "no_hours"
    assert bt.run("learning_phase_guard", hrs, S, target=21.0, ua_kw_k=None)["reason"] == "no_saving_role"
    assert bt.run("damped_lwt_comfort_trim", hrs, S, target=None, ua_kw_k=None)["reason"] == "no_target"
    assert bt.run("damped_lwt_comfort_trim", hrs, S, target=21.0, ua_kw_k=None)["writes"] == 1
    assert bt.run("mild_weather_turnover_guard", hrs, S, target=21.0, ua_kw_k=None)["reason"] == "no_heat_loss"
    assert bt.run("room_temp_climate_start_stop", hrs, S, target=21.0, ua_kw_k=0.2)["writes"] == 1
    empty = bt._finish(bt._base("x", []), 0.0, 0, 0)
    assert empty["pct"] is None and empty["writes_per_day"] is None


# ---------- in Home Assistant ----------

async def test_backtest_and_readiness_in_home_assistant(hass: HomeAssistant,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    c.options = {**c.options, "room_setpoint_c": 20.5}
    monkeypatch.setattr(br, "target_of", lambda hass, coord: 20.5)
    c._heat_loss = {"published": True, "ua_w_k": 180.0, "turnover_c": 12.0}
    await st.async_refresh(hass, c, now=_now())
    back = c.backtest
    assert back["history_days"] >= 30 and back["target"] == 20.5 and back["settings"]["turnover_learned"]
    trim = back["blueprints"]["damped_lwt_comfort_trim"]
    assert trim["days"] == bt.WINDOW_D and trim["hours"] > 100 and trim["reason"] is None
    assert back["blueprints"]["learning_phase_guard"]["reason"] == "no_saving_role"
    # #1537: observation days need the room of the hour itself, not the mean of the day.
    stored = c.observation_history
    assert len(stored["hours"]) == trim["hours"] and {h["room"] for h in stored["hours"]} == {None}
    assert isinstance(stored["water_days"], list) and "observation_history" not in back
    guard = back["blueprints"]["mild_weather_turnover_guard"]
    assert guard["el_kwh"] > 0 and guard["reason"] == "no_room"
    assert "kwh_saved" not in guard
    summ = control_summary(c)
    ready = summ["readiness"]["damped_lwt_comfort_trim"]
    assert ready["backtest"] is True and "room_sensor" in ready["missing"]   # no room sensor in this test
    assert summ["backtest"]["blueprints"]["damped_lwt_comfort_trim"]["writes"] == trim["writes"]


async def test_room_statistics_and_no_days(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    from custom_components.daikin_cycle_ml import coordinator as co

    async def stats(hass: Any, entity: str, days: int) -> list[dict[str, Any]]:
        return [{"start": 0.0, "mean": 20.1}, {"start": H, "mean": None}]
    monkeypatch.setattr(co, "_room_statistics", stats)
    c = await _with_history(hass)
    assert await br._room(hass, c, 3) == {}                              # no room sensor
    c.indoor_temp_entity = "sensor.room"
    assert await br._room(hass, c, 3) == {0.0: 20.1}
    res = await br.async_update(hass, c, c.db._require(), final=[], by_day={}, tz=dt.UTC)
    assert res["blueprints"]["damped_lwt_comfort_trim"]["reason"] == "no_hours"
    assert br.target_of(hass, c) is None or isinstance(br.target_of(hass, c), float)


def _guard(hours: list[dict[str, Any]], *, target: float | None = 21.0,
           ua_kw: float | None = 0.2) -> dict[str, Any]:
    return bt.run("mild_weather_turnover_guard", hours, S, target=target, ua_kw_k=ua_kw)


def test_turnover_guard_does_not_count_deferred_heat() -> None:
    hours = _hours([21.0, 20.0, 21.0], [13.0] * 3)
    result = _guard(hours)
    assert result["el_kwh"] == 3.0
    assert result["writes"] == 1
    assert result["kwh_saved"] == 0.0
    assert result["cold_hours"] == 1


def test_turnover_guard_counts_only_observed_overshoot() -> None:
    hours = _hours([23.0, 22.0, 20.0], [13.0] * 3)
    hours[1]["run"] = 0.5
    hours[2]["ts"] += 3600.0  # Missing interval is not another hour of evidence.
    result = _guard(hours)
    assert result["kwh_saved"] == 0.12  # (0.2 * 2 / 4) + (0.2 * 1 / 4 / 2), rounded
    assert result["el_kwh"] == 3.0
    assert result["method"] == "open_loop_replay"


def test_turnover_guard_missing_room_or_target_does_not_credit_daily_average() -> None:
    hourly = [{"ts": 0.0, "day": "d", "t_out": 13.0, "lwt": 35.0, "cop": 4.0, "n": 120}]
    hours = bt.hours_of({"d": {"heat_el": 3.0, "t_in": 23.0}}, hourly)
    assert _guard(hours)["reason"] == "no_room"
    assert _guard(hours, target=None)["reason"] == "no_target"
    assert _guard(_hours([23.0], [13.0]), ua_kw=None)["reason"] == "no_heat_loss"


@pytest.mark.parametrize(("key", "value", "reason"), [
    ("room", None, "no_room"), ("room", float("nan"), "no_room"),
    ("heat_el_known", False, "no_energy"), ("el", -1.0, "no_energy"),
    ("el", float("inf"), "no_energy"),
    ("cop", None, "no_cop"), ("cop", 0.0, "no_cop"), ("cop", -2.0, "no_cop"),
    ("run", None, "no_cop"), ("run", -0.5, "no_cop"), ("run", 2.0, "no_cop"),
])
def test_turnover_guard_withholds_incomplete_paused_hour_evidence(key, value, reason) -> None:
    hours = _hours([23.0, 23.0], [13.0, 13.0])
    hours[1][key] = value
    result = _guard(hours)
    assert result["reason"] == reason and "kwh_saved" not in result


def test_turnover_guard_withholds_invalid_reference_and_heat_loss() -> None:
    hours = _hours([23.0], [13.0])
    assert _guard(hours, target=float("inf"))["reason"] == "no_target"
    for ua in (0.0, -0.2, float("nan")):
        assert _guard(hours, ua_kw=ua)["reason"] == "no_heat_loss"
    assert _guard(_hours([23.0], [13.0], el=0.0))["kwh_saved"] == 0.0
    assert _guard(_hours([23.0], [5.0]))["kwh_saved"] == 0.0
    assert _guard(_hours([23.0], [13.0], el=0.01))["kwh_saved"] == 0.01


def test_turnover_guard_repeated_dst_hour_uses_each_utc_bucket_once() -> None:
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Brussels")
    day = "2026-10-25"
    first = dt.datetime(2026, 10, 25, 2, tzinfo=tz, fold=0).timestamp()
    second = dt.datetime(2026, 10, 25, 2, tzinfo=tz, fold=1).timestamp()
    assert second - first == H
    input_hours = [{"ts": ts, "day": day, "t_out": 13.0, "lwt": 35.0, "cop": 4.0, "n": 120}
                   for ts in (first, second)]
    hours = bt.hours_of({day: {"heat_el": 2.0, "t_in": 21.0}}, input_hours,
                        {first: 23.0, second: 22.0})
    result = _guard(hours)
    assert result["hours"] == 2 and result["days"] == 1
    assert result["el_kwh"] == 2.0 and result["kwh_saved"] == 0.15
    assert result["savings_basis"] == "estimated_overshoot_heat_loss"


async def test_guard_real_backtest_runner_uses_observed_room_not_daily_mean(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    c = await _with_history(hass)
    c._heat_loss = {"published": True, "ua_w_k": 200.0, "turnover_c": 12.0}
    monkeypatch.setattr(br, "target_of", lambda hass, coordinator: 21.0)
    conn = c.db._require()
    day = "2025-10-25"
    tz = dt.UTC
    first = dt.datetime.fromisoformat(day).replace(tzinfo=tz).timestamp()
    for ts in (first, first + H):
        await conn.execute(
            "INSERT OR REPLACE INTO cop_hourly (ts_hour, mode, n_samples, cop_mean, "
            "lwt_mean, outdoor_mean, updated_ts) VALUES (?, 'heating', 120, 4, 35, 13, ?)",
            (int(ts // H), ts),
        )
    await conn.commit()

    async def room(hours_hass: HomeAssistant, coordinator: Any, days: int) -> dict[float, float]:
        return {first: 21.0, first + H: 20.0}

    monkeypatch.setattr(br, "_room", room)
    result = await br.async_update(
        hass, c, conn, final=[day], tz=tz,
        by_day={day: {"all": {"data": {"indoor_mean": 23.0}},
                      "heating": {"data": {"el_kwh": 2.0}}}},
    )
    guard = result["blueprints"]["mild_weather_turnover_guard"]
    assert c.backtest is result
    assert guard["el_kwh"] == 2.0 and guard["kwh_saved"] == 0.0 and guard["reason"] is None
