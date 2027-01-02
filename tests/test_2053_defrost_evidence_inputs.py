"""Defrost evidence keeps what a normal installation reports.

A meter that reports more often than the heat pump, a weather service that
reports every half hour and a source that is away for two minutes now and then.
Relative times only, no household trace.
"""
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from custom_components.daikin_cycle_ml import defrost_capture as capture
from custom_components.daikin_cycle_ml.const import (
    ATTR_DEFROST_OPERATION,
    ATTR_INLET_WATER_R4T,
    ATTR_LEAVING_WATER_BEFORE_BUH,
    CONF_WEATHER_ENTITY,
)
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.engine.defrost_evidence import DefrostEvidence, Observation
from custom_components.daikin_cycle_ml.engine.reversal_learning import project

from tests.test_defrost_capture import _inputs, _state

COIL = "O/U Heat Exch. Temp.(R4T)"


def _s(t: float, **kw: object) -> Observation:
    return replace(Observation(t, "pump", True, "heating", False, False, False, 4, 5, 80, 800, 3, 0), **kw)


def _after_event() -> DefrostEvidence:
    e = DefrostEvidence()
    for t, on in ((0, False), (60, True), (120, False), (180, False)):
        e.observe(_s(t, defrost=on))
    assert e.exposure_s == 60
    return e


def test_short_loss_keeps_the_running_time() -> None:
    e = _after_event()
    e.hold(240, lost=True)
    assert e.exposure_s is None
    e.hold(270, lost=True)                  # every lost tick holds again
    e.observe(_s(307))
    assert e.exposure_s == e.heating_exposure_s == 187
    e.observe(_s(437))                      # no lost tick, only a late report
    assert e.exposure_s == 317
    e.observe(_s(467, mode="dhw"))
    e.observe(_s(527, mode="dhw"))
    e.hold(530, lost=True)
    e.observe(_s(587, mode="dhw"))
    assert e.exposure_s == 467 and e.heating_exposure_s == 317
    e.heating_exposure_s = None
    e.hold(590, lost=True)
    e.observe(_s(650, mode="dhw"))
    assert e.exposure_s == 530 and e.heating_exposure_s is None


@pytest.mark.parametrize("back", [
    {"ts": 391}, {"compressor": False}, {"mode": "dhw"}, {"defrost": True}, {"phase": True}, {"source": "other"},
])
def test_a_loss_that_can_hide_something_still_ends_it(back: dict) -> None:
    e = _after_event()
    e.hold(240, lost=True)
    e.observe(_s(300, **back) if "ts" not in back else _s(back["ts"]))
    assert e.exposure_s is None
    e.observe(_s(420))
    assert e.exposure_s is None             # a held value is used once


def test_a_loss_during_a_reversal_is_not_bridged() -> None:
    e = _after_event()
    e.observe(_s(240, defrost=True))
    e.hold(300, lost=True)
    e.observe(_s(360))
    assert e.exposure_s is None


def test_newer_meter_and_idle_backup_heater_count() -> None:
    coord, snap, raw, meter = _inputs()
    coord.buh_power_sensor = "sensor.backup"
    coord.hass.states["sensor.backup"] = _state(524, "sensor.backup", "-1.5", {"unit_of_measurement": "W"})
    snap.last_sample_ts = 530
    meter.last_reported = datetime.fromtimestamp(524, UTC)
    obs = capture._observe(coord, snap, raw, {}, meter, {})
    assert obs and obs.ts == 500 and obs.electric_w == 800 and obs.buh_w == 0
    meter.state = "-0.1"                    # only an idle backup heater may read below zero
    assert capture._observe(coord, snap, raw, {}, meter, {}).electric_w is None


@pytest.mark.parametrize(("age", "expected"), [(1700, 86), (3601, None), (-10, None)])
def test_humidity_lasts_as_long_as_a_weather_report(age: int, expected: int | None) -> None:
    coord, snap, raw, meter = _inputs(t=5000)
    coord.options = {CONF_WEATHER_ENTITY: "weather.home"}
    snap.last_sample_ts = 5020
    coord.hass.states["weather.home"] = _state(5000 - age, "weather.home", "rainy", {"humidity": 86})
    if age == 3601:
        snap.last_sample_ts = 5000
    obs = capture._observe(coord, snap, raw, {}, meter, {})
    assert obs and obs.rh_pct == expected


async def test_replay_learns_the_pattern_and_the_energy() -> None:
    """Twelve reversals about six hours of running apart, with two short losses between each."""
    coord, _, raw, meter = _inputs()
    raw.attributes[COIL] = 3
    t = 1_000_000.0
    for _ in range(12):
        for minute in range(366):
            t += 60
            on = minute >= 360
            if minute in (100, 101, 250, 251):
                if minute in (100, 250):
                    capture.hold(coord, t, lost=True)
                continue
            raw.attributes.update({ATTR_DEFROST_OPERATION: "ON" if on else "OFF",
                                   ATTR_INLET_WATER_R4T: 26 if on else 20, ATTR_LEAVING_WATER_BEFORE_BUH: 23})
            raw.last_reported = datetime.fromtimestamp(t, UTC)
            meter.last_reported = datetime.fromtimestamp(t + 24, UTC)
            snap = DataSnapshot(attrs=dict(raw.attributes), last_sample_ts=t + 30)
            await capture.observe(coord, snap, raw, {}, meter, {})
    events = coord._defrost_evidence["events"]
    assert len(events) == 11                # the twelfth still runs
    assert all(row["electric_kwh"] == pytest.approx(0.08) for row in events)
    assert all(row["exposure_s"] == pytest.approx(21540, abs=60) for row in events[1:])
    view, _ = project(coord._defrost_evidence, [], t)
    assert view["periodic"]["status"] == "qualified"
    assert view["categories"]["periodic_likely"]["count"] == 10
