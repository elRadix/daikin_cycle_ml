"""Solar Reports do not turn missing meter hours into a measured zero."""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import solar_tracker as so
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.storage import report_query as rq
from custom_components.daikin_cycle_ml.storage import reports as rp
from homeassistant.core import HomeAssistant
from tests.test_639_savings import _with_history

DAY = "2026-11-20"
START = dt.datetime.fromisoformat(DAY).replace(tzinfo=dt.UTC).timestamp()
HOUR = 3600
PV = "sensor.pv"
HP = "sensor.hp"
EXPORT = "sensor.grid_export"


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> dict[str, dict[float, float]]:
    data = {HP: {START + h * HOUR: 2.0 for h in range(24)},
            EXPORT: {START + h * HOUR: 0.0 for h in range(24)}}

    async def hourly(*_args: Any) -> dict[str, dict[float, float]]:
        return data

    async def prices(*_args: Any) -> tuple[dict[str, float], dict[str, float]]:
        return {DAY: 0.25}, {DAY: 0.05}

    monkeypatch.setattr(es, "_hourly", hourly)
    monkeypatch.setattr(so, "_prices", prices)
    return data


def _coordinator(*pv: str) -> SimpleNamespace:
    return SimpleNamespace(options={}, energy_setup={"lines": {
        "heat_pump_meter": {"entity": HP}, "solar": {"entities": list(pv)},
        "grid": {"exports": [EXPORT]},
    }})


@pytest.mark.parametrize("finalized", [True, False])
async def test_missing_and_partial_meter_coverage_are_not_zero(hass: HomeAssistant,
        recorder: dict[str, dict[float, float]], finalized: bool) -> None:
    end = None if finalized else START + 2.5 * HOUR
    c = _coordinator(PV, "sensor.second_pv")
    recorder[PV] = dict(recorder[EXPORT])
    recorder[EXPORT][START] = 1.5
    missing = (await so.blocks_for(hass, c, [DAY], dt.UTC, end=end))[DAY]
    assert missing == {"v": 2, "coverage_complete": False}
    recorder["sensor.second_pv"] = {START: 0.0}
    assert (await so.blocks_for(hass, c, [DAY], dt.UTC, end=end))[DAY] == missing
    recorder["sensor.second_pv"] = dict(recorder[PV])
    recorder[EXPORT][START] = 0.0
    complete = (await so.blocks_for(hass, c, [DAY], dt.UTC, end=end))[DAY]
    assert complete is not None
    assert complete["solar_kwh"] == 0 and complete["green_pct"] == 0
    assert complete["hours"] == (24 if finalized else 2)


async def test_old_solar_report_is_unknown_and_recorder_gap_retries(hass: HomeAssistant,
        recorder: dict[str, dict[float, float]]) -> None:
    c = await _with_history(hass)
    c.energy_setup = _coordinator(PV).energy_setup
    conn = c.db._require()
    row = (await rp.fetch_days(conn, DAY, DAY, pr.ALL))[0]
    old = {"v": 1, "solar_kwh": 0.0, "green_kwh": 0.0, "green_pct": 0.0}
    data = {**row["data"], "solar": old}
    await rp.set_day_data(conn, [(DAY, pr.ALL, data)])
    await rp.upsert_period(conn, "day", DAY, pr.ALL, DAY, DAY, data, True, force=True)
    await conn.commit()
    report = await rq.get_report(conn, period_type="day", key=DAY, include_days=True)
    assert report["data"]["solar"]["coverage_complete"] is False
    assert "green_pct" not in report["days"][0]["solar"]
    by_day = {DAY: {pr.ALL: {"data": data}}}
    pending = await so.day_blocks(hass, c, final=[DAY], by_day=by_day, tz=dt.UTC)
    assert pending[DAY]["coverage_complete"] is False
    by_day[DAY][pr.ALL]["data"]["solar"] = pending[DAY]
    assert await so.day_blocks(hass, c, final=[DAY], by_day=by_day, tz=dt.UTC) == {}
    recorder[PV] = {h: 2.0 for h in recorder[HP]}
    repaired = await so.day_blocks(hass, c, final=[DAY], by_day=by_day, tz=dt.UTC)
    assert repaired[DAY]["green_pct"] == 100
    by_day[DAY][pr.ALL]["data"]["solar"] = repaired[DAY]
    assert await so.day_blocks(hass, c, final=[DAY], by_day=by_day, tz=dt.UTC) == {}
    period = pr.aggregate([{"day": DAY, "data": {"solar": repaired[DAY]}},
                           {"day": "2026-11-21", "data": {"solar": pending[DAY]}}],
                          n_days_in_period=2)["solar"]
    assert period["coverage_complete"] is False
    assert period["days"] == 1 and period["missing_days"] == 1
    assert period["solar_kwh"] == repaired[DAY]["solar_kwh"]     # #1869: the known day, marked incomplete
