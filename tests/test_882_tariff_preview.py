"""Automatic tariffs stay on the display side of the planner."""
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import control_ledger, energy_setup, plan_builder
from custom_components.daikin_cycle_ml import tariff_preview as tp
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from tests.test_639_savings import _with_history
from tests.test_658_energy_detect import NO_SOLAR

NOW = datetime(2026, 12, 14, 12, tzinfo=UTC).timestamp()
AUTO = {"lines": {"import_price": {"status": "missing"}}}


def _iso(delta: int, now: float = NOW) -> str:
    return datetime.fromtimestamp(now + delta, UTC).isoformat()


def _rows(duration: int, *, key: str = "price", now: float = NOW) -> list:
    return [{"start": _iso(i * duration, now), "end": _iso((i + 1) * duration, now), key: amount}
            for i, amount in enumerate((0.2, 0, -0.07))]


@pytest.mark.parametrize("market", ["BE", "FR", "NL"])
async def test_nord_pool_eur_mwh_and_unpublished_tomorrow(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, market: str,
) -> None:
    hass.config.country = market
    hass.config.currency = "EUR"
    MockConfigEntry(domain="nordpool", data={"areas": [market]}).add_to_hass(hass)
    rows = [dict(r, price=r["price"] * 1000) for r in _rows(900)]
    reply = AsyncMock(side_effect=[{market: rows}, HomeAssistantError("not published")])
    monkeypatch.setattr(type(hass.services), "async_call", reply)
    got = await tp.async_preview(hass, SimpleNamespace(energy_setup=AUTO), NOW + 1)
    assert got == {"provider": "Nord Pool", "currency": "EUR", "basis": "market",
                   "status": "available", "rate": 0.2, "expires": NOW + 900, "through": NOW + 2700,
                   "market": market, "vat_basis": "excluded", "coverage": "continuous",
                   "tomorrow_available": False,
                   "cheapest": {"start": NOW + 1800, "end": NOW + 2700, "rate": -0.07}}
    assert [c.args[2]["date"] for c in reply.await_args_list] == ["2026-12-14", "2026-12-15"]
    assert reply.await_args_list[0].args[2]["areas"] == [market]


