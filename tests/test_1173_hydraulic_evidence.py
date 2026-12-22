"""Synchronized source → observation → rendered card. Test data only, no device writes."""
from __future__ import annotations

from datetime import UTC, datetime
import shutil
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_3WAY_VALVE, ATTR_BOILER_DHW_DEMAND, ATTR_BOILER_OPERATION_DEMAND, ATTR_BUH_STEP1,
    ATTR_DEFROST_OPERATION, ATTR_FLOW_SENSOR, ATTR_INLET_WATER_R4T, ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE, ATTR_LEAVING_WATER_AFTER_BUH, ATTR_WATER_PUMP_OPERATION,
    SOURCE_TYPE_AUTO, SOURCE_TYPE_MONOLITHIC,
)
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.engine.hydraulic_evidence import KEY, ROLES, InputWatermarks, Window
from custom_components.daikin_cycle_ml.sensor import _attrs_thermal_power_live
from tests.test_efficiency_min_flow_dt import _live
from tests.test_efficiency_native_card import _run, _set, _text
from tests.test_v2_flap_recovery_e2e import _bare, _full_attrs

SOURCE = "sensor.althermasensors"
END = 1_798_000_000.0
NODE = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")


def _reading(now=END, *, dt=1.91, flow=15):
    attrs = {**_full_attrs(), ATTR_INV_FREQUENCY_RPS: 20, ATTR_FLOW_SENSOR: flow,
             ATTR_LEAVING_WATER_AFTER_BUH: 30 + dt, ATTR_INLET_WATER_R4T: 30,
             ATTR_BOILER_OPERATION_DEMAND: False, ATTR_BOILER_DHW_DEMAND: False}
    snap = DataSnapshot(state="running", mode="heating", last_sample_ts=now,
                        cycle_start_ts=END - 4000, attrs=attrs)
    obs = {"source": SOURCE, "epoch": "a", "meter": "meter-a", "origin": "independent_heat_meter",
           "meter_kw": round(4.186 * dt * flow / 60, 2), "supply_key": ATTR_LEAVING_WATER_AFTER_BUH,
           "dt_error_k": 0.6, **{k + "_ts": now for k in ROLES}}
    return snap, obs


def _ready(window, **inputs):
    for offset in range(1800, -1, -30):
        snap, obs = _reading(END - offset, **inputs)
        result = window.update(snap, SOURCE, obs)
        assert ("steady" in result) == (offset == 0)
    return result


@pytest.mark.parametrize("source_type", [SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_AUTO])
async def test_real_source_selection_never_restamps_cached_roles(hass, monkeypatch, source_type):
    c = _bare(source_type)
    c.hass = hass
    c.detector.state = "running"
    c.detector.snapshot.return_value = {"mode": "heating", "start_ts": END - 4000}
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.async_check_repairs", AsyncMock())
    now = datetime.now().timestamp()
    snap, raw = _reading(now - 5)
    raw["return_ts"] = now - 100
    hass.states.async_set(SOURCE, "on", {**snap.attrs, KEY: raw})
    hass.states.async_set("sensor.other", "on", {**snap.attrs, KEY: _reading(now)[1]})
    for _ in range(2):
        actual = await c._async_update_data()
        assert actual.errors == 0
        attrs = _attrs_thermal_power_live(actual, c)
        evidence = attrs["hydraulic_observation"]
        assert evidence["valid_until"] == {r: now + 85 for r in ROLES if r != "return"}
        assert "steady" not in evidence and "meter-a" not in repr(evidence)
    hass.states.async_set(SOURCE, "on", snap.attrs)
    assert (await c._async_update_data()).hydraulic_observation == {"valid_until": {}}
    assert c._hydraulic_window is None


@pytest.mark.parametrize("change", [
    {"source": "sensor.other"}, {"epoch": ""}, {"meter": None}, {"origin": "flow_dt"},
    {"meter_kw": 8}, {"meter_kw": True}, {"operation_ts": END + 1}, {"flow_ts": END - 91},
    {"supply_ts": END - 11}, {"dt_error_k": float("nan")}, {"dt_error_k": 2},
    {"supply_key": "different"}, {"return_ts": "now"}, {"meter_ts": None},
])
def test_bad_provenance_breaks_continuity(change):
    window = Window()
    _ready(window)
    snap, raw = _reading()
    assert "steady" not in window.update(snap, SOURCE, {**raw, **change})
    assert "steady" not in window.update(snap, SOURCE, raw)


@pytest.mark.parametrize("change", [
    {"mode": "cooling"}, {"state": "idle"}, {"is_hybrid": True}, {"is_bivalent": True},
    {"boiler_active": True}, {"hydraulics_source_unavailable": True},
    {"unavailable_hydraulic_inputs": ("flow",)}, {"cycle_start_ts": END + 1},
])
def test_known_transitions_invalidate_previous_window(change):
    window = Window()
    _ready(window)
    snap, raw = _reading()
    for name, value in change.items():
        setattr(snap, name, value)
    assert "steady" not in window.update(snap, SOURCE, raw)


