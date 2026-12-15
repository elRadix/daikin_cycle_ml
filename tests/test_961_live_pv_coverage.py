"""Fresh all-array PV coverage for actionable Solar Planner decisions."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from custom_components.daikin_cycle_ml.blueprint_support import live_flags
from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import pv_forecast_cache as pv
from custom_components.daikin_cycle_ml import solar_planner as spl
from custom_components.daikin_cycle_ml.engine import day_plan
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests.test_639_savings import _now, _with_history
from tests.test_641_solar_plan import H, _hourly_fake, _setup_energy
from tests.test_901_pv_forecast_cache import _iso, _platform


async def test_live_solar_boost_requires_all_forecast_sources(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator = await _with_history(hass)
    _setup_energy(coordinator)
    coordinator.options = {**coordinator.options, "floor_area_m2": 120,
                           "heating_system": "underfloor", "screed_cm": 6}
    solar = coordinator.energy_setup["lines"]["solar"]
    solar["forecast_entries"] = ["a", "b", "a"]
    coordinator.energy_setup["lines"].pop("battery")
    monkeypatch.setattr(es, "_hourly", _hourly_fake(4.0))
    now = _now() - 4 * H
    tz = dt_util.get_default_time_zone()
    hours = day_plan.day_hours(dt_util.utc_from_timestamp(now).astimezone(tz).date(), tz)
    add, feeds = _platform(hass, monkeypatch)
    add("a")
    add("b")
    feeds["a"] = {"wh_hours": {_iso(h): 5000 for h in hours}}
    feeds["b"] = {"wh_hours": {_iso(h): 1000 for h in hours}}
    assert await pb.solar(hass, coordinator) == dict.fromkeys(hours, 6000.0)
    candidate = spl.next_boost(await spl.async_refresh(hass, coordinator, now=now))
    assert candidate is not None
    with patch("custom_components.daikin_cycle_ml.blueprint_support.time.time", return_value=candidate["start"]):
        assert live_flags(SimpleNamespace(), coordinator)["solar_boost"]["want"] is True
    await pv.async_read(hass, coordinator, hours, now)

    del feeds["b"]
    preview = await pv.async_read(hass, coordinator, hours, now + 60)
    assert preview.status is not None and preview.status["status"] == "cached"
    assert preview.watt_hours == dict.fromkeys(hours, 6000.0)
    failed = await spl.async_refresh(hass, coordinator, now=now + 60)
    assert failed["reason"] == "no_forecast"
    assert spl.next_boost(failed) is None
    with patch("custom_components.daikin_cycle_ml.blueprint_support.time.time", return_value=candidate["start"]):
        assert live_flags(SimpleNamespace(), coordinator)["solar_boost"]["want"] is False

    feeds["b"] = {"wh_hours": {_iso(hours[-1]): 0}}
    assert await pb.solar(hass, coordinator) == {hours[-1]: 5000.0}
    feeds["b"] = {"wh_hours": {_iso(h): 1000 for h in hours}}
    assert spl.next_boost(await spl.async_refresh(hass, coordinator, now=now + 120))

    solar["forecast_entries"] = ["a"]
    del feeds["b"]
    assert await pb.solar(hass, coordinator) == dict.fromkeys(hours, 5000.0)
    assert spl.next_boost(await spl.async_refresh(hass, coordinator, now=now + 180))
