"""#667: the weekly legionella cycle's BUH is not back-up heater overuse.

Reported: a week with one legionella run (tank to 60 °C+ with the BUH) and
no other BUH raised buh_excessive ("back-up heater used too often"). The
quality score already waived it (option buh_penalty_legionella_waived);
the 7-day BUH ratio now subtracts it as well.
"""
from __future__ import annotations

import time
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import coordinator as coord_mod
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from homeassistant.util import dt as dt_util


@pytest.fixture
async def db(tmp_path: Any) -> Any:
    d = CycleDB(tmp_path / "leg.db")
    await d.async_open()
    await d.async_initialize()
    try:
        yield d
    finally:
        await d.async_close()


def _day(ts: float) -> str:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).date().isoformat()


async def test_667_legionella_week_does_not_count_as_buh_overuse(db: Any) -> None:
    now = time.time()
    leg = now - 2 * 86400
    # the legionella run: DHW, tank 62 °C, 40 min of BUH
    await db.async_insert_cycle({"start_ts": leg, "end_ts": leg + 3600, "duration_s": 3600, "mode": "dhw",
                                 "buh_used": 1, "dhw_tank_temp": 62.0, "buh_s": 2400.0})
    # a normal DHW run with a little BUH (tank 50 °C): stays counted
    await db.async_insert_cycle({"start_ts": leg + 7200, "end_ts": leg + 9000, "duration_s": 1800, "mode": "dhw",
                                 "buh_used": 1, "dhw_tank_temp": 50.0, "buh_s": 120.0})
    runs = await db.async_legionella_buh_since(now - 8 * 86400)
    assert runs == [(leg, 2400.0)]

    d = _day(leg)
    rows = [{"day": d, "total_duration_s": 6 * 3600}]
    events = {d: {"buh_min": 42.0, "buh_defrost_min": 0.0}}
    before = coord_mod._buh_time_ratio(rows, {k: dict(v) for k, v in events.items()})
    assert before == round(42 * 60 / (6 * 3600), 3)            # 0.117: above a 0.1 threshold
    coord_mod._add_legionella_buh(events, runs)
    assert events[d]["buh_legionella_min"] == 40.0
    assert coord_mod._buh_time_ratio(rows, events) == round(2 * 60 / (6 * 3600), 3)


def test_667_legionella_buh_only_on_known_days_and_never_below_zero() -> None:
    ts = time.time()
    events: dict[str, dict[str, Any]] = {_day(ts): {"buh_min": 10.0, "buh_defrost_min": 5.0}}
    coord_mod._add_legionella_buh(events, [(ts, 900.0), (ts - 30 * 86400, 600.0)])
    assert set(events) == {_day(ts)} and events[_day(ts)]["buh_legionella_min"] == 15.0
    assert coord_mod._buh_time_ratio([{"day": _day(ts), "total_duration_s": 3600}], events) == 0.0


async def test_667_closed_db_returns_nothing(tmp_path: Any) -> None:
    assert await CycleDB(tmp_path / "x.db").async_legionella_buh_since(0.0) == []


# ---------- the 7-day rollup in the coordinator ----------

class _LegDB:
    """The rollup's database: one day with 30 min BUH of which 25 min legionella."""

    def __init__(self, runs: Any) -> None:
        self.runs = runs
        self.day = _day(time.time() - 86400)

    async def async_daily_summary(self, days: int = 7) -> list[dict[str, Any]]:
        return [{"day": self.day, "total_duration_s": 36000, "cycles": 3, "buh_count": 1}]

    async def async_runtime_events_by_day(self, *, preserve_unknown_defrost=False) -> dict[str, dict[str, Any]]:
        return {self.day: {"buh_min": 30.0, "buh_defrost_min": 0.0, "defrost_events": 0}}

    async def async_legionella_buh_since(self, since: float) -> list[tuple[float, float]]:
        if isinstance(self.runs, Exception):
            raise self.runs
        return self.runs


@pytest.mark.parametrize(("runs", "options", "ratio"), [
    ("leg", {}, round(5 * 60 / 36000, 3)),                                   # waived (default): 5 min left
    ("leg", {"buh_penalty_legionella_waived": False}, round(30 * 60 / 36000, 3)),   # option off: all 30 min
    (RuntimeError("db"), {}, round(30 * 60 / 36000, 3)),                    # query fails: as before
])
async def test_667_rollup_subtracts_legionella_buh(runs: Any, options: dict[str, Any], ratio: float) -> None:
    from tests.test_prod1_v1232_datasheet_buh_source import _rollup_coord
    db = _LegDB(None)
    db.runs = [(time.time() - 86400, 1500.0)] if runs == "leg" else runs
    c = _rollup_coord(db)
    c.options = options
    await c._refresh_7d_rollups()
    assert c._buh_7d_ratio == ratio
