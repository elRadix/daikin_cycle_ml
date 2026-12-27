"""Chronological replay through the same diagnostic-only COP collector as HA."""
import hashlib
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import ml_shadow as shadow
from custom_components.daikin_cycle_ml.storage.db import CycleDB

T = 1800000000
ROW = dict(mode="heating", cop=3.0, lwt=34, thermal_kw=4, flow_lmin=12,
           boiler_active=False, buh_active=False, power_w=1000, outdoor=4, ts=T)


def test_refuse_estimates_flags_and_legacy_thermal_artifacts():
    for changes, reason in [
        ({"flow_lmin": 0}, "unsupported_water_heat"), ({"thermal_kw": None}, "unsupported_water_heat"),
        ({"outdoor": -40}, "outside_model"), ({"buh_active": True}, "excluded_operation"),
        ({"boiler_active": True}, "excluded_operation"), ({"is_transition_artifact": 1}, "excluded_operation")
    ]:
        assert shadow._quality(ROW | changes, 1000, True) == reason
    assert shadow._quality(ROW, None, True) == "cop_derived_power"
    assert shadow._quality(ROW | {"power_w": None}, None, True) == "missing_power"
    assert shadow._quality(ROW, 1000, False) == "unverified_reports"
    assert shadow._forecast([], (3, 35, 1)) == [None, None]


@pytest.mark.parametrize("kind", ["jump", "gap", "duplicate_report", "stale"])
def test_endpoint_comparison_is_not_interval_proof(kind):
    state = shadow._advance({}, ROW, 1000, T, "reported")
    later = T + (390 if kind == "gap" else 300)
    out = shadow._advance(state, ROW | {"ts": later}, 1200 if kind == "jump" else 1000,
                          T if kind == "duplicate_report" else later,
                          "unverified_reports" if kind == "stale" else "reported")
    assert out["rows"][-1]["reason"] == {"jump": "power_step", "stale": "unverified_reports"}.get(kind, "gap")
    assert not out["train"]


async def test_real_store_frozen_splits_fallback_and_source_switch(tmp_path):
    db = CycleDB(tmp_path / "shadow.db")
    await db.async_initialize()
    coord = SimpleNamespace(db=db, entry=SimpleNamespace(entry_id="private"), power_sensor="sensor.power",
                            hass=SimpleNamespace(states={}))
    snap = SimpleNamespace(power_w=1000, cop_source="computed_power_meter", source_entity_ids=("sensor.private",))
    async def tick(i, **overrides):
        now = T + 300*i
        for entity in (*snap.source_entity_ids, coord.power_sensor):
            coord.hass.states[entity] = SimpleNamespace(state="ok", last_reported=datetime.fromtimestamp(now, timezone.utc))
        await shadow.collect(coord, snap, dict(ROW, ts=now, outdoor=2+i%4, cop=3+i%3*.1) | overrides)
    try:
        for i in range(220):
            await tick(i)
            if i == 64:
                frozen = await db.async_get_model_state(shadow.KEY)
                assert len(frozen["heating"]["calibration"]) == 16
                await db.async_close()
                db = coord.db = CycleDB(tmp_path / "shadow.db")
                await db.async_initialize()
        await tick(220, lwt=45)
        await tick(221, outdoor=25)
        await tick(222)
        await tick(222)
        saved = await db.async_get_model_state(shadow.KEY)
        assert len(json.dumps(saved)) < 50000
        assert saved["heating"]["train"] == frozen["heating"]["train"]
        assert saved["heating"]["calibration"] == frozen["heating"]["calibration"]
        out = coord._ml_shadow["heating"]
        assert "private" not in str(coord._ml_shadow)
        assert out["requests"] == shadow.KEEP == sum(out["reasons"].values())
        assert out["reasons"]["fallback"] == out["reasons"]["baseline_unavailable"] == 1
        assert out["paired_context"]["n"] == out["paired_weather"]["n"] == out["baseline"]["n"] - 1
        assert 0 <= out["paired_context"]["coverage"] <= 1
        assert out["with_fallback"]["n"] == out["baseline"]["n"]
        await tick(223, mode="dhw")
        assert (await db.async_get_model_state(shadow.KEY))["heating"]["pending"] is None
        await tick(224, mode="unknown")
        snap.source_entity_ids = (coord.source_entity,) = ("sensor.new",)      # the composite sensor takes over
        await tick(225)
        assert coord._ml_shadow["heating"]["requests"] == 1
        assert "dhw" not in coord._ml_shadow
        snap.source_entity_ids = ("sensor.private",)      # #1738: a short switch keeps the evidence
        await tick(226)
        back = await db.async_get_model_state(shadow.KEY)
        assert back["heating"]["train"] == frozen["heating"]["train"]
        assert back["heating"]["rows"][-1]["reason"] == "reported"
        assert coord._ml_shadow["heating"]["requests"] == shadow.KEEP
        assert len(json.dumps(back)) < 50000
        coord.db = SimpleNamespace(async_get_model_state=AsyncMock(side_effect=RuntimeError))
        await tick(227)
    finally:
        await db.async_close()


def test_calibration_abstention_and_bad_clock():
    state = {}
    for i in range(49):
        state = shadow._advance(state, dict(ROW, ts=T+300*i, outdoor=i%4), 1000, T+300*i, "reported")
    state["pending"]["predictions"] = [3.1, None]
    later = shadow._advance(state, dict(ROW, ts=T+300*49), 1000, T+300*49, "reported")
    assert not later["calibration"]
    assert shadow._advance(later, ROW, 1000, T, "reported") == later


