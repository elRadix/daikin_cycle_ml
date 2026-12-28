"""#1877: long runs are no warning, and one proof of a day's currency counts for cost and solar."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import solar_tracker as so
from custom_components.daikin_cycle_ml.engine import report_compare as rc
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry


@pytest.mark.parametrize(("run", "starts", "want"), [
    ((248.3, 301.4), (0.2, 0.16), ("good", "good")),        # a mild month: still four hours a run
    ((40.0, 47.0), (1.5, 1.2), ("watch", "watch")),         # really shorter than a good run
    ((20.0, 60.0), (3.0, 1.0), ("act", "act")),
    ((248.3, 301.4), (2.0, 1.0), ("good", "act")),          # many short starts between the long runs
])
def test_only_short_runs_are_a_warning(run: tuple[float, float], starts: tuple[float, float],
                                       want: tuple[str, str]) -> None:
    v = rc.verdicts({"run_mean_min": rc._delta(*run), "starts_per_h": rc._delta(*starts)}, False)
    assert (v["run_mean_min"], v["starts_per_h"]) == want


async def test_solar_takes_the_currency_the_cost_ledger_proved(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    hass.config.currency = "EUR"
    monkeypatch.setattr(so, "_currencies", AsyncMock(return_value={}))       # the recorder no longer has these days
    reg = er.async_get(hass)
    ids = {}
    for name, provider in (("import", "a"), ("export", "a"), ("other", "b")):
        entry = hass.config_entries.async_get_entry(provider)
        if entry is None:
            entry = MockConfigEntry(domain="test", entry_id=provider)
            entry.add_to_hass(hass)
        ids[name] = reg.async_get_or_create("sensor", "test", name, config_entry=entry).entity_id
    days = {"2026-12-07": {"currency": "EUR"}, "2026-12-08": {"currency": "GBP"}, "2026-12-09": {}}
    old = {d: {"value": 0.97, "green_kwh": 6.4, "direct_kwh": 3.6} for d in [*days, "2026-12-10"]}

    async def prove(export: str | None, stored: object) -> dict[str, dict[str, object]]:
        lines = {"import_price": {"entity": ids["import"]}, **({"export_price": {"entity": export}} if export else {})}
        c = SimpleNamespace(options={}, energy_setup={"lines": lines},
                            db=SimpleNamespace(async_get_model_state=AsyncMock(return_value=stored)))
        return await so._prove_values(hass, c, old, dt_util.UTC)

    done = await prove(ids["export"], {"days": days})
    assert done == {"2026-12-07": {**old["2026-12-07"], "currency": "EUR", "currency_status": "confirmed"}}
    assert await prove(ids["other"], {"days": days}) == {}       # another provider may use another currency
    assert await prove(None, {"days": days}) == {}
    assert await prove(ids["export"], None) == {}
