"""Replay fully bounded published rates through outage, restart and refresh."""
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import plan_builder
from custom_components.daikin_cycle_ml import tariff_cache as tc
from custom_components.daikin_cycle_ml import tariff_preview as tp
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.helpers import entity_registry as er
from tests.test_639_savings import _with_history
from tests.test_652_planner_card import _node, _text
from tests.test_882_tariff_card_status import BASE, _case
from tests.test_882_tariff_preview import AUTO, NOW, _rows


async def test_auto_outage_partial_refresh_restart_and_market_switch(hass, monkeypatch):
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    MockConfigEntry(domain="energyzero").add_to_hass(hass)
    entry = MockConfigEntry(domain="daikin_cycle_ml")
    c = SimpleNamespace(entry=entry, energy_setup=AUTO)
    published = _rows(900)
    reply = AsyncMock(return_value={"prices": published})
    monkeypatch.setattr(type(hass.services), "async_call", reply)
    before = await tp.async_preview(hass, c, NOW)
    assert before["rate"] == 0.2 and before["freshness"]["status"] == "fresh"

    reply.return_value = {}
    restarted = SimpleNamespace(entry=entry, energy_setup=AUTO)
    after = await tp.async_preview(hass, restarted, NOW + 901)
    assert after["rate"] == 0 and after["cheapest"]["rate"] == -0.07
    assert after["published_slots"] == [(NOW, NOW + 900, 0.2), (NOW + 900, NOW + 1800, 0),
                                          (NOW + 1800, NOW + 2700, -0.07)]
    assert after["freshness"] == {"status": "cached", "updated_ts": NOW,
                                  "covered_until_ts": NOW + 2700, "current_cached": True}
    # New prices replace only their own slots; missing ones remain explicitly cached.
    reply.return_value = {"prices": [dict(published[1], price=0.09)]}
    mixed = await tp.async_preview(hass, restarted, NOW + 1000)
    assert mixed["rate"] == 0.09
    assert mixed["freshness"]["status"] == "partial" and not mixed["freshness"]["current_cached"]
    assert mixed["cheapest"]["rate"] == -0.07

    reply.return_value = {}
    assert (await tp.async_preview(hass, restarted, NOW + 2700))["status"] == "unavailable"
    assert (await tp.async_preview(hass, SimpleNamespace(entry=MockConfigEntry(), energy_setup=AUTO), NOW))["status"] == "unavailable"
    hass.config.country = "BE"
    assert await tp.async_preview(hass, restarted, NOW) == {}


async def test_selected_native_nordpool_cache_is_visible_but_not_act_price(hass):
    hass.config.country = "BE"
    hass.config.currency = "EUR"
    price = MockConfigEntry(domain="nordpool", data={"areas": ["BE"]})
    price.add_to_hass(hass)
    reg = er.async_get(hass)
    sensor = reg.async_get_or_create("sensor", "nordpool", "be_home", config_entry=price).entity_id
    c = await _with_history(hass)
    c.entry = MockConfigEntry(domain="daikin_cycle_ml")
    c.energy_setup = {"lines": {"import_price": {"entity": sensor}}}
    attrs = {"raw_today": [dict(r, value=r["price"]) for r in _rows(900)], "unit_of_measurement": "EUR/kWh"}
    hass.states.async_set(sensor, "0.20", attrs)
    first = await tp.async_configured_preview(hass, c, NOW)
    assert first["freshness"]["status"] == "fresh"
    hass.states.async_set(sensor, "unavailable", attrs)
    result = await plan_builder.async_refresh(hass, c, now=NOW + 901)
    assert result["tariff_preview"]["label_kind"] == "configured"
    assert result["tariff_preview"]["rate"] == 0
    assert len(result["tariff_preview"]["published_slots"]) == 3
    assert result["input_freshness"]["price"]["status"] == "cached"
    assert result["price_kind"] == "dynamic"
    assert all(row["v"] is None for row in result["price"])
    c.energy_setup = {"lines": {"import_price": {"number": 0.25}}}
    assert not await tp.async_configured_preview(hass, c, NOW + 901)


