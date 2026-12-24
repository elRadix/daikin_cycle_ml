"""#1632: the rooms take less heat than the heat pump makes. The fixture is a day of one home with fan coils."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml import binary_sensor as bs
from custom_components.daikin_cycle_ml.const import (
    ATTR_DEFROST_OPERATION, ATTR_LEAVING_WATER_BEFORE_BUH, ATTR_LW_SETPOINT,
)
from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator as Coordinator, DataSnapshot
from custom_components.daikin_cycle_ml.engine.heat_uptake import HeatUptake
from tests.test_467_performance_card import _run
from tests.test_478_performance_replay import _reported
from tests.test_efficiency_native_card import _set, _text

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
        c._record_heat_uptake(1_798_000_000 + minute * 60, DataSnapshot(
            **{"state": "running", "mode": "heating", "attrs": attrs, **changes}))
    return c


def test_the_binary_sensor():
    spec = next(s for s in bs.BINARY_SENSOR_DEFS if s["key"] == "heat_not_taken_up")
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
    assert spec["state_fn"](None, Coordinator.__new__(Coordinator)) is False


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
        assert ("6.3 K" if lang == "en" else "6,3 K") in texts[lang] and "{k}" not in cards[lang]["html"], lang
    assert "Open more fan coils or valves" in texts["en"] and "of kranen open, of laat de ventilatoren sneller" in texts["nl"]
    assert cards["none"]["key"] != "surplus"


def test_names_and_docs_in_every_language():
    root = Path(bs.__file__).parent
    names = {lang: json.loads((root / f"translations/{lang}.json").read_text())["entity"]["binary_sensor"]["heat_not_taken_up"]["name"]
             for lang in LANGS}
    assert len(set(names.values())) == len(LANGS)
    recipe = (root.parents[1] / "docs/RECIPES.md").read_text()
    assert "binary_sensor.daikin_cycle_ml_" + re.sub(r"\W+", "_", names["en"].lower()) in recipe
