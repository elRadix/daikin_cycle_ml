"""Planner/tariff/EMHASS regressions from rounds 101–120."""
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import control_ledger as cl
from custom_components.daikin_cycle_ml import emhass_bridge as b
from custom_components.daikin_cycle_ml import emhass_setup, fixed_tariff
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import tariff_cache as tc
from custom_components.daikin_cycle_ml import tariff_preview as tp
from homeassistant.helpers import entity_registry as er
from tests.test_877_emhass_bridge import CFG, T, clock, iso, packets, prepare
from tests.test_882_tariff_preview import AUTO, NOW, _rows


async def test_huge_price_next_to_valid_quotes_preserves_gap(hass, monkeypatch):
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    MockConfigEntry(domain="energyzero").add_to_hass(hass)
    published = _rows(900)
    published[1]["price"] = 10**400
    monkeypatch.setattr(type(hass.services), "async_call", AsyncMock(return_value={"prices": published}))
    result = await tp.async_preview(hass, NS(energy_setup=AUTO), NOW)
    assert result["rate"] == .2 and result["coverage"] == "gap" and result["through"] == NOW + 900


@pytest.mark.parametrize("invalid", [10**400, float("inf"), float("-inf"), float("nan")])
async def test_invalid_cached_quote_does_not_discard_valid_neighbor(invalid):
    fake_store = NS(
        async_load=AsyncMock(return_value={"source": "fixture",
            "quotes": [[NOW, NOW + 900, .2, NOW], [NOW + 900, NOW + 1800, invalid, NOW]]}),
        async_save=AsyncMock(),
    )
    rows, evidence = await tc.merge(fake_store, key="fixture", now=NOW + 1,
                                    bounds=(NOW, NOW + 3600), live=[])
    assert rows == [(NOW, NOW + 900, .2)]
    assert evidence["status"] == "cached"


def test_invalid_fixed_tariff_confirmation_timestamp():
    source = {"source_type": "ha_energy_fixed", "statistic_id": "sensor.import", "number": .25}
    record = fixed_tariff.confirmation(source, "EUR", 10**400)
    assert fixed_tariff.evidence(source, record, "EUR") == {"status": "unconfirmed"}


@pytest.mark.parametrize("factor", [float("inf"), float("nan"), 1e308])
async def test_invalid_tariff_formula_never_produces_a_price(hass, factor):
    hass.states.async_set("sensor.spot", "2", {"unit_of_measurement": "EUR/kWh"})
    c = NS(energy_setup={"lines": {"import_price": {"entity": "sensor.spot"}}},
           options={"price_factor": factor})
    points, kind = await pb.prices(hass, c, NOW)
    assert kind == "entity" and points and all(v is None for _t, v in points)
    assert cl.tariff(cl.price_source(c), 2) is None


