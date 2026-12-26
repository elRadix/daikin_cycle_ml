"""Upstream Zonneplan 2026.12.1 tariff fixtures (194a7cf, public tests)."""
from datetime import datetime, UTC, timedelta

import pytest
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml import plan_builder as pb, plan_tariff_evidence as pe
from custom_components.daikin_cycle_ml.engine import energy_detect as ed
from tests.test_1555_plan_inputs import _coordinator
from custom_components.daikin_cycle_ml.engine import day_plan as dp


def rows(start, seconds, amounts):
    return [{"start_date": (start + timedelta(seconds=seconds*i)).isoformat(),
             "end_date": (start + timedelta(seconds=seconds*(i+1))).isoformat(),
             "price_tax_included": {"amount": amount},
             "price_tax_excluded": {"amount": amount - 1108481},
             "sustainability_score": {"permille": 416}}
            for i, amount in enumerate(amounts)]


@pytest.mark.parametrize("seconds,amounts", [
    (3600, [4254275, 4826393]),
    (900, [4105263, 4170603, 4221786, 4519446]),
])
async def test_nested_upstream_forecast(hass, monkeypatch, seconds, amounts):
    start = datetime(2026, 11, 7, 13, tzinfo=UTC)
    now = start.timestamp()+120
    monkeypatch.setattr(pb.time, "time", lambda: now)
    data = rows(start, seconds, amounts)
    eid = er.async_get(hass).async_get_or_create("sensor", "zonneplan_one", "fixture", translation_key=(
        "current_quarter_hourly_electricity_tariff" if seconds == 900 else "current_hourly_electricity_tariff")).entity_id
    hass.states.async_set(eid, str(amounts[0]/10_000_000), {"unit_of_measurement": "€/kWh", "forecast": data})
    prices, kind = await pb.prices(hass, _coordinator(eid), start.timestamp())
    assert kind == "dynamic"
    assert prices[0] == (start.timestamp(), amounts[0]/10_000_000)
    assert prices[-1] == (start.timestamp()+seconds*len(amounts), None)
    source = pe.snapshot(hass, eid)
    assert source is not None
    assert pe.declared(source, {}) == set()
    assert pe.declared(source, {"formula": {"a": float("inf"), "b": 0.0}}, now) == set()
    hours = [start.timestamp()]
    result = pe.evidence(source, {}, "EUR", prices, {"price": dp.price_row(hours, prices, complete=True)}, now)
    assert result["verified_price_ts"] == hours
    # A stale or wrong scalar cannot attest an actual current interval.
    hass.states.async_set(eid, str(amounts[-1]/10_000_000), {"unit_of_measurement": "€/kWh", "forecast": data})
    assert (await pb.prices(hass, _coordinator(eid), start.timestamp()))[0] == [(now, None)]
    # Fail closed during outage; stale forecast is not a current quote.
    hass.states.async_set(eid, "unavailable", {"unit_of_measurement": "€/kWh", "forecast": data})
    assert (await pb.prices(hass, _coordinator(eid), start.timestamp()))[0][-1] == (now, None)


def test_dst_and_malformed_nested_quotes():
    # The repeated civil clock hour is two distinct aware UTC instants.
    data = rows(datetime(2026, 10, 25, 0, tzinfo=UTC), 3600, [4105263, -1200000])
    data[0].update(start_date="2026-10-25T02:00:00+02:00", end_date="2026-10-25T02:00:00+01:00")
    data[1].update(start_date="2026-10-25T02:00:00+01:00", end_date="2026-10-25T03:00:00+01:00")
    attrs = {"forecast": data, "unit_of_measurement": "EUR/kWh"}
    quotes = ed.price_intervals("zonneplan_one", attrs)
    assert len(quotes) == 2 and quotes[0][1] == quotes[1][0] and quotes[1][2] == -0.12
    data[1]["price_tax_included"]["currency"] = "GBP"
    assert not ed.price_intervals("zonneplan_one", attrs)


def test_candidate_discovery_is_not_selection():
    from custom_components.daikin_cycle_ml.engine.zonneplan import candidates

    entities = [{"entity_id": f"sensor.fixture_{i}", "platform": "zonneplan_one", "translation_key": key}
                for i, key in enumerate(("current_quarter_hourly_electricity_tariff", "current_hourly_electricity_tariff",
                    "current_return_price", "current_epex_price", "state_of_charge", "charge_point_power"))]
    entities.extend([{"entity_id": "binary_sensor.fixture", "platform": "zonneplan_one", "translation_key": "dynamic_charging_enabled"},
                    {"entity_id": "sensor.unrelated", "platform": "mqtt", "translation_key": "state_of_charge"}])
    found = candidates(entities)
    assert found["import_quarter"] == ["sensor.fixture_0"] and found["battery_dynamic"] == ["binary_sensor.fixture"]
    assert found["export_estimate"] == ["sensor.fixture_2"] and found["battery_soc"] == ["sensor.fixture_4"]
    entities.append({"entity_id": "sensor.other_role", "platform": "zonneplan_one", "translation_key": "unknown_role"})
    assert "sensor.other_role" not in repr(candidates(entities))
    assert ed.detect(None, entities)["lines"]["import_price"]["status"] == "missing"