async def test_external_source_and_unavailable_meter_do_not_qualify(hass):
    from time import time
    db = CycleDB(":memory:")
    await db.async_initialize()
    try:
        coord = SimpleNamespace(hass=hass, entry=SimpleNamespace(entry_id="private"), db=db,
                                power_sensor="sensor.power", cop_sensor_entity="sensor.cop")
        snap = SimpleNamespace(cop_source="cop_sensor", source_entity_ids=("sensor.heat",), power_w=1000)
        hass.states.async_set("sensor.heat", "running")
        hass.states.async_set("sensor.power", "unavailable")
        await shadow.collect(coord, snap, dict(ROW, ts=time()))
        assert coord._ml_shadow["heating"]["reasons"] == {"unverified_reports": 1}
        hass.states.async_set("sensor.power", "1000")
        hass.states.async_set("sensor.cop", "3")
        await shadow.collect(coord, snap, dict(ROW, ts=time()+1))
        assert coord._ml_shadow["heating"]["reasons"]["reported"] == 1
        snap.cop_source = "private_value"
        await shadow.collect(coord, snap, dict(ROW, ts=time()+2))
        assert coord._ml_shadow["cop_source"] == "unknown"
        assert "private" not in str(coord._ml_shadow)
    finally:
        await db.async_close()


def test_steady_weather_recovers_before_calibration():
    state = {}
    for i in range(250):
        row = dict(ROW, ts=T+300*i, outdoor=0 if i < 48 else i%5)
        state = shadow._advance(state, row, 1000, row["ts"], "reported")
        if i == 90:
            frozen = list(state["train"])
    assert state["train"] == frozen
    assert len(state["calibration"]) == 16
    assert any(r["reason"] == "paired" for r in state["rows"])


async def test_a_sensor_without_a_reading_is_not_another_source():
    """Two different short dropouts used to push the real evidence out of the ledger."""
    db = CycleDB(":memory:")
    await db.async_initialize()
    try:
        full = ("sensor.v2_flow", "sensor.v2_pressure", "sensor.v2_fan")
        coord = SimpleNamespace(
            hass=SimpleNamespace(states=SimpleNamespace(get=lambda _id: None)), db=db, power_sensor="sensor.power",
            source_type="individual", source_entity="sensor.althermasensors",
            entry=SimpleNamespace(entry_id="one", data={"individual_prefix": "sensor.v2_"}))
        snap = SimpleNamespace(cop_source="p_electric", source_entity_ids=full, power_w=1000)
        old = hashlib.sha256(repr(("one", full, "sensor.power", "p_electric", None)).encode()).hexdigest()
        await db.async_set_model_state(shadow.KEY, {"scope": old, "heating": {
            "at": T, "train": [[[1, 2, 3], 4]], "calibration": [], "pending": None, "rows": []}})
        for i, ids in enumerate((full, full[:2], full[1:], full), 1):
            snap.source_entity_ids = ids
            await shadow.collect(coord, snap, dict(ROW, ts=T + 300 * i))
        saved = await db.async_get_model_state(shadow.KEY)
        assert saved["heating"]["train"] == [[[1, 2, 3], 4]] and len(saved["heating"]["rows"]) == 4
        assert "previous" not in saved
        snap.source_entity_ids = ("sensor.althermasensors",)              # really the other source
        await shadow.collect(coord, snap, dict(ROW, ts=T + 1500))
        saved = await db.async_get_model_state(shadow.KEY)
        assert saved["heating"]["train"] == [] and saved["previous"]["heating"]["train"]
    finally:
        await db.async_close()


@pytest.mark.parametrize("switch_index", [11, 17])
async def test_hourly_shadow_cannot_complete_forecast_across_a_source_handover(tmp_path, switch_index):
    """The per-mode pending comparisons and hourly forecast must share the source boundary."""
    db = CycleDB(tmp_path / "shadow.db")
    await db.async_initialize()
    start = T // 3600 * 3600
    coord = SimpleNamespace(db=db, entry=SimpleNamespace(entry_id="one"), power_sensor="sensor.power",
                            source_entity="sensor.original", hass=SimpleNamespace(states={}))
    snap = SimpleNamespace(power_w=1000, cop_source="computed_power_meter", source_entity_ids=("sensor.original",))

    async def tick(now):
        for entity in (*snap.source_entity_ids, coord.power_sensor):
            coord.hass.states[entity] = SimpleNamespace(state="ok", last_reported=datetime.fromtimestamp(now, timezone.utc))
        await shadow.collect(coord, snap, dict(ROW, ts=now))

    try:
        for i in range(24):
            await tick(start + 300 * i)
            if i == switch_index:
                # A restart or source reconfiguration can cause an immediate accepted
                # sample (rather than waiting another five minutes) on the other route.
                snap.source_entity_ids = (coord.source_entity,) = ("sensor.fallback",)
                await tick(start + 300 * i + 30)
                snap.source_entity_ids = (coord.source_entity,) = ("sensor.original",)
        stats = coord._ml_shadow["hourly_heating"]
        assert stats["training_pairs"] == 0
        assert stats["missed_windows_total"] == 1
    finally:
        await db.async_close()
