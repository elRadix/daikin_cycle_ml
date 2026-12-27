"""#643 PR 2: what the heat pump's electricity cost, hour by hour, and
what the same kWh would have cost at the usual times.

Engine (``engine/price_cost.py``): the usual hourly shape, a day's cost,
the counterfactual at that shape, the cheapest-quarter share, periods.
In Home Assistant: the savings refresh (every 6 h) prices the fixture's
finalised days of the real integration (daily_stats from test_639) with
the heat pump meter's hourly statistics and the price entity's recorded
states through the tariff formula (#643 PR 1); ``heat_cost_total``
carries it as ``tariff`` (not recorded, R401).
"""
from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import control_ledger as cl
from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import price_cost_tracker as pct
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml.engine import price_cost as pc
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests.test_639_savings import _now, _with_history
from tests.test_1489_avoided_cost_retry import _audited_history, _event, _registered_price
from custom_components.daikin_cycle_ml import fixed_tariff, plan_builder

H = 3600.0
DAY0 = dt.datetime(2026, 12, 10, tzinfo=dt.UTC).timestamp()


def _hours(kwh: Any, price: Any) -> dict[float, tuple[int, float | None, float | None]]:
    return {DAY0 + k * H: (k, kwh(k), price(k)) for k in range(24)}


def night(k: int) -> float:
    return 0.10 if k < 6 else 0.30


def test_usual_shape_and_day_cost() -> None:
    flat = {h: 0.5 for h in range(24)}
    assert pc.profile([flat] * 6) is None                           # below 7 usable days
    assert pc.profile([flat] * 6 + [{0: 0.1}]) is None              # a near-idle day does not count
    usual = pc.profile([flat] * 7)
    assert usual is not None and usual[0] == pytest.approx(1 / 24)
    # the day ran harder in the cheap night: 6 h x 1.0 + 18 h x 0.25 = 10.5 kWh
    day = pc.day_item("2026-12-10", _hours(lambda k: 1.0 if k < 6 else 0.25, night),
                      heat_kwh=42.0, usual=usual, fixed=False)
    cost = 6 * 1.0 * 0.10 + 18 * 0.25 * 0.30                         # 0.60 + 1.35 = 1.95
    normal = 10.5 * (6 * 0.10 + 18 * 0.30) / 24                        # the same kWh spread flat: 2.625
    assert day["kwh"] == 10.5 and day["cost"] == pytest.approx(cost) and day["normal_cost"] == pytest.approx(normal)
    assert day["saved"] == pytest.approx(normal - cost) and day["reason"] is None
    assert day["eur_per_kwh_heat"] == pytest.approx(cost / 42.0, abs=1e-4)
    assert day["price_paid"] == pytest.approx(cost / 10.5, abs=1e-4) and day["price_mean"] == pytest.approx(0.25)
    # the cheapest quarter of the hours (6 of 24 at 0.10) bought 6 of the 10.5 kWh
    assert day["cheap_share"] == pytest.approx(6 / 10.5, abs=1e-3)
    # reasons
    gaps = pc.day_item("d", _hours(lambda k: 0.5 if k < 10 else None, night), heat_kwh=None, usual=usual, fixed=False)
    assert gaps["reason"] == "no_data" and "cost" not in gaps
    idle = pc.day_item("d", _hours(lambda k: 0.0, night), heat_kwh=0, usual=usual, fixed=False)
    assert idle["reason"] == "idle" and idle["cost"] == 0.0 and idle["price_paid"] is None and idle["eur_per_kwh_heat"] is None
    fixed = pc.day_item("d", _hours(lambda k: 0.5, lambda k: 0.3), heat_kwh=True, usual=usual, fixed=True)
    assert fixed["reason"] == "flat_price" and fixed["cost"] == pytest.approx(3.6) and fixed["heat_kwh"] is None
    flat_p = pc.day_item("d", _hours(lambda k: 0.5, lambda k: 0.3), heat_kwh=None, usual=usual, fixed=False)
    assert flat_p["reason"] == "flat_price" and flat_p["saved"] is None
    assert pc.day_item("d", _hours(lambda k: 0.5, lambda k: 0.0), heat_kwh=None, usual=usual, fixed=False)["reason"] == "flat_price"
    young = pc.day_item("d", _hours(lambda k: 0.5, night), heat_kwh=None, usual=None, fixed=False)
    assert young["reason"] == "no_profile" and young["cheap_share"] == 0.25 and young["saved"] is None
    nowhere = pc.day_item("d", _hours(lambda k: 0.5, night), heat_kwh=None, usual={h: 0.0 for h in range(24)}, fixed=False)
    assert nowhere["reason"] == "no_profile"
    # a period: sums, the saving over the days that have one, cheap share weighted by kWh
    agg = pc.aggregate([day, young, gaps, fixed])
    assert agg["days"] == 3 and agg["days_saved"] == 1 and agg["saved"] == pytest.approx(round(normal - cost, 2))
    assert agg["kwh"] == pytest.approx(10.5 + 12 + 12) and agg["eur_per_kwh_heat"] == pytest.approx(cost / 42.0, abs=1e-4)
    assert agg["cheap_share"] == pytest.approx((6 + 3) / 22.5, abs=1e-3)
    assert pc.aggregate([]) == {"days": 0, "days_partial": 0, "kwh": 0.0, "cost": 0.0, "price_paid": None, "eur_per_kwh_heat": None,
                                "days_saved": 0, "normal_cost": None, "saved": None, "cheap_share": None}