@pytest.mark.parametrize(("key", "value"), [
    (ATTR_DEFROST_OPERATION, True), (ATTR_IU_OPERATION_MODE, "DHW"), (ATTR_3WAY_VALVE, None),
    (ATTR_BUH_STEP1, True), (ATTR_BOILER_OPERATION_DEMAND, None), (ATTR_WATER_PUMP_OPERATION, False),
    (ATTR_INV_FREQUENCY_RPS, 0), (ATTR_FLOW_SENSOR, 0), (ATTR_LEAVING_WATER_AFTER_BUH, 28.09),
    (ATTR_LEAVING_WATER_AFTER_BUH, 31.49), (ATTR_INLET_WATER_R4T, None),
])
def test_unfit_readings_cannot_hold_a_verdict(key, value):
    window = Window()
    _ready(window)
    snap, raw = _reading()
    snap.attrs[key] = value
    assert "steady" not in window.update(snap, SOURCE, raw)


def test_continuity_gap_replay_and_comparable_load():
    window = Window()
    evidence = _ready(window)
    snap, raw = _reading()
    assert window.update(snap, SOURCE, raw) == evidence
    assert window.update(snap, SOURCE, None) == {}
    for change in ({"epoch": "b"}, {"meter": "b"}, {"meter_kw": 2.4}):
        _ready(window)
        snap, raw = _reading(END + 30)
        assert "steady" not in window.update(snap, SOURCE, {**raw, **change})
    for delay in (-1, 91):
        _ready(window)
        snap, raw = _reading(END + delay)
        assert "steady" not in window.update(snap, SOURCE, raw)
    _ready(window)
    snap, raw = _reading(END + 5)
    raw["return_ts"] = END
    assert "steady" not in window.update(snap, SOURCE, raw)
    _ready(window)
    snap, raw = _reading(END + 30)
    snap.attrs[ATTR_INV_FREQUENCY_RPS] = 28
    assert "steady" not in window.update(snap, SOURCE, raw)
    for t in range(60, 691, 30):
        snap, raw = _reading(END + t)
        evidence = window.update(snap, SOURCE, raw)
    assert evidence["steady"]["minutes"] == 10


def _card(dt=1.91, flow=15, lang="en", minimum=None):
    evidence = _ready(Window(), dt=dt, flow=flow)
    case = _live(evidence["steady"]["kw"], flow, dt, minimum, lang)
    now = datetime.fromisoformat(case["now"]).timestamp()
    evidence["valid_until"] = dict.fromkeys(ROLES, now + 80)
    _set(case, "hp_specs", kw=8)
    _set(case, "current_cycle", state="heating", started_at=now - 3600)
    return _set(case, "thermal_power_live", input_dt_signed_k=dt, input_rps=20,
                input_operation_mode="heating", hydraulic_observation=evidence)


@NODE
@pytest.mark.parametrize(("lang", "phrase"), [
    ("en", "low output"), ("nl", "laag verwarmingsvermogen"),
    ("fr", "faible puissance"), ("it", "bassa potenza"),
])
def test_measured_window_and_direct_flow_warning(lang, phrase):
    out = _run({
        "light": _card(lang=lang),
        "low": _card(2, 35, lang),
        "high": _card(10, 8, lang, 11),
        "uncertain": _card(2.6, 15, lang),
        "reference": _card(1.91, 15, lang, 11),
    })["cases"]
    for name, key in {"light": "w_low_load", "low": "w_steady_low", "high": "w_steady_high",
                      "uncertain": "w_dt_low", "reference": "w_dt_flow_limit"}.items():
        assert out[name]["v"]["water"] == ["info", key], name
        assert out[name]["html"]["advice"].count('data-dx="no_flow"') == int(name == "high")
    assert phrase in _text(out["light"]["html"]["live"])
    for name in ("light", "low", "high"):
        assert "10 min" in _text(out[name]["html"]["live"])


@NODE
def test_per_role_expiry_and_assisted_heat():
    now = datetime.fromisoformat(_card()["now"]).timestamp()
    cases = {}
    for k in ROLES:
        valid = {**dict.fromkeys(ROLES, now + 45), k: now}
        cases[k] = _set(_card(), "thermal_power_live", input_flow_lmin=0,
                        hydraulic_observation={"valid_until": valid})
    cases["assisted"] = _set(_card(), "thermal_power_live", hydraulics_assisted=True, input_flow_lmin=0)
    out = _run(cases)["cases"]
    for name, result in out.items():
        assert result["v"]["hydraulics"][1] == ("h_no_sensor" if name == "flow" else "h_no_flow")
    for name, key in {"supply": "w_no_data", "return": "w_no_dt", "operation": "w_dt_observed",
                      "assisted": "w_dt_observed"}.items():
        assert out[name]["v"]["water"][1] == key


