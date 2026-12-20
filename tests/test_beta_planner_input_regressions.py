"""Offline regression checks for beta Planner issues #955, #963, and #965."""
from __future__ import annotations

import datetime as dt
import shutil
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from custom_components.daikin_cycle_ml.engine import weather_forecast as wf
from tests.test_652_plan_builder import NOON, _wire, _with_history
from tests.test_652_planner_card import LANGS, _node, _states, _text

DAY = dt.date(2026, 12, 6)
H = 3600.0
HOURS = dp.day_hours(DAY, dt.UTC)


@pytest.mark.parametrize(("begin", "end", "overlap"), [
    (10.5, 11.5, True), (11.5, 13, True), (10.5, 13, True),
    (11.25, 11.75, True), (10, 11, False), (12, 13, False),
])
@pytest.mark.parametrize("with_inputs", [True, False])
def test_native_reheat_blocks_only_overlapping_solar_advice(begin, end, overlap, with_inputs):
    at = HOURS[11]
    solar = {
        "ok": True, "start": HOURS[0] + begin * H, "end": HOURS[0] + end * H,
        "boost_kwh": 2, "heat_kwh": 8, "extra_k": 1,
    }
    inputs = {"solar_plan": solar, "dhw": {"reheats": [at], "cop_at": lambda _t: 3}}
    if with_inputs:
        inputs.update(prices=[(HOURS[0], 0.25)], forecast_t=lambda _ts: 8)
    result = dp.build(day=DAY, tz=dt.UTC, now=HOURS[8], inp=inputs)
    boosts = [a for a in result["actions"] if a["kind"] == "solar_boost"]
    if overlap:
        assert not boosts and result["solar_plan_reason"] == "native_dhw_overlap"
        assert not result["next"] or result["next"]["kind"] != "solar_boost"
    else:
        assert len(boosts) == 1 and boosts[0]["green_kwh"] == 2
        assert boosts[0]["start"] == solar["start"] and boosts[0]["end"] == solar["end"]
        assert "solar_plan_reason" not in result
    assert inputs["dhw"]["reheats"] == [at]
    assert result["saving_cost"] == result["saving_kwh"] == 0
    if with_inputs:
        native = next(a for a in result["actions"] if a["kind"] == "dhw_reheat")
        assert native["start"] == at and native["end"] == at + H and not native["moved"]


@pytest.mark.parametrize("unavailable", [None, "unavailable", "unknown", "invalid", "inf", "-inf"])
async def test_generic_price_outage_does_not_promote_recorded_rate(hass, monkeypatch, unavailable):
    entity = "sensor.custom_import_rate"
    now = HOURS[11]
    monkeypatch.setattr(pb, "time", SimpleNamespace(time=lambda: now))
    monkeypatch.setattr(pb, "_points", AsyncMock(return_value=[(HOURS[0], 0.25)]))
    c = SimpleNamespace(energy_setup={"lines": {"import_price": {"entity": entity}}}, options={})
    if unavailable is not None:
        hass.states.async_set(entity, unavailable)
    points, kind = await pb.prices(hass, c, HOURS[0])
    row = dp.price_row(HOURS, points)
    assert kind == "entity"
    assert row[9]["v"] == 0.25 and row[11]["v"] is None and row[12]["v"] is None
    hass.states.async_set(entity, "0.19")
    points, kind = await pb.prices(hass, c, HOURS[0])
    assert kind == "entity" and dp.price_row(HOURS, points)[12]["v"] == 0.19
    c.energy_setup["lines"]["import_price"] = {"number": 0.23}
    assert await pb.prices(hass, c, HOURS[0]) == ([(HOURS[0], 0.23)], "fixed")


