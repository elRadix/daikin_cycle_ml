"""Values the reports lost or misjudged on a real installation (#1869)."""
from __future__ import annotations

import datetime as dt
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun import freeze_time

from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml.engine import energy_totals as et
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from custom_components.daikin_cycle_ml.engine import report_compare as rc
from custom_components.daikin_cycle_ml.services_reports import _fill_solar
from custom_components.daikin_cycle_ml.storage import report_query as rq
from custom_components.daikin_cycle_ml.storage import report_repairs as rr
from custom_components.daikin_cycle_ml.storage import reports as rp
from tests.test_508_period_reports_store import _mk_db

TZ = ZoneInfo("Europe/Brussels")
NOW = dt.datetime(2026, 12, 28, 12, tzinfo=TZ)


def _blk(green: float) -> dict[str, Any]:
    return {"v": 2, "green_kwh": green, "hp_kwh": 10.0, "green_pct": green * 10}


@freeze_time(NOW)
async def test_open_days_and_periods_show_the_solar_that_is_known(tmp_path: Path) -> None:
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        missing = {"v": 2, "coverage_complete": False}
        week = [("2026-12-21", missing, True), ("2026-12-22", _blk(1), True), ("2026-12-23", {"v": 1}, True),
                ("2026-12-26", None, False), ("2026-12-27", None, False)]
        rows = [(d, pr.ALL, {"el_kwh": 10.0, **({"solar": s} if s else {})}, [], f) for d, s, f in week]
        await rp.upsert_days(conn, rows)
        days = [{"day": d, "data": data, "checks": []} for d, _, data, _, _ in rows]
        await rp.upsert_period(conn, "week", "2026-W52", pr.ALL, "2026-12-21", "2026-12-27",
                               pr.aggregate(days, n_days_in_period=7), False)
        for d, data in (("2026-12-27", rows[-1][2]), ("2026-12-23", rows[2][2])):
            await rp.upsert_period(conn, "day", d, pr.ALL, d, d, data, False)
        await conn.commit()
        live = {"ts": NOW.timestamp(), "days": {"2026-12-26": _blk(2), "2026-12-27": _blk(3), "2026-12-28": _blk(4)}}
        c = SimpleNamespace(solar_pending=live)

        async def report(coord: Any = c, **kw: Any) -> dict[str, Any]:
            res = await rq.get_report(conn, include_days=True, tz=TZ, **kw)
            await _fill_solar(conn, res, coord, TZ)
            return res
        # yesterday, two days before it is final
        assert (await report(period_type="day", key="2026-12-27"))["data"]["solar"] == _blk(3)
        assert (await report(period_type="day", key="2026-12-23"))["data"]["solar"] == missing   # legacy zero
        got = await report(period_type="week", key="2026-W52")
        assert got["data"]["solar"]["green_kwh"] == 6 and got["data"]["solar"]["hp_kwh"] == 30
        assert (got["data"]["solar"]["days"], got["data"]["solar"]["missing_days"]) == (3, 2)
        assert got["data"]["solar"]["coverage_complete"] is False
        assert [(d.get("solar") or {}).get("green_kwh") for d in got["days"]] == [None, 1, None, 2, 3]
        # an old live reading is not used; without one there is nothing to add
        old = SimpleNamespace(solar_pending={**live, "ts": NOW.timestamp() - 7300})
        assert (await report(old, period_type="week", key="2026-W52"))["data"]["solar"]["days"] == 1
        assert not (await report(old, period_type="day", key="2026-12-27"))["data"].get("solar")
        ranged = await rq.get_range_report(conn, start="2026-12-26", end="2026-12-27", tz=TZ)
        await _fill_solar(conn, ranged, c, TZ)
        assert ranged["data"]["solar"]["green_kwh"] == 5 and "coverage_complete" not in ranged["data"]["solar"]
        await _fill_solar(conn, ranged, None, TZ)                                       # complete: kept
        assert ranged["data"]["solar"]["green_kwh"] == 5
        none = await rq.get_range_report(conn, start="2026-12-26", end="2026-12-27", tz=TZ)
        await _fill_solar(conn, none, SimpleNamespace(solar_pending={**live, "days": {"2026-12-28": _blk(4)}}), TZ)
        assert none["data"]["solar"] is None
    finally:
        await db.async_close()


def test_totals_of_an_incomplete_period_have_no_change() -> None:
    full = {"coverage_days": 1.0, "el_kwh": 1424.0, "th_kwh": 7000.0, "cop_el_kwh": 1424.0, "cop": 4.9, "runtime_h": 900.0,
            "cycles": 400}
    few = {**full, "coverage_days": 0.02, "el_kwh": 6.0, "cop": 5.0}
    res = rc.compare(full, few, "nl18")
    assert res["partial"] and res["metrics"]["el_kwh"] == {"cur": 1424.0, "ref": 6.0, "delta": None, "delta_pct": None}
    assert res["metrics"]["cop"]["delta_pct"] == -2.0                    # an average still compares
    assert rc.compare(full, {**few, "coverage_days": 0.9}, "nl18")["metrics"]["el_kwh"]["delta"] == 1418.0


