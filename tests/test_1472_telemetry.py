"""Replays of the beta.11 forecast, start counter and coordinator observations."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import pv_forecast_cache as pv
from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml.engine import energy_detect
from tests.test_423_data_polish import _persist_coord
from tests.test_652_plan_builder import NOON, _wire, _with_history
from tests.test_782_energy_setup_regressions import _prefs
from tests.test_901_pv_forecast_cache import H, _iso, _platform
from tests.test_v1228_runtime_sync import _mk_coord, _mk_snap


@pytest.mark.parametrize("meters", [
    (("a", "b"),), (("a",), ("a",)), (("a",), ()), (("a", "b"), ("c",)),
])
async def test_ambiguous_or_incomplete_meter_scope_withholds_pv(hass, monkeypatch, meters):
    reader = AsyncMock()
    monkeypatch.setattr(pv, "async_solar_forecast_by_entry", reader)
    energy = energy_detect.detect(_prefs(*meters), [], overrides={"energy_solar": "sensor.pv"})
    c = SimpleNamespace(energy_setup=energy, db=AsyncMock())
    assert energy["lines"]["solar"]["entities"] == ["sensor.pv"]
    assert await pb.solar(hass, c) == {}
    assert await pb.solar_grids(hass, c, [NOON + H / 4]) == ({}, {})
    first = await pv.async_read(hass, c, [NOON], NOON, outlook_hours=[NOON + H])
    assert first.watt_hours == first.outlook == {}
    assert first.status == {"status": "unavailable", "reason": "forecast_scope_ambiguous"}
    assert first.rolling_status([{"ts": NOON, "kw": None}], NOON) == first.status
    reader.assert_not_awaited()
    c.db.async_get_model_state.assert_not_awaited()


async def test_separate_meter_forecasts_need_every_sub_hour(hass, monkeypatch):
    add, feeds = _platform(hass, monkeypatch)
    a = add("a")
    add("b")
    now = NOON
    # The next hour establishes a half-hour cadence. An explicit zero is a
    # complete interval, but a missing second half is not an hourly quote.
    feeds["a"] = {"wh_hours": {_iso(now): 500, _iso(now + H): 600, _iso(now + 1.5 * H): 0}}
    feeds["b"] = {"wh_hours": {_iso(now): 800, _iso(now + H): 900}}
    c = SimpleNamespace(energy_setup=energy_detect.detect(_prefs(("a", "a"), ("b",)), []), db=AsyncMock())
    c.db.async_get_model_state.return_value = {
        "a": {"source": [a.domain, a.modified_at.isoformat()], "rows": [[now, 500, now]]},
    }
    assert await pb.solar(hass, c) == {now + H: 1500}
    p = await pv.async_read(hass, c, [now, now + H], now)
    assert p.watt_hours == {now + H: 1500} and p.status["status"] == "partial"
    # The unrendered next hour still prevents half an hour being mistaken
    # for a complete interval in the outlook.
    assert (await pv.async_read(hass, c, [now + H], now, outlook_hours=[now])).outlook == {}
    feeds["a"]["wh_hours"][_iso(now + H / 2)] = 0
    assert await pb.solar(hass, c) == {now: 1300, now + H: 1500}
    del feeds["b"]
    assert await pb.solar(hass, c) == {}
    assert pv._bucket({_iso(now): 500, _iso(now + H / 2): None}, [now]) == {}


async def test_rolling_pv_after_sunset_uses_the_rendered_horizon(hass, monkeypatch):
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    now = NOON + 7.5 * H
    hours = await _wire(hass, c, now, monkeypatch)
    c._weather["cache_status"] = {"status": "fresh", "updated_ts": now}
    midnight = hours[-1] + H
    rows = {_iso(midnight + h * H): 570 for h in range(8, 17)}
    monkeypatch.setattr(pv, "async_solar_forecast_by_entry", AsyncMock(return_value={"fc1": rows}))
    plan = await pb.async_refresh(hass, c, now=now)
    assert plan["input_freshness"]["pv"] == {"status": "unavailable"}
    assert plan["outlook"]["input_freshness"]["pv"] == {
        "status": "partial", "cached_hours": 0, "updated_ts": now, "covered_until_ts": None,
    }
    rolling = plan["rolling"]
    assert sum(r["kw"] is not None for r in rolling["solar"]) == 8
    assert rolling["input_freshness"]["pv"] == {
        "status": "partial", "cached_hours": 0, "updated_ts": now, "covered_until_ts": None,
    }
    assert rolling["input_freshness"]["weather"] == plan["input_freshness"]["weather"]
    rows.clear()
    none = await pb.async_refresh(hass, c, now=now)
    assert none["rolling"]["input_freshness"]["pv"] == {"status": "unavailable"}
    assert none["outlook"]["input_freshness"]["pv"] == {"status": "unavailable"}
    rows.update({_iso(hours[0] + i * H): 0 for i in range(48)})
    complete = await pb.async_refresh(hass, c, now=now)
    assert complete["outlook"]["input_freshness"]["pv"] == {
        "status": "fresh", "cached_hours": 0, "updated_ts": now, "covered_until_ts": midnight + 24 * H,
    }
    status = complete["rolling"]["input_freshness"]["pv"]
    assert status["status"] == "fresh" and status["covered_until_ts"] == now + 24 * H
    rows.pop(_iso(hours[-1]))
    recovered = await pb.async_refresh(hass, c, now=now + 5)
    mixed = recovered["rolling"]["input_freshness"]["pv"]
    assert mixed["status"] == "partial" and mixed["cached_hours"] == 2
    assert mixed["updated_ts"] == now


@pytest.mark.parametrize(("hourly", "expected", "source"), [
    ("2", 2, "native"), (0, 0, "native"), (None, 0, "computed"),
    (True, 0, "computed"), (-1, 0, "computed"), (1.5, 0, "computed"),
    ("unknown", 0, "computed"), (float("nan"), 0, "computed"),
])
def test_native_starts_during_uninterrupted_heating(hourly, expected, source, at_noon):
    s = _mk_snap(state="running", cycle_start_ts=sensor._now() - 3 * H, attrs={
        "Stats: Compressor starts today": 7, "Stats: Compressor starts last hour": hourly,
        "Stats: Defrosts today": 4,
    })
    s.mode = "heating"
    c = _mk_coord()
    c.detector = None
    a = sensor._attrs_compressor_starts_today(s, c)
    assert a["starts_last_hour"] == expected and a["starts_last_hour_source"] == source
    assert a["native_count"] == 7 and a["computed_count"] == 1
    assert a["per_mode"]["heating"] == 1
    assert s.state == "running"


def test_invalid_or_stale_source_never_overrides_detected_starts(at_noon):
    c = _mk_coord(cycles=[{"start_ts": sensor._now() - 600, "mode": "dhw"}])
    s = _mk_snap(attrs={"Stats: Compressor starts last hour": 0})
    assert sensor._attrs_compressor_starts_today(s, c)["starts_last_hour"] == 0
    s.report_hold = "missing_reports"
    assert sensor._attrs_compressor_starts_today(s, c)["starts_last_hour"] == 1
    s.report_hold = None
    s.last_success_ts = sensor._now() - 3600
    assert sensor._attrs_compressor_starts_today(s, c)["starts_last_hour_source"] == "computed"


async def test_pending_write_does_not_spend_the_tick_budget_or_overlap(caplog):
    c = _persist_coord(0)
    gate = asyncio.Event()
    calls = []

    async def blocked(now):
        calls.append(now)
        await gate.wait()
        raise RuntimeError("deferred write failed")

    c._maybe_persist_accumulators = blocked
    try:
        async with asyncio.timeout(0.5):
            await c._persist_accumulators_bounded(1.0)
            await c._persist_accumulators_bounded(2.0)
            assert calls == [1.0] and c._db_write_pending()
    finally:
        gate.set()
        await asyncio.gather(c._persist_task, return_exceptions=True)
    assert "deferred write failed" in caplog.text
    assert c._late_tasks["persist_acc"]["count"] == 1
    with pytest.raises(RuntimeError, match="deferred write failed"):
        await c._persist_accumulators_bounded(3.0)


def test_tomorrow_pv_status_not_configured():
    from custom_components.daikin_cycle_ml.pv_forecast_cache import Snapshot

    assert Snapshot({}, None).outlook_status([], 0) is None
