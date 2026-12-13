"""#596 PR 3: forecast turnover for the mild-weather turnover guard.

The integration tells the blueprints whether the forecast stays above the
learned turnover point over the floor's window (``mild_ahead``); the guard
(1.2.0, opt-in) then holds back before the mild hours instead of after the
room overheated, and keeps holding until the forecast turns colder."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml.engine import lwt_trim_forecast as lt
from custom_components.daikin_cycle_ml.engine.blueprint_tuning import BLUEPRINT_VERSIONS
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup as _setup_entry
from tests.test_574_blueprints import DCM, HASS, _automation_attrs, _ctl, _run, _setup, _stop, _vals

GUARD = "mild_weather_turnover_guard.yaml"
QUIET = "select.hc_quiet_quiet_mode"


def _weather(now: float, temps: list[float], age_s: float = 0.0) -> dict[str, Any]:
    return {"rows": [{"ts": now - 1800 + i * 3600, "t": t, "cloud": 50.0} for i, t in enumerate(temps)],
            "ok_ts": now - age_s}


# ---------- the integration ----------

def test_mild_ahead() -> None:
    now = 1_800_000_000.0
    mild = _weather(now, [9.0, 10.0, 12.0, 11.0, 9.5, 9.0, 8.0, 7.0])
    r = lt.mild_ahead(mild, now, 8.0, "radiators")
    assert r == {"mild_ahead": True, "mild_ahead_h": 3.0, "outdoor_min_ahead_c": 9.0}   # at least 3 h
    # underfloor with 6 cm screed looks 6 h ahead: 8.0 at the end is not above 8
    assert lt.mild_ahead(mild, now, 8.0, "underfloor", 6) == {
        "mild_ahead": False, "mild_ahead_h": 6.0, "outdoor_min_ahead_c": 8.0}
    unknown = {"mild_ahead": None, "mild_ahead_h": 3.0, "outdoor_min_ahead_c": None}
    assert lt.mild_ahead(mild, now, None, "radiators") == unknown                  # turnover not learned
    assert lt.mild_ahead(None, now, 8.0, "radiators") == unknown                   # no weather entity
    assert lt.mild_ahead(_weather(now, [12.0] * 8, age_s=4 * 3600), now, 8.0, "radiators") == unknown
    assert lt.mild_ahead(_weather(now, [12.0]), now, 8.0, "radiators") == unknown  # covers < 75 %


async def test_live_flags_carry_it(hass: HomeAssistant) -> None:
    entry = await _setup_entry(hass, {"compressor_rps_threshold": 3, "heating_system": "radiators"})
    c = entry.runtime_data
    now = time.time()
    # the forecast is aligned to the outdoor sensor (#596): build it around the sensor
    from custom_components.daikin_cycle_ml.coordinator import _stooklijn_room
    out = _stooklijn_room(c.data.attrs)["outdoor_c"]
    c._heat_loss = {**(c._heat_loss or {}), "turnover_c": out - 1.0}
    c._weather = _weather(now, [out - 2.0] * 8)                       # the grid cell reads 2 K colder
    live = bs.live_flags(c.data, c)
    assert live["mild_ahead"] is True and live["mild_ahead_h"] == 3.0 and live["outdoor_min_ahead_c"] == round(out, 1)
    c._weather = None
    assert bs.live_flags(c.data, c)["mild_ahead"] is None


# ---------- the blueprint ----------

def _attrs(**auto: Any) -> dict[str, Any]:
    base = {"room_c": 22.0, "outdoor_c": 6.0, "turnover_c": 8.0, "mild_ahead": True,
            "mild_ahead_h": 6.0, "outdoor_min_ahead_c": 10.0}
    return _automation_attrs(controls=_ctl(p1p2={"quiet_mode": QUIET}), automation={**base, **auto})


@HASS
async def test_guard_holds_early_before_a_mild_afternoon(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    # This test calls _run explicitly; avoid the real five-minute trigger.
    freezer.move_to("2026-03-15 08:02:17")
    hass.states.async_set(QUIET, "Always off")
    freezer.tick(7200)
    attrs = _attrs()
    sensor = attrs["entity_map"]["sensor"]["control"] = "sensor.dcm_control"
    calls = await _setup(hass, tmp_path, GUARD, {"forecast_hold": True}, attrs)
    await _run(hass)
    assert _vals(calls["select.select_option"], "option") == ["Always on"]     # 6 °C now, mild ahead
    rep = calls["daikin_cycle_ml.report_action"][0].data
    assert rep["kind"] == "hold" and rep["version"] == BLUEPRINT_VERSIONS["mild_weather_turnover_guard"]
    assert "forecast stays above it for 6.0 h (min 10.0 °C)" in rep["reason"]
    # Replay the bridge acknowledgement and the integration's observation
    # of this guard's own hold, rather than a foreign quiet-mode change.
    hass.states.async_set(QUIET, "Always on", context=calls["select.select_option"][0].context)
    stamp = hass.states.get(QUIET).last_changed.timestamp()
    hass.states.async_set(sensor, "ok", {"controllers": {
        "automation.bp": {"hold": {"entity": QUIET, "changed_ts": stamp}}}})
    # Still below turnover - 1 now, but the forecast stays mild: no release.
    freezer.tick(7200)
    await _run(hass)
    assert len(calls["select.select_option"]) == 1
    # the forecast turns colder: released
    attrs["automation"]["mild_ahead"] = False
    hass.states.async_set(DCM, "running", attrs)
    await _run(hass)
    assert _vals(calls["select.select_option"], "option")[-1] == "Always off"
    await _stop(hass)


@HASS
async def test_guard_without_the_input_waits_for_the_mild_weather(hass: HomeAssistant, tmp_path: Path,
                                                                  freezer: Any) -> None:
    hass.states.async_set(QUIET, "Always off")
    freezer.tick(7200)
    calls = await _setup(hass, tmp_path, GUARD, {}, _attrs())
    await _run(hass)
    assert not calls["select.select_option"]                                     # opt-in
    await _stop(hass)


@HASS
async def test_guard_early_needs_a_warm_room_and_a_known_forecast(hass: HomeAssistant, tmp_path: Path,
                                                                  freezer: Any) -> None:
    hass.states.async_set(QUIET, "Always off")
    freezer.tick(7200)
    calls = await _setup(hass, tmp_path, GUARD, {"forecast_hold": True}, _attrs(room_c=21.0))
    await _run(hass)
    assert not calls["select.select_option"]                                     # room not warm
    hass.states.async_set(DCM, "running", _attrs(mild_ahead=None))
    await _run(hass)
    assert not calls["select.select_option"]                                     # no forecast
    await _stop(hass)


@HASS
async def test_notify_method_advises_early(hass: HomeAssistant, tmp_path: Path) -> None:
    attrs = _automation_attrs(controls=_ctl(), automation={"room_c": 22.0, "outdoor_c": 6.0, "turnover_c": 8.0,
                                                           "mild_ahead": True, "mild_ahead_h": 3.0})
    calls = await _setup(hass, tmp_path, GUARD, {"forecast_hold": True}, attrs)
    await _run(hass)
    assert "room too warm" in calls["daikin_cycle_ml.notify"][0].data["title"]
    assert "forecast stays above it" in calls["daikin_cycle_ml.notify"][0].data["message"]
    await _stop(hass)
