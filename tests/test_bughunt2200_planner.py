"""Fresh contract checks R1601–1800: report cost parity, PV proof, quotes and plan receipts."""
from __future__ import annotations

import datetime as dt
from dataclasses import replace
from itertools import product
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import services_reports as sr
from custom_components.daikin_cycle_ml import solar_tracker as st
from custom_components.daikin_cycle_ml.engine import battery_advice_journal as bj
from custom_components.daikin_cycle_ml.engine import be_electricity_prices as be
from custom_components.daikin_cycle_ml.engine import emhass_plan_compare as ec
from custom_components.daikin_cycle_ml.engine import solar_plan as sp
from custom_components.daikin_cycle_ml.price_cost_tracker import STATE_KEY
from custom_components.daikin_cycle_ml.storage import control_savings_store as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_1887_same_savings import _proof, _report, _row
from tests.test_be_electricity_prices_parser import DAY, _attrs, _rows

H = 3600
START = int(dt.datetime(2026, 12, 5, tzinfo=dt.UTC).timestamp())


def _ids(first, items):
    return [f"R{first+i}-{item}" for i, item in enumerate(items)]


# Repository ledger sums at different controller/currency/completeness combinations.
# Each case has a distinct monetary reconciliation contract, not duplicate test runs.
LEDGER = list(product(("positive", "negative", "zero", "mixed", "rounding"),
                      ("complete", "mixed_sources", "partial", "wrong_currency"),
                      ("period_price", "without_price")))