async def test_entry_to_plan_preview_never_becomes_a_cost_or_control_price(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    c = await _with_history(hass)
    c.energy_setup = AUTO
    MockConfigEntry(domain="energyzero").add_to_hass(hass)
    reply = AsyncMock(return_value={"prices": [{"timestamp": r["start"], "price": r["price"]}
                                             for r in _rows(900)]})
    monkeypatch.setattr(type(hass.services), "async_call", reply)
    result = await plan_builder.async_refresh(hass, c, now=NOW + 950)
    assert result["tariff_preview"]["provider"] == "EnergyZero"
    assert result["tariff_preview"]["rate"] == 0.0
    assert result["price_kind"] is None
    assert all(row["v"] is None for row in result["price"])
    assert control_ledger.price_source(c) is None
    assert not any(action["kind"] in {"cheap", "preheat"} for action in result["actions"])
    assert reply.await_args.args[2]["price_type"] == "market"


async def test_fixed_prod1_manual_and_disabled_do_not_fetch_auto(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hass.config.country = "BE"
    hass.config.currency = "EUR"
    MockConfigEntry(domain="nordpool", data={"areas": ["BE"]}).add_to_hass(hass)
    monkeypatch.setattr(energy_setup, "async_preferences", AsyncMock(return_value=NO_SOLAR))
    reply = AsyncMock()
    monkeypatch.setattr(type(hass.services), "async_call", reply)
    for opts in ({}, {"energy_import_price": "sensor.my_tariff"}, {"energy_not_used": ["import_price"]}):
        c = SimpleNamespace(entry=SimpleNamespace(options=opts))
        c.energy_setup = await energy_setup.async_detect(hass, c)
        assert not await tp.async_preview(hass, c, NOW)
        if not opts:
            assert await plan_builder.prices(hass, c, NOW) == ([(NOW, 0.31)], "fixed")
    reply.assert_not_called()


async def test_retail_preferred_and_outage_does_not_fall_back(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hass.config.country = None
    hass.config.currency = "EUR"
    a = MockConfigEntry(domain="zonneplan")
    a.add_to_hass(hass)
    MockConfigEntry(domain="energyzero").add_to_hass(hass)
    MockConfigEntry(domain="nordpool", data={"areas": ["NL"]}).add_to_hass(hass)
    c = SimpleNamespace(energy_setup=AUTO)
    reply = AsyncMock(side_effect=[{"prices": _rows(3600)}, {"prices": _rows(3600)}, None])
    monkeypatch.setattr(type(hass.services), "async_call", reply)
    assert (await tp.async_preview(hass, c, NOW))["basis"] == "retail"
    assert (await tp.async_preview(hass, c, NOW + 10800))["status"] == "unavailable"
    assert (await tp.async_preview(hass, c, NOW))["status"] == "unavailable"
    assert {call.args[0] for call in reply.await_args_list} == {"zonneplan"}
    MockConfigEntry(domain="zonneplan").add_to_hass(hass)
    assert await tp.async_preview(hass, c, NOW) == {"status": "ambiguous"}
    hass.config.country = "FR"
    hass.states.async_set("weather.holiday", "sunny", {"country": "NL"})
    assert await tp.async_preview(hass, c, NOW) == {}


async def test_new_retail_feed_does_not_replace_selected_market_when_it_is_stale(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    MockConfigEntry(domain="energyzero").add_to_hass(hass)
    reply = AsyncMock(side_effect=[{"prices": _rows(900)}, {}])
    monkeypatch.setattr(type(hass.services), "async_call", reply)
    c = SimpleNamespace(energy_setup=AUTO)
    assert (await tp.async_preview(hass, c, NOW))["provider"] == "EnergyZero"
    MockConfigEntry(domain="zonneplan").add_to_hass(hass)
    result = await tp.async_preview(hass, c, NOW + 900)
    assert result["provider"] == "EnergyZero" and result["status"] == "unavailable"
    assert [call.args[0] for call in reply.await_args_list] == ["energyzero", "energyzero"]


async def test_octopus_import_meters_same_contract_no_export_or_dispatch(hass: HomeAssistant) -> None:
    hass.config.country = "GB"
    hass.config.currency = "GBP"
    registry = er.async_get(hass)
    tariff = "E-1R-AGILE-24-10-01-A"

    def sensor(serial: str, *, is_export: bool = False, name: str = tariff) -> str:
        key = f"octopus_energy_electricity_{serial}_1"
        ent = registry.async_get_or_create("sensor", "octopus_energy", key + "_current_rate",
                                           suggested_object_id=key + "_current_rate")
        hass.states.async_set(ent.entity_id, "0.2", {
            "mpan": "1", "serial_number": serial, "tariff": name, "is_export": is_export})
        return f"event.{key}_current_day_rates"

    event = sensor("import")
    sensor("export", is_export=True)
    sensor("dispatch", name="E-1R-INTELLI-VAR")
    hass.states.async_set(event, _iso(0), {"mpan": "1", "serial_number": "other",
                                         "tariff_code": tariff, "rates": _rows(1800, key="value_inc_vat")})
    c = SimpleNamespace(energy_setup=AUTO)
    assert (await tp.async_preview(hass, c, NOW))["status"] == "unavailable"
    hass.states.async_set(event, _iso(0), {"mpan": "1", "serial_number": "import",
                                         "tariff_code": tariff, "rates": _rows(1800, key="value_inc_vat")})
    got = await tp.async_preview(hass, c, NOW + 1800)
    assert got["basis"] == "retail" and got["currency"] == "GBP" and got["rate"] == 0.0
    import_sensor = "sensor.octopus_energy_electricity_import_1_current_rate"
    attrs = hass.states.get(import_sensor).attributes
    hass.states.async_set(import_sensor, "unavailable", attrs)
    assert (await tp.async_preview(hass, c, NOW))["status"] == "unavailable"
    hass.states.async_set(import_sensor, "0.2", attrs)
    MockConfigEntry(domain="zonneplan").add_to_hass(hass)
    hass.config.country = None
    assert (await tp.async_preview(hass, c, NOW))["status"] == "ambiguous"
    hass.config.country = "GB"
    hass.config.currency = "EUR"
    assert (await tp.async_preview(hass, c, NOW))["status"] == "currency"
    sensor("other_meter")
    assert (await tp.async_preview(hass, c, NOW))["status"] == "ambiguous"


@pytest.mark.parametrize("start", ["2026-03-29T01:30:00+01:00", "2026-10-25T02:30:00+02:00"])
async def test_absolute_intervals_gap_overlap_and_dst(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, start: str,
) -> None:
    now = datetime.fromisoformat(start).timestamp()
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    MockConfigEntry(domain="zonneplan").add_to_hass(hass)
    response = _rows(1800, now=now)
    reply = AsyncMock(side_effect=[{"prices": [response[0], response[2]]},
                                  {"prices": [*response, {"start": _iso(900, now),
                                                            "end": _iso(1800, now), "price": 0.3}]}])
    monkeypatch.setattr(type(hass.services), "async_call", reply)
    c = SimpleNamespace(energy_setup=AUTO)
    got = await tp.async_preview(hass, c, now)
    assert got["through"] == now + 1800 and "cheapest" not in got
    assert got["coverage"] == "gap"
    assert (await tp.async_preview(hass, c, now))["reason"] == "overlap"


def test_invalid_rows_and_valid_datetime() -> None:
    end = _iso(3600)
    assert tp._intervals([None, {}, {"start": "not a date", "end": end, "price": 2},
                          {"start": "2026-12-14T12:00:00", "end": end, "price": 2},
                          {"start": _iso(0), "end": end, "price": True},
                          {"start": _iso(0), "end": end, "price": float("inf")}]) == []
    assert tp._intervals([{"start": datetime.fromtimestamp(NOW, UTC), "end": end, "price": -0.1}]) == [
        (NOW, NOW + 3600, -0.1)]


def test_fixed_tariff_can_shift_heating_to_a_better_cop() -> None:
    from custom_components.daikin_cycle_ml.engine.day_plan import house_plan
    from tests.test_652_day_plan import COOL, FIT, HOURS

    hours = HOURS[12:22]
    plan = house_plan(hours=hours, now=hours[0], price=[{"v": 0.25}] * len(hours),
                      t_out=[{"v": 8.0}] * 4 + [{"v": 2.0}] * 6,
                      fit=FIT, cooldown=COOL, room_c=20.5, target_c=20.5,
                      supply_c=lambda _: 35.0, cop_at=lambda t: 4.5 if t > 5 else 2.5,
                      hp_max_kw=3.0, max_heat_kw=None)
    assert plan is not None
    assert [(a["kind"], a["start"]) for a in plan["actions"]] == [
        ("preheat", HOURS[12]), ("coast", HOURS[16])]
    # #1839: 1.29 kWh while more heat in an hour cost no efficiency. Now spread over the four mild hours.
    assert plan["saving_kwh"] == 0.32 and plan["saving_cost"] == 0.08


async def test_energyzero_bounds_and_legacy_hourly_schema(hass, monkeypatch):
    import voluptuous as vol

    hass.config.country = "NL"
    hass.config.currency = "EUR"
    MockConfigEntry(domain="energyzero").add_to_hass(hass)
    c = SimpleNamespace(energy_setup=AUTO)
    response = {"prices": [dict(row, timestamp=row["start"]) for row in _rows(3600)]}
    reply = AsyncMock(side_effect=[response, vol.Invalid("unsupported fields"),
                                  {"prices": [{"timestamp": _iso(0), "price": .2}]},
                                  vol.Invalid("bad request"), vol.Invalid("also invalid")])
    monkeypatch.setattr(type(hass.services), "async_call", reply)
    assert (await tp.async_preview(hass, c, NOW + 1000))["expires"] == NOW + 3600
    assert (await tp.async_preview(hass, c, NOW + 1000))["coverage"] == "current_only"
    day_request = reply.await_args_list[0].args[2]
    assert day_request["start"] == "2026-12-14T00:00:00+01:00"
    assert day_request["end"] == "2026-12-16T00:00:00+01:00"
    assert "interval" not in reply.await_args_list[2].args[2]
    assert (await tp.async_preview(hass, c, NOW + 1000))["status"] == "unavailable"
    assert tp._energyzero_intervals([None, {"start": _iso(0), "timestamp": _iso(0), "price": .2}], 900) == []
    midnight = datetime.fromisoformat("2026-12-15T00:00:00+01:00").timestamp()
    reply.side_effect = None
    reply.return_value = {"prices": _rows(900, now=midnight - 900)}
    future = await tp.async_preview(hass, c, midnight - 1)
    assert future["tomorrow_available"] is True and future["through"] == midnight + 1800


async def test_renamed_octopus_and_exact_import_meter_then_attributed_outage(hass):
    hass.config.country = "GB"
    hass.config.currency = "GBP"
    reg = er.async_get(hass)
    tariff = "E-1R-AGILE-24-10-01-A"

    def new(domain, provider, uid, name):
        return reg.async_get_or_create(domain, provider, uid, suggested_object_id=name).entity_id

    meter = new("sensor", "octopus_energy", "consumption", "home_consumption")
    hi = new("sensor", "octopus_energy", "octopus_energy_electricity_A_1_current_rate", "home_rate")
    other = new("sensor", "octopus_energy", "octopus_energy_electricity_B_2_current_rate", "other_rate")
    event = new("event", "octopus_energy", "octopus_energy_electricity_A_1_current_day_rates", "home_rates")
    attrs = {"mpan": "1", "serial_number": "A", "is_export": False, "tariff": tariff}
    hass.states.async_set(meter, "12", attrs)
    hass.states.async_set(hi, "12.5", attrs | {"start": _iso(0), "end": _iso(1800),
                                             "unit_of_measurement": "p/kWh"})
    hass.states.async_set(other, "0.4", attrs | {"mpan": "2", "serial_number": "B",
                                                 "start": _iso(0), "end": _iso(1800),
                                                 "unit_of_measurement": "GBP/kWh"})
    c = SimpleNamespace(energy_setup={"lines": {**AUTO["lines"], "grid": {"imports": [meter]}}})
    got = await tp.async_preview(hass, c, NOW)
    assert got["rate"] == .125 and got["expires"] == NOW + 1800
    assert got["coverage"] == "current_only" and "cheapest" not in got
    assert "mpan" not in got and "serial_number" not in got
    hass.states.async_set(event, _iso(0), attrs | {"tariff_code": tariff, "rates": _rows(1800, key="value_inc_vat")})
    assert (await tp.async_preview(hass, c, NOW))["cheapest"]["rate"] == -0.07
    hass.states.async_set(hi, "unavailable", {})
    assert (await tp.async_preview(hass, c, NOW)) == {
        "provider": "Octopus Agile", "currency": "GBP", "basis": "retail", "status": "unavailable",
        "market": "GB", "vat_basis": "included", "reason": "selected_source_unavailable"}
    hass.states.async_set(hi, "unavailable", attrs)
    assert (await tp.async_preview(hass, c, NOW))["status"] == "unavailable"
    hass.states.async_remove(event)
    hass.states.async_set(hi, "not a number", attrs | {"unit_of_measurement": "GBP/kWh"})
    assert (await tp.async_preview(hass, c, NOW))["status"] == "unavailable"
    c.energy_setup["lines"]["grid"]["imports"] = ["sensor.no_registry", new("sensor", "template", "else", "wrong_platform"), meter]
    hass.states.async_set(meter, "12", {"is_export": True})
    assert (await tp.async_preview(hass, c, NOW))["status"] == "ambiguous"


async def test_actions_that_return_no_mapping_are_unavailable(hass, monkeypatch):
    hass.config.country = "NL"
    hass.config.currency = "EUR"
    MockConfigEntry(domain="zonneplan").add_to_hass(hass)
    monkeypatch.setattr(type(hass.services), "async_call", AsyncMock(return_value=[]))
    assert (await tp.async_preview(hass, SimpleNamespace(energy_setup=AUTO), NOW))["status"] == "unavailable"


async def test_octopus_current_scalar_does_not_discard_verified_later_rates(hass):
    hass.config.country = "GB"
    hass.config.currency = "GBP"
    reg = er.async_get(hass)
    base = "octopus_energy_electricity_A_1"
    key = base + "_current_rate"
    sensor = reg.async_get_or_create("sensor", "octopus_energy", key).entity_id
    event = reg.async_get_or_create("event", "octopus_energy", base + "_next_day_rates").entity_id
    tariff = "E-1R-AGILE-24-10-01-A"
    attrs = {"mpan": "1", "serial_number": "A", "is_export": False, "tariff": tariff}
    scalar = {"start": _iso(0), "end": _iso(1800), "unit_of_measurement": "p/kWh"}
    quote = {"start": _iso(1800), "end": _iso(3600), "value_inc_vat": -0.07}
    hass.states.async_set(sensor, "12.5", attrs | scalar)
    hass.states.async_set(event, _iso(0), attrs | {"tariff_code": tariff, "rates": [quote]})
    c = SimpleNamespace(energy_setup=AUTO)
    got = await tp.async_preview(hass, c, NOW)
    assert got["rate"] == 0.125
    assert got["coverage"] == "continuous"
    assert got["cheapest"] == {"start": NOW + 1800, "end": NOW + 3600, "rate": -0.07}

    # A missing quarter between today's rate and the next quote is still a gap.
    distant = {"start": _iso(2700), "end": _iso(4500), "value_inc_vat": -0.07}
    hass.states.async_set(event, _iso(0), attrs | {"tariff_code": tariff, "rates": [distant]})
    gap = await tp.async_preview(hass, c, NOW)
    assert gap["coverage"] == "gap" and "cheapest" not in gap
    hass.states.async_set(event, _iso(0), attrs | {"tariff_code": tariff, "rates": [quote]})

    # The current sensor is still attributed but does not publish usable bounds.
    hass.states.async_set(sensor, "12.5", attrs)
    feed = tp._feeds(hass)[0]
    assert await tp._rows(hass, feed, NOW) == [(NOW + 1800, NOW + 3600, -0.07)]
    assert (await tp.async_preview(hass, c, NOW))["status"] == "unavailable"

    # Partial overlap cannot invent rates or claim a contiguous window.
    hass.states.async_set(sensor, "12.5", attrs | scalar | {"end": _iso(3600)})
    assert await tp._rows(hass, feed, NOW) == [(NOW + 1800, NOW + 3600, -0.07)]
    assert (await tp.async_preview(hass, c, NOW))["status"] == "unavailable"


    # A stale scalar cannot fill a later slot even if it is otherwise valid.
    hass.states.async_set(sensor, "12.5", attrs | scalar | {"start": _iso(-1800), "end": _iso(0)})
    assert await tp._rows(hass, feed, NOW) == [(NOW + 1800, NOW + 3600, -0.07)]