def _octopus(hass, *, disabled=False):
    hass.config.country = "GB"
    hass.config.currency = "GBP"
    registry = er.async_get(hass)
    key = "octopus_energy_electricity_serial_1"
    sensor = registry.async_get_or_create("sensor", "octopus_energy", key + "_current_rate",
                                         suggested_object_id=key + "_current_rate")
    event = registry.async_get_or_create("event", "octopus_energy", key + "_current_day_rates",
                                        suggested_object_id=key + "_current_day_rates")
    if disabled:
        registry.async_update_entity(sensor.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    attrs = {"mpan": "1", "serial_number": "serial", "is_export": False, "tariff": "E-1R-AGILE-24-10-01-A"}
    hass.states.async_set(sensor.entity_id, ".2", attrs)
    hass.states.async_set(event.entity_id, iso(NOW), attrs | {
        "tariff_code": attrs["tariff"], "rates": _rows(1800, key="value_inc_vat")})
    return sensor.entity_id, attrs


@pytest.mark.parametrize("mismatch", [{"mpan": "9"}, {"serial_number": "other"}, {"is_export": True}])
async def test_octopus_cache_cannot_cross_meter_or_direction(hass, mismatch):
    sensor, attrs = _octopus(hass)
    c = NS(entry=MockConfigEntry(), energy_setup=AUTO)
    assert (await tp.async_preview(hass, c, NOW))["rate"] == .2
    hass.states.async_set(sensor, "unavailable", attrs | mismatch)
    result = await tp.async_preview(hass, c, NOW + 1800)
    assert result["reason"] == "selected_source_unavailable" and "rate" not in result


async def test_disabled_octopus_sensor_not_selected(hass):
    _octopus(hass, disabled=True)
    assert await tp.async_preview(hass, NS(energy_setup=AUTO), NOW) == {}


async def test_disabled_emhass_meter_is_not_eligible(hass, freezer, monkeypatch):
    obj = await prepare(hass, freezer, monkeypatch, counter_id="dedicated")
    reg = er.async_get(hass)
    row = reg.async_get_or_create("sensor", "hardware", "dedicated", suggested_object_id="hp")
    attrs = {"state_class": "total_increasing", "device_class": "energy", "unit_of_measurement": "Wh"}
    clock(freezer, T)
    hass.states.async_set(row.entity_id, "1000", attrs | {"sample_utc": iso(T)})
    with pytest.raises(ValueError, match="waiting for next boundary"):
        obj.meter(T)
    reg.async_update_entity(row.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    clock(freezer, T + 1800)
    hass.states.async_set(row.entity_id, "1400", attrs | {"sample_utc": iso(T + 1800)})
    assert row.entity_id not in emhass_setup.meters(hass, MockConfigEntry())
    with pytest.raises(ValueError, match="unverified dedicated counter"):
        obj.meter(T + 1800)
    assert obj.counter is None


@pytest.mark.parametrize("close_after", ["already_closed", b.RUN, b.PLAN, "last_run"])
async def test_emhass_closure_stops_inflight_capture(hass, freezer, monkeypatch, close_after):
    clock(freezer, T - 60)
    obj = b.Bridge(hass, "a", b.CONNECTION(CFG))
    run, plan = packets()
    calls = []

    async def request(_hass, _cfg, path, *_args):
        calls.append(path)
        phase = "last_run" if len(calls) == 3 else path
        if phase == close_after:
            obj.closed = True
        return run if path == b.RUN else plan

    if close_after == "already_closed":
        obj.closed = True
    monkeypatch.setattr(b, "request", request)
    result = await obj.update(None)
    assert result["status"] == "unavailable" and result["plan"] == [] and obj.latest is None
    assert calls == {"already_closed": [], b.RUN: [b.RUN], b.PLAN: [b.RUN, b.PLAN],
                     "last_run": [b.RUN, b.PLAN, b.RUN]}[close_after]


@pytest.mark.parametrize("formula", ["bad", {"a": 2}, {"a": 1, "b": float("inf")}, {"a": True, "b": 0}])
def test_bad_formula_never_becomes_a_ledger_price(formula):
    assert cl.tariff({"formula": formula}, .2) is None
    assert cl.tariff(None, float("inf")) is None
    assert cl.tariff({"formula": {"a": 1.1, "b": .1}}, -.5) == -.45


async def test_emhass_closure_during_sync_stops_after_solve(hass, freezer, monkeypatch):
    clock(freezer, T - 60)
    obj = b.Bridge(hass, "a", b.CONNECTION(CFG | {"sync": True, "isolated_optimizer": True}))
    run, _ = packets()
    calls = []

    async def request(_hass, _cfg, path, *_args):
        calls.append(path)
        if path == b.SOLVE:
            obj.closed = True
            return {}
        return run | {"timestamp": None, "status": "no-run"}

    monkeypatch.setattr(b, "request", request)
    result = await obj.update({"sources": [{"id": "hp"}]})
    assert result["status"] == "unavailable" and result["plan"] == []
    assert calls == [b.RUN, b.SOLVE]


@pytest.mark.parametrize("change", ["explicit", "currency", "contract", "grid"])
async def test_auto_preview_discards_response_for_changed_selection(hass, monkeypatch, change):
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    entry = MockConfigEntry(domain="energyzero")
    entry.add_to_hass(hass)
    c = NS(energy_setup={"lines": {"import_price": {"status": "missing"},
                                   "grid": {"imports": ["sensor.house"]}}})

    async def reply(*_args, **_kwargs):
        if change == "explicit":
            c.energy_setup["lines"]["import_price"] = {"status": "override", "entity": "sensor.new"}
        elif change == "currency":
            hass.config.currency = "GBP"
        elif change == "contract":
            hass.config_entries.async_update_entry(entry, data={"different_meter": "new_contract"})
        else:
            c.energy_setup["lines"]["grid"]["imports"] = ["sensor.other_home"]
        return {"prices": _rows(900)}

    monkeypatch.setattr(type(hass.services), "async_call", reply)
    assert await tp.async_preview(hass, c, NOW) == {}
    assert getattr(c, "_auto_tariff_feed", None) is None


async def test_auto_preview_discards_cache_after_fixed_selection(hass, monkeypatch):
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    MockConfigEntry(domain="energyzero").add_to_hass(hass)
    c = NS(energy_setup={"lines": {"import_price": {"status": "missing"}}})
    monkeypatch.setattr(type(hass.services), "async_call", AsyncMock(return_value={"prices": _rows(900)}))

    async def merge(_store, **kwargs):
        c.energy_setup["lines"]["import_price"] = {"status": "found", "number": .3}
        return kwargs["live"], None

    monkeypatch.setattr(tc, "merge", merge)
    assert await tp.async_preview(hass, c, NOW) == {}


async def test_configured_preview_discards_cache_after_fixed_selection(hass, monkeypatch):
    hass.config.country = "BE"
    hass.config.currency = "EUR"
    entry = MockConfigEntry(domain="nordpool", data={"areas": ["BE"]})
    entry.add_to_hass(hass)
    entity = er.async_get(hass).async_get_or_create("sensor", "nordpool", "house",
                                                   config_entry=entry).entity_id
    hass.states.async_set(entity, "unavailable")
    c = NS(energy_setup={"lines": {"import_price": {"entity": entity}}})

    async def merge(_store, **_kwargs):
        c.energy_setup["lines"]["import_price"] = {"number": .3}
        return [(NOW, NOW + 900, .25)], {"status": "cached"}

    monkeypatch.setattr(tc, "merge", merge)
    assert await tp.async_configured_preview(hass, c, NOW) == {}
