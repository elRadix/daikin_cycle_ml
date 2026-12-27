"""#1839: heating before a cold spell with a fixed price: how far the plan looks, what it costs and who may use it."""
from __future__ import annotations

from typing import Any

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from custom_components.daikin_cycle_ml.engine import heat_load as hl
from custom_components.daikin_cycle_ml.engine.price_shift import tariff_basis
from homeassistant.core import HomeAssistant
from tests.test_639_savings import _with_history
from tests.test_652_plan_builder import NOON, _wire

H = 3600.0
# A heavy house: a slab that holds its heat, and a heat pump that suffers from the cold.
FIT = {"published": True, "ua_w_k": 150.0, "gains_w": 250.0, "pmin": {"a_kw": 2.5}, "t_out_range": [-5.0, 12.0]}
COOL = {"published": True, "capacity_kwh_k": 25.0}


def _plan(t: Any, ahead: int = 0, n: int = 6, **over: Any) -> dict[str, Any]:
    args: dict[str, Any] = {"fit": FIT, "cooldown": COOL, "room_c": 20.5, "target_c": 20.5,
                            "supply_c": lambda _: 33.0, "cop_at": lambda o: 5.5 if o > 0 else 3.0, "hp_max_kw": 3.0,
                            "max_heat_kw": None, "ahead": [((n + k) * H, 0.25, t(n + k)) for k in range(ahead)]} | over
    res = dp.house_plan(hours=[k * H for k in range(n)], now=0.0, price=[{"v": 0.25}] * n,
                        t_out=[{"v": t(k)} for k in range(n)], **args)
    assert res is not None and res["ok"]
    return res


def _cold_after(k: int) -> float:
    return 8.0 if k < 6 else -4.0


def test_cold_after_midnight_already_counts_this_evening() -> None:
    evening = _plan(_cold_after)                                   # the old plan stopped at midnight
    assert not evening["actions"] and evening["saving_cost"] == 0
    seen = _plan(_cold_after, ahead=24)
    assert [a["kind"] for a in seen["actions"]] == ["preheat"] and seen["saving_cost"] > 0
    assert len(seen["hp_plan"]) == len(seen["room_plan"]) == 6     # only this evening is shown
    assert seen["flat_cost"] == evening["flat_cost"] and seen["heating_cost"] > seen["flat_cost"] > seen["plan_cost"]
    assert max(r["v"] for r in seen["room_plan"]) <= 21.5
    # what tomorrow saves on its own is not a saving of this evening
    later = _plan(lambda k: 8.0 if k < 18 else -4.0, ahead=24)
    assert not later["actions"] and later["saving_cost"] == pytest.approx(0, abs=0.02)
    # an unknown hour this evening also ends the look ahead
    gap = dp.house_plan(hours=[k * H for k in range(6)], now=0.0, price=[{"v": 0.25}] * 6,
                        t_out=[{"v": 8.0}] * 5 + [{"v": None}], fit=FIT, cooldown=COOL, room_c=20.5, target_c=20.5,
                        supply_c=lambda _: 33.0, cop_at=None, hp_max_kw=3.0, max_heat_kw=None, ahead=[(6 * H, 0.25, -4.0)])
    assert gap is not None and len(gap["hp_plan"]) == 5


def test_a_defrost_shift_keeps_working_with_the_later_hours() -> None:
    risk = {k * H: 0.8 if k < 3 else 0.1 for k in range(6)}
    assert _plan(lambda _: 4.0, ahead=6, defrost_risk=risk)["ok"]


