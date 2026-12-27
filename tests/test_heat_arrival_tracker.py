"""Automatic heat-arrival evidence keeps invalid nights away from the planner."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.daikin_cycle_ml import heat_arrival_tracker as tracker
from custom_components.daikin_cycle_ml.engine.heat_arrival_evidence import Run, Trace, window


def trace(*points):
    return Trace.from_rows(points)


@pytest.mark.parametrize(("state", "mode", "flow", "delta", "rps", "reverse", "expected"), [
    ("idle", "heating", 0.0, None, 0.0, False, (9, 0.0)),
    ("idle", "heating", 2.0, None, 0.0, False, None),
    ("running", "heating", 15.0, 4.0, 30.0, False, (9, 4.186)),
    ("running", "dhw", 15.0, 4.0, 30.0, False, None),
    ("running", "heating", 15.0, 4.0, 30.0, True, None),
    ("running", "heating", 15.0, None, 30.0, False, None),
    ("running", "heating", None, 4.0, 30.0, False, None),
    ("running", "heating", 15.0, 4.0, None, False, None),
])
def test_heat_sample_only_accepts_observed_idle_or_measured_space_heat(state, mode, flow, delta, rps,
                                                                reverse, expected):
    snap = SimpleNamespace(state=state, mode=mode, last_sample_ts=1200, last_success_ts=1199)
    assert tracker.heat_sample(snap, flow=flow, dt_k=delta, rps=rps, reversed_flow=reverse) == expected
    snap.last_success_ts = 100
    assert tracker.heat_sample(snap, flow=flow, dt_k=delta, rps=rps, reversed_flow=reverse) is None


def test_trace_integral_is_time_weighted_and_rejects_stale_unknown_or_bridged_values():
    points = trace((0, 2.), (50, 4.), (100, None), (120, 6.))
    assert points.integral(10, 70, 60) == 160
    assert points.at(-1, 200) is None
    assert points.at(45, 10) is None
    assert points.at(100, 10) is None
    assert points.integral(-1, 69, 60) is None
    assert points.integral(80, 115, 60) is None
    assert points.integral(120, 190, 60) is None


def good_window_kwargs():
    return dict(room=trace(*[(t, 20.0) for t in range(0, 28801, 1800)]),
                outdoor=trace(*[(t, 5.0) for t in range(0, 28801, 1800)]),
                heat=trace(*[(t, 0.0 if t < 7200 else 4.0) for t in range(0, 28801, 120)]),
                sun=trace((0, 0.)),
                runs=[Run(7200, 28800, True)])


def test_paired_night_requires_actual_heat_zero_and_no_material_exclusions():
    kw = good_window_kwargs()
    data = window(0, **kw)
    assert data is not None
    assert data["intervals"][3]["heat_kw"] == 0
    assert data["intervals"][4]["heat_kw"] == 4
    for changes in ({"sun": trace((0, 0.), (28000, 1.))},
                    {"room": trace((0, 20.), (1050, None))},
                    {"runs": []},
                    {"runs": [Run(7199, 28800, True)]},
                    {"runs": [Run(7200, 28800, False)]},
                    {"runs": [Run(7200, 8000, True)]},
                    {"heat": trace((0, 0.), (7200, 4.))},
                    {"heat": trace(*[(t, 0.0) for t in range(0, 28801, 120)])},
                    {"outdoor": trace()}):
        assert window(0, **(kw | changes)) is None


def _state(t, value, **attrs):
    return SimpleNamespace(last_updated=dt.datetime.fromtimestamp(t, dt.UTC), state=value, attributes=attrs)


def test_recorder_rows_use_units_and_marked_measurements_only():
    temp = tracker._trace([_state(0, "68", unit_of_measurement="°F"),
                           _state(1, "unavailable")], "temperature")
    assert temp.at(0, 10) == 20.0
    assert temp.at(1, 10) is None
    sun = tracker._trace([_state(0, "below_horizon"), _state(1, "above_horizon"),
                          _state(2, "unknown")], "sun")
    assert sun.val == (0.0, 1.0, None)
    heat = tracker._trace([_state(1200, "2", calculation_source="power_cop"),
                           _state(1201, "3", heat_arrival_sample=[10, 4.0]),
                           _state(1202, "0", heat_arrival_sample=[0, 0.0]),
                           _state(1203, "0", heat_arrival_sample=[10, True]),
                           _state(1204, "0", heat_arrival_sample=[20, 0.0])], "thermal")
    assert heat.val == (None, 4.0, None, None, None)


@pytest.mark.asyncio
async def test_entry_scoped_recorder_summary_has_no_raw_data_or_plan_effect(monkeypatch):
    room, outdoor, thermal, sun = "sensor.room", "sensor.out", "sensor.unit_a_thermal", "sun.sun"
    coord = SimpleNamespace(entry=SimpleNamespace(entry_id="unit_a"), indoor_temp_entity=room,
                            options={tracker.CONF_OUTDOOR_SENSOR: outdoor, tracker.CONF_HEATING_SYSTEM: "underfloor"},
                            heat_loss={"published": True, "ua_w_k": 150.0, "gains_w": 200.0},
                            house_cooldown={"published": True, "capacity_kwh_k": 9.0})
    hass = SimpleNamespace(config=SimpleNamespace(components={"recorder"}))
    reg = MagicMock()
    reg.async_get_entity_id.return_value = thermal
    monkeypatch.setattr(tracker.er, "async_get", lambda _h: reg)
    histories = AsyncMock(return_value={x: [_state(0, "0")] for x in (room, outdoor, thermal, sun)})
    monkeypatch.setattr(tracker, "_history", histories)
    conn = MagicMock()
    conn.execute.return_value.__aenter__.return_value.fetchall = AsyncMock(return_value=[])
    calc = MagicMock(return_value={"outcome": "candidate_improved_all_validation_windows", "candidate_delay_h": 2})
    monkeypatch.setattr(tracker, "compare_arrival", calc)
    monkeypatch.setattr(tracker, "window", lambda at, **_kw: {"start_ts": at})
    now = dt.datetime(2026, 12, 14, 14, tzinfo=dt.UTC).timestamp()
    await tracker.async_update(hass, coord, conn, now=now, tz=dt.UTC)
    reg.async_get_entity_id.assert_called_once_with("sensor", tracker.DOMAIN, f"{tracker.DOMAIN}_unit_a_thermal_power_live")
    assert histories.await_args.args[1] == [room, outdoor, thermal, sun]
    assert coord.heat_arrival == {"outcome": "candidate_improved_all_validation_windows",
                                  "candidate_delay_h": 2, "paired_windows": 10, "used_in_plan": False}
    assert calc.call_args.args[0]["evidence"] == "recorded"
    assert coord._heat_arrival_basis[-1] == "underfloor"

    monkeypatch.setattr(tracker, "window", lambda *_a, **_kw: None)
    await tracker.async_update(hass, coord, conn, now=now, tz=dt.UTC)
    assert coord.heat_arrival == {"outcome": "waiting_for_paired_windows", "candidate_delay_h": None,
                                  "paired_windows": 0}
    histories.side_effect = RuntimeError("recorder outage")
    await tracker.async_update(hass, coord, conn, now=now, tz=dt.UTC)
    assert coord.heat_arrival == {"outcome": "recorder_unavailable", "candidate_delay_h": None}
    coord.heat_loss["scatter"] = True
    await tracker.async_update(hass, coord, conn, now=now, tz=dt.UTC)
    assert coord.heat_arrival == {"outcome": "inputs_missing", "candidate_delay_h": None}


@pytest.mark.asyncio
async def test_history_requests_only_exact_entities_without_a_fake_start(monkeypatch):
    from homeassistant.components.recorder import history
    from homeassistant.helpers import recorder

    get_states = MagicMock(return_value={})
    monkeypatch.setattr(history, "get_significant_states", get_states)
    async def execute(call):
        return call()
    monkeypatch.setattr(recorder, "get_instance", lambda _h: SimpleNamespace(async_add_executor_job=execute))
    hass = object()
    assert await tracker._history(hass, ["sensor.room"], 0, 60) == {}
    get_states.assert_called_once_with(hass, dt.datetime.fromtimestamp(0, dt.UTC),
                                       dt.datetime.fromtimestamp(60, dt.UTC), ["sensor.room"],
                                       include_start_time_state=False, significant_changes_only=False)


def test_dst_and_in_progress_night_do_not_create_independent_full_windows():
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("Europe/Brussels")
    now = dt.datetime(2026, 3, 29, 0, 5, tzinfo=tz).timestamp()
    assert len(tracker._starts(now, tz)) == 9
    now = dt.datetime(2026, 3, 31, 12, 0, tzinfo=tz).timestamp()
    starts = tracker._starts(now, tz)
    assert len(starts) == 9
    assert min(b - a for a, b in zip(starts, starts[1:])) == 86400


@pytest.mark.asyncio
async def test_no_fallback_to_another_unit_or_missing_recorder_data(monkeypatch):
    reg = MagicMock()
    reg.async_get_entity_id.return_value = None
    monkeypatch.setattr(tracker.er, "async_get", lambda _h: reg)
    histories = AsyncMock(return_value={})
    monkeypatch.setattr(tracker, "_history", histories)
    hass = SimpleNamespace(config=SimpleNamespace(components={"recorder"}))
    coord = SimpleNamespace(entry=SimpleNamespace(entry_id="unit_b"),
                            indoor_temp_entity="sensor.room", options={tracker.CONF_OUTDOOR_SENSOR: "sensor.out"},
                            heat_loss={"published": True}, house_cooldown={"published": True})
    now = dt.datetime(2026, 12, 14, 14, tzinfo=dt.UTC).timestamp()
    await tracker.async_update(hass, coord, object(), now=now, tz=dt.UTC)
    histories.assert_not_called()
    reg.async_get_entity_id.return_value = "sensor.unit_b_thermal"
    await tracker.async_update(hass, coord, object(), now=now, tz=dt.UTC)
    histories.assert_awaited_once()
    assert coord.heat_arrival == {"outcome": "inputs_missing", "candidate_delay_h": None}


@pytest.mark.parametrize("reason", ["missing_room", "missing_outdoor", "same", "mix", "hybrid", "bivalent"])
def test_no_extra_recorder_evidence_without_existing_compatible_inputs(reason):
    opts = {tracker.CONF_OUTDOOR_SENSOR: "sensor.out"}
    coord = SimpleNamespace(indoor_temp_entity="sensor.room", options=opts)
    if reason == "missing_room":
        coord.indoor_temp_entity = ""
    if reason == "missing_outdoor":
        opts[tracker.CONF_OUTDOOR_SENSOR] = ""
    if reason == "same":
        coord.indoor_temp_entity = "sensor.out"
    if reason == "mix":
        opts[tracker.CONF_ROOM_SOURCE] = "combined"
    if reason == "hybrid":
        coord.is_hybrid = True
    if reason == "bivalent":
        coord.is_bivalent = True
    assert tracker.paired_entities(coord) is None


@pytest.mark.asyncio
async def test_validated_candidate_from_paired_recorder_nights(monkeypatch):
    from tests.test_heat_arrival_replay import _window

    tz = dt.UTC
    now = dt.datetime(2026, 12, 14, 14, tzinfo=tz).timestamp()
    starts = tracker._starts(now, tz)[-4:]
    raw = {eid: [] for eid in ("sensor.room", "sensor.out", "sensor.heat", "sun.sun")}
    runs = []
    for day, at in enumerate(starts):
        raw["sun.sun"].append(_state(at, "below_horizon"))
        for item in _window(day, 2.0)["intervals"][:16]:
            t = at + item["offset_s"]
            raw["sensor.room"].append(_state(t, str(item["room_start_c"]), unit_of_measurement="°C"))
            raw["sensor.out"].append(_state(t, str(item["outdoor_mean_c"]), unit_of_measurement="°C"))
            for k in range(t, t + 1800, 120):
                raw["sensor.heat"].append(_state(k, str(item["heat_kw"]),
                                                heat_arrival_sample=(k // 120, item["heat_kw"])))
        last = _window(day, 2.0)["intervals"][15]
        raw["sensor.room"].append(_state(at + 8 * 3600, str(last["room_end_c"]), unit_of_measurement="°C"))
        runs.append((at + 2 * 3600, at + 7 * 3600, "heating", 0, 0, 0, 0))

    coord = SimpleNamespace(entry=SimpleNamespace(entry_id="unit_x"), indoor_temp_entity="sensor.room",
                            options={tracker.CONF_OUTDOOR_SENSOR: "sensor.out"},
                            heat_loss={"published": True, "ua_w_k": 150.0, "gains_w": 200.0},
                            house_cooldown={"published": True, "capacity_kwh_k": 9.0})
    hass = SimpleNamespace(config=SimpleNamespace(components={"recorder"}))
    reg = MagicMock()
    reg.async_get_entity_id.return_value = "sensor.heat"
    monkeypatch.setattr(tracker.er, "async_get", lambda _h: reg)
    monkeypatch.setattr(tracker, "_history", AsyncMock(return_value=raw))
    conn = MagicMock()
    conn.execute.return_value.__aenter__.return_value.fetchall = AsyncMock(return_value=runs)

    await tracker.async_update(hass, coord, conn, now=now, tz=tz)

    assert coord.heat_arrival["input_evidence"] == "recorded"
    assert coord.heat_arrival["paired_windows"] == 4
    assert coord.heat_arrival["candidate_delay_h"] == 2.0
    assert coord.heat_arrival["candidate_mae_k"] == 0.0
    assert coord.heat_arrival["used_in_plan"] is False


def test_existing_power_sensor_keeps_its_value_and_publishes_separate_measured_evidence(monkeypatch):
    from custom_components.daikin_cycle_ml import sensor

    monkeypatch.setattr(sensor, "_live_temps", lambda _s, _c: {})
    monkeypatch.setattr(sensor, "_lwt_tracking", lambda _c: None)
    from custom_components.daikin_cycle_ml.const import (
        ATTR_FLOW_SENSOR, ATTR_INLET_WATER_R4T, ATTR_INV_FREQUENCY_RPS, ATTR_LEAVING_WATER_BEFORE_BUH,
    )
    # Exercise the signed and absolute paths with the same reported temperatures (#1173).
    water = {ATTR_FLOW_SENSOR: 15.0, ATTR_INV_FREQUENCY_RPS: 30.0,
             ATTR_LEAVING_WATER_BEFORE_BUH: 35.0, ATTR_INLET_WATER_R4T: 31.0}
    source_id = "sensor.bridge"
    coordinator = SimpleNamespace(indoor_temp_entity="sensor.room",
                                  options={tracker.CONF_OUTDOOR_SENSOR: "sensor.out"},
                                  hass=SimpleNamespace(states={source_id: _state(1199, "ok")}))
    snap = SimpleNamespace(power_w=1000.0, cop=3.0, attrs=water, state="running", mode="heating",
                           last_sample_ts=1200, last_success_ts=1199, source_entity_ids=(source_id,))
    attrs = sensor._attrs_thermal_power_live(snap, coordinator)
    assert attrs["calculation_source"] == "power_cop"
    assert sensor._value_thermal_power_live(snap, coordinator) == 3.0
    assert attrs["heat_arrival_sample"] == (9, 4.186)
    assert attrs["input_dt_signed_k"] == attrs["input_dt_k"] == 4.0

    coordinator.indoor_temp_entity = ""
    assert sensor._attrs_thermal_power_live(snap, coordinator)["heat_arrival_sample"] is None

    coordinator.indoor_temp_entity = "sensor.room"
    snap.source_entity_ids = (source_id, "sensor.stale_flow")
    assert sensor._attrs_thermal_power_live(snap, coordinator)["heat_arrival_sample"] is None
    coordinator.hass.states["sensor.stale_flow"] = _state(500, "9")
    assert sensor._attrs_thermal_power_live(snap, coordinator)["heat_arrival_sample"] is None
    assert tracker.sources_fresh(snap, None) is False
    assert tracker.sources_fresh(SimpleNamespace(), coordinator.hass) is False


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", [None, "no_candidate", "old_window", "source", "stale_room",
                                     "invalid_room", "recorder_failure", "gap", "no_peak", "confounded",
                                     "unavailable_heat", "unknown_heat",
                                     "mixed", "unknown", "changed_emitter", "other", "unset",
                                     "radiators", "fan_coils"])
async def test_planner_start_uses_only_current_device_and_measured_heat(monkeypatch, reason):
    now = 120000.0
    pair = ("sensor.room", "sensor.out")
    thermal = "sensor.unit_a_thermal"
    emitter = {"mixed": "mixed", "unknown": "unknown", "other": "other", "unset": None,
               "radiators": "radiators", "fan_coils": "fan_coils"}.get(reason, "underfloor")
    coord = SimpleNamespace(
        entry=SimpleNamespace(entry_id="unit_a"), indoor_temp_entity=pair[0],
        options={tracker.CONF_OUTDOOR_SENSOR: pair[1],
                 tracker.CONF_HEATING_SYSTEM: "fan_coils" if reason == "changed_emitter" else emitter},
        heat_loss={"published": True, "ua_w_k": 150.0, "gains_w": 200.0},
        house_cooldown={"published": True, "capacity_kwh_k": 9.0},
        heat_arrival={"outcome": "candidate_improved_all_validation_windows", "candidate_delay_h": 1.0},
        _heat_arrival_basis=(pair, thermal, 150.0, 200.0, 9.0,
                             now - (tracker.FRESH_WINDOW_S + 1 if reason == "old_window" else 3600), emitter),
    )
    if reason == "no_candidate":
        coord.heat_arrival = {}
    room = _state(now, "unavailable" if reason == "invalid_room" else "68", unit_of_measurement="°F")
    hass = SimpleNamespace(states=SimpleNamespace(get=lambda _eid: room))
    reg = MagicMock()
    reg.async_get_entity_id.return_value = "sensor.unit_b_thermal" if reason == "source" else thermal
    monkeypatch.setattr(tracker.er, "async_get", lambda _h: reg)
    monkeypatch.setattr(tracker, "latest_source_report", lambda *_a: now - (181 if reason == "stale_room" else 1))
    confounded = [Run(now - 3600, now, False)] if reason == "confounded" else []
    monkeypatch.setattr(tracker, "_runs", AsyncMock(return_value=confounded))
    async def get_history(_hass, ids, start, _end):
        assert ids == [thermal]
        if reason == "recorder_failure":
            raise RuntimeError("offline")
        rows = [_state(t, {"unavailable_heat": "unavailable", "unknown_heat": "unknown"}.get(reason, "0"),
                       heat_arrival_sample=[t // 120, 0.0 if reason == "no_peak" else 4.0])
                for t in range(int(now) - 8 * 3600, int(now), 120) if t >= start]
        return {thermal: rows[:1] if reason == "gap" else rows}
    monkeypatch.setattr(tracker, "_history", get_history)
    res = await tracker.async_plan_start(hass, coord, object(), now=now)
    if reason in (None, "radiators", "fan_coils"):
        assert res is not None
        assert res.room_c == 20.0
        assert res.delay_h == 1.0
        assert res.pending_kw[0] < 4.0 < res.pending_kw[1]
        assert res.observed_peak_kw == 4.0
    else:
        assert res is None
