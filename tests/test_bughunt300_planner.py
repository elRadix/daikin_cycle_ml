"""Planner source continuity and archive scope regressions from rounds 201–220."""

from datetime import UTC
from math import ceil
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import energy_setup as es
from custom_components.daikin_cycle_ml import energy_statistics as stats
from custom_components.daikin_cycle_ml import fixed_tariff
from custom_components.daikin_cycle_ml import planner_coast_tracker as coast
from custom_components.daikin_cycle_ml import price_cost_tracker as pct
from custom_components.daikin_cycle_ml import pv_forecast_cache as pv
from custom_components.daikin_cycle_ml import solar_tracker as solar
from homeassistant.components.energy import websocket_api
from homeassistant.config_entries import ConfigEntryDisabler
from tests.test_832_planner_coast_evidence import NOW, _project, _records, _update
from tests.test_832_planner_coast_evidence import env as env
from tests.test_901_pv_forecast_cache import _coord, _iso, _platform
from tests.test_1489_avoided_cost_retry import _registered_price

H = 3600
T = 1796947200.0
DAY = "2026-12-10"


def _db():
    return SimpleNamespace(
        async_get_model_state=AsyncMock(return_value=None), async_set_model_state=AsyncMock()
    )


@pytest.mark.parametrize("change", ["selection", "contract"])
async def test_pv_forecast_rejects_source_change_during_provider_fetch(hass, monkeypatch, change):
    add, _ = _platform(hass, monkeypatch)
    a = add("a")
    add("b")
    c = _coord(_db(), "a")

    async def response(*_):
        if change == "selection":
            c.energy_setup["lines"]["solar"]["forecast_entries"] = ["b"]
        else:
            hass.config_entries.async_update_entry(a, data={"tilt": 40})
        return {"wh_hours": {_iso(T): 500}}

    monkeypatch.setattr(
        websocket_api, "async_get_energy_platforms", AsyncMock(return_value={"pv": response})
    )
    result = await pv.async_read(hass, c, [T], T)
    assert result.watt_hours == {}
    c.db.async_set_model_state.assert_not_awaited()


async def test_disabled_pv_source_cannot_refresh_or_use_cache(hass, monkeypatch):
    add, feeds = _platform(hass, monkeypatch)
    a = add("a")
    c = _coord(_db(), "a")
    feeds["a"] = {"wh_hours": {_iso(T): 500}}
    assert (await pv.async_read(hass, c, [T], T)).watt_hours == {T: 500}
    c.db.async_get_model_state.return_value = c.db.async_set_model_state.await_args.args[1]
    await hass.config_entries.async_set_disabled_by(a.entry_id, ConfigEntryDisabler.USER)
    result = await pv.async_read(hass, c, [T], T + 60)
    assert result.watt_hours == {}
    assert await pv.async_live_grids(hass, ["a"], {}) == ({}, {})
    assert await es.async_solar_forecast_by_entry(hass, ["a"]) == {}


async def test_malformed_provider_does_not_break_other_forecast(hass, monkeypatch):
    add, feeds = _platform(hass, monkeypatch)
    add("a")
    add("b")
    feeds["a"] = ["malformed"]
    feeds["b"] = {"wh_hours": {_iso(T): 500}}
    assert await es.async_solar_forecast_by_entry(hass, ["a", "b"]) == {"b": {_iso(T): 500}}


@pytest.mark.parametrize("fractional", [False, True])
async def test_price_archive_does_not_cross_local_midnight(hass, monkeypatch, fractional):
    zone = "Asia/Kolkata" if fractional else "Europe/Brussels"
    hass.config.time_zone = zone
    hass.config.currency = "EUR"
    tz = ZoneInfo(zone)
    lo = pct._start(DAY, tz)
    start = ceil(lo / H) * H
    source = {"source_type": "ha_energy_fixed", "statistic_id": "sensor.grid", "number": 0.25}
    proof = fixed_tariff.confirmation(source, "EUR", lo - H)
    c = SimpleNamespace(
        options={},
        db=_db(),
        energy_setup={
            "lines": {
                "import_price": {
                    "number": 0.25,
                    "price_evidence": fixed_tariff.evidence(source, proof, "EUR"),
                }
            }
        },
    )
    hp = {start + i * H: 1.0 for i in range(24)}
    monkeypatch.setattr(stats, "meters", lambda *_: {"heat_pump": "sensor.hp"})
    monkeypatch.setattr(stats, "_hourly", AsyncMock(return_value={"sensor.hp": hp}))
    result = await pct.async_update(
        hass, c, final=[DAY], by_day={DAY: {"all": {"data": {"th_kwh": 72}}}}, tz=tz
    )
    yesterday = result["yesterday"]
    count = 23 if fractional else 24
    assert yesterday["priced_hours"] == count
    assert yesterday["heat_kwh"] == (None if fractional else 72.0)
    assert yesterday["cost"] == count * 0.25
    assert bool(pct._local_hours(hp, DAY, tz)) is not fractional


