"""COP today uses Home Assistant midnight, not the host date or 24 elapsed hours."""
from __future__ import annotations

import datetime as dt
import shutil
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.coordinator import DaikinCycleMLCoordinator, DataSnapshot
from custom_components.daikin_cycle_ml.sensor import SENSOR_DEFS
from tests.test_daily_summary_native_card import _fixture, _run, _text
from tests.test_v2_cop_daily_e2e import _mk_fresh_db


@pytest.fixture
def utc_host(monkeypatch: pytest.MonkeyPatch):
    with monkeypatch.context() as mp:
        mp.setenv("TZ", "UTC")
        time.tzset()
        yield
    time.tzset()


def _coordinator(db, zone: str) -> DaikinCycleMLCoordinator:
    c = object.__new__(DaikinCycleMLCoordinator)
    c.db = db
    c.hass = SimpleNamespace(config=SimpleNamespace(time_zone=zone))
    c.entry = SimpleNamespace(data={"model": "EVLQ08CV3"})
    return c


def _ts(local: str, zone: str) -> float:
    return dt.datetime.fromisoformat(local).replace(tzinfo=ZoneInfo(zone)).timestamp()


async def _samples(db, rows: list[tuple[float, float, str, int, int]]) -> None:
    conn = db._require()
    await conn.executemany("INSERT INTO cop_samples (ts,cop,mode,boiler_active,is_transition_artifact) VALUES (?,?,?,?,?)",
                           rows)
    await conn.commit()


@pytest.mark.parametrize(("zone", "day", "at", "elapsed"), [
    ("Europe/Brussels", "2026-11-15", "00:30", 0.5),
    ("Europe/Brussels", "2026-03-29", "23:30", 22.5),
    ("Europe/Brussels", "2026-10-25", "23:30", 24.5),
    ("UTC", "2026-11-15", "00:30", 0.5),
])
async def test_hybrid_cop_today_reads_the_configured_local_day(tmp_path: Path, utc_host, zone: str, day: str,
                                                              at: str, elapsed: float) -> None:
    db = await _mk_fresh_db(tmp_path)
    try:
        start, now = _ts(day + "T00:00", zone), _ts(day + "T" + at, zone)
        assert now - start == elapsed * 3600
        await _samples(db, [
            (start - 1800, 2, "heating", 0, 0),   # yesterday, still in trailing week
            (start, 4, "heating", 0, 0),          # start-inclusive, even on a 25 h day
            (start + 1200, 9, "heating", 1, 0),   # co-fire only: denominator, not mean
            (start + 1201, 30, "heating", 0, 1),  # transition artifact: neither
            (now + 1, 40, "heating", 0, 0),      # future: neither
        ])
        c = _coordinator(db, zone)
        with patch("time.time", return_value=now):
            await c._refresh_cop_today(now)
            week = await db.async_fetch_cop_samples(days=7, include_artifacts=False)
        assert [r["cop"] for r in week] == [2, 4, 9]
        assert c._cop_today_cache == c._cop_today_heating_cache == {
            "cop": 4.0, "samples_today": 1, "cop_min": 4.0, "cop_max": 4.0,
            "baseline_cop_verlies_pct": 0.0, "boiler_pct": 50.0,
        }
        snap = DataSnapshot(is_hybrid=True, cop_today=c._cop_today_heating_cache, cop_combined_today=c._cop_today_cache)
        specs = {d["key"]: d for d in SENSOR_DEFS}
        for key in ("cop_today", "cop_combined_today"):
            assert specs[key]["value_fn"](snap, c) == 4.0
            assert specs[key]["attr_fn"](snap, c)["samples_today"] == 1
        assert specs["boiler_contribution_today_pct"]["value_fn"](snap, c) == 50.0
        if at == "00:30" and zone == "Europe/Brussels" and shutil.which("node"):
            card = _fixture("en")
            card["now"] = dt.datetime.fromtimestamp(now, dt.UTC).isoformat()
            card["states"]["sensor.daikin_cycle_ml_cop_combined_today"]["state"] = str(
                specs["cop_combined_today"]["value_fn"](snap, c))
            today = _text(_run({"local": card})["cases"]["local"]["html"]["today"])
            assert "COP today 4.0" in today
    finally:
        await db.async_close()


@pytest.mark.parametrize("outage", [False, True])
async def test_hybrid_cop_throttle_does_not_cross_midnight(tmp_path: Path, utc_host, outage: bool) -> None:
    db = await _mk_fresh_db(tmp_path)
    try:
        zone = "Europe/Brussels"
        start = _ts("2026-11-15T00:00", zone)
        c = _coordinator(db, zone)
        await _samples(db, [(start - 30, 2, "heating", 0, 0), (start, 4, "heating", 0, 0)])
        with patch("time.time", return_value=start - 10):
            await c._refresh_cop_today(start - 10)
        assert c._cop_today_heating_cache["cop"] == 2.0
        with patch("time.time", return_value=start + 10):
            if outage:
                with patch.object(db, "async_fetch_cop_samples", side_effect=RuntimeError("recorder unavailable")):
                    await c._refresh_cop_today(start + 10)
                assert c._cop_today_cache == c._cop_today_heating_cache == {}
            else:
                await c._refresh_cop_today(start + 10)
                assert c._cop_today_heating_cache["cop"] == 4.0
    finally:
        await db.async_close()
