"""#1632: the water stays far above its target while heating. The fixture is a day of one home with fan coils."""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import binary_sensor as bs
from custom_components.daikin_cycle_ml.const import (
    ATTR_DEFROST_OPERATION,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    ATTR_LW_SETPOINT,
    SOURCE_TYPE_MONOLITHIC,
)
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator as Coordinator
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.engine.heat_uptake import HeatUptake
from tests.test_467_performance_card import _run
from tests.test_478_performance_replay import _reported
from tests.test_574_blueprint_support import SRC
from tests.test_efficiency_native_card import _set, _text
from tests.test_v2_flap_recovery_e2e import _full_attrs
from tests.test_v2_ha_lifecycle_e2e import _make_entry, _patch_platforms, _teardown

DAY = json.loads((Path(__file__).parent / "fixtures/heat_uptake_1632.json").read_text())
LANGS = ("en", "nl", "fr", "it", "de", "pl")


def _feed(up: HeatUptake, start: int, minutes: int, water: float | None, target: float | None, heating: bool = True) -> bool:
    for minute in range(start, start + minutes):
        up.update(minute * 60.0, water, target, heating=heating)
    return up.on


def test_a_real_day_with_fan_coils():
    up, found = HeatUptake(), []
    for minute, (water, target, heating) in enumerate(DAY["rows"]):
        was = up.on
        if up.update(minute * 60.0, water, target, heating=bool(heating)) and not was:
            found.append([minute, None, None])
        elif was and not up.on:
            found[-1][1:] = [minute, bool(heating)]
    assert len(found) == 5
    ended = [f for f in found if f[1] is not None]
    # Three of the four that ended did so because the compressor stopped, within 20 minutes.
    assert len(ended) == 4 and sum(not heating and end - start <= 20 for start, end, heating in ended) == 3


def test_on_after_ten_minutes_and_off_near_the_target():
    up = HeatUptake()
    assert not _feed(up, 0, 10, 34.0, 28.0) and _feed(up, 10, 1, 34.0, 28.0)
    assert (up.over_k, up.water_c, up.target_c, up.since) == (6.0, 34.0, 28.0, 0.0)
    assert _feed(up, 11, 5, 31.2, 28.0)                          # hysteresis
    assert not _feed(up, 16, 1, 30.9, 28.0) and up.since is None and up.over_k == 2.9
    assert not _feed(up, 17, 30, 32.5, 28.0)                     # the unit's own overshoot


def test_what_does_not_count():
    for water, target, heating in ((None, 28.0, True), (34.0, None, True), (float("nan"), 28.0, True),
                                   (34.0, 0.0, True), (0.0, 28.0, True), (50.0, 28.0, False)):
        up = HeatUptake()
        assert not _feed(up, 0, 30, water, target, heating) and up.over_k is None
    up = HeatUptake()
    _feed(up, 0, 9, 34.0, 28.0)
    assert not _feed(up, 20, 10, 34.0, 28.0)                     # a silence starts again
    _feed(up, 30, 1, 34.0, 28.0)
    assert up.on and not up.update(20 * 60.0, 34.0, 28.0, heating=True)     # so does a clock set back
    lowered = HeatUptake()
    _feed(lowered, 0, 5, 35.0, 35.0)
    assert not _feed(lowered, 5, 30, 35.0, 28.0)                 # the water has yet to follow
    assert lowered.over_k == 7.0 and _feed(lowered, 35, 12, 35.0, 28.0)


def _coordinator(**changes) -> Coordinator:
    c = Coordinator.__new__(Coordinator)
    attrs = {ATTR_LEAVING_WATER_BEFORE_BUH: 34.0, ATTR_LW_SETPOINT: 28.0, **changes.pop("attrs", {})}
    for minute in range(12):
        now = 1_798_000_000 + minute * 60
        c._record_heat_uptake(now, DataSnapshot(
            last_success_ts=now, **{"state": "running", "mode": "heating", "attrs": attrs, **changes}))
    return c


def test_the_binary_sensor():
    spec = next(s for s in bs.BINARY_SENSOR_DEFS if s["key"] == "heat_surplus")
    c = _coordinator()
    assert spec["state_fn"](None, c) is True
    found = spec["attr_fn"](None, c)
    assert found == {"above_target_k": 6.0, "water_c": 34.0, "target_c": 28.0, "since": "2026-12-23T04:26:40+00:00"}
    assert set(found) - {"since"} == bs.DaikinCycleMLBinarySensor._unrecorded_attributes
    for case in (dict(mode="dhw"), dict(state="idle"), dict(boiler_active=True), dict(attrs={ATTR_DEFROST_OPERATION: "ON"}),
                 dict(attrs={"BUH Step1": "ON"}), dict(mode="cooling")):
        off = _coordinator(**case)
        assert spec["state_fn"](None, off) is False, case
        assert set(spec["attr_fn"](None, off).values()) == {None}


async def _surplus(hass, freezer, source_type):
    """A real coordinator after 11 minutes of heating with 34 °C water and a 28 °C target."""
    freezer.move_to("2026-12-14T18:00:00+00:00")
    _patch_platforms(hass)
    entry = _make_entry(hass, "surplus", source_type)
    c = Coordinator(hass, entry)
    frame = {**_full_attrs(), ATTR_INV_FREQUENCY_RPS: 25, ATTR_LEAVING_WATER_BEFORE_BUH: 34.0, ATTR_LW_SETPOINT: 28.0}
    sensor = bs.DaikinCycleMLBinarySensor(c, "heat_surplus", "x", lambda s, c: c.heat_uptake_now().on, attr_fn=bs._uptake_attrs)
    await _heat(hass, freezer, c, frame, 22)
    assert c.data.mode == "heating" and sensor.is_on is True and c.lwt_tracking_now()["surplus_k"] == 6.0
    return entry, c, frame, sensor


