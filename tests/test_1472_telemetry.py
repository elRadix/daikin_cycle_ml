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


async def test_providers_on_one_meter_are_not_separate_generation(hass, monkeypatch):
    add, feeds = _platform(hass, monkeypatch)
    now = NOON
    tomorrow = now + 24 * H
    for name, wh in (("open", 7211), ("ml", 1790), ("solcast", 1992.5), ("annex", 700)):
        add(name)
        feeds[name] = {"wh_hours": {_iso(now): wh, _iso(tomorrow): wh / 2}}
    prefs = _prefs(("open", "ml", "solcast", "open"), ("annex",))
    c = SimpleNamespace(energy_setup=energy_detect.detect(prefs, [], overrides={"energy_solar": "sensor.pv"}),
                        db=AsyncMock())
    c.db.async_get_model_state.return_value = None
    # Lower envelope per meter for ambiguous providers. Add independent meters.
    assert await pb.solar(hass, c) == {now: 2490, tomorrow: 1245}
    first = await pv.async_read(hass, c, [now], now, outlook_hours=[tomorrow])
    assert first.watt_hours == {now: 2490} and first.outlook == {tomorrow: 1245}
    c.db.async_get_model_state.return_value = c.db.async_set_model_state.await_args.args[1]
    del feeds["solcast"]
    assert await pb.solar(hass, c) == {}
    cached = await pv.async_read(hass, c, [now], now + 1, outlook_hours=[tomorrow])
    assert cached.watt_hours == {now: 2490} and cached.status["status"] == "cached"
    assert cached.outlook == {}


async def test_multiple_meters_sharing_a_provider_cannot_count_it_twice(hass, monkeypatch):
    add, feeds = _platform(hass, monkeypatch)
    for name, wh in (("a", 900), ("b", 1500), ("c", 750)):
        add(name)
        feeds[name] = {"wh_hours": {_iso(NOON): wh}}
    c = SimpleNamespace(energy_setup=energy_detect.detect(_prefs(("a", "b"), ("b", "c")), []))
    assert await pb.solar(hass, c) == {NOON: 750}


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
    rolling = plan["rolling"]
    assert sum(r["kw"] is not None for r in rolling["solar"]) == 8
    assert rolling["input_freshness"]["pv"] == {
        "status": "partial", "cached_hours": 0, "updated_ts": now, "covered_until_ts": None,
    }
    assert rolling["input_freshness"]["weather"] == plan["input_freshness"]["weather"]
    rows.clear()
    none = await pb.async_refresh(hass, c, now=now)
    assert none["rolling"]["input_freshness"]["pv"] == {"status": "unavailable"}
    rows.update({_iso(hours[0] + i * H): 0 for i in range(48)})
    complete = await pb.async_refresh(hass, c, now=now)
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