async def test_estimated_return_is_not_future_export_price(hass):
    for key in ("current_return_price", "current_epex_price"):
        entity = er.async_get(hass).async_get_or_create("sensor", "zonneplan_one", key, translation_key=key).entity_id
        hass.states.async_set(entity, "0.12", {"unit_of_measurement": "€/kWh"})
        c = _coordinator(entity)
        c.energy_setup["lines"]["export_price"] = {"entity": entity}
        assert pb.export_price(hass, c) is None


@pytest.mark.parametrize("modification", ["naive", "invalid_date", "overlap", "duplicate", "bad_bounds", "wrong_unit", "boolean",
                                           "no_tax", "mixed", "row_unit", "outer_currency", "inner_currency", "huge"])
def test_modern_forecast_invalid_inputs(modification):
    from custom_components.daikin_cycle_ml.engine.zonneplan import modern_quotes
    data = rows(datetime(2026, 11, 7, 13, tzinfo=UTC), 900, [4105263, 4170603])
    attrs = {"forecast": data, "unit_of_measurement": "EUR/kWh"}
    if modification == "naive":
        data[0]["start_date"] = "2026-11-07T13:00:00"
    elif modification == "invalid_date":
        data[0]["start_date"] = "not-a-date"
    elif modification == "overlap":
        data[1].update(start_date="2026-11-07T13:05:00+00:00", end_date="2026-11-07T13:20:00+00:00")
    elif modification == "duplicate":
        data.append(data[0].copy())
    elif modification == "bad_bounds":
        data[0]["end_date"] = data[0]["start_date"]
    elif modification == "wrong_unit":
        attrs["unit_of_measurement"] = "EUR/MWh"
    elif modification == "boolean":
        data[0]["price_tax_included"]["amount"] = True
    elif modification == "no_tax":
        data[0].pop("price_tax_included")
    elif modification == "mixed":
        data.append("unknown")
    elif modification == "row_unit":
        data[0]["unit"] = "GBP/kWh"
    elif modification == "outer_currency":
        attrs["currency"] = "USD"
    elif modification == "inner_currency":
        data[0]["price_tax_included"]["currency"] = "GBP"
    else:
        data[0]["price_tax_included"]["amount"] = 10 ** 400
    assert modern_quotes(attrs) == []
    assert ed.price_intervals("zonneplan_one", attrs) == []


async def test_nested_gap_not_bridged_or_cost_certified(hass, monkeypatch):
    from custom_components.daikin_cycle_ml.engine.zonneplan import modern_quotes
    start = datetime(2026, 11, 7, 13, tzinfo=UTC)
    now = start.timestamp()+120
    monkeypatch.setattr(pb.time, "time", lambda: now)
    data = rows(start, 900, [4105263, 4170603, 4221786, 4519446])
    data.pop(1)
    attrs = {"forecast": data, "unit_of_measurement": "€/kWh"}
    assert len(modern_quotes(attrs)) == 3
    eid = er.async_get(hass).async_get_or_create("sensor", "zonneplan_one", "fixture").entity_id
    hass.states.async_set(eid, "0.4105263", attrs)
    prices, kind = await pb.prices(hass, _coordinator(eid), start.timestamp())
    assert kind == "dynamic" and (start.timestamp()+900, None) in prices
    source = pe.snapshot(hass, eid)
    assert source is not None
    assert pe.declared(source, {}, now) == set()


async def test_estimated_export_withholds_plan_cost_evidence(hass, monkeypatch):
    from tests.test_652_plan_builder import NOON, _with_history, _wire

    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    await _wire(hass, c, NOON, monkeypatch)
    eid = er.async_get(hass).async_get_or_create("sensor", "zonneplan_one", "return",
                                               translation_key="current_return_price").entity_id
    hass.states.async_set(eid, ".12", {"unit_of_measurement": "€/kWh"})
    c.energy_setup["lines"]["export_price"] = {"entity": eid}
    plan = await pb.async_refresh(hass, c, now=NOON)
    for view in (plan, plan["rolling"], plan["outlook"]):
        assert view["price_evidence"]["export_status"] == "estimated"
        assert view["price_evidence"]["cost_status"] == "unconfirmed"


