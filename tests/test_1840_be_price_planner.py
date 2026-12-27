"""Public provider contract replay through real HA registry and Planner."""

from __future__ import annotations

import datetime as dt
from types import SimpleNamespace as NS

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import control_ledger as cl
from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import plan_tariff_evidence as pe
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from homeassistant.helpers import entity_registry as er
from tests.test_1555_plan_inputs import MIDNIGHT, NOW, RATE, TZ, _contract, _rows

H = 3600.0


def _cx(eid, export=None):
    return NS(
        energy_setup={
            "lines": {
                "import_price": {
                    "entity": eid,
                    "provider_domain": "be_electricity_prices",
                    "all_in": True,
                },
                "export_price": {"entity": export, "provider_domain": "be_electricity_prices"}
                if export
                else {},
            }
        },
        options={"price_factor": 2.0, "price_adder": 0.1},
    )


def _export(hass, entry, rates, next_rates, *, key="injection_price"):
    eid = (
        er.async_get(hass)
        .async_get_or_create(
            "sensor",
            "be_electricity_prices",
            f"{entry.entry_id}_{key}",
            config_entry=entry,
            translation_key=key,
        )
        .entity_id
    )

    def rows(day, prices):
        return [
            {"start": dt.datetime.fromtimestamp(day + i * H, TZ).isoformat(), "injection": v}
            for i, v in enumerate(prices)
        ]

    hass.states.async_set(
        eid,
        str(rates[0]),
        {
            "unit_of_measurement": "EUR/kWh",
            "today": rows(MIDNIGHT, rates),
            "tomorrow": rows(MIDNIGHT + 24 * H, next_rates),
        },
    )
    return eid


async def test_all_in_no_duplicate_adders_and_exact_active_bounds(hass, monkeypatch):
    monkeypatch.setattr(pb.time, "time", lambda: NOW)
    eid = _contract(hass, [RATE] * 24, [RATE] * 24)
    c = _cx(eid)
    assert cl.price_source(c) == {"kind": "entity", "entity": eid, "all_in": True}
    points, kind = await pb.prices(hass, c, MIDNIGHT)
    assert kind == "entity"
    assert dp.step_mean(points, NOW, NOW + H, complete=True) == pytest.approx(RATE)
    assert points[-1] == (MIDNIGHT + 48 * H, None)
    assert pb._live_entity_price(hass, c, kind) == RATE
    quote = pe.snapshot(hass, eid)
    assert quote and quote.role == "import_price"
    proof = pe.evidence(
        quote,
        cl.price_source(c),
        "EUR",
        points,
        {"price": dp.price_row([NOW], points, complete=True)},
        NOW,
        dynamic=True,
    )
    assert proof["current_rate"] == RATE
    assert proof["current_valid_until"] == NOW + H
    assert proof["verified_price_ts"] == [NOW]
    assert es._avoidance_scope(hass, cl.price_source(c), "2026-12-22", TZ) is None
    assert pe.declared(quote, {"formula": {"a": 1.0, "b": 0.1}}, NOW) == set()


@pytest.mark.parametrize(
    "failure",
    ["stale", "missing-stale", "wrong-state", "wrong-currency", "wrong-role", "unknown", "expired"],
)
async def test_invalid_source_never_becomes_a_future_tariff(hass, monkeypatch, failure):
    monkeypatch.setattr(pb.time, "time", lambda: NOW)
    eid = _contract(hass, [RATE] * 24, [])
    state = hass.states.get(eid)
    attrs = dict(state.attributes)
    value = state.state
    if failure == "stale":
        attrs["snapshot_stale"] = True
    elif failure == "missing-stale":
        attrs.pop("snapshot_stale")
    elif failure == "wrong-state":
        value = "0.5"
    elif failure == "wrong-currency":
        hass.config.currency = "USD"
    elif failure == "wrong-role":
        entry = hass.config_entries.async_entries("be_electricity_prices")[0]
        eid = _export(hass, entry, [RATE] * 24, [], key="energy_price")
    elif failure == "unknown":
        value = "unknown"
    else:
        monkeypatch.setattr(pb.time, "time", lambda: MIDNIGHT + 24 * H)
    hass.states.async_set(eid, value, attrs)
    c = _cx(eid)
    assert await pb.prices(hass, c, MIDNIGHT) == ([], "dynamic")
    assert pb.published_prices(hass, c) == []
    assert pb._live_entity_price(hass, c, "entity") is None