async def test_cost_totals_count_the_proven_days(hass: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    hass.config.currency = "EUR"
    ledger = {"days": {
        "2026-12-01": {"cost": 9.0, "price_mean": 0.3},                                                     # no currency
        "2026-12-02": {"cost": 2.0, "price_mean": 0.2, "currency": "EUR"},
        "2026-12-03": {"cost": 3.0, "price_mean": 0.3, "currency": "EUR", "priced_hours": 24, "expected_hours": 24},
        "2026-12-04": {"cost": 1.0, "price_mean": 0.3, "currency": "EUR", "priced_hours": 9, "expected_hours": 24},
        "2026-12-05": {"cost": 5.0, "price_mean": 0.3, "currency": "EUR"}}}                                  # not counted yet
    saved = {**et.empty(), "through": "2026-12-04", "heat_cost": 99.0, "days_heat_cost": 4, "avoided_cost": 7.0,
             "days_avoided_cost": 4, "monetary_currency": {"heat_cost": None, "avoided_cost": None}}
    state = {es.TOTALS_KEY: saved, "price_cost_v1": ledger}

    class Db:
        async def async_get_model_state(self, key: str) -> Any:
            return state.get(key)

        async def async_set_model_state(self, key: str, value: Any) -> None:
            state[key] = value
    c = SimpleNamespace(db=Db(), energy_setup={"lines": {"import_price": {"number": 0.3}}})
    monkeypatch.setattr(es, "meters", lambda *_: {"heat_pump": None, "solar": [], "export": []})
    blocks = {d: {"reason": None, "saved_kwh": 10.0} for d in ("2026-12-01", "2026-12-02", "2026-12-04")}

    async def run() -> dict[str, Any]:
        return await es.async_update(hass, c, final=[], by_day={}, blocks=blocks, tz=TZ)
    first = await run()
    assert (first["heat_cost"], first["days_heat_cost"]) == (5.0, 2)
    assert (first["avoided_cost"], first["days_avoided_cost"]) == (2.0, 1)
    assert first["monetary_currency"] == {"heat_cost": "EUR", "avoided_cost": "EUR"}
    assert (await run())["heat_cost"] == 5.0                              # counted once
    hass.config.currency = "GBP"                                          # nothing proven in this currency
    state[es.TOTALS_KEY] = saved
    assert (await run())["monetary_currency"] == {"heat_cost": None, "avoided_cost": None}


async def test_a_currency_change_during_the_update_proves_nothing(hass: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    hass.config.currency = "EUR"
    saved = {**et.empty(), "through": "2026-12-04", "heat_cost": 9.0, "days_heat_cost": 1}

    class Db:
        async def async_get_model_state(self, key: str) -> Any:
            return saved if key == es.TOTALS_KEY else {"days": {"2026-12-02": {"cost": 2.0, "currency": "EUR"}}}

        async def async_set_model_state(self, key: str, value: Any) -> None:
            assert value["heat_cost"] == 9.0

    async def green(*_: Any) -> dict[str, Any]:
        hass.config.currency = "GBP"
        return {}
    monkeypatch.setattr(es, "_green_for_totals", green)
    monkeypatch.setattr(es, "meters", lambda *_: {"heat_pump": None, "solar": [], "export": []})
    c = SimpleNamespace(db=Db(), energy_setup={"lines": {}})
    res = await es.async_update(hass, c, final=[], by_day={}, blocks={}, tz=TZ)
    assert res["heat_cost"] == 9.0 and res["monetary_currency"] == {"heat_cost": None}


async def test_finished_clock_change_day_gets_its_hour_back(tmp_path: Path) -> None:
    from custom_components.daikin_cycle_ml.storage import report_builder as rb
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        for day in ("2026-10-24", "2026-10-25"):                          # only the 25-hour day is corrected
            await rp.upsert_days(conn, [
                (day, "heating", {"runtime_s": 54596, "runs": 2, "el_kwh": 10.0}, [], True),
                (day, "dhw", {"runtime_s": 6372, "runs": 0}, [], True),
                (day, pr.ALL, {"runtime_s": 60968, "runs": 2, "el_kwh": 10.0}, [], True)])
            await conn.execute("INSERT INTO daily_summary (day, mode, cycles, total_duration_s, updated_ts) VALUES "
                               "(?, 'heating', 2, 58196, 0), (?, 'dhw', 1, 6372, 0)", (day, day))
            await rp.upsert_period(conn, "day", day, pr.ALL, day, day, {"runtime_s": 60968}, True)
        await conn.commit()
        for _ in range(2):
            await rb.build_reports(db, today="2026-12-28", tz=TZ)
        rows = {(r["day"], r["mode"]): r["data"] for r in await rp.fetch_days(conn, "2026-10-24", "2026-10-25")}
        assert rows["2026-10-24", pr.ALL]["runtime_s"] == 60968
        whole = rows["2026-10-25", pr.ALL]
        assert whole["runtime_s"] == 64568 and whole["duty_pct"] == 71.7 and whole["run_mean_min"] == 538.1
        assert rows["2026-10-25", "heating"]["runtime_s"] == 58196 and rows["2026-10-25", "dhw"]["runtime_s"] == 6372
        week = (await rp.fetch_periods(conn, "week", ["2026-W43"], pr.ALL))[0]
        assert week["data"]["runtime_s"] == 60968 + 64568 if "runtime_s" in week["data"] else (
            week["data"]["runtime_h"] == pytest.approx((60968 + 64568) / 3600, abs=0.06))
        assert (await rp.fetch_periods(conn, "day", ["2026-10-25"], pr.ALL))[0]["data"]["runtime_h"] == pytest.approx(17.9, abs=0.05)
        assert await rr.sync_clock_days(conn, TZ) == []                   # nothing left to do
    finally:
        await db.async_close()