def test_more_heat_in_an_hour_costs_efficiency(monkeypatch: pytest.MonkeyPatch) -> None:
    load = (hl.loads(FIT, 20.5, [8.0], lambda _: 33.0) or [])[0]
    assert load.ref_kw == load.floor_kw == 2.5                     # below its minimum the compressor only runs shorter
    assert hl.cop_at(5.0, 1.0, load) == hl.cop_at(5.0, 2.5, load) == 5.0 > hl.cop_at(5.0, 5.0, load) > 3.5
    heat = hl.heat_cap(5.0, 2.0, load)                             # the power limit still holds at the lower COP
    assert heat < 10.0 and heat / hl.cop_at(5.0, heat, load) == pytest.approx(2.0, abs=0.01)
    assert hl.cop_at(5.0, 0.0, hl.Load(4.0, 2.0, 0.05)) == pytest.approx(5.0 / 0.9)    # less heat, cooler water
    assert hl.loads(FIT, 20.5, [8.0], lambda _: 21.0) is None      # nothing known about the emitters
    assert hl.loads({"ua_w_k": 150.0}, 20.5, [21.0], lambda _: 33.0) is None
    honest = _plan(_cold_after, ahead=24)
    monkeypatch.setattr(hl, "loads", lambda *_: None)
    assert _plan(_cold_after, ahead=24)["saving_cost"] > honest["saving_cost"] > 0


def test_a_cold_room_is_no_loss_of_the_plan() -> None:
    assert _plan(lambda _: 6.0, room_c=20.3)["saving_cost"] == 0   # was negative: the comparison started warm


def test_only_a_full_day_at_one_rate_is_a_fixed_price() -> None:
    day = [(k * H, 0.25) for k in range(24)] + [(24 * H, None)]
    assert pb.flat_price(day, 0.25, 5 * H)
    assert not pb.flat_price(day, 0.25, 24 * H)                    # the list has ended
    assert not pb.flat_price(day, 0.30, 5 * H)                     # another rate now
    assert not pb.flat_price(day, None, 5 * H)
    assert not pb.flat_price(day[:7] + [(7 * H, None)] + day[8:], 0.25, 5 * H)         # a gap
    assert not pb.flat_price([*day[:20], (20 * H, 0.31), (24 * H, None)], 0.25, 5 * H)  # a night rate
    assert not pb.flat_price([(0.0, 0.25), (8 * H, None)], 0.25, 5 * H)                # too short
    assert not pb.flat_price([], 0.25, 5 * H)                      # a sensor that lists nothing
    assert tariff_basis({"price_kind": "entity", "flat_price": True}) == "fixed"
    assert tariff_basis({"price_kind": "entity"}) == "entity" and tariff_basis({"price_kind": "dynamic"}) == "dynamic"


async def test_builder_marks_the_flat_sensor_and_looks_to_the_end_of_tomorrow(
        hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    c = await _with_history(hass)
    await _wire(hass, c, NOON, monkeypatch)
    seen: list[Any] = []
    plan = dp.house_plan
    monkeypatch.setattr(dp, "house_plan", lambda **kw: seen.append(kw) or plan(**kw))
    start = NOON - 12 * H

    async def entity(*_: Any) -> tuple[list[tuple[float, float]], str]:
        return [(start, 0.25)], "entity"
    listed = [(start + k * H, 0.25) for k in range(60)] + [(start + 60 * H, None)]
    monkeypatch.setattr(pb, "prices", entity)
    monkeypatch.setattr(pb, "published_prices", lambda *_: listed)
    monkeypatch.setattr(pb, "_live_entity_price", lambda *_: 0.25)
    res = await pb.async_refresh(hass, c, now=NOON)
    assert res["price_kind"] == "entity" and res["flat_price"] is True
    today, rolling = seen
    for kw in (today, rolling):
        ahead = kw["ahead"]
        assert ahead and ahead[0][0] == kw["hours"][-1] + H and ahead[-1][0] + H <= res["outlook"]["end"]
        assert all(b[0] - a[0] == H for a, b in zip(ahead, ahead[1:]))
    seen.clear()                                                   # weather for both days: the whole of tomorrow counts
    c._weather["rows"] = [{"ts": start + k * H, "t": 3.0, "cloud": 50.0} for k in range(72)]
    res = await pb.async_refresh(hass, c, now=NOON)
    assert seen[0]["ahead"][-1][0] + H == res["outlook"]["end"]
    seen.clear()
    monkeypatch.setattr(pb, "published_prices", lambda *_: [])     # only a rate for now: nothing is known ahead
    res = await pb.async_refresh(hass, c, now=NOON)
    assert "flat_price" not in res and seen[0]["ahead"] == []
