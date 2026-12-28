"""#652 phase 1: the control ledger (savings per blueprint and day)."""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml import control_ledger as cl
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml.engine import control_savings as cs
from custom_components.daikin_cycle_ml.storage import control_savings_store as store
from homeassistant.core import HomeAssistant
from tests.test_639_savings import _now, _with_history
from tools.ingest_db import load

OLD_DB = Path(__file__).parent / "fixtures" / "db" / "epra12eav3_20261206.sql.gz"
UTC = dt.UTC
D0 = dt.datetime(2026, 12, 1, tzinfo=UTC).timestamp()
H = 3600.0


def _trim(*acts: tuple[float, float, str | None]) -> dict[str, Any]:
    return {"blueprint": "damped_lwt_comfort_trim", "role": "lwt_offset", "first_write_ts": acts[0][0],
            "last_ts": acts[-1][0] + 2 * H,
            "actions": [{"ts": t, "kind": "step", "new": v, **({"source": s} if s else {})} for t, v, s in acts]}


def test_mean_value_and_carnot() -> None:
    acts = [{"ts": D0 - H, "kind": "step", "new": -1.0}, {"ts": D0 + 12 * H, "kind": "step", "new": -3.0},
            {"ts": D0 + 13 * H, "kind": "advice", "new": 9.0}, {"ts": D0 + 14 * H, "kind": "step", "new": "x"}]
    assert cs.mean_value(acts, D0, D0 + 24 * H) == pytest.approx(-2.0)
    assert cs.mean_value(acts[1:2], D0, D0 + 24 * H) == pytest.approx(-1.5)   # 0 before the first write
    assert cs.mean_value(acts, D0 - 30 * H, D0 - 6 * H) is None             # nothing written yet
    assert cs.mean_value([], D0, D0 + 1) is None
    gain = cs.carnot_gain(10.0, 35.0, 5.0, -2.0)                              # 2 K cooler water
    assert gain is not None and 0.5 < gain < 0.8                             # ~6 % of 10 kWh
    assert cs.carnot_gain(10.0, 35.0, 5.0, 2.0) < 0                          # warmer water: a loss
    assert cs.carnot_gain(10.0, 8.0, 5.0, 0.0) is None                       # no lift


def test_day_rows_modelled_measured_and_shared() -> None:
    trim = _trim((D0 - H, -2.0, "advice"), (D0 + 6 * H, -2.0, "advice"))
    trim["last_ts"] = D0 + 30 * H
    guard = {"blueprint": "mild_weather_turnover_guard", "role": "turnover_guard",
             "first_write_ts": D0 - 5 * H, "last_ts": D0 + 30 * H,
             "actions": [{"ts": D0 + 3 * H, "kind": "stop"}, {"ts": D0 + 4 * H, "kind": "notify"}]}
    room = {"blueprint": "room_temp_climate_start_stop", "role": "start_stop",
            "first_write_ts": D0 + 12 * H, "last_ts": D0 + 30 * H, "actions": []}
    block = {"reason": None, "saved_kwh": 2.0}
    rows = cs.day_rows("2026-12-01", {"a.trim": trim, "b.guard": guard, "c.room": room, "d.idle": {"last_ts": D0}},
                       block=block, heating={"el_kwh": 10.0, "lwt_mean": 35.0}, t_out=5.0, price=0.3,
                       now=D0 + 40 * H, tz=UTC)
    by = {r["controller"]: r for r in rows}
    assert set(by) == {"a.trim", "b.guard", "c.room"}                        # never written: no row
    t = by["a.trim"]
    assert t["method"] == "modelled" and t["offset_k"] == -2.0 and t["followed"] == 1 and t["actions"] == 1
    rest = (2.0 * 1.0 - t["kwh_delta"]) / 2
    assert by["b.guard"]["method"] == "shared" and by["b.guard"]["kwh_delta"] == pytest.approx(rest, abs=1e-3)
    assert by["b.guard"]["actions"] == 1 and by["c.room"]["share"] == 0.5
    assert by["c.room"]["cost_delta"] == pytest.approx(by["c.room"]["kwh_delta"] * 0.3, abs=1e-3)
    solo = cs.day_rows("2026-12-01", {"b.guard": guard}, block=block, heating=None, t_out=None,
                       price=None, now=D0 + 40 * H, tz=UTC)[0]
    assert solo["method"] == "measured" and solo["kwh_delta"] == 2.0 and solo["cost_delta"] is None