async def _heat(hass, freezer, c, frame, ticks):
    for _ in range(ticks):
        freezer.tick(30)
        hass.states.async_set(SRC, "Online", frame, force_update=True)
        c.data = await c._async_update_data()
        assert not c.data.errors and not c.data.report_hold


def _unknown(c, sensor) -> bool:
    return (sensor.is_on is None and sensor.extra_state_attributes["reason_unknown"] == "no_fresh_readings"
            and sensor.extra_state_attributes["above_target_k"] is None and "surplus_k" not in c.lwt_tracking_now())


@pytest.mark.parametrize("loss", ["removed", "unavailable", "partial", "silent", "error"])
async def test_a_lost_source_ends_the_hint_and_starts_the_time_again(hass, freezer, monkeypatch, loss):
    entry, c, frame, sensor = await _surplus(hass, freezer, SOURCE_TYPE_MONOLITHIC)
    try:
        if loss == "removed":
            hass.states.async_remove(SRC)
        elif loss == "unavailable":
            hass.states.async_set(SRC, "unavailable", {})
        elif loss == "partial":
            hass.states.async_set(SRC, "Online", {ATTR_LW_SETPOINT: 28.0})
        elif loss == "error":
            monkeypatch.setattr(c, "_track_setpoint", lambda attrs: 1 / 0)
        freezer.tick(150 if loss == "silent" else 30)
        c.data = await c._async_update_data()
        assert _unknown(c, sensor)
        monkeypatch.undo()
        await _heat(hass, freezer, c, frame, 20)
        assert sensor.is_on is False and "reason_unknown" not in sensor.extra_state_attributes
        await _heat(hass, freezer, c, frame, 1)
        assert sensor.is_on is True
    finally:
        await _teardown(hass, entry)


def test_a_split_source_may_repeat_a_report_for_two_minutes():
    c = _coordinator()
    up, last = c.heat_uptake_now(), 1_798_000_000 + 11 * 60
    up.hold(last + 120, lost=False)
    assert up.on and up.known and up.over_k == 6.0
    up.hold(last + 121, lost=False)
    assert not up.on and not up.known and up.since is None


def test_the_performance_sensor_carries_it_only_while_on():
    for c, extra in ((_coordinator(), {"surplus_k": 6.0}), (_coordinator(mode="dhw"), {})):
        c._rps_top = lambda: None
        c._lwt_motion().record(1_798_000_000, 34.0, 28.0)
        found = c.lwt_tracking_now()
        assert {k: v for k, v in found.items() if k == "surplus_k"} == extra


@pytest.fixture(scope="module")
def cards() -> dict:
    track = {"hold": "collecting", "gap_k": None, "collected_min": 12, "rps": 25}
    over = dict(lwt_c=34.6, lw_setpoint_c=28.3, input_rps=25)
    cases = {lang: _set(_reported(lang), "thermal_power_live", "3.9", lwt_tracking={**track, "surplus_k": 6.3}, **over) for lang in LANGS}
    cases["none"] = _set(_reported("en"), "thermal_power_live", "3.9", lwt_tracking=track, **over)
    return _run(cases)["cases"]


def test_the_performance_card_says_what_to_do(cards):
    texts = {lang: _text(cards[lang]["html"]) for lang in LANGS}
    for lang in LANGS:
        assert (cards[lang]["lvl"], cards[lang]["key"]) == ("watch", "surplus"), lang
        assert ("+6.3 K" if lang == "en" else "+6,3 K") in texts[lang] and "{k}" not in cards[lang]["html"], lang
    assert "The rooms may take less heat" in texts["en"] and "Misschien nemen de kamers minder warmte op" in texts["nl"]
    assert cards["none"]["key"] != "surplus"


def test_names_and_docs_in_every_language():
    root = Path(bs.__file__).parent
    names = {lang: json.loads((root / f"translations/{lang}.json").read_text())["entity"]["binary_sensor"]["heat_surplus"]["name"]
             for lang in LANGS}
    assert len(set(names.values())) == len(LANGS)
    recipe = (root.parents[1] / "docs/RECIPES.md").read_text()
    assert "binary_sensor.daikin_cycle_ml_" + re.sub(r"\W+", "_", names["en"].lower()) in recipe


@pytest.mark.parametrize("missing", [ATTR_LEAVING_WATER_BEFORE_BUH, ATTR_LW_SETPOINT])
def test_fresh_heating_report_without_required_temperature_is_unknown(missing):
    c = _coordinator(attrs={missing: None})
    c.data = DataSnapshot(state="running", mode="heating")
    c.entry = SimpleNamespace(entry_id="audit", data={})
    sensor = bs.DaikinCycleMLBinarySensor(c, "heat_surplus", "x", lambda s, c: c.heat_uptake_now().on,
                                          attr_fn=bs._uptake_attrs)
    assert sensor.is_on is None
    assert sensor.extra_state_attributes["reason_unknown"] == "no_fresh_readings"