async def test_unpublished_tomorrow_and_variable_export_are_not_flat_assumptions(hass, monkeypatch):
    monkeypatch.setattr(pb.time, "time", lambda: NOW)
    eid = _contract(hass, [RATE] * 24, [])
    entry = hass.config_entries.async_entries("be_electricity_prices")[0]
    export = _export(hass, entry, [0.07] * 24, [0.07] * 24)
    c = _cx(eid, export)
    # No unpublished import tomorrow may be filled; the current import
    # confirms the price card but the injection horizon must be complete.
    points, _ = await pb.prices(hass, c, MIDNIGHT)
    assert points[-1] == (MIDNIGHT + 24 * H, None)
    assert pb.export_price(hass, c, now=NOW) == 0.07
    export = _export(hass, entry, [0.07] * 24, [0.12] * 24)
    assert pb.export_price(hass, _cx(eid, export), now=NOW) is None
    export = _export(hass, entry, [0.07] * 24, [])
    assert pb.export_price(hass, _cx(eid, export), now=NOW) is None
    export = _export(hass, entry, [0.07] * 24, [0.07] * 24)
    state = hass.states.get(export)
    hass.states.async_set(export, "0.1", dict(state.attributes))
    assert pb.export_price(hass, _cx(eid, export), now=NOW) is None
    second = MockConfigEntry(domain="be_electricity_prices", entry_id="different_contract")
    second.add_to_hass(hass)
    export = _export(hass, second, [0.07] * 24, [0.07] * 24)
    assert pb.export_price(hass, _cx(eid, export), now=NOW) is None


async def test_provider_switch_does_not_borrow_expired_source(hass, monkeypatch):
    monkeypatch.setattr(pb.time, "time", lambda: NOW)
    first = _contract(hass, [RATE] * 24, [RATE] * 24)
    c = _cx(first)
    assert (await pb.prices(hass, c, MIDNIGHT))[1] == "entity"
    entry = MockConfigEntry(domain="be_electricity_prices", entry_id="second_be")
    entry.add_to_hass(hass)
    second = (
        er.async_get(hass)
        .async_get_or_create(
            "sensor",
            "be_electricity_prices",
            f"{entry.entry_id}_current_price",
            config_entry=entry,
            translation_key="current_price",
        )
        .entity_id
    )
    hass.states.async_set(
        second,
        "0.31",
        {
            "unit_of_measurement": "EUR/kWh",
            "snapshot_stale": False,
            "today": _rows(MIDNIGHT, [0.31] * 12 + [0.19] * 12),
            "tomorrow": [],
        },
    )
    c.energy_setup["lines"]["import_price"]["entity"] = second
    points, kind = await pb.prices(hass, c, MIDNIGHT)
    assert kind == "dynamic" and dp.step_mean(points, NOW, NOW + H, complete=True) == pytest.approx(
        0.31
    )
    assert pb.published_prices(hass, c)[-1] == (MIDNIGHT + 24 * H, None)


@pytest.mark.parametrize("failure", ["wrong_role", "stale", "missing-stale", "wrong_unit"])
async def test_bad_provider_snapshot_does_not_attest_a_quote(hass, failure):
    eid = _contract(hass, [RATE] * 24, [RATE] * 24)
    state = hass.states.get(eid)
    attrs = dict(state.attributes)
    if failure == "wrong_role":
        entry = hass.config_entries.async_entries("be_electricity_prices")[0]
        eid = _export(hass, entry, [RATE] * 24, [], key="energy_price")
    elif failure == "stale":
        attrs["snapshot_stale"] = True
    elif failure == "missing-stale":
        attrs.pop("snapshot_stale")
    else:
        attrs["unit_of_measurement"] = "USD/kWh"
    hass.states.async_set(eid, str(RATE), attrs)
    assert pe.snapshot(hass, eid) is None


async def test_injection_price_without_pair_has_no_future_scalar(hass, monkeypatch):
    monkeypatch.setattr(pb.time, "time", lambda: NOW)
    eid = _contract(hass, [RATE] * 24, [RATE] * 24)
    entry = hass.config_entries.async_entries("be_electricity_prices")[0]
    export = _export(hass, entry, [0.07] * 24, [0.07] * 24)
    c = _cx(eid, export)
    c.energy_setup["lines"]["import_price"] = {"number": 0.25}
    assert pb.export_price(hass, c, now=NOW) is None
    c.energy_setup["lines"]["import_price"] = {"entity": "sensor.missing"}
    assert pb.export_price(hass, c, now=NOW) is None
    c.energy_setup["lines"]["import_price"] = {"entity": eid}
    st = hass.states.get(eid)
    hass.states.async_set(eid, st.state, {**st.attributes, "snapshot_stale": True})
    assert pb.export_price(hass, c, now=NOW) is None
    quote = pe.snapshot(hass, export)
    assert quote and quote.role == "export_price"
    assert pe.declared(quote, {}, NOW) == set()