def _wire(c: Any, monkeypatch: pytest.MonkeyPatch, *, legacy_adder: bool = False) -> Any:
    """The explicitly denominated all-in price (0.10 night, 0.30 day) and the
    heat pump meter (flat 0.5 kWh, the last final day shifted to the night)."""
    now = _now()
    c.hass.config.currency = "EUR"
    entity = _registered_price(c.hass)
    c.energy_setup = {"lines": {"import_price": {"status": "found", "entity": entity.entity_id}}}
    # The legacy extra charge retains its raw arithmetic but has no separately
    # established denomination. The ordinary fixture instead supplies genuine
    # all-in EUR quotes as independent Recorder observations.
    c.options = {**c.options, "price_factor": 1.0, "price_adder": 0.1 if legacy_adder else 0.0}
    tz = dt_util.get_default_time_zone()                      # Home Assistant's days, not the container's
    last = dt.datetime.fromtimestamp(now, tz).date()

    def local_hour(h: float) -> int:
        return dt.datetime.fromtimestamp(h, tz).hour

    def rate(h: float) -> float:
        return (0.0 if local_hour(h) < 6 else 0.2) if legacy_adder else (0.1 if local_hour(h) < 6 else 0.3)

    quote_start = int((now - 90 * 86400) // H) * int(H)
    quotes = [_event(h, rate(h)) for h in range(quote_start, int(now + 86400), int(H))]
    _audited_history(c.hass, monkeypatch, quotes)

    async def hourly(hass: HomeAssistant, ids: list[str], start: dt.datetime,
                     end: dt.datetime) -> dict[str, dict[float, float]]:
        out: dict[float, float] = {}
        h = start.timestamp()
        while h < end.timestamp():                     # the usual days flat, the last final day in the night
            shifted = dt.datetime.fromtimestamp(h, tz).date() == last - dt.timedelta(days=2)   # the last final day
            out[h] = (1.0 if local_hour(h) < 6 else 0.25) if shifted else 0.5
            h += H
        return {ids[0]: out}
    monkeypatch.setattr(es, "_hourly", hourly)

    async def points(hass: HomeAssistant, entity: str, start: float) -> list[tuple[float, float]]:
        pts, h = [], start - 2 * H
        while h < now + 86400.0:                       # spot 0.00 in the night, 0.20 by day (the state history)
            pts.append((h, rate(h)))
            h += H
        return pts
    monkeypatch.setattr(cl, "_points", points)
    monkeypatch.setattr(plan_builder, "_points", points)
    return points


async def test_cost_in_home_assistant(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    now = _now()
    last = dt.datetime.fromtimestamp(now, dt_util.get_default_time_zone()).date()
    points = _wire(c, monkeypatch)
    await st.async_refresh(hass, c, now=now)
    res = c.price_cost
    y = res["yesterday"]
    assert res["reason"] is None and "formula" not in res["price"] and y is not None
    assert res["currency"] == "EUR" and res["currency_status"] == "confirmed" and y["currency"] == "EUR"
    assert y["day"] == (last - dt.timedelta(days=2)).isoformat() and y["kwh"] == 10.5
    assert y["cost"] == pytest.approx(6 * 1.0 * 0.1 + 18 * 0.25 * 0.3)
    assert y["normal_cost"] == pytest.approx(10.5 * (6 * 0.1 + 18 * 0.3) / 24) and y["saved"] > 0
    assert y["heat_kwh"] and y["eur_per_kwh_heat"] == pytest.approx(y["cost"] / y["heat_kwh"], abs=1e-4)   # th_kwh of the day
    month = res["periods"]["month"]
    assert month["days"] >= 1 and month["saved"] == pytest.approx(y["saved"], abs=0.01) and month["days_saved"] >= 1
    assert set(res["periods"]) == {"week", "month", "year"} and len(res["days"]) <= pct.RECENT_DAYS
    assert res["months"][-1] == {"key": month["key"], "cost": month["cost"], "kwh": month["kwh"]}   # #1828: the month bars
    assert len(res["months"]) <= pct.MONTHS
    # stored: a second refresh prices nothing again
    calls: list[int] = []
    monkeypatch.setattr(cl, "_points", lambda *a: calls.append(1) or points(*a))
    await st.async_refresh(hass, c, now=now)
    assert calls == [] and c.price_cost["yesterday"] == y
    # the sensor and diagnostics
    spec = {d["key"]: d for d in sensor.SENSOR_DEFS}["heat_cost_total"]
    assert spec["attr_fn"](None, c)["tariff"] is c.price_cost
    assert "heat_cost_total" in sensor.LARGE_ATTR_SENSORS and "tariff" in sensor.DaikinCycleMLLargeSensor._unrecorded_attributes
    diag = pct.diagnostics(c)
    assert diag is not None and "days" not in diag and "months" not in diag and diag["n_days"] == len(c.price_cost["days"])


async def test_unverified_price_adder_preserves_ledger_but_not_money_display(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    _wire(c, monkeypatch, legacy_adder=True)
    await st.async_refresh(hass, c, now=_now())
    projected = c.price_cost["yesterday"]
    raw = (await c.db.async_get_model_state(pct.STATE_KEY))["days"][projected["day"]]
    assert c.price_cost["price"]["formula"] == {"a": 1.0, "b": 0.1}
    assert raw["cost"] == pytest.approx(1.95)
    assert projected["currency_status"] == "unverified"
    month = c.price_cost["periods"]["month"]
    assert "cost" not in projected and month["cost"] is None
    # #1855: the electricity does not depend on a proven currency
    assert month["days"] == 0 and month["days_all"] >= 1 and month["kwh_all"] > 0


async def test_without_price_meter_or_days(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    tz = dt.UTC
    c.energy_setup = {"lines": {}}
    assert await pct.async_update(hass, c, final=[], by_day={}, tz=tz) == {"reason": "no_price"}
    hass.config.currency = "EUR"
    selected = {"source_type": "ha_energy_fixed", "statistic_id": "sensor.grid_import", "number": 0.25}
    confirmed = fixed_tariff.confirmation(selected, "EUR", DAY0 - H)
    c.energy_setup = {"lines": {"import_price": {"number": 0.25,
                                                "price_evidence": fixed_tariff.evidence(selected, confirmed, "EUR")}}}
    monkeypatch.setattr(es, "meters", lambda hass, coordinator: {"heat_pump": None})
    assert (await pct.async_update(hass, c, final=[], by_day={}, tz=tz))["reason"] == "no_meter"
    monkeypatch.setattr(es, "meters", lambda hass, coordinator: {"heat_pump": "sensor.hp"})

    async def hourly(hass: HomeAssistant, ids: list[str], start: dt.datetime, end: dt.datetime) -> dict[str, Any]:
        return {ids[0]: {DAY0 + k * H: 0.5 for k in range(24)}}
    monkeypatch.setattr(es, "_hourly", hourly)
    # a fixed tariff: the cost, no counterfactual; no final day yet: no periods
    res = await pct.async_update(hass, c, final=["2026-12-10"], by_day={}, tz=tz)
    assert res["yesterday"]["reason"] == "flat_price" and res["yesterday"]["cost"] == pytest.approx(3.0)
    assert res["yesterday"]["currency"] == "EUR"
    assert (await pct.async_update(hass, c, final=[], by_day={}, tz=tz))["periods"] == {}
    # a price entity without recorded states: no hours priced
    c.energy_setup = {"lines": {"import_price": {"entity": "sensor.spot"}}}

    async def none(hass: HomeAssistant, entity: str, start: float) -> list[tuple[float, float]]:
        return []
    monkeypatch.setattr(cl, "_points", none)
    res = await pct.async_update(hass, c, final=["2026-12-11"], by_day={}, tz=tz, exclude={"2026-12-10"})
    assert res["yesterday"]["reason"] == "no_data"
    c.price_cost = None
    assert pct.diagnostics(c) is None


async def test_cost_on_the_planner_card(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """The Planner card's Today tab (1.4.0) reads heat_cost_total's tariff
    from the real integration's states, in every language (R402)."""
    from tests import test_652_planner_card as card
    base = await card._states(hass, monkeypatch, before=lambda c: _wire(c, monkeypatch))
    out = card._node({lang: {**base, "lang": lang} for lang in card.LANGS})
    for k in card.LANGS:
        assert set(out["i18n"][k]["cost"]) == set(out["i18n"]["en"]["cost"]), k
    en = card._text(out["cases"]["en"]["html"]["today"])
    assert "On December 4 the heat pump used 10.5 kWh for €1.95 (€0.186 per kWh)." in en
    assert "per kWh of heat" in en and "€0.68 saved by running at cheaper hours" in en and "57 % of it" in en and "(4 days compared)" in en
    assert 'data-cost="saved"' in out["cases"]["en"]["html"]["today"]
    for lang, word in (("nl", "Op 4 december verbruikte de warmtepomp"), ("fr", "Le 4 décembre, la pompe à chaleur"),
                       ("it", "Il 4 dicembre la pompa di calore")):
        assert word in card._text(out["cases"][lang]["html"]["today"]), lang
    # more than usual, without a heat meter or a month: the lines that remain
    hid = next(k for k, v in base["entities"].items() if v["translation_key"] == "heat_cost_total")
    t = base["states"][hid]["attributes"]["tariff"]
    t["yesterday"] = {**t["yesterday"], "day": "?", "saved": -0.4, "eur_per_kwh_heat": None, "cheap_share": None, "price_paid": None}
    t["periods"]["month"] = {**t["periods"]["month"], "saved": -0.4}
    lost = card._node({"lost": {**base, "lang": "en"}})["cases"]["lost"]["html"]["today"]
    assert "On ? the heat pump" in card._text(lost) and "€0.40 more than usual" in card._text(lost) and "(— per kWh)" in card._text(lost)
    assert "per kWh of heat" not in lost and "more than at the usual hours" in lost and 'data-cost="lost"' in lost
    t["yesterday"]["saved"] = None
    t["periods"]["month"] = {"cost": 1.0, "days": 3, "saved": None}
    flat = card._node({"flat": {**base, "lang": "en"}})["cases"]["flat"]["html"]["today"]
    assert 'data-cost="none"' in flat and "This month: €1.00 over 3 days." in card._text(flat)
    t["periods"] = {}
    assert "This month" not in card._node({"y": {**base, "lang": "en"}})["cases"]["y"]["html"]["today"]
    t["yesterday"] = None
    t["periods"] = {"month": {"cost": 1.0, "days": 3, "saved": None}}
    monthly = card._node({"n": {**base, "lang": "en"}})["cases"]["n"]["html"]["today"]
    assert 'data-cost="none"' in monthly and "This month: €1.00 over 3 days." in card._text(monthly)
    assert 'class="cb"' not in monthly
    t["periods"] = {}
    assert "data-cost" not in card._node({"n": {**base, "lang": "en"}})["cases"]["n"]["html"]["today"]


async def test_cost_on_the_planner_card_in_chromium(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """The card element with the cost line: phone and desktop fit, no errors (R402)."""
    import json
    import subprocess

    from tests import test_652_planner_card as card
    if not card._playwright():
        pytest.skip("playwright (node) not installed")
    base = await card._states(hass, monkeypatch, before=lambda c: _wire(c, monkeypatch))
    resp = {lang: await hass.services.async_call(card.DOMAIN, "get_card_setup", {"card": "planner", "language": lang},
                                                 blocking=True, return_response=True) for lang in ("en", "nl")}
    shots = card.SHOTS / "cost"
    shots.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["node", "-e", card.BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps({"files": [str(card.FRONT / f) for f in card.FILES],
                                            "setup": str(card.FRONT / "dcm-setup.js"), "base": base, "clock": card._clock(base),
                                            "resp": json.loads(json.dumps(resp, default=str)), "shots": str(shots)}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for name in ("phone", "desktop"):
        assert out[name]["errors"] == [] and all(out[name]["fits"].values()), (name, out[name])
    assert (shots / "phone-today.png").exists()