@pytest.mark.parametrize("change", ["price", "meter"])
async def test_changed_price_or_meter_during_recorder_read_is_not_archived(
    hass, monkeypatch, change
):
    hass.config.currency = "EUR"
    hass.config.time_zone = "UTC"
    start = pct._start(DAY, UTC)
    line = {"number": 0.25}
    c = SimpleNamespace(options={}, db=_db(), energy_setup={"lines": {"import_price": line}})
    meter = ["sensor.hp"]
    monkeypatch.setattr(stats, "meters", lambda *_: {"heat_pump": meter[0]})

    async def hourly(*_):
        if change == "price":
            c.energy_setup["lines"]["import_price"] = {"number": 0.5}
        else:
            meter[0] = "sensor.other"
        return {"sensor.hp": {start + i * H: 1.0 for i in range(24)}}

    monkeypatch.setattr(stats, "_hourly", hourly)
    await pct.async_update(hass, c, final=[DAY], by_day={}, tz=UTC)
    c.db.async_set_model_state.assert_not_awaited()


async def test_coast_score_retried_after_model_storage_outage(env, monkeypatch):
    hass, c, _ = env
    monkeypatch.setattr(coast.arrival, "_history", AsyncMock(return_value=_records(_project())))
    monkeypatch.setattr(coast.arrival, "_runs", AsyncMock(return_value=[]))
    await _update(hass, c)
    c.db.async_set_model_state.side_effect = RuntimeError("store unavailable")
    await _update(hass, c, now=NOW + 2150, start=None)
    assert c._planner_coast_session.pending is not None
    c.db.async_set_model_state.side_effect = None
    await _update(hass, c, now=NOW + 2160, start=None)
    assert coast.diagnostics(c, NOW + 2160)["scored"] == 1


async def test_coast_scope_change_during_history_read_withholds_score(env, monkeypatch):
    hass, c, _ = env

    async def history(*_):
        c.indoor_temp_entity = "sensor.other"
        return _records(_project())

    monkeypatch.setattr(coast.arrival, "_history", history)
    monkeypatch.setattr(coast.arrival, "_runs", AsyncMock(return_value=[]))
    await _update(hass, c)
    await _update(hass, c, now=NOW + 2150, start=None)
    assert coast.diagnostics(c, NOW + 2150)["withheld"] == {"scope_changed": 1}


async def test_solar_currency_recorder_failure_is_optional(hass, monkeypatch):
    from homeassistant.helpers import recorder

    hass.config.currency = "EUR"
    ent = _registered_price(hass)
    hass.config.components.add("recorder")
    src = {"kind": "entity", "entity": ent.entity_id}
    assert stats._avoidance_scope(hass, src, DAY, UTC) is not None

    class Recorder:
        async def async_add_executor_job(self, _):
            raise RuntimeError("Recorder disconnected")

    monkeypatch.setattr(recorder, "get_instance", lambda _: Recorder())
    assert await solar._recorded_currency_days(hass, src, [DAY], UTC) == set()


async def test_solar_currency_revalidates_registry_after_recorder_read(hass, monkeypatch):
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers import recorder

    hass.config.currency = "EUR"
    ent = _registered_price(hass)
    hass.config.components.add("recorder")
    src = {"kind": "entity", "entity": ent.entity_id}
    assert stats._avoidance_scope(hass, src, DAY, UTC) is not None

    class Recorder:
        async def async_add_executor_job(self, _):
            er.async_get(hass).async_update_entity(
                ent.entity_id, disabled_by=er.RegistryEntryDisabler.USER
            )
            return {DAY}

    monkeypatch.setattr(recorder, "get_instance", lambda _: Recorder())
    assert await solar._recorded_currency_days(hass, src, [DAY], UTC) == set()


@pytest.mark.parametrize("change", ["confirmation", "zone"])
async def test_solar_currency_revalidates_fixed_proof_and_zone_during_read(
    hass, monkeypatch, change
):
    hass.config.currency = "EUR"
    hass.config.time_zone = "UTC"
    start = pct._start(DAY, UTC)
    selected = {"source_type": "ha_energy_fixed", "statistic_id": "sensor.grid", "number": 0.25}
    proof = fixed_tariff.confirmation(selected, "EUR", start - H)
    c = SimpleNamespace(
        options={},
        energy_setup={
            "lines": {
                "import_price": {
                    "number": 0.25,
                    "price_evidence": fixed_tariff.evidence(selected, proof, "EUR"),
                },
                "export_price": {"entity": "sensor.export"},
            }
        },
    )

    async def recorded(*_):
        if change == "confirmation":
            c.energy_setup["lines"]["import_price"]["price_evidence"] = {}
        else:
            hass.config.time_zone = "Asia/Kolkata"
        return {DAY}

    monkeypatch.setattr(solar, "_recorded_currency_days", recorded)
    assert await solar._currencies(hass, c, [DAY], UTC) == {}


@pytest.mark.parametrize("stage", ["cache_read", "cache_write", "live_grid"])
async def test_pv_scope_is_rechecked_after_each_async_boundary(hass, monkeypatch, stage):
    add, feeds = _platform(hass, monkeypatch)
    a = add("a")
    add("b")
    feeds["a"] = {"wh_hours": {_iso(T): 500}}
    c = _coord(_db(), "a")
    if stage == "live_grid":

        async def response(*_):
            hass.config_entries.async_update_entry(a, data={"new_roof": True})
            return feeds["a"]

        monkeypatch.setattr(
            websocket_api, "async_get_energy_platforms", AsyncMock(return_value={"pv": response})
        )
        assert await pv.async_live_grids(hass, ["a"], {}) == ({}, {})
        return

    async def cache(*_):
        c.energy_setup["lines"]["solar"]["forecast_entries"] = ["b"]
        return

    if stage == "cache_read":
        c.db.async_get_model_state.side_effect = cache
    else:
        c.db.async_set_model_state.side_effect = cache
    assert (await pv.async_read(hass, c, [T], T)).watt_hours == {}
