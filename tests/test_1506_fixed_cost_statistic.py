"""Fixed-rate proof must follow HA's actual active cost mechanism."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml import energy_setup, fixed_tariff
from custom_components.daikin_cycle_ml.config_flow import DaikinCycleMLOptionsFlow
from homeassistant.components.energy.data import async_get_manager
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup


def _preferences(legacy: bool, *, cost=None, compensation=None):
    if legacy:
        source = {
            "flow_from": [{"stat_energy_from": "sensor.grid_import", "stat_cost": cost,
                           "entity_energy_price": None, "number_energy_price": .25}],
            "flow_to": [{"stat_energy_to": "sensor.grid_export", "stat_compensation": compensation,
                         "entity_energy_price": None, "number_energy_price": .05}],
        }
    else:
        source = {
            "stat_energy_from": "sensor.grid_import", "stat_cost": cost,
            "entity_energy_price": None, "number_energy_price": .25,
            "stat_energy_to": "sensor.grid_export", "stat_compensation": compensation,
            "entity_energy_price_export": None, "number_energy_price_export": .05,
            # Empty legacy lists keep the old HA test host's cost adapter
            # happy without changing the new flat source read by DCM.
            "flow_from": [], "flow_to": [],
        }
    return {"energy_sources": [{"type": "grid", **source}]}


@pytest.mark.parametrize("legacy", [False, True])
def test_preexisting_statistic_replaces_rate_even_with_same_number(legacy):
    import_line = {"from": "energy_dashboard", "number": .25}
    export_line = {"from": "energy_dashboard", "number": .05}
    baseline = _preferences(legacy)
    assert fixed_tariff.source(baseline, "import", import_line) is not None
    assert fixed_tariff.source(baseline, "export", export_line) is not None
    for value in ("sensor.energy_cost", ""):
        imported = _preferences(legacy, cost=value)
        assert fixed_tariff.source(imported, "import", import_line) is None
        assert fixed_tariff.source(imported, "export", export_line) is not None
        exported = _preferences(legacy, compensation=value)
        assert fixed_tariff.source(exported, "export", export_line) is None
        assert fixed_tariff.source(exported, "import", import_line) is not None

    # A separate cost-only grid source also prevents one retained fixed rate
    # from being attested as the uniquely selected dashboard tariff.
    other = {"type": "grid", "stat_energy_from": "sensor.other", "stat_cost": "sensor.other_cost"}
    assert fixed_tariff.source({"energy_sources": [*baseline["energy_sources"], other]},
                               "import", import_line) is None


@pytest.mark.parametrize("legacy", [False, True])
async def test_real_options_statistic_switch_invalidates_only_that_direction(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, legacy: bool,
) -> None:
    hass.config.currency = "EUR"
    entry = await _setup(hass)
    monkeypatch.setattr(DaikinCycleMLOptionsFlow, "config_entry", property(lambda self: entry), raising=False)
    manager = await async_get_manager(hass)
    prefs = _preferences(legacy)
    await manager.async_update(prefs)
    await hass.async_block_till_done()
    await energy_setup.async_refresh(hass, entry.runtime_data)
    options = hass.config_entries.options
    flow = await options.async_init(entry.entry_id)
    form = await options.async_configure(flow["flow_id"], {"next_step_id": "energy"})
    # #1707: fixed import/export must be separate real lines in the form.
    found = form["description_placeholders"]["found"]
    assert found.splitlines()[-3:] == [
        "– heat_pump_meter", "import: sensor.grid_import = 0.25/kWh",
        "export: sensor.grid_export = 0.05/kWh",
    ]
    result = await options.async_configure(form["flow_id"], {
        "fixed_import_currency": "EUR", "fixed_export_currency": "EUR",
    })
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    await energy_setup.async_refresh(hass, entry.runtime_data)
    records = entry.options[fixed_tariff.OPTION]
    export_record = dict(records["export"])
    assert records["import"]["number"] == .25 and export_record["number"] == .05
    assert entry.runtime_data.energy_setup["lines"]["import_price"]["price_evidence"]["status"] == "confirmed"

    # HA's dedicated cumulative cost statistic is now active. The original
    # fixed number stays in preferences but must lose publication authority.
    await manager.async_update(_preferences(legacy, cost="sensor.actual_cost"))
    await hass.async_block_till_done()
    lines = entry.runtime_data.energy_setup["lines"]
    assert lines["import_price"]["number"] == .25  # internal planning selection unchanged
    assert lines["import_price"]["fixed_source"] is None
    assert lines["import_price"]["price_evidence"]["status"] in ("source_changed", "unconfirmed")
    assert "import" not in entry.options.get(fixed_tariff.OPTION, {})
    assert entry.options[fixed_tariff.OPTION]["export"] == export_record
    assert lines["export_price"]["price_evidence"]["status"] == "confirmed"

    # The same change is independent for feed-in compensation.
    await manager.async_update(_preferences(legacy, cost="sensor.actual_cost", compensation="sensor.actual_compensation"))
    await hass.async_block_till_done()
    lines = entry.runtime_data.energy_setup["lines"]
    assert lines["export_price"]["number"] == .05
    assert lines["export_price"]["fixed_source"] is None
    assert lines["export_price"]["price_evidence"]["status"] in ("source_changed", "unconfirmed")
    assert not entry.options.get(fixed_tariff.OPTION)

    # Reverting a previously observed source change does not revive permission.
    await manager.async_update(prefs)
    await hass.async_block_till_done()
    lines = entry.runtime_data.energy_setup["lines"]
    for direction in ("import", "export"):
        assert lines[f"{direction}_price"]["fixed_source"] is not None
        assert lines[f"{direction}_price"]["price_evidence"]["status"] == "unconfirmed"