@NODE
async def test_selected_composite_to_card_and_back_to_frozen(hass, monkeypatch, freezer):
    """Observe actual coordinator selection over simulated acquisition clocks."""
    c = _bare(SOURCE_TYPE_AUTO)
    c.hass = hass
    c.detector.state = "running"
    c.detector.snapshot.return_value = {"mode": "heating", "start_ts": END - 4000}
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.async_check_repairs", AsyncMock())
    for now in range(int(END) - 1800, int(END) + 1, 60):
        freezer.move_to(datetime.fromtimestamp(now, UTC))
        snap, raw = _reading(now)
        hass.states.async_set(SOURCE, "on", {**snap.attrs, KEY: raw})
        actual = await c._async_update_data()
        assert actual.errors == 0
    attrs = _attrs_thermal_power_live(actual, c)
    assert attrs["hydraulic_observation"]["steady"]["minutes"] == 10
    case = _card()
    case["now"] = datetime.fromtimestamp(END, UTC).isoformat()
    _set(case, "current_cycle", started_at=END - 4000)
    _set(case, "thermal_power_live", **attrs)
    assert _run({"actual": case})["cases"]["actual"]["v"]["water"] == ["info", "w_low_load"]
    hass.states.async_set(SOURCE, "on", {KEY: raw, ATTR_FLOW_SENSOR: 0})
    frozen = await c._async_update_data()
    assert c._hydraulic_window is None
    assert "steady" not in frozen.hydraulic_observation
    assert "flow" not in frozen.hydraulic_observation["valid_until"]
    _set(case, "thermal_power_live", **_attrs_thermal_power_live(frozen, c))
    assert _run({"conflicting": case})["cases"]["conflicting"]["v"]["hydraulics"] == ["info", "h_no_sensor"]
    freezer.tick(30)
    hass.states.async_set(SOURCE, "on", {KEY: {**raw, "flow_ts": END + 30}, ATTR_FLOW_SENSOR: 0})
    recovered = await c._async_update_data()
    assert recovered.hydraulic_observation["valid_until"]["flow"] == END + 120
    case["now"] = datetime.fromtimestamp(END + 30, UTC).isoformat()
    _set(case, "thermal_power_live", **_attrs_thermal_power_live(recovered, c))
    assert _run({"measured": case})["cases"]["measured"]["v"]["hydraulics"] == ["bad", "h_no_flow"]



@NODE
@pytest.mark.parametrize("source_type", [SOURCE_TYPE_MONOLITHIC, SOURCE_TYPE_AUTO])
async def test_selected_timed_source_cannot_fall_back_to_untimed_flow(
    hass, monkeypatch, freezer, source_type,
):
    """Missing/foreign metadata must not validate a partial zero after timed readings."""
    c = _bare(source_type)
    c.hass = hass
    c.detector.state = "running"
    c.detector.snapshot.return_value = {"mode": "heating", "start_ts": END - 4000}
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.async_check_repairs", AsyncMock())
    snap, raw = _reading(END)
    cases = {}
    for name, attrs, second in (
        ("legacy_before_timed", {ATTR_FLOW_SENSOR: 0}, -5),
        ("timed", {**snap.attrs, KEY: raw}, 0),
        ("foreign", {ATTR_FLOW_SENSOR: 0, KEY: {**raw, "source": "sensor.foreign"}}, 5),
        ("missing", {ATTR_FLOW_SENSOR: 0}, 6),
        ("same_stamp", {ATTR_FLOW_SENSOR: 0, KEY: raw}, 7),
        ("fresh_zero", {ATTR_FLOW_SENSOR: 0, KEY: {**raw, "flow_ts": END + 30}}, 30),
        ("switched_legacy", {ATTR_FLOW_SENSOR: 0}, 35),
        ("back_after_switch", {ATTR_FLOW_SENSOR: 0}, 36),
    ):
        freezer.move_to(datetime.fromtimestamp(END + second, UTC))
        if name == "switched_legacy":
            c.source_entity = "sensor.replacement"
        elif name == "back_after_switch":
            c.source_entity = SOURCE
        hass.states.async_set(c.source_entity, "on", attrs)
        actual = await c._async_update_data()
        assert actual.errors == 0
        if name in {"foreign", "missing"}:
            assert actual.hydraulic_observation == {"valid_until": {}}
        case = _card()
        case["now"] = datetime.fromtimestamp(END + second, UTC).isoformat()
        _set(case, "current_cycle", started_at=END - 4000)
        cases[name] = _set(case, "thermal_power_live", **_attrs_thermal_power_live(actual, c))
    out = _run(cases)["cases"]
    for name, verdict in {
        "legacy_before_timed": ["bad", "h_no_flow"],
        "timed": ["info", "h_observed"],
        "foreign": ["info", "h_no_sensor"],
        "missing": ["info", "h_no_sensor"],
        "same_stamp": ["info", "h_no_sensor"],
        "fresh_zero": ["bad", "h_no_flow"],
        "switched_legacy": ["bad", "h_no_flow"],
        "back_after_switch": ["bad", "h_no_flow"],
    }.items():
        assert out[name]["v"]["hydraulics"] == verdict, name