async def test_complete_plan_uses_selected_contract_and_freshness(hass, monkeypatch):
    from tests.test_639_savings import _with_history
    from tests.test_652_plan_builder import NOON, _wire

    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    hours = await _wire(hass, c, NOON, monkeypatch)
    monkeypatch.setattr(pb.time, "time", lambda: NOON)
    eid = _contract(hass, [RATE] * 24, [RATE] * 24, midnight=hours[0])
    entry = hass.config_entries.async_entries("be_electricity_prices")[0]
    export = (
        er.async_get(hass)
        .async_get_or_create(
            "sensor",
            "be_electricity_prices",
            f"{entry.entry_id}_injection_price",
            config_entry=entry,
            translation_key="injection_price",
        )
        .entity_id
    )

    def erows(day):
        return [
            {"start": dt.datetime.fromtimestamp(day + i * H, TZ).isoformat(), "injection": 0.07}
            for i in range(24)
        ]

    hass.states.async_set(
        export,
        "0.07",
        {
            "unit_of_measurement": "EUR/kWh",
            "today": erows(hours[0]),
            "tomorrow": erows(hours[0] + 24 * H),
        },
    )
    c.energy_setup["lines"].update(_cx(eid, export).energy_setup["lines"])
    result = await pb.async_refresh(hass, c, now=NOON)
    assert result["price_kind"] == "entity"
    assert result["price_evidence"]["export_status"] == "confirmed"
    assert result["price_evidence"]["current_rate"] == RATE
    assert "SMARD.de" in result["price_evidence"]["attribution"]
    assert result["rolling"]["price_now"] == RATE
    assert result["rolling"]["price_evidence"]["current_valid_until"] == NOON + H
    assert result["input_freshness"]["price"]["status"] == "fresh"
    assert result["input_freshness"]["price"]["covered_until_ts"] == hours[0] + 48 * H
    assert all(row["v"] == pytest.approx(round(RATE, 4)) for row in result["outlook"]["price"])
    # A source change while building the plan must also invalidate export proof.
    original_unchanged = pe.unchanged
    with monkeypatch.context() as race:
        race.setattr(pe, "unchanged", lambda h, q: q.role != "import_price" and original_unchanged(h, q))
        changed = await pb.async_refresh(hass, c, now=NOON)
        assert changed["price_evidence"].get("export_status") != "confirmed"
    state = hass.states.get(eid)
    attrs = dict(state.attributes)
    attrs["today"] = [r for i, r in enumerate(attrs["today"]) if i != 13]
    hass.states.async_set(eid, state.state, attrs)
    gap = await pb.async_refresh(hass, c, now=NOON)
    assert gap["input_freshness"]["price"]["covered_until_ts"] == NOON + H
    assert gap["price_evidence"]["cost_status"] == "unconfirmed"
    hass.states.async_set(eid, state.state, {**state.attributes, "snapshot_stale": True})
    result = await pb.async_refresh(hass, c, now=NOON)
    assert result["input_freshness"]["price"]["status"] == "unavailable"
    assert not result["price_evidence"]["verified_price_ts"]
    assert result["rolling"]["price_now"] is None


async def test_gap_cannot_certify_full_cost_or_current_scalar(hass, monkeypatch):
    monkeypatch.setattr(pb.time, "time", lambda: NOW)
    eid = _contract(hass, [RATE] * 24, [RATE] * 24)
    st = hass.states.get(eid)
    attrs = dict(st.attributes)
    attrs["today"] = [r for i, r in enumerate(attrs["today"]) if i != 3]
    hass.states.async_set(eid, str(RATE), attrs)
    c = _cx(eid)
    quotes = pe.snapshot(hass, eid)
    assert quotes
    points, _ = await pb.prices(hass, c, MIDNIGHT)
    view = {"price": dp.price_row([NOW, NOW + H], points, complete=True)}
    proof = pe.evidence(quotes, cl.price_source(c), "EUR", points, view, NOW, dynamic=True)
    assert proof["verified_price_ts"] == [NOW] and proof["cost_status"] == "unconfirmed"
    assert pe.declared(quotes, cl.price_source(c), now=NOW + H) == set()
    assert pe.be_role(None) is None
    assert pe.be_role(NS(disabled=True)) is None
    assert (
        pe.be_role(
            NS(
                disabled=False,
                platform="mqtt",
                translation_key=None,
                unique_id="x",
                config_entry_id=None,
            )
        )
        is None
    )


async def test_non_belgian_scalar_and_missing_export_state(hass, monkeypatch):
    monkeypatch.setattr(pb.time, "time", lambda: NOW)
    generic = er.async_get(hass).async_get_or_create("sensor", "mqtt", "generic_price").entity_id
    hass.states.async_set(generic, "0.2")
    c = NS(energy_setup={"lines": {"import_price": {"entity": generic}}}, options={})
    assert pb._live_entity_price(hass, c, "entity") == 0.2
    eid = _contract(hass, [RATE] * 24, [RATE] * 24)
    entry = hass.config_entries.async_entries("be_electricity_prices")[0]
    export = _export(hass, entry, [0.07] * 24, [0.07] * 24)
    assert hass.states.async_remove(export)
    assert pb.export_price(hass, _cx(eid, export), now=NOW) is None
