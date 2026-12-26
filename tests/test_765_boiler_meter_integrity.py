"""Beta gas attribution preserves direction, native units, and provenance."""
import json
from types import SimpleNamespace

import pytest
from homeassistant.core import HomeAssistant

from custom_components.daikin_cycle_ml import boiler_meter as bm, hybrid_cost_tracker as tracker
from custom_components.daikin_cycle_ml.const import (
    ATTR_FLOW_SENSOR, ATTR_INLET_WATER_R4T, ATTR_LEAVING_WATER_AFTER_BUH,
)
from custom_components.daikin_cycle_ml.engine import boiler_gas as bg, hybrid_cost as hc


@pytest.mark.parametrize(("supply", "power"), [(25, 0), (30, None), (35, 5.232), (None, None)])
def test_heat_flow_direction(supply, power):
    assert bm.heat_kw({ATTR_FLOW_SENSOR: 15, ATTR_INLET_WATER_R4T: 30,
                       ATTR_LEAVING_WATER_AFTER_BUH: supply}) == power


@pytest.mark.parametrize(("value", "unit", "meter", "gas"), [
    (111, "kWh", "sensor.gas", None), (12, "m³", "sensor.new", None),
    (2, "m³", "sensor.gas", None), (11, "m³", "sensor.gas", 1),
])
def test_gas_counter_identity(value, unit, meter, gas):
    st = bg.new_state()

    def tick(now, on, reading, units, entity):
        return bg.step(st, now=now, boiler_on=on, gas=reading, unit=units, heat_kw=4, meter=entity)

    tick(1000, True, 10, "m³", "sensor.gas")
    tick(1060, True, None, None, "sensor.gas")
    tick(1120, True, value, unit, meter)
    tick(1180, False, value, unit, meter)
    row = tick(9200, False, value, unit, meter)
    assert row["gas"] == gas and row["heat_kwh"] > 0
    assert bg.since([row], 0, 11)["gas_kwh"] == (11 if gas else 0)


async def test_tariff_unit_unknown_does_not_assume_volume(hass: HomeAssistant):
    # Provider-specific tariffs now consult the real HA entity registry.
    c = SimpleNamespace(energy_setup={"lines":{"gas":{"meter":"sensor.gas","price":{"number":.11}}}})
    assert tracker.gas_source(hass, c) is None
    hass.states.async_set("sensor.gas", "2", {"unit_of_measurement":"kWh"})
    assert tracker.gas_source(hass, c)["number"] == .11
    c.energy_setup["lines"]["gas"]["price"] = {"entity":"sensor.price"}
    assert tracker.gas_source(hass, c)["formula"]["a"] == 1
    hass.states.async_remove("sensor.gas")
    assert tracker.gas_source(hass, c) is None
    c.options = {"gas_price_kwh": .12}
    assert tracker.gas_source(hass, c)["number"] == .12


def test_cost_provenance_round_trips_without_relabeling_legacy_days():
    runs = [{"start_ts": 1000, "heat_kwh": 9, "gas": 1, "unit": unit}
            for unit in ("bar", "m³")]
    judged = hc.judge_runs(runs, el_at=lambda _: .3, gas_at=lambda _: .1,
                           eta=.9, cop_at=lambda _: 4, cv=11)
    assert [r["measured"] for r in judged] == [False, True]
    assert [r["cost"] for r in judged] == pytest.approx([1.0, 1.1])
    row = json.loads(json.dumps(hc.day_item("2026-10-25", judged, eta=.9, eta_source="assumed")))
    assert row["boiler"]["measured_runs"] == row["boiler"]["estimated_runs"] == 1
    legacy = {**row, "boiler": {k: v for k, v in row["boiler"].items() if not k.endswith("_runs")}}
    boiler = hc.aggregate([row, legacy])["boiler"]
    assert [boiler[k] for k in ("measured_runs", "estimated_runs", "unknown_runs")] == [1, 1, 2]
