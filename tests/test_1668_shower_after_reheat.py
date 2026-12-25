"""#1668: the first shower after a full reheat gets its own share of the heat.

Real readings: on these evenings two showers followed each other. The sensor sits
halfway up, so the first moved it 1 to 2 K and the second 10 to 30 K.
"""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from tests.test_1614_tank_stock import LITRES, runs, samples


def _sized() -> tuple[list[dict], float]:
    series = samples()
    found = tank.draws(series, LITRES)
    loss = tank.standing_loss(series, found)
    assert loss
    return balance.reconcile(found, series, runs(), LITRES, tank.kwh(loss["k_per_h"], LITRES) * 24), loss["k_per_h"]


def test_the_first_of_two_evening_showers_is_no_hand_wash() -> None:
    sized = [d for d in _sized()[0] if d.get("measured") and not d.get("small")]
    pairs = [(a, b) for a, b in zip(sized, sized[1:], strict=False)
             if 1 <= a["k"] < 3 and b["k"] >= 9 and b["ts"] - a["end_ts"] < 3 * 3600]
    assert len(pairs) >= 5
    litres = sorted(first["litres_40"] for first, _ in pairs)    # before: 9 to 34 l, half of them under 14
    assert 20 <= litres[0] and 50 <= litres[len(litres) // 2] <= litres[-1] <= 100
    assert all(first["litres_40"] < second["litres_40"] < 230 for first, second in pairs)      # before: up to 268 l


def test_a_period_still_adds_up_to_the_heat_of_its_reheat() -> None:
    sized, loss_kph = _sized()
    series, checked = samples(), 0
    ends = balance.ends(series, runs())
    for (a, top), (b, low) in zip(ends, ends[1:], strict=False):
        mine = [d for d in sized if a["end_ts"] <= d["onset_ts"] < b["end_ts"]]
        if top is None or low is None or min(top, low) < 51 or not mine or not all(d.get("measured") for d in mine):
            continue
        hours = (b["end_ts"] - a["end_ts"]) / 3600
        assert sum(d["kwh"] for d in mine) == pytest.approx(b["kwh"] + tank.kwh(top - low - loss_kph * hours, LITRES), abs=.1)
        checked += 1
    assert checked >= 10


def _site(low: float, heat: float) -> tuple[list[tank.Sample], list[dict]]:
    """A full tank, a fall of 1.5 K, then one to ``low``, and a reheat."""
    temps = [53.0] * 90 + [53 - m * .1 for m in range(1, 16)] + [51.5] * 60
    temps += [max(low, 51.5 - m) for m in range(1, 41)] + [low] * 60
    series = [(1.8e9 + m * 60, t, 0) for m, t in enumerate(temps)]
    end = series[-1][0]
    series += [(end + m * 60, low + (53 - low) * m / 60, tank.HEATING) for m in range(1, 61)]
    run = {"kwh": heat, "compressor_only": True}
    return series, [{"start_ts": 1.8e9 - 3600, "end_ts": 1.8e9, **run}, {"start_ts": end, "end_ts": series[-1][0], **run}]


@pytest.mark.parametrize(("low", "heat", "first"), [
    (20.0, 9.0, 5.75 * 1.5 / 3.5),       # the cold layer passed: half the tank is shared by both
    (40.0, 4.0, 4.0 * 1.5 / 13.0),       # less than half a tank drawn: one rate
    (49.0, 5.5, 5.5 * 1.5 / 4.0),        # the sensor saw little, and half a tank explains it: no longer refused
])
def test_the_share_of_the_first_draw(low: float, heat: float, first: float) -> None:
    series, both = _site(low, heat)
    sized = balance.reconcile(tank.draws(series, LITRES), series, both, LITRES, 0.0)
    assert len(sized) == 2 and all(d["measured"] for d in sized)
    assert sized[0]["kwh"] == pytest.approx(first, abs=.05)
    assert sum(d["kwh"] for d in sized) == pytest.approx(heat, abs=.05)


def test_more_than_half_a_tank_without_a_trace_is_refused() -> None:
    series, both = _site(49.0, 8.0)
    raw = tank.draws(series, LITRES)
    assert balance.reconcile(raw, series, both, LITRES, 0.0) == raw