@pytest.mark.parametrize("direction,evidence,period", LEDGER, ids=_ids(1601, LEDGER))
async def test_report_ledger_prices(tmp_path, direction, evidence, period):
    db = CycleDB(str(tmp_path / "ledger.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        # Distinct controllers, days and signed energy totals. Ledger cost is
        # deliberately different from the period average.
        a, b = {"positive": (8., 2.), "negative": (-8., -2.), "zero": (0., 0.),
                "mixed": (8., -2.), "rounding": (1.234, 2.344)}[direction]
        rows = [{**_row("2026-12-05", "room", a), "currency": "EUR", "cost_delta": a * .4},
                {**_row("2026-12-06", "water", b), "currency": "EUR", "cost_delta": b * .45}]
        if evidence == "mixed_sources":
            rows[1]["cost_delta"] = None
        elif evidence == "partial":
            # 2 judged room days, only one priced; the room's whole amount
            # must be estimated at the paid average, not just the first day.
            rows.append({**_row("2026-12-07", "room", 4.), "cost_delta": None})
        elif evidence == "wrong_currency":
            rows[1]["currency"] = "GBP"
        await store.migrate_v37(db._conn)
        await store.upsert(db._conn, rows)
        rate = .25 if period == "period_price" else None
        if rate is not None:
            await db.async_set_model_state(STATE_KEY, {"days": {
                "2026-12-05": {"cost": 2., "kwh": 8., "currency": "EUR"}}})
        await _proof(db, ["2026-12-05", "2026-12-06", "2026-12-07", "2026-12-08"])
        report = _report(saving={"days": 4, "saved_kwh": 8.})
        await sr._add_functions(db._conn, report, SimpleNamespace(db=db), "EUR")
        funcs = report["data"]["savings"]["functions"]
        room = round(a + (4 if evidence == "partial" else 0), 2)
        water = round(b, 2)
        assert funcs["kwh"] == pytest.approx(round(room + water, 2))
        assert funcs["price_paid"] == rate
        vroom = round(a * .4, 2) if evidence != "partial" else room * rate if rate is not None else None
        vwater = round(b * .45, 2) if evidence not in ("mixed_sources", "wrong_currency") else water * rate if rate is not None else None
        expected = round(vroom + vwater, 2) if vroom is not None and vwater is not None else None
        # No complete ledger evidence: legacy schema may still use period-rate fallback.
        cost = funcs.get("cost_delta", funcs["kwh"] * rate if rate is not None else None)
        assert round(cost, 2) == pytest.approx(expected) if expected is not None and cost is not None else cost is None and expected is None
    finally:
        await db.async_close()


# Forecast calibration: 20 single-source and 20 multi-source hour outcomes.
# Every observation scenario explicitly tests real source-level completeness and
# the *actual* bias learning call, not only helper return values.
PV_VARIANTS = list(product(("single", "double"),
    ("valid", "zero", "negative", "missing", "future", "nan", "infinity", "partial", "bad_forecast", "no_forecast"),
    ("quiet", "bright")))


@pytest.mark.parametrize("topology,observation,weather", PV_VARIANTS, ids=_ids(1641, PV_VARIANTS))
async def test_pv_bias_uses_complete_observed_generation(hass, monkeypatch, topology, observation, weather):
    ids = ["sensor.pv_a"] + (["sensor.pv_b"] if topology == "double" else [])
    members = {k: [] for k in ("hp", "solar", "import", "export", "b_in", "b_out")}
    members["solar"] = ids
    state = sp.new_state()
    forecast = .2 if weather == "quiet" else 4.
    now = START + H
    data = {eid: {START: forecast / len(ids)} for eid in ids}
    if observation == "zero":
        data = {eid: {START: 0.} for eid in ids}
    elif observation == "negative":
        data[ids[0]][START] = -1.
    elif observation == "missing":
        data[ids[0]].clear()
    elif observation == "future":
        now = START + H - 1
    elif observation == "nan":
        data[ids[0]][START] = float("nan")
    elif observation == "infinity":
        data[ids[0]][START] = float("inf")
    elif observation == "partial":
        # Complete zero or small losses can be confounded by a member reset.
        data[ids[-1]][START] = -0.01
        data[ids[0]][START] = -0.01 if topology == "single" else 10.
    elif observation == "bad_forecast":
        forecast = -1.
    if observation != "no_forecast":
        sp.remember(state, {START: forecast}, START-1)
    monkeypatch.setattr(st, "_stats", AsyncMock(return_value=data))
    series = await st._series(hass, members, START-H, now)
    learned = sp.learn(state, series["solar"], now, lambda _: 0)
    valid = observation in ("valid", "zero")
    assert learned == int(valid)
    if valid:
        assert state["slots"]["0"]["n"] == 1
        assert state["slots"]["0"]["a"] == pytest.approx(0. if observation == "zero" else forecast)
    else:
        assert state["slots"] == {}


# Belgian tariff quote integrity at interval boundaries, hour/quarter and
# injected vs purchased side are independent source contracts.
QUOTE_VARIANTS = list(product(("import", "export"), (900, 3600),
    ("positive", "negative", "zero", "reordered", "gap", "duplicate", "stale", "foreign", "bad_unit", "end_exclusive")))


@pytest.mark.parametrize("role,width,case", QUOTE_VARIANTS, ids=_ids(1681, QUOTE_VARIANTS))
def test_quote_boundaries_and_scope(role, width, case):
    export = role == "export"
    rows = _rows(DAY, width=width, export=export)
    key = "injection" if export else "all_in"
    value = -.12 if case == "negative" else 0. if case == "zero" else .23
    for row in rows:
        row[key] = value
    attrs = _attrs(rows)
    if case == "reordered":
        rows.reverse()
    elif case == "gap":
        rows.pop(4)
    elif case == "duplicate":
        rows.append(rows[5].copy())
    elif case == "stale":
        attrs["snapshot_stale"] = True
    elif case == "foreign":
        rows[4]["currency"] = "GBP"
    elif case == "bad_unit":
        attrs["unit_of_measurement"] = "EUR/MWh"
    parse = be.export_quotes if export else be.import_quotes
    quotes = parse(attrs)
    if case in ("duplicate", "stale", "foreign", "bad_unit"):
        assert not quotes
    elif case == "gap":
        assert quotes
        assert not be.current_matches(quotes, str(value), DAY.timestamp() + 4 * width)
    else:
        assert len(quotes) == 86400 // width
        assert all(end - start == width and price == value for start, end, price in quotes)
        start = DAY.timestamp()
        assert be.current_matches(quotes, str(value), start)
        assert not be.current_matches(quotes, str(value), start + 86400)
        if case == "end_exclusive":
            assert not be.current_matches(quotes, str(value), start-1)
            assert be.current_matches(quotes, str(value), start + width-1)


# Exact read-only EMHASS assessment; vary load and interval type without
# conflating plan prediction with actual run attribution.
EMHASS_VARIANTS = list(product((0, 3), (900, 3600),
    ("exact", "zero_plan", "zero_actual", "wrong_scope", "wrong_revision", "offset", "incomplete", "whole_home", "uncompleted", "duplicate")))


@pytest.mark.parametrize("load,width,case", EMHASS_VARIANTS, ids=_ids(1721, EMHASS_VARIANTS))
def test_emhass_load_interval_contract(load, width, case):
    scope = ec.Scope("unit-a", load, "map-v2")
    slot = ec.Slot(START, START + width, 0. if case == "zero_plan" else 1000.)
    plan = ec.Plan(scope, START-60, START-30, True, (slot,))
    outcome = ec.Outcome(scope, START, START+width, 0. if case == "zero_actual" else width / H, True, True)
    if case == "wrong_scope":
        outcome = replace(outcome, scope=replace(scope, load_index=load+1))
    elif case == "wrong_revision":
        outcome = replace(outcome, scope=replace(scope, revision="old"))
    elif case == "offset":
        outcome = replace(outcome, start=START+1, end=START+width+1)
    elif case == "incomplete":
        outcome = replace(outcome, measurements_complete=False)
    elif case == "whole_home":
        outcome = replace(outcome, dedicated_meter=False)
    asof = START+width-(1 if case == "uncompleted" else 0)
    result = ec.compare(plan, [outcome, outcome] if case == "duplicate" else [outcome], as_of=asof)
    if case in ("exact", "zero_plan", "zero_actual"):
        assert result.reason is None and result.paired_slots == 1
        assert result.energy_mae_kwh_per_slot == pytest.approx(0. if case == "exact" else width/H)
    else:
        assert result.paired_slots == 0 and result.energy_mae_kwh_per_slot is None
        assert result.reason == ("no_completed_preissued_slots" if case == "uncompleted" else "no_paired_meter_outcomes")


# Frozen battery advice: no adoption or savings inferred from incomplete or
# unpaired actual load/PV. Vary independent channels and forecast duration.
BATTERY_VARIANTS = list(product(("pv", "load"), (1, 3),
    ("complete", "positive_error", "negative_error", "missing", "negative", "nonfinite", "wrong_source", "immature", "timeout", "duplicate_night")))


@pytest.mark.parametrize("field,hours,case", BATTERY_VARIANTS, ids=_ids(1761, BATTERY_VARIANTS))
def test_battery_journal_contract(field, hours, case):
    end = START + H * hours
    record = {"night": "2026-12-05", "source": "a", "issued_ts": START-60, "end": end,
              "status": "pending", "forecast": [{"ts": START+i*H, "pv": 1., "load": 1.} for i in range(hours)]}
    actual = {START+i*H: {"pv": 1., "load": 1.} for i in range(hours)}
    now = end + bj.MATURITY
    src = "a"
    if case == "positive_error":
        actual[START][field] = 2.
    elif case == "negative_error":
        actual[START][field] = 0.
    elif case == "missing":
        actual[START].pop(field)
    elif case == "negative":
        actual[START][field] = -1.
    elif case == "nonfinite":
        actual[START][field] = float("inf")
    elif case == "wrong_source":
        src = "b"
    elif case == "immature":
        now -= 1
    elif case == "timeout":
        now = end + bj.WAIT
        actual[START].pop(field)
    forecast = bj.restore({"records": [record]})
    assert len(forecast) == 1
    updated = bj.update(forecast, now=now, night=record["night"], source=src,
        status={"status": "estimated", "end": now+H, "proposed": {"rows": [
            {"start": now, "end": now+H, "pv_kwh": 1., "house_kwh": 1., "heat_kwh": 0., "water_kwh": 0., "ev_kwh": 0.}]}},
        observations=actual)
    assert len(updated) == 1 and updated[0]["forecast"] == record["forecast"]
    status = bj.public(updated)
    if case in ("complete", "positive_error", "negative_error", "duplicate_night"):
        assert updated[0]["status"] == "scored"
        assert updated[0][field + "_mae_kwh"] == pytest.approx(round(1/hours, 3) if case in ("positive_error", "negative_error") else 0.)
    elif case == "wrong_source":
        assert status["last"]["status"] == "source_changed"
    elif case == "timeout":
        assert status["last"]["status"] == "incomplete"
    else:
        assert status["pending"] == 1 and status["last"] is None


def test_invalid_restored_pending_can_neither_teach_nor_block_later_real_data():
    """A signed Recorder reset may be corrected on the next refresh."""
    state = sp.restore({"v": sp.LEARN_VERSION, "pending": {
        str(START-H): -1., str(START): 1., str(START+H): float("inf")}})
    now = START+3*H
    assert sp.learn(state, {START-H: 2., START: -1., START+H: 2.}, now, lambda _: 0) == 0
    assert state["pending"] == {str(START): 1.}
    assert sp.learn(state, {START: 2.}, now, lambda _: 0) == 1
    assert state["slots"]["0"]["a"] == 2.
    sp.remember(state, {now: float("inf"), now+H: 0.}, now)
    assert state["pending"] == {str(now+H): 0.}


async def test_series_without_pv_retains_independent_meter_observations(hass, monkeypatch):
    members = {k: [] for k in ("hp", "solar", "import", "export", "b_in", "b_out")}
    members["hp"] = ["sensor.hp"]
    monkeypatch.setattr(st, "_stats", AsyncMock(return_value={"sensor.hp": {START: 1.}}))
    series = await st._series(hass, members, START, START+H)
    assert series["solar"] == {} and series["hp"] == {START: 1.}