def test_candidate_scope_is_exact_and_ambiguous_properties_hidden():
    from custom_components.daikin_cycle_ml.engine.zonneplan import scoped_candidates, selected_ids, modern_quotes
    rows = [{"entity_id": "sensor.main_price", "platform": "zonneplan_one", "device_id": "main",
             "translation_key": "current_quarter_hourly_electricity_tariff"},
            {"entity_id": "sensor.main_export", "platform": "zonneplan_one", "device_id": "main",
             "translation_key": "current_return_price"},
            {"entity_id": "sensor.foreign_price", "platform": "zonneplan_one", "device_id": "foreign",
             "translation_key": "current_hourly_electricity_tariff"},
            {"entity_id": "sensor.ev", "platform": "zonneplan_one", "device_id": "ev",
             "translation_key": "charge_point_power"}]
    assert scoped_candidates(rows, set()) == {}
    assert scoped_candidates(rows[:2], set()) == {
        "import_quarter": ["sensor.main_price"], "export_estimate": ["sensor.main_export"]}
    sel = selected_ids({"import_price": {"entity": "sensor.main_price"}, "gas": {
        "price": {"entity": "sensor.gas"}, "meter": "sensor.gas_meter"},
        "battery": {"soc": "sensor.soc", "ins": ["sensor.in"], "outs": ["sensor.out"]},
        "grid": {"imports": ["sensor.imp"], "exports": ["sensor.exp"]},
        "solar": {"entities": ["sensor.pv"]}, "missing": {"status": "missing", "entity": "sensor.no"}},
        [{"entity": "sensor.ev"}, {}])
    assert {"sensor.main_price", "sensor.ev", "sensor.gas", "sensor.gas_meter", "sensor.soc",
            "sensor.in", "sensor.out", "sensor.imp", "sensor.exp", "sensor.pv"} == sel
    assert scoped_candidates(rows, sel) == {
        "import_quarter": ["sensor.main_price"], "export_estimate": ["sensor.main_export"], "ev_power": ["sensor.ev"]}
    assert modern_quotes({"forecast": [{"datetime": "2026-11-07T13:00:00+00:00", "electricity_price": 123}]}) is None


def test_zonneplan_gas_conversion_requires_explicit_basis_and_actual_quote(hass, freezer):
    from custom_components.daikin_cycle_ml import hybrid_cost_tracker as hc

    start = datetime(2026, 11, 8, 5, tzinfo=UTC)
    freezer.move_to(start + timedelta(hours=5))
    hass.config.currency = "EUR"
    entity = er.async_get(hass).async_get_or_create("sensor", "zonneplan_one", "gas", translation_key="current_gas_tariff").entity_id
    data = rows(start, 86400, [18337612])
    hass.states.async_set(entity, "1.8337612", {"unit_of_measurement": "€/m³", "forecast": data})
    c = _coordinator(entity)
    c.energy_setup["lines"]["gas"] = {"meter": "sensor.energy_unit_gas", "price": {"entity": entity}}
    # Volumetric price must not be interpreted as cost per kWh even if the
    # configured gas meter happens to expose kWh already.
    hass.states.async_set("sensor.energy_unit_gas", "20", {"unit_of_measurement": "kWh"})
    assert hc.gas_source(hass, c) is None
    c.options["gas_calorific_kwh_m3"] = 10.0
    source = hc.gas_source(hass, c)
    assert source is not None and source["formula"]["a"] == .1
    assert hc._now_price(hass, source) == pytest.approx(.183376, abs=1e-6)
    assert hc._source_currency(hass, c, source, gas=True) is None  # converted evidence is not certified historical money
    hass.config.currency = "GBP"
    assert hc.gas_source(hass, c) is None
    hass.config.currency = "EUR"
    hass.states.async_set(entity, "1.8337612", {"unit_of_measurement": "EUR/kWh", "forecast": data})
    assert hc.gas_source(hass, c) is None
    hass.states.async_set(entity, "1.8337612", {"unit_of_measurement": "€/m³", "forecast": data})
    freezer.move_to(start + timedelta(days=1, hours=1))
    assert hc.gas_source(hass, c) is None


def test_electricity_has_one_cadence_while_gas_days_can_vary():
    from custom_components.daikin_cycle_ml.engine.zonneplan import modern_quotes, gas_quotes
    start = datetime(2026, 11, 7, 13, tzinfo=UTC)
    mixed = rows(start, 3600, [4254275]) + rows(start+timedelta(hours=1), 900, [4105263])
    assert modern_quotes({"unit_of_measurement": "€/kWh", "forecast": mixed}) == []
    gas = rows(start, 23 * 3600, [18337612]) + rows(start+timedelta(hours=23), 24 * 3600, [18201000])
    assert len(gas_quotes({"unit_of_measurement": "€/m³", "forecast": gas})) == 2
