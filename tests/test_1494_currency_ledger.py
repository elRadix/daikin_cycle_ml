"""Historical cost publication requires an independent denomination (#1494)."""
from __future__ import annotations

import json
import sqlite3

from custom_components.daikin_cycle_ml import price_cost_tracker as pct
from custom_components.daikin_cycle_ml.engine import price_cost as pc


def test_confirmed_rate_cannot_denominate_preconfirmation_history() -> None:
    evidence = {"status": "confirmed", "currency": "EUR", "unit": "EUR/kWh", "confirmed_ts": 20}
    assert pct._confirmed_fixed_currency(evidence, "EUR", 20) == "EUR"
    assert pct._confirmed_fixed_currency(evidence, "EUR", 19) is None
    assert pct._confirmed_fixed_currency(evidence, "GBP", 20) is None
    assert pct._confirmed_fixed_currency({**evidence, "confirmed_ts": True}, "EUR", 20) is None
    assert pct._confirmed_fixed_currency({**evidence, "confirmed_ts": float("nan")}, "EUR", 20) is None
    assert pct._confirmed_fixed_currency({**evidence, "status": "source_changed"}, "EUR", 20) is None
    assert pct._confirmed_fixed_currency({**evidence, "unit": "ct/kWh"}, "EUR", 20) is None


def test_historical_currency_projection_does_not_modify_sqlite_rows() -> None:
    with sqlite3.connect(":memory:") as db:
        db.execute("CREATE TABLE rows (data TEXT)")
        for day, currency, rate in (
            ("2026-01-01", "EUR", 0), ("2026-01-02", "GBP", -.5),
            ("2026-01-03", None, .25), ("2026-01-04", "EUR", -.1),
        ):
            row = pc.day_item(day, {i: (i, 1, rate) for i in range(24)},
                              heat_kwh=72, usual=None, fixed=True)
            if currency:
                row["currency"] = currency
            db.execute("INSERT INTO rows VALUES (?)", (json.dumps(row),))
        stored = [raw[0] for raw in db.execute("SELECT data FROM rows")]
        rows = [json.loads(raw) for raw in stored]
        assert pct._published_day(rows[0], "EUR")["cost"] == 0
        assert pct._published_day(rows[2], "EUR")["currency_status"] == "unverified"
        assert pct._published_day(rows[0], "GBP")["currency_status"] == "currency_mismatch"
        assert "cost" not in pct._published_day(rows[2], "EUR")
        assert rows[2]["cost"] == 6
        actual = pct._published_period(rows, "EUR")
        assert actual["cost"] == -2.4 and actual["days_unpriced_currency"] == 2
        assert pct._published_period(rows, "GBP")["cost"] == -12
        assert pct._published_period(rows, "USD")["cost"] is None
        assert stored == [raw[0] for raw in db.execute("SELECT data FROM rows")]


def test_lifetime_scope_never_retroactively_verifies_legacy_or_mixed() -> None:
    from custom_components.daikin_cycle_ml import energy_statistics as es

    proof = es._currency_history({"days_heat_cost": 1})
    assert proof == {"heat_cost": None}
    es._record_currency(proof, "heat_cost", "EUR")
    assert proof["heat_cost"] is None
    es._record_currency(proof, "avoided_cost", "EUR")
    es._record_currency(proof, "avoided_cost", "EUR")
    assert proof["avoided_cost"] == "EUR"
    es._record_currency(proof, "avoided_cost", "GBP")
    assert proof["avoided_cost"] is None


async def test_control_ledger_sqlite_aggregation_uses_proven_currency() -> None:
    import aiosqlite

    from custom_components.daikin_cycle_ml import control_ledger as ledger
    from custom_components.daikin_cycle_ml.storage import control_savings_store as store

    async with aiosqlite.connect(":memory:") as conn:
        await store.migrate_v37(conn)
        rows = [
            {"day": "2026-01-01", "controller": "x", "method": "measured",
             "kwh_delta": 2, "cost_delta": 0, "currency": "EUR"},
            {"day": "2026-01-02", "controller": "x", "method": "measured",
             "kwh_delta": 3, "cost_delta": -.5, "currency": "GBP"},
            {"day": "2026-01-03", "controller": "x", "method": "measured",
             "kwh_delta": -1, "cost_delta": .25},
        ]
        await store.upsert(conn, rows)
        got = await store.fetch(conn, "2026-01-01", "2026-01-03")
        e = ledger._currency_aggregate(got, "EUR")
        assert e["cost_delta"] == 0 and e["kwh_delta"] == 4
        assert e["cost_days"] == 1 and e["days_unpriced_currency"] == 2
        g = ledger._currency_aggregate(got, "GBP")
        assert g["cost_delta"] == -.5 and g["kwh_delta"] == 4
        assert ledger._currency_aggregate(got, "USD")["cost_delta"] is None
        assert await store.fetch(conn, "2026-01-01", "2026-01-03") == got