@pytest.mark.parametrize(("state", "rate"), [
    ("0.2547", 0.2547), ("0", 0.0), ("-0.02", -0.02),
    ("unavailable", None), ("inf", None), (None, None),
])
async def test_live_generic_rate_is_displayed_only_as_current_quote(hass, monkeypatch, state, rate):
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    hours = await _wire(hass, c, NOON, monkeypatch)
    entity = "sensor.custom_import_rate"
    c.energy_setup["lines"]["import_price"] = {"entity": entity}
    monkeypatch.setattr(pb, "time", SimpleNamespace(time=lambda: NOON))
    monkeypatch.setattr(pb, "_points", AsyncMock(return_value=[(hours[0], 0.20)]))
    if state is not None:
        hass.states.async_set(entity, state)
    plan = await pb.async_refresh(hass, c, now=NOON)

    assert plan["price_kind"] == "entity" and plan["price"][0]["v"] == 0.20
    roll = plan["rolling"]
    assert roll["price_now"] == rate
    assert all(slot["v"] is None for slot in roll["price"])
    assert roll["heating_estimate_end"] is None


def test_generic_quote_applies_tariff_formula_and_rejects_nonfinite_result(hass):
    entity = "sensor.custom_import_rate"
    c = SimpleNamespace(energy_setup={"lines": {"import_price": {"entity": entity}}},
                        options={"price_factor": 2.0, "price_adder": 0.01})
    hass.states.async_set(entity, "0.12")
    assert pb._live_entity_price(hass, c, "entity") == 0.25
    c.options["price_factor"] = float("inf")
    assert pb._live_entity_price(hass, c, "entity") is None
    c.energy_setup["lines"]["import_price"] = {"number": 0.21}
    assert pb._live_entity_price(hass, c, "entity") is None
    c.energy_setup["lines"].clear()
    assert pb._live_entity_price(hass, c, "entity") is None


@pytest.mark.parametrize("cached", [False, True])
async def test_forecast_missing_hour_stays_missing_in_real_plan(hass, monkeypatch, cached):
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    await _wire(hass, c, NOON, monkeypatch)
    rows = [{"ts": NOON + k * H, "t": 8.0 + k} for k in (0, 1, 2, 4, 5, 6)]
    freshness = {"cache_status": {"status": "cached"}} if cached else {}
    monkeypatch.setattr(c, "_weather_aligned", lambda *_a, **_kw: {"rows": rows, **freshness})
    assert wf.window(rows, NOON + 3 * H, NOON + 4 * H, min_share=1) is None
    plan = await pb.async_refresh(hass, c, now=NOON)
    temps = {row["ts"]: row for row in plan["t_out"]}
    assert temps[NOON]["v"] is not None and temps[NOON + 4 * H]["src"] == "forecast"
    assert temps[NOON + 3 * H] == {"ts": NOON + 3 * H, "v": None, "src": None}
    assert max(r["ts"] for r in plan["hp_plan"]) < NOON + 3 * H


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
async def test_native_reheat_conflict_reaches_planner_card(hass, monkeypatch):
    async def hook(c):
        c.dhw_schedule = {**c.dhw_schedule, "source": "schedule"}
        # The Planner proposes a cheaper reheat at 13:00 in this fixture.
        # The original 19:00 reheat still owns its native slot.
        c.solar_plan = {"plan": {
            "ok": True, "start": NOON + 6.5 * H, "end": NOON + 7.5 * H,
            "boost_kwh": 2, "heat_kwh": 8, "extra_k": 1,
        }}

    base = await _states(hass, monkeypatch, hook=hook)
    pid = next(k for k, v in base["entities"].items() if v["translation_key"] == "plan")
    assert base["states"][pid]["attributes"]["solar_plan_reason"] == "native_dhw_overlap"
    out = _node({lang: {**base, "lang": lang} for lang in LANGS})
    for lang in LANGS:
        phrase = out["i18n"][lang]["solar_dhw_overlap"]
        for tab in ("today", "plan"):
            assert phrase in _text(out["cases"][lang]["html"][tab])
    assert not any(a["kind"] == "solar_boost" for a in base["states"][pid]["attributes"]["actions"])


@pytest.mark.parametrize(("source", "enabled", "native"), [
    ("schedule", True, True), ("schedule", False, False), ("runs", True, False),
])
async def test_only_enabled_native_schedule_reserves_the_compressor(hass, monkeypatch, source, enabled, native):
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    hours = await _wire(hass, c, NOON, monkeypatch)
    c.dhw_schedule = {**c.dhw_schedule, "source": source, "current": {"enabled": enabled}}
    info = pb.dhw_inputs(c, hours[0])
    assert info["reheats"] == [hours[19]]
    assert info["native_reheats"] == ([hours[19]] if native else [])
