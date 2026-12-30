"""#1964: a tank temperature that DCM chose is compared with the fixed temperature of the user."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.core import HomeAssistant

from custom_components.daikin_cycle_ml import dhw_follow as df
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml.engine import dhw_fixed, savings
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from tests.test_639_savings import _base, _day, _now, _with_history

DAY = 86400.0
T0 = dt.datetime(2026, 1, 12, tzinfo=dt.UTC).timestamp()
LOG = [{"ts": T0, "c": 45.0, "base": 51.0}, {"ts": T0 + DAY, "c": 57.0, "base": 51.0}, {"ts": T0 + 1.5 * DAY, "c": None, "base": None}]
TANK = {"kwh_k": 0.25, "loss_kph": 0.2, "tank_c": 40.0}


def test_the_heat_that_a_cooler_tank_loses_less() -> None:
    def day(n: float) -> float:
        return dhw_fixed.less_loss_kwh(LOG, T0 + n * DAY, T0 + (n + 1) * DAY, **TANK)
    assert day(0) == pytest.approx(6 * 0.01 * 24 * 0.25)                # 6 K cooler, 1 % of the difference an hour
    assert day(1) == pytest.approx(-6 * 0.01 * 12 * 0.25)               # hotter costs heat; nothing after it was turned off
    assert day(2) == day(-1) == 0
    assert dhw_fixed.less_loss_kwh(LOG[:1], T0, T0 + DAY, **TANK) == day(0)
    assert dhw_fixed.spans(LOG, T0 + 9 * DAY) == [(T0, T0 + DAY), (T0 + DAY, T0 + 1.5 * DAY)]
    assert dhw_fixed.spans(LOG[:1], T0 + 5) == [(T0, T0 + 5)] and dhw_fixed.spans([], T0) == []


def test_it_counts_as_a_hot_water_saving() -> None:
    cop = {"mean": 2.0, "cop": 3.0}
    plain, chosen = savings.judge(_day(), _base(dhw=cop), 1.0), savings.judge(_day(), _base(dhw=cop), 1.0, 0.0, 0.36)
    assert plain["dhw_saved_kwh"] == 0.0 and chosen["dhw_saved_kwh"] == 0.12       # 0.36 kWh of heat at the usual COP of 3
    assert chosen["saved_kwh"] - plain["saved_kwh"] == pytest.approx(0.12)
    assert savings.judge(_day(), _base(), 1.0, 0.0, 0.36) == savings.judge(_day(), _base(), 1.0)      # no COP known: not counted


async def test_smart_hot_water_gets_it_in_the_savings(hass: HomeAssistant) -> None:
    c = await _with_history(hass)
    before = await st.async_refresh(hass, c, now=_now())
    assert "smart_hot_water" not in before["controllers"]
    start = dt.datetime(2026, 12, 1, tzinfo=rb.store.report_zone(hass)).timestamp()
    log = [{"ts": start, "c": 45.0, "base": 51.0}, {"ts": start + 2 * DAY, "c": None, "base": None}]
    follow = df.Follow(MagicMock())
    follow.state = {"log": log, "days": {"2026-12-01": 0.36, "2026-12-02": 0.36}}
    c.dhw_tank = NS(follow=follow)
    after = await st.async_refresh(hass, c, now=_now())
    total = after["controllers"]["smart_hot_water"]["total"]
    assert total["days"] == 2 and total["kwh_delta"] is not None
    changed = {a["day"]: a["saved_kwh"] - b["saved_kwh"] for a, b in zip(after["days"], before["days"], strict=True)
               if a["saved_kwh"] != b["saved_kwh"]}
    assert set(changed) == {"2026-12-01", "2026-12-02"} and all(v > 0 for v in changed.values())


async def test_a_finished_day_is_kept_as_it_was(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("UTC")
    water: dict[str, Any] = {"litres": 215}
    db = NS(async_set_model_state=AsyncMock())
    follow = df.Follow(MagicMock(hass=hass, coordinator=NS(db=db, dhw_usage=water)))
    await follow._close_days(T0)
    follow.state = {"log": LOG}
    await follow._close_days(T0 + 2.5 * DAY)
    assert "days" not in follow.state                                   # the heat loss of the tank is not known yet
    water |= {"standing_loss_k_per_h": 0.2, "standing_loss_tank_c": 40.0}
    await follow._close_days(T0 + 2.5 * DAY)
    first = follow.state["days"]
    assert list(first) == ["2026-01-12", "2026-01-13"] and first["2026-01-12"] == pytest.approx(0.36, abs=0.01) and first["2026-01-13"] < 0
    water["standing_loss_k_per_h"] = 0.9
    await follow._close_days(T0 + 2.6 * DAY)
    assert follow.state["days"] == first and db.async_set_model_state.await_count == 1
    assert follow.spans(T0 + 9 * DAY)[0] == (T0, T0 + DAY)


async def test_turning_it_on_twice_keeps_the_fixed_temperature() -> None:
    follow = df.Follow(MagicMock(coordinator=NS(db=NS(async_set_model_state=AsyncMock()), dhw_usage=None)))
    follow._held = lambda found: 45.0                                   # type: ignore[method-assign]
    follow.blocked = lambda found: None                                 # type: ignore[method-assign]
    assert await follow.turn(True, {"by": "set", "target_c": 51.0})
    assert await follow.turn(True, {"by": "set", "target_c": 45.0})     # by now the temperature that DCM set itself
    assert follow.state["base"] == 51.0 and [r["base"] for r in follow.state["log"]] == [51.0]
    await follow.choose(48.0)
    assert follow.state["log"][-1]["c"] is None and follow.state["on"] is False
