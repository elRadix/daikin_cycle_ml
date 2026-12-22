from __future__ import annotations

from custom_components.daikin_cycle_ml import fixed_tariff as ft


def _prefs(meter="sensor.grid", rate=0.25, *, legacy=False):
    row = {"stat_energy_from": meter, "number_energy_price": rate}
    return {"energy_sources": [{"type": "grid", **({"flow_from": [row]} if legacy else row)}]}


def _line(rate=0.25):
    return {"from": "energy_dashboard", "number": rate}


def test_exact_source_and_confirmation():
    for legacy in (False, True):
        for rate in (0.25, 0, -0.07):
            src = ft.source(_prefs(rate=rate, legacy=legacy), "import", _line(rate))
            assert src == {"source_type": "ha_energy_fixed", "statistic_id": "sensor.grid", "number": rate}
            assert ft.evidence(src, None, "EUR") == {"status": "unconfirmed"}
            record = ft.confirmation(src, "EUR", 100.0)
            assert ft.evidence(src, record, "EUR")["status"] == "confirmed"
            assert ft.evidence(src, record, "GBP")["status"] == "currency_mismatch"
            assert ft.evidence(ft.source(_prefs("sensor.other", rate, legacy=legacy), "import", _line(rate)), record, "EUR")["status"] == "source_changed"
            assert ft.evidence(src, {**record, "unit": "GBP/kWh"}, "EUR") == {"status": "unconfirmed"}


def test_ambiguous_and_invalid_rates():
    p = _prefs()
    p["energy_sources"] += _prefs("sensor.other")["energy_sources"]
    assert ft.source(p, "import", _line()) is None
    for value in (True, float("inf"), float("nan")):
        assert ft.source(_prefs(rate=value), "import", _line(value)) is None
    assert ft.source(_prefs(), "import", {"from": "user", "number": 0.25}) is None
    assert not ft.valid_currency("eur")
    assert not ft.valid_currency("EUR/kWh")
    assert not ft.valid_currency("ZZZ")
    assert not ft.valid_currency(None)
    assert ft.confirmed_records("invalid") == {}
    assert ft.confirmed_records({"import": {"currency": "EUR"}, "other": 123}) == {"import": {"currency": "EUR"}}
    assert ft.valid_currency("EUR")


def test_export_independent():
    p = _prefs()
    p["energy_sources"][0].update({"stat_energy_to": "sensor.feed", "number_energy_price_export": 0.05})
    assert ft.source(p, "export", _line(0.05))["statistic_id"] == "sensor.feed"
    assert ft.source(p, "import", _line(0.25))["statistic_id"] == "sensor.grid"


async def test_fixed_confirmation_real_ha_options(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import energy_setup as es
    from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
    from homeassistant.components.energy.data import async_get_manager
    from tests.test_574_blueprint_support import _setup

    entry = await _setup(hass)
    monkeypatch.setattr(DaikinCycleMLOptionsFlow, "config_entry", property(lambda self: entry), raising=False)
    manager = await async_get_manager(hass)
    preferences = _prefs(legacy=True)
    await manager.async_update(preferences)
    await hass.async_block_till_done()
    coord = entry.runtime_data
    await es.async_refresh(hass, coord)
    assert coord.energy_setup["lines"]["import_price"]["price_evidence"]["status"] == "unconfirmed"
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    form = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "energy"})
    assert form["step_id"] == "energy"
    bad = await hass.config_entries.options.async_configure(form["flow_id"], {"fixed_import_currency": "ZZZ"})
    assert bad["errors"]["fixed_import_currency"] == "invalid_fixed_currency"
    result = await hass.config_entries.options.async_configure(form["flow_id"], {"fixed_import_currency": "EUR"})
    assert result["type"] == "create_entry"
    assert entry.options[ft.OPTION]["import"]["currency"] == "EUR"
    await es.async_refresh(hass, entry.runtime_data)
    line = entry.runtime_data.energy_setup["lines"]["import_price"]
    assert line["price_evidence"]["currency"] == "EUR"
    assert line["price_evidence"]["status"] == ("confirmed" if hass.config.currency == "EUR" else "currency_mismatch")
    # Change the rate, then revert: a previously observed change clears proof.
    await manager.async_update(_prefs(rate=0.3, legacy=True))
    await hass.async_block_till_done()
    assert "import" not in entry.options.get(ft.OPTION, {})
    await manager.async_update(preferences)
    await hass.async_block_till_done()
    assert entry.runtime_data.energy_setup["lines"]["import_price"]["price_evidence"]["status"] == "unconfirmed"
