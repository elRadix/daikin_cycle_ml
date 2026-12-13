"""#643 PR 1: prices as you pay them.

- 15-minute prices (EU day-ahead markets since 2025-10): the hour's price
  is the time-weighted mean of its quarters, not its first quarter;
- the tariff formula (Configure -> Energy): import price = factor x the
  price sensor + adder, for a spot sensor without taxes or the supplier's
  mark-up; applied wherever the import price is read (day prices of the
  ledger, savings and green share; the plan's price curve; the hot-water
  price now), never to a fixed tariff.

The 15-minute list has the Nord Pool integration's documented shape
(``raw_today``: start / end / value); a list from a real install is
blocked-data (TE VERIFIEREN when a user with 15-min prices sends
diagnostics).
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import control_ledger as cl
from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from custom_components.daikin_cycle_ml.engine import energy_detect as ed
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from tests.test_639_savings import _now, _with_history

H = 3600.0
D0 = dt.datetime(2026, 12, 10, tzinfo=dt.UTC).timestamp()


def _quarters(day0: float) -> dict[str, Any]:
    """A Nord Pool ``raw_today`` with 15-min prices: 0.10 / 0.20 / 0.30 / 0.40 in every hour."""
    rows = []
    for q in range(96):
        s = dt.datetime.fromtimestamp(day0 + q * 900, dt.UTC)
        rows.append({"start": s.isoformat(), "end": (s + dt.timedelta(minutes=15)).isoformat(),
                     "value": 0.1 * (q % 4 + 1)})
    return {"raw_today": rows, "raw_tomorrow": []}


def test_quarter_prices_make_the_hour_mean() -> None:
    pts = ed.hourly_prices("nordpool", _quarters(D0))
    assert len(pts) == 96
    hours = [D0 + k * H for k in range(24)]
    row = dp.price_row(hours, pts)
    # the old row took the first quarter (0.10); the hour costs the mean of its four quarters
    assert [r["v"] for r in row] == [0.25] * 24
    assert dp.step_mean(pts, D0, D0 + 900) == pytest.approx(0.1)
    # an hour price stays the hour price; a price only from the middle of the hour counts from there
    assert dp.price_row([D0], [(D0, 0.3)])[0]["v"] == 0.3
    assert dp.price_row([D0], [(D0 + 1800, 0.2)])[0]["v"] == 0.2 and dp.price_row([D0], [])[0]["v"] is None


def test_tariff_formula() -> None:
    def coord(**opts: Any) -> SimpleNamespace:
        return SimpleNamespace(energy_setup={"lines": {"import_price": {"entity": "sensor.spot"}}}, options=opts)
    assert cl.price_source(coord()) == {"kind": "entity", "entity": "sensor.spot"}           # 1 x price + 0: no formula
    assert cl.price_source(coord(price_factor=1.0, price_adder=0.0)) == {"kind": "entity", "entity": "sensor.spot"}
    src = cl.price_source(coord(price_factor=1.06, price_adder=0.15))
    assert src is not None and src["formula"] == {"a": 1.06, "b": 0.15}
    assert cl.tariff(src, 0.10) == pytest.approx(0.256) and cl.tariff(src, None) is None
    assert cl.price_source(coord(price_adder=0.12))["formula"] == {"a": 1.0, "b": 0.12}
    assert cl.price_source(coord(price_factor=True))["kind"] == "entity"                    # not a number
    assert "formula" not in cl.price_source(coord(price_factor=True))
    # a fixed tariff is the price you pay: no formula
    fixed = SimpleNamespace(energy_setup={"lines": {"import_price": {"number": 0.3}}}, options={"price_factor": 2.0})
    assert cl.price_source(fixed) == {"kind": "fixed", "number": 0.3} and cl.tariff(cl.price_source(fixed), 0.3) == 0.3


async def test_formula_where_prices_are_read(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    now = _now()
    c.energy_setup = {"lines": {"import_price": {"entity": "sensor.spot"}}}
    c.options = {**c.options, "price_factor": 2.0, "price_adder": 0.1}
    # the plan's price curve: a provider list with quarters, each as you pay it
    reg = er.async_get(hass).async_get_or_create("sensor", "nordpool", "spot_1", suggested_object_id="spot")
    day0 = now - now % 86400.0
    hass.states.async_set(reg.entity_id, "0.1", _quarters(day0))
    c.energy_setup = {"lines": {"import_price": {"entity": reg.entity_id}}}
    pts, kind = await pb.prices(hass, c, now)
    assert kind == "dynamic" and pts[0][1] == pytest.approx(0.3) and pts[1][1] == pytest.approx(0.5)
    # the price now for hot water
    assert du._price(hass, c) == pytest.approx(0.3)
    # the day prices of the ledger / savings / green share: the day's mean as you pay it

    async def points(hass: HomeAssistant, entity: str, start: float) -> list[tuple[float, float]]:
        return [(start - H, 0.2)]
    monkeypatch.setattr(cl, "_points", points)
    tz = dt.UTC
    day = dt.datetime.fromtimestamp(now, tz).date().isoformat()
    assert (await cl.day_prices(hass, cl.price_source(c), [day], tz))[day] == pytest.approx(0.5)


def test_negative_prices_still_mark_cheap_hours() -> None:
    """M7.5: on a spot-price day whose mean is zero or negative the cheap
    hours were not marked (span / mean needs a positive mean), so the
    cheap-hours pre-heat saw nothing on the cheapest days."""
    from custom_components.daikin_cycle_ml.engine import day_plan as dp
    hours = [3600.0 * i for i in range(6)]
    prices = [(h, v) for h, v in zip(hours, (0.05, -0.02, -0.10, -0.08, 0.01, 0.06), strict=True)]
    levels = [r["level"] for r in dp.price_row(hours, prices)]
    assert levels == ["expensive", "normal", "cheap", "cheap", "expensive", "expensive"]   # thirds of -0.10..0.06
    flat = [(h, -0.01) for h in hours]                       # no spread: no levels
    assert {r["level"] for r in dp.price_row(hours, flat)} == {None}
