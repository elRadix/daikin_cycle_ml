"""Missing tariff evidence must not become a fabricated quote."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from custom_components.daikin_cycle_ml.engine import energy_detect as ed

START = 1797897600.0
TOMORROW = START + 86400.0
QUOTES = [
    {"start": TOMORROW, "end": TOMORROW + 900, "value": 0.0},
    {"start": TOMORROW + 900, "end": TOMORROW + 1800, "value": -0.10},
]


@pytest.mark.parametrize("invalid", [None, 42, "not a row array", {"start": TOMORROW}])
@pytest.mark.parametrize("healthy", ["raw_today", "raw_tomorrow"])
def test_periods_are_decoded_independently(invalid: object, healthy: str) -> None:
    other = "raw_tomorrow" if healthy == "raw_today" else "raw_today"
    assert ed.price_intervals("nordpool", {other: invalid, healthy: QUOTES}) == [
        (TOMORROW, TOMORROW + 900, 0.0),
        (TOMORROW + 900, TOMORROW + 1800, -0.10),
    ]


def test_both_invalid_periods_have_no_quotes() -> None:
    assert ed.price_intervals("nordpool", {"raw_today": 42, "raw_tomorrow": False}) == []


@pytest.mark.parametrize("dynamic", [False, True])
async def test_history_gap_preserves_unknown_and_dynamic_quote_bounds(dynamic: bool) -> None:
    entity = "sensor.import_price"
    now = START + 3600
    data = [(START, 0.0), (START + 900, None), (START + 2700, -0.1)]
    attrs = {"raw_tomorrow": QUOTES} if dynamic else {}
    hass = SimpleNamespace(states={entity: SimpleNamespace(state="-0.1", attributes=attrs)})
    coord = SimpleNamespace(energy_setup={"lines": {"import_price": {"entity": entity}}})
    reg = SimpleNamespace(platform="nordpool", disabled=False) if dynamic else None
    with (
        patch.object(pb, "_points", AsyncMock(return_value=data)),
        patch.object(pb.er, "async_get", return_value=SimpleNamespace(async_get=lambda _: reg)),
        patch.object(pb.time, "time", return_value=now),
    ):
        prices, kind = await pb.prices(hass, coord, START)
    assert kind == ("dynamic" if dynamic else "entity")
    assert dp.step_mean(prices, START, START + 900, complete=True) == 0.0
    assert dp.step_mean(prices, START, now, complete=True) is None
    assert dp.step_mean(prices, START + 2700, now, complete=True) == pytest.approx(-0.1)
    if dynamic:
        assert dp.step_mean(prices, now, TOMORROW, complete=True) is None
        assert dp.step_mean(prices, TOMORROW, TOMORROW + 900, complete=True) == 0.0
        assert dp.step_mean(prices, TOMORROW + 900, TOMORROW + 1800, complete=True) == pytest.approx(-0.1)
        assert dp.step_mean(prices, TOMORROW + 1800, TOMORROW + 2700, complete=True) is None


async def test_explicit_fixed_tariff_still_covers_the_hour() -> None:
    coord = SimpleNamespace(energy_setup={"lines": {"import_price": {"number": 0.27}}})
    prices, kind = await pb.prices(SimpleNamespace(), coord, START)
    assert kind == "fixed"
    assert dp.step_mean(prices, START, START + 3600, complete=True) == pytest.approx(0.27)
