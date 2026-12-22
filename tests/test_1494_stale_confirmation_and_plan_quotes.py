"""Regression coverage for stale tariff configuration and changed plan snapshots."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import energy_setup, fixed_tariff, plan_builder, plan_tariff_evidence, tariff_preview
from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
from homeassistant.components.energy.data import async_get_manager
from homeassistant.helpers import entity_registry as er
from tests.test_1494_fixed_tariff_evidence import _prefs, _line
from tests.test_1494_fixed_plan_scope import proof
from tests.test_1494_quote_edge_probes import _source, _ts
from tests.test_574_blueprint_support import _setup
from tests.test_652_plan_builder import NOON, PRICE, _wire, _with_history
from tests.test_882_tariff_preview import NOW, _rows


def test_source_candidate_disagrees_or_has_duplicate_identity() -> None:
    assert fixed_tariff.source(_prefs(meter=None, legacy=True), "import", _line()) is None
    assert fixed_tariff.source(_prefs(rate=.3), "import", _line()) is None
    p = _prefs()
    p["energy_sources"].append({"type": "grid", "stat_energy_from": "sensor.grid"})
    assert fixed_tariff.source(p, "import", _line()) is None


async def test_stale_confirmation_form_and_entity_replacement(hass, monkeypatch) -> None:
    entry = await _setup(hass)
    monkeypatch.setattr(DaikinCycleMLOptionsFlow, "config_entry", property(lambda self: entry), raising=False)
    manager = await async_get_manager(hass)
    await manager.async_update(_prefs(legacy=True))
    await hass.async_block_till_done()
    await energy_setup.async_refresh(hass, entry.runtime_data)
    options = hass.config_entries.options
    flow = await options.async_init(entry.entry_id)
    form = await options.async_configure(flow["flow_id"], {"next_step_id": "energy"})

    # The person opened the EUR confirmation form on a .25 quote; a new rate
    # appearing before their confirmation must not inherit the authorization.
    await manager.async_update(_prefs(rate=.3, legacy=True))
    await hass.async_block_till_done()
    stale = await options.async_configure(form["flow_id"], {"fixed_import_currency": "EUR"})
    assert stale["errors"]["fixed_import_currency"] == "fixed_source_changed"
    assert not entry.options.get(fixed_tariff.OPTION)
    accepted = await options.async_configure(form["flow_id"], {"fixed_import_currency": "EUR"})
    assert accepted["type"] == "create_entry"
    record = entry.options[fixed_tariff.OPTION]["import"]
    assert record["number"] == .3
    await hass.async_block_till_done()

    # Ordinary nested advanced settings still flatten while the explicit
    # tariff record remains intact and entry-specific.
    flow = await options.async_init(entry.entry_id)
    form = await options.async_configure(flow["flow_id"], {"next_step_id": "advanced"})
    result = await options.async_configure(form["flow_id"], {"retention": {"cycle_retention_days": 120}, "season": {"season_start_month": 10}})
    assert result["type"] == "create_entry"
    assert entry.options["cycle_retention_days"] == 120
    assert entry.options[fixed_tariff.OPTION]["import"] == record
    await hass.async_block_till_done()

    ent = _prefs(legacy=True)
    rate = ent["energy_sources"][0]["flow_from"][0]
    rate.pop("number_energy_price")
    rate["entity_energy_price"] = "sensor.replacement"
    await manager.async_update(ent)
    await hass.async_block_till_done()
    assert "import" not in entry.options.get(fixed_tariff.OPTION, {})
    assert entry.runtime_data.energy_setup["lines"]["import_price"]["entity"] == "sensor.replacement"


async def test_rate_source_changes_during_plan_refresh(hass, monkeypatch) -> None:
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    await _wire(hass, c, NOON, monkeypatch)
    c.energy_setup["lines"]["import_price"] = {"number": .25, "price_evidence": proof(confirmed=NOON - 100)}
    c.energy_setup["lines"]["export_price"] = {"number": .05, "price_evidence": proof(confirmed=NOON - 100)}
    original = plan_builder.onecta_heating.async_read

    async def replaced(*args, **kwargs):
        result = await original(*args, **kwargs)
        c.energy_setup["lines"]["import_price"] = {"number": .30, "price_evidence": proof(confirmed=NOON - 100)}
        c.energy_setup["lines"]["export_price"] = {"number": .08, "price_evidence": proof(confirmed=NOON - 100)}
        return result

    monkeypatch.setattr(plan_builder.onecta_heating, "async_read", replaced)
    plan = await plan_builder.async_refresh(hass, c, now=NOON)
    assert plan["price_evidence"]["status"] == "source_changed"
    assert plan["price_evidence"]["export_status"] == "source_changed"
    assert plan["price_evidence"]["verified_price_ts"] == []
    assert plan["price_evidence"]["cost_status"] == "unconfirmed"
    assert plan["price"][0]["v"] == .25  # internal original plan was not relabelled


@pytest.mark.parametrize("unit", [None, "GBP/kWh"])
async def test_unqualified_export_and_live_import(hass, monkeypatch, unit) -> None:
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    await _wire(hass, c, NOON, monkeypatch)
    eid = c.energy_setup["lines"]["export_price"]["entity"]
    hass.states.async_set(eid, ".05", {"unit_of_measurement": unit})
    # Explicit import quote remains independently displayed; export
    # mismatch/unconfirmed denomination withholds the mixed money estimate.
    plan = await plan_builder.async_refresh(hass, c, now=NOON)
    e = plan["price_evidence"]
    assert e["status"] == "confirmed" and e["verified_price_ts"]
    assert e["export_status"] == "unconfirmed" and e["cost_status"] == "unconfirmed"
    attrs = dict(hass.states.get(PRICE).attributes)
    attrs.pop("unit_of_measurement")
    hass.states.async_set(PRICE, "0.24", attrs)
    plan = await plan_builder.async_refresh(hass, c, now=NOON)
    for view in (plan, plan["rolling"], plan["outlook"]):
        assert view["price_evidence"]["status"] == "unconfirmed"
        assert view["price_evidence"]["verified_price_ts"] == []


def test_conflicting_currency_rejected_at_bound_parser() -> None:
    source = _source()
    row = {"start": _ts(0), "end": _ts(3600), "value": .2, "currency": "GBP"}
    assert plan_tariff_evidence._row(source, row, ("start",), ("value",), {}) is None


async def test_configured_nordpool_preview_rejects_mixed_currency(hass) -> None:
    hass.config.country = "BE"
    hass.config.currency = "EUR"
    entry = MockConfigEntry(domain="nordpool", data={"areas": ["BE"]})
    entry.add_to_hass(hass)
    eid = er.async_get(hass).async_get_or_create("sensor", "nordpool", "denom_preview", config_entry=entry).entity_id
    c = SimpleNamespace(entry=MockConfigEntry(), energy_setup={"lines": {"import_price": {"entity": eid}}})
    rows = [dict(r, value=r["price"]) for r in _rows(900)]
    hass.states.async_set(eid, "0.2", {"unit_of_measurement": "GBP/kWh", "raw_today": rows})
    assert await tariff_preview.async_configured_preview(hass, c, NOW) == {}
    hass.states.async_set(eid, "0.2", {"unit_of_measurement": "EUR/kWh",
                                      "raw_today": [dict(rows[0], currency="GBP"), *rows[1:]]})
    assert await tariff_preview.async_configured_preview(hass, c, NOW) == {}
    hass.states.async_set(eid, "0.2", {"unit_of_measurement": "EUR/kWh", "raw_today": rows})
    assert (await tariff_preview.async_configured_preview(hass, c, NOW))["freshness"]["status"] == "fresh"
