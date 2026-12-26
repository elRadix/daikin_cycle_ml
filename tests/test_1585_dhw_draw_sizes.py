"""#1585: the draws of today get the size that the next reheat measured."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests.test_651_dhw_tank import _coord, _setup

DATA = json.loads((Path(__file__).parent / "fixtures" / "dhw_1585_two_days.json").read_text())
T0 = 1_800_000_000.0
DAY = T0 + DATA["day_two"] * 60


def _samples(until: int) -> list[tank.Sample]:
    points, out, i = DATA["points"], [], 0
    for minute in range(until):
        while i + 1 < len(points) and points[i + 1][0] <= minute:
            i += 1
        out.append((T0 + minute * 60, points[i][1], points[i][2]))
    return out


def _verified_samples(until: int) -> list[tank.Sample]:
    """Explicit synthetic modern capture, rather than relabel legacy data as measured."""
    return [(ts, c, f | tank.OBSERVED) for ts, c, f in _samples(until)]


def _runs() -> list[dict[str, Any]]:
    return [{"start_ts": T0 + a * 60, "end_ts": T0 + (a + n) * 60, "kwh": kw * n / 60, "compressor_only": not heater}
            for a, n, kw, heater in DATA["runs"]]


def _usage(until: int) -> dict[str, Any]:
    samples = _verified_samples(until)
    return tank.usage(samples, 230, DAY, week_start=T0,
                      size=lambda found, loss: balance.reconcile(found, samples, _runs(), 230, loss))


def test_the_reheat_sizes_what_was_drawn_before_it() -> None:
    raw = tank.usage(_samples(DATA["end"]), 230, DAY, week_start=T0)
    got = _usage(DATA["end"])
    # The mixed capture contains a fourth fall entirely in held rows after
    # genuine reporting began. It cannot establish a modern draw; explicitly
    # verified synthetic observation of the same fall can still qualify.
    assert raw["draws_today"] == 3 and got["draws_today"] == 4 and raw["draws_provisional"] == 0
    assert [d.get("measured", False) for d in got["draws"]] == [True, True, True, False]
    # The evening shower came after the reheat of 11:00: seen, not yet measured.
    assert got["draws"][-1]["litres_40"] == raw["draws"][-1]["litres_40"] and got["draws_provisional"] == 1
    # #1668: the tank was already cold at the sensor, so most of the heat went to the draws of the day before.
    verified_raw = tank.usage(_verified_samples(DATA["end"]), 230, DAY, week_start=T0)
    assert 0.7 * verified_raw["kwh_drawn"] < got["kwh_drawn"] < verified_raw["kwh_drawn"]
    assert got["kwh_drawn"] == pytest.approx(sum(d["kwh"] for d in got["draws"]), abs=0.02)


def test_original_capture_with_unobserved_reheat_end_stays_provisional() -> None:
    series = _samples(DATA["end"])
    raw = tank.draws(series, 230.)
    loss = tank.standing_loss(series, raw)
    assert loss is not None
    sized = balance.reconcile(raw, series, _runs(), 230., tank.kwh(loss["k_per_h"], 230.) * 24)
    assert sized == raw


def test_the_meter_of_today_never_runs_back() -> None:
    monitor = du.DhwUsage.__new__(du.DhwUsage)
    monitor._counter = (0.0, 0.0)
    counted = [monitor._count(day, {"kwh_drawn": drawn, "kwh_counter": max(drawn, seen)})
               for day, drawn, seen in [(DAY, 2.0, 1.0), (DAY, 1.4, 1.0), (DAY, 1.8, 2.3), (DAY + 86400, 0.1, 0.1)]]
    assert counted == [2.0, 2.0, 2.3, 0.1]


async def test_the_sensor_uses_the_measured_sizes(hass: HomeAssistant, freezer: Any) -> None:
    """The whole way, from the stored readings and runs to the attributes of the sensor."""
    entry = await _setup(hass)
    coord = _coord(entry)
    monitor = coord.dhw_tank
    monitor.cache, monitor._runs = _verified_samples(DATA["end"]), _runs()
    now = T0 + DATA["end"] * 60
    # The jump makes every timer due. Without this they all start while the test shuts down.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    freezer.move_to(dt_util.utc_from_timestamp(now))
    with patch.object(du, "known_tank_litres", return_value=230.0):
        monitor.refresh(now)
    assert any(d.get("measured") for d in coord.dhw_usage["draws"])
    monitor._runs = []
    monitor.refresh(now)
    assert not any(d.get("measured") for d in coord.dhw_usage["draws"])