async def test_dst_two_repeated_slots_keep_distinct_bounds_and_signed_quotes(hass):
    tz = ZoneInfo("Europe/Brussels")
    first = datetime(2026, 10, 25, 2, 0, tzinfo=tz, fold=0).timestamp()
    repeated = datetime(2026, 10, 25, 2, 0, tzinfo=tz, fold=1).timestamp()
    bounds = tc.day_bounds(first, tz)
    assert bounds[1] - bounds[0] == 49 * 3600
    quotes = [(first, repeated, 0.02), (repeated, repeated + 3600, -0.1)]
    assert repeated - first == 3600 and not tc.overlaps(quotes)
    c = SimpleNamespace(entry=MockConfigEntry())
    kwargs = {"key": "same source", "bounds": bounds}
    await tc.merge(tc.cache_store(hass, c, "auto"), **kwargs, now=first, live=quotes)
    recovered, status = await tc.merge(tc.cache_store(hass, c, "auto"), **kwargs, now=repeated + 1, live=[])
    assert recovered == quotes and status["current_cached"]
    assert tc.day_bounds(datetime(2026, 3, 29, 12, tzinfo=UTC).timestamp(), tz)[1] - tc.day_bounds(
        datetime(2026, 3, 29, 12, tzinfo=UTC).timestamp(), tz)[0] == 47 * 3600


def test_actual_planner_renderer_marks_cached_prices_and_age():
    out = _node({lang: _case({**BASE, "freshness": {"status": "cached", "updated_ts": NOW - 3600}}, lang=lang)
                 for lang in ("en", "fr", "it", "nl")})["cases"]
    for lang, label in {"en": "Cached rates", "fr": "Tarifs en cache", "it": "Tariffe in cache",
                        "nl": "Bewaarde tarieven"}.items():
        assert label in _text(out[lang]["html"]["today"])
    assert "oldest refresh" in _text(out["en"]["html"]["today"])


async def test_cache_rejects_invalid_records_and_does_not_extend_a_quote(hass):
    bounds = (NOW, NOW + 24 * 3600)
    coord = SimpleNamespace(entry=MockConfigEntry())
    store = tc.cache_store(hass, coord, "auto")
    kwargs = {"key": "entry+meter+contract", "now": NOW + 3601, "bounds": bounds}
    await store.async_save({"source": kwargs["key"], "quotes": [
        [NOW + 3600, NOW + 4500, -0.02, NOW],  # covers now
        [NOW + 5400, NOW + 6300, 0.02, NOW],  # gap; cannot extend coverage
        [NOW + 6300, NOW + 7200, 999, NOW + 4000],  # future file timestamp
        [NOW + 7200, NOW + 9000, "inf", NOW],
        [NOW + 9000, NOW + 9100, 3.5, NOW],  # not a supported period
        ["broken"], 10,
    ]})
    found, details = await tc.merge(store, live=[], **kwargs)
    assert [r[2] for r in found] == [-0.02, 0.02]
    assert details["covered_until_ts"] == NOW + 4500
    await store.async_save({"source": kwargs["key"], "quotes": [
        [NOW + 3600, NOW + 4500, 0.1, NOW], [NOW + 3600, NOW + 5400, 0.3, NOW],
    ]})
    assert (await tc.merge(store, live=[], **kwargs))[0] == []
    await store.async_save({"source": kwargs["key"], "quotes": {"not": "a list"}})
    assert (await tc.merge(store, live=[], **kwargs))[0] == []


async def test_store_failure_still_shows_fresh_quotes():
    fake = SimpleNamespace(async_load=AsyncMock(side_effect=OSError("temp read fail")),
                           async_save=AsyncMock(side_effect=OSError("temp write fail")))
    rows = [(NOW, NOW + 900, 0.1)]
    result, freshness = await tc.merge(fake, key="test", now=NOW, bounds=(NOW, NOW + 900),
                                        live=rows)
    assert result == rows and freshness["status"] == "fresh"