def test_day_rows_without_judgement() -> None:
    trim = _trim((D0 + H, -1.0, None))
    nothing = cs.day_rows("2026-12-01", {"t": trim}, block=None, heating={"el_kwh": 0.0}, t_out=5.0,
                          price=0.3, now=D0 + 40 * H, tz=UTC)[0]
    assert nothing["method"] == "none" and nothing["reason"] == "no_heating" and nothing["cost_delta"] is None
    no_off = cs.day_rows("2026-12-01", {"t": {**trim, "actions": []}}, block=None, heating=None, t_out=None,
                         price=None, now=D0 + 40 * H, tz=UTC)[0]
    assert no_off["reason"] == "no_offset"
    guard = {"role": "turnover_guard", "first_write_ts": D0, "last_ts": D0 + 2 * H}
    for block, why in ((None, "no_baseline"), ({"reason": "out_of_range"}, "out_of_range")):
        r = cs.day_rows("2026-12-01", {"g": guard}, block=block, heating=None, t_out=None, price=None,
                        now=D0 + 40 * H, tz=UTC)[0]
        assert r["reason"] == why and r["kwh_delta"] is None and r["role"] == "turnover_guard"


def test_aggregate() -> None:
    rows = [{"kwh_delta": 1.0, "cost_delta": 0.3, "actions": 2, "followed": 1, "method": "modelled"}] * 15
    agg = cs.aggregate(rows + [{"kwh_delta": None, "method": "none"}])
    assert agg["days"] == 16 and agg["days_judged"] == 15 and agg["kwh_delta"] == 15.0
    assert agg["cost_delta"] == 4.5 and agg["actions"] == 30 and agg["confidence"] == "medium"
    assert cs.aggregate(rows * 2)["confidence"] == "high"
    empty = cs.aggregate([])
    assert empty["kwh_delta"] is None and empty["cost_delta"] is None and empty["confidence"] == "low"


