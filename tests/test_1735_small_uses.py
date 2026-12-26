"""#1735: a day with only washbasin use is not an empty home (recorded tank reports)."""
import json
from pathlib import Path
from types import SimpleNamespace

from custom_components.daikin_cycle_ml.dhw_usage import DhwUsage
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from pytest_homeassistant_custom_component.common import MockConfigEntry

T0 = 1_800_000_000.0
RUNS = json.loads((Path(__file__).parent / "fixtures" / "dhw_small_uses_1735.json").read_text())["runs"]
DAY = [(T0 + (m + i) * 60, c, f) for m, n, c, f in RUNS for i in range(n)]


def _usage(hass, samples):
    c = SimpleNamespace(entry=MockConfigEntry(domain="daikin_cycle_ml"), source_entity="sensor.tank", data=None,
                        dhw_present=True, options={"energy_tank": 230}, dhw_schedule={})
    monitor = DhwUsage(hass, c)
    monitor.cache = samples
    monitor.refresh(samples[-1][0])
    return c.dhw_usage


async def test_recorded_washbasin_day_is_not_an_empty_home(hass):
    assert tank.draws(DAY, 230.0) == []
    usage = _usage(hass, DAY)
    assert usage["draws_today"] == 0
    assert usage["pause_reason"] is None


async def test_a_day_without_small_falls_still_pauses(hass):
    flat = [(ts, 50.0 - (ts - T0) / 3600 * 0.2, tank.OBSERVED) for ts, _, _ in DAY]
    assert _usage(hass, flat)["pause_reason"] == "away"
    # one fall can be the tank settling after its reheat
    last = max(ts for ts, _, f in DAY if f & tank.HEATING)
    one = [(ts, c if ts < last + 3 * 3600 else 53.2, f) for ts, c, f in DAY]
    assert _usage(hass, one)["pause_reason"] == "away"


async def test_holiday_pause_is_unchanged(hass):
    away = [*DAY[:-1], (*DAY[-1][:2], DAY[-1][2] | tank.HOLIDAY)]
    assert _usage(hass, away)["pause_reason"] == "holiday"