async def test_changed_account_cannot_reuse_a_rate_on_same_provider_entry(hass, monkeypatch):
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    provider = MockConfigEntry(domain="zonneplan", unique_id="source", data={"account_id": "first"})
    provider.add_to_hass(hass)
    coordinator = SimpleNamespace(entry=MockConfigEntry(), energy_setup=AUTO)
    mocked = AsyncMock(return_value={"prices": _rows(900)})
    monkeypatch.setattr(type(hass.services), "async_call", mocked)
    assert (await tp.async_preview(hass, coordinator, NOW))["rate"] == 0.2
    hass.config_entries.async_update_entry(provider, data={"account_id": "second"})
    mocked.return_value = {}
    state = await tp.async_preview(hass, coordinator, NOW + 1)
    assert state["status"] == "unavailable" and state["freshness"]["status"] == "unavailable"
    assert "rate" not in state


async def test_configured_preview_requires_matching_market_registry_currency_and_bounds(hass):
    hass.config.country = "BE"
    hass.config.currency = "EUR"
    entry = MockConfigEntry(domain="nordpool", data={"areas": ["BE"]})
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    selected = reg.async_get_or_create("sensor", "nordpool", "selected", config_entry=entry)
    other = reg.async_get_or_create("sensor", "other", "other", config_entry=entry)
    no_entry = reg.async_get_or_create("sensor", "nordpool", "no_entry")
    coord = SimpleNamespace(entry=MockConfigEntry())
    for eid in ("sensor.missing", other.entity_id, no_entry.entity_id):
        coord.energy_setup = {"lines": {"import_price": {"entity": eid}}}
        assert not await tp.async_configured_preview(hass, coord, NOW)
    coord.energy_setup = {"lines": {"import_price": {"entity": selected.entity_id}}}
    for country, currency in [("FR", "EUR"), ("IE", "EUR"), ("BE", "GBP")]:
        hass.config.country, hass.config.currency = country, currency
        assert not await tp.async_configured_preview(hass, coord, NOW)
    hass.config.country = "BE"
    hass.config.currency = "EUR"
    hass.states.async_set(selected.entity_id, "48", {"unit_of_measurement": "EUR/MWh"})
    assert not await tp.async_configured_preview(hass, coord, NOW)
    sample = [dict(r, value=r["price"]) for r in _rows(900)]
    attrs = {"unit_of_measurement": "EUR/kWh", "raw_today": sample}
    hass.states.async_set(selected.entity_id, "0.2", {**attrs, "raw_tomorrow": [dict(sample[0], value=0.9)]})
    assert not await tp.async_configured_preview(hass, coord, NOW)  # conflicting overlapping intervals
    hass.states.async_set(selected.entity_id, "0.2", attrs)
    assert not await tp.async_configured_preview(hass, SimpleNamespace(energy_setup=coord.energy_setup), NOW)
    assert (await tp.async_configured_preview(hass, coord, NOW))["freshness"]["status"] == "fresh"
    hass.states.async_set(selected.entity_id, "unavailable")
    coord.options = {"energy_import_price_factor": 2}
    # Prices are never silently reused after the owner explicitly selects another tariff.
    coord.energy_setup = {"lines": {"import_price": {"entity": other.entity_id}}}
    assert not await tp.async_configured_preview(hass, coord, NOW + 1)


async def test_missing_current_slot_keeps_known_future_without_inventing_price(hass):
    hass.config.country = "BE"
    hass.config.currency = "EUR"
    price = MockConfigEntry(domain="nordpool", data={"areas": ["BE"]})
    price.add_to_hass(hass)
    eid = er.async_get(hass).async_get_or_create("sensor", "nordpool", "belgium", config_entry=price).entity_id
    c = SimpleNamespace(entry=MockConfigEntry(), energy_setup={"lines": {"import_price": {"entity": eid}}})
    future = [dict(r, value=r["price"]) for r in _rows(900, now=NOW + 1800)]
    hass.states.async_set(eid, "0.2", {"raw_today": future, "unit_of_measurement": "EUR/kWh"})
    await tp.async_configured_preview(hass, c, NOW)
    hass.states.async_set(eid, "unavailable")
    status = await tp.async_configured_preview(hass, c, NOW + 1)
    assert status["freshness"]["status"] == "cached" and status["freshness"]["covered_until_ts"] is None
    assert "rate" not in status