async def test_migration_v37_on_an_old_database(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    load(OLD_DB, path).close()
    async with aiosqlite.connect(path) as conn:
        assert await store.migrate_v37(conn) is True                   # the table was missing
        assert await store.migrate_v37(conn) is False                  # idempotent
        assert await store.upsert(conn, []) == 0
        row = {"day": "2026-12-01", "controller": "a", "blueprint": "b", "role": "lwt_offset",
               "kwh_delta": 1.5, "cost_delta": None, "method": "modelled", "confidence": "low",
               "actions": 2, "followed": 1, "share": 1.0, "offset_k": -2.0}
        assert await store.upsert(conn, [row, {**row, "day": "2026-12-02"}]) == 2
        got = await store.fetch(conn, "2026-12-02", "2026-12-31")
        assert got == [{**row, "day": "2026-12-02"}]
        assert await store.days(conn) == {"2026-12-01", "2026-12-02"}
        assert await store.stats(conn) == {"rows": 2, "first_day": "2026-12-01", "last_day": "2026-12-02",
                                           "controllers": 1}


def test_price_source_and_mean() -> None:
    lines = lambda line: SimpleNamespace(energy_setup={"lines": {"import_price": line}})  # noqa: E731
    assert cl.price_source(lines({"status": "found", "number": 0.25})) == {"kind": "fixed", "number": 0.25}
    assert cl.price_source(lines({"status": "found", "entity": "sensor.p"})) == {"kind": "entity", "entity": "sensor.p"}
    assert cl.price_source(lines({"status": "missing"})) is None and cl.price_source(SimpleNamespace()) is None
    pts = [(D0 - H, 0.2), (D0 + 12 * H, 0.4), (D0 + 30 * H, 9.0)]
    assert cl.mean_over(pts, D0, D0 + 24 * H) == pytest.approx(0.3)
    assert cl.mean_over(pts[1:2], D0, D0 + 24 * H) == pytest.approx(0.4)   # from the first value
    assert cl.mean_over(pts, D0 - 9 * H, D0 - 5 * H) is None


async def test_ledger_in_home_assistant(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    conn = c.db._require()
    t0 = time.mktime(time.strptime("2026-11-28 09", "%Y-%m-%d %H"))
    t1 = time.mktime(time.strptime("2026-12-02 09", "%Y-%m-%d %H"))
    c.control.state["controllers"] = {
        "automation.trim": {"blueprint": "damped_lwt_comfort_trim", "role": "lwt_offset",
                            "first_write_ts": t0, "last_ts": _now(),
                            "actions": [{"ts": t0, "kind": "step", "new": -1.0, "source": "advice"}]},
        "automation.guard": {"blueprint": "mild_weather_turnover_guard", "role": "turnover_guard",
                             "first_write_ts": t1, "last_ts": _now(), "actions": []}}
    from tests.test_1489_avoided_cost_retry import _audited_history, _event, _registered_price

    hass.config.currency = "EUR"
    ent = _registered_price(hass)
    c.energy_setup = {"lines": {"import_price": {"status": "found", "entity": ent.entity_id}}}
    # Declare the rate, currency, and each actual interval separately.
    lo = int((_now() - 90 * 86400) // H) * int(H)
    _audited_history(hass, monkeypatch, [_event(h, .30) for h in range(lo, int(_now() + H), int(H))])

    async def points(hass: HomeAssistant, entity: str, start: float) -> list[tuple[float, float]]:
        return [(start, 0.30)]
    monkeypatch.setattr(cl, "_points", points)
    res = await st.async_refresh(hass, c, now=_now())
    ctrls = res["controllers"]
    trim = ctrls["automation.trim"]
    assert trim["role"] == "lwt_offset" and trim["first_day"] == "2026-11-28"
    assert trim["total"]["methods"] == ["modelled"] and trim["total"]["kwh_delta"] > 0
    assert trim["total"]["cost_delta"] == pytest.approx(trim["total"]["kwh_delta"] * 0.3, abs=0.05)
    assert ctrls["automation.guard"]["first_day"] == "2026-12-02" and res["ledger"]["price"]["kind"] == "entity"
    rows = await store.fetch(conn, "2026-11-01", "2026-12-31")
    assert {r["day"] for r in rows} >= {"2026-11-28", "2026-12-04"} and "2026-12-05" not in {r["day"] for r in rows}
    # a second refresh rewrites only the recent days and keeps the rest
    c.energy_setup = {"lines": {"import_price": {"status": "found", "number": 0.25}}}
    again = await st.async_refresh(hass, c, now=_now())
    assert again["ledger"]["rows_written"] == 0 and again["ledger"]["price"] == {"kind": "fixed", "number": 0.25}
    # The unconfirmed replacement tariff must not reprice the already
    # denominated days or invent a new denomination.
    assert await store.fetch(conn, "2026-11-01", "2026-12-31") == rows
    assert again["controllers"]["automation.trim"]["total"]["cost_delta"] == trim["total"]["cost_delta"]
    # #1885: after a change of the formula the old days are worked out once more, at their own price
    old = [r for r in rows if r["day"] < "2026-12-01" and r["kwh_delta"] is not None]
    assert old
    gone = {**old[0], "controller": "automation.gone", "kwh_delta": 7.0}       # no longer reports: stays as it is
    fuller = {**old[-1], "actions": 9, "kwh_delta": 8.0}                       # its actions are no longer kept: stays too
    monkeypatch.setattr(cl, "RECOMPUTE_DAYS", 0)
    await store.upsert(conn, [{**r, "kwh_delta": 99.0} for r in old[1:-1]]
                       + [{**old[0], "kwh_delta": 99.0, "price": None, "currency": None, "cost_delta": None}, gone, fuller])
    assert (await st.async_refresh(hass, c, now=_now()))["ledger"]["rows_written"] == 0
    await c.db.async_set_model_state(cl.REVISION_KEY, {"revision": cl.REVISION - 1})
    assert (await st.async_refresh(hass, c, now=_now()))["ledger"]["rows_written"] > 0
    after = {(r["day"], r["controller"]): r for r in await store.fetch(conn, "2026-11-01", "2026-12-31")}
    assert after.pop((gone["day"], gone["controller"]))["kwh_delta"] == 7.0
    assert after[(fuller["day"], fuller["controller"])]["kwh_delta"] == 8.0
    bare = after[(old[0]["day"], old[0]["controller"])]                         # had no price: gets the one known now
    assert bare["kwh_delta"] == old[0]["kwh_delta"] and bare["price"] == 0.25
    assert [r for r in rows if r not in (old[0], old[-1])] == [r for r in after.values() if r["day"] not in (old[0]["day"], old[-1]["day"])
                                                               or r["controller"] != old[0]["controller"]]
    await conn.execute("DELETE FROM control_savings WHERE controller = 'automation.gone'")
    diag = await st.diagnostics(c)
    assert diag["ledger"]["rows"] == len(rows)


async def test_ledger_without_controllers_or_recorder(hass: HomeAssistant) -> None:
    c = await _with_history(hass)
    res = await st.async_refresh(hass, c, now=_now())
    assert res["controllers"] == {} and res["ledger"]["rows_written"] == 0
    assert await cl._points(hass, "sensor.price", 0.0) == []               # no recorder in this test


async def test_price_points_from_the_recorder(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """Negative dynamic prices are kept (the tank reader drops values below -20)."""
    from homeassistant.components.recorder import history
    from homeassistant.helpers import recorder as rec

    def changes(*args: Any) -> dict[str, list[Any]]:
        when = SimpleNamespace(timestamp=lambda: 100.0)
        return {args[3]: [SimpleNamespace(state=v, last_updated=when) for v in ("0.21", "unknown", "-0.05")]}

    class Inst:
        async def async_add_executor_job(self, fn: Any) -> Any:
            return fn()

    monkeypatch.setattr(history, "state_changes_during_period", changes)
    monkeypatch.setattr(rec, "get_instance", lambda h: Inst())
    hass.config.components.add("recorder")
    assert await cl._points(hass, "sensor.price", 0.0) == [(100.0, 0.21), (100.0, None), (100.0, -0.05)]