def test_flow_watermark_with_conflict_and_recovery():
    w = InputWatermarks()
    good, meta = _reading()
    different, _ = _reading(flow=0)
    assert w.qualify(good, SOURCE, None) is None
    assert w.qualify(good, "sensor.other", meta) is meta
    for epoch in ("", None):
        assert w.qualify(good, SOURCE, {**meta, "epoch": epoch})["flow_ts"] is None
    for changes in ({"flow_ts": None}, {"flow_ts": END - 90}, {"flow_ts": END + 1}):
        bad_meta = {**meta, **changes}
        assert w.qualify(good, SOURCE, bad_meta) is bad_meta
    for value in (None, True, -0.5, 1001):
        good.attrs[ATTR_FLOW_SENSOR] = value
        assert w.qualify(good, SOURCE, meta) is meta
    good.attrs[ATTR_FLOW_SENSOR] = 15
    assert w.qualify(good, SOURCE, meta) is meta
    assert w.qualify(good, SOURCE, meta) is meta
    assert w.qualify(different, SOURCE, {**meta, "flow_ts": END - 1})["flow_ts"] is None
    assert w.qualify(different, SOURCE, meta)["flow_ts"] is None
    assert w.qualify(good, SOURCE, meta)["flow_ts"] is None
    newer, new_meta = _reading(END + 30, flow=0)
    assert w.qualify(newer, SOURCE, new_meta) is new_meta
    assert w.qualify(newer, SOURCE, {**new_meta, "epoch": "b"})["flow_ts"] is None
    latest, latest_meta = _reading(END + 60)
    other_epoch = {**latest_meta, "epoch": "b"}
    assert w.qualify(latest, SOURCE, other_epoch) is other_epoch
    assert w.qualify(latest, SOURCE, {**other_epoch, "epoch": "a"})["flow_ts"] is None
    assert w.qualify(latest, SOURCE, {**other_epoch, "epoch": "a", "flow_ts": END + 30})["flow_ts"] is None
    assert w.qualify(latest, SOURCE, other_epoch) is other_epoch
    other_source = {**meta, "source": "sensor.other"}
    assert w.qualify(good, "sensor.other", other_source) is other_source


@NODE
@pytest.mark.parametrize(("role", "attr", "expected"), [
    ("supply", ATTR_LEAVING_WATER_AFTER_BUH, "w_no_data"),
    ("return", ATTR_INLET_WATER_R4T, "w_no_dt"),
])
async def test_conflicting_temperature_receipt_is_not_fresh(hass, monkeypatch, freezer, role, attr, expected):
    """Do not qualify a changed temperature with its earlier measurement time."""
    freezer.move_to(datetime.fromtimestamp(END, UTC))
    c = _bare(SOURCE_TYPE_AUTO)
    c.hass = hass
    c.detector.state = "running"
    c.detector.snapshot.return_value = {"mode": "heating", "start_ts": END - 4000}
    monkeypatch.setattr("custom_components.daikin_cycle_ml.coordinator.async_check_repairs", AsyncMock())
    original, raw = _reading()
    hass.states.async_set(SOURCE, "on", {**original.attrs, KEY: raw})
    measured = await c._async_update_data()
    assert role in measured.hydraulic_observation["valid_until"]
    freezer.tick(30)
    raw = {**raw, "flow_ts": END + 30}
    changed = {**original.attrs, attr: original.attrs[attr] + 1}
    hass.states.async_set(SOURCE, "on", {**changed, KEY: raw})
    conflicting = await c._async_update_data()
    case = _card()
    case["now"] = datetime.fromtimestamp(END + 30, UTC).isoformat()
    _set(case, "current_cycle", started_at=END - 4000)
    _set(case, "thermal_power_live", **_attrs_thermal_power_live(conflicting, c))
    assert _run({"conflicting": case})["cases"]["conflicting"]["v"]["water"][1] == expected
    assert role not in conflicting.hydraulic_observation["valid_until"]
    assert conflicting.hydraulic_observation["valid_until"]["flow"] == END + 120
    freezer.tick(30)
    hass.states.async_set(SOURCE, "on", {**changed, KEY: {**raw, role + "_ts": END + 60}})
    recovered = await c._async_update_data()
    assert recovered.hydraulic_observation["valid_until"][role] == END + 150