async def test_octopus_sensor_unavailable_keeps_only_same_registered_meter_quote(hass):
    hass.config.country = "GB"
    hass.config.currency = "GBP"
    c = SimpleNamespace(entry=MockConfigEntry(), energy_setup=AUTO)
    registry = er.async_get(hass)
    uid = "octopus_energy_electricity_serial_1_"
    entity = registry.async_get_or_create("sensor", "octopus_energy", uid + "current_rate")
    event = registry.async_get_or_create("event", "octopus_energy", uid + "current_day_rates")
    contract = "E-1R-AGILE-24-10-01-A"
    attributes = {"mpan": "1", "serial_number": "serial", "is_export": False, "tariff": contract}
    hass.states.async_set(entity.entity_id, "0.2", attributes)
    hass.states.async_set(event.entity_id, "2026-12-14T12:00:00+00:00",
                          {**attributes, "tariff_code": contract, "rates": _rows(1800, key="value_inc_vat")})
    assert (await tp.async_preview(hass, c, NOW))["rate"] == 0.2
    hass.states.async_set(entity.entity_id, "unavailable")
    offline = await tp.async_preview(hass, c, NOW + 1800)
    assert offline["rate"] == 0 and offline["freshness"]["current_cached"]
    assert (await tp.async_preview(hass, c, NOW + 24 * 3600))["reason"] == "selected_source_unavailable"
    hass.states.async_set(entity.entity_id, "unavailable", {"tariff": "E-1R-INTELLI-VAR"})
    assert (await tp.async_preview(hass, c, NOW + 1800))["reason"] == "selected_source_unavailable"
    registry.async_remove(entity.entity_id)
    assert (await tp.async_preview(hass, c, NOW + 1800))["reason"] == "selected_source_unavailable"


async def test_removed_provider_config_entry_invalidates_its_cache(hass, monkeypatch):
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    old = MockConfigEntry(domain="energyzero")
    old.add_to_hass(hass)
    c = SimpleNamespace(entry=MockConfigEntry(), energy_setup=AUTO)
    reply = AsyncMock(return_value={"prices": _rows(900)})
    monkeypatch.setattr(type(hass.services), "async_call", reply)
    assert (await tp.async_preview(hass, c, NOW))["rate"] == 0.2
    await hass.config_entries.async_set_disabled_by(old.entry_id, ConfigEntryDisabler.USER)
    assert (await tp.async_preview(hass, c, NOW + 1))["reason"] == "selected_source_unavailable"


def test_intervals_display_without_filling_price_gaps_or_promoting_advice():
    feed = BASE | {"freshness": {"status": "cached", "updated_ts": NOW - 3600},
                   "published_slots": [[NOW - 900, NOW, 0.11], [NOW, NOW + 900, -0.035],
                                       [NOW + 1800, NOW + 2700, -0.05]]}
    test = _case(feed)
    stale = _case(feed)
    stale["clock"] = NOW + 7200
    fresh = _case(feed | {"freshness": {"status": "fresh"}})
    out = _node({"cached": test, "stale": stale, "fresh": fresh})["cases"]
    chart = out["cached"]["html"]["today"].split("Published prices today")[1:]
    assert len(chart) == 2  # visible heading and matching accessible name
    assert chart[1].count("<title>") == 3  # no artificial bar in the uncovered slot
    assert "-£0.05/kWh" in chart[1]
    assert "Published prices today" not in out["stale"]["html"]["today"]
    assert "Published prices today" not in out["fresh"]["html"]["today"]
