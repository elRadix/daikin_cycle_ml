"""#1658: a shower while the heat pump heats the tank is recorded at its own time."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml.dhw_usage import sample_of
from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank
from tests import test_1585_dhw_draw_sizes as two_days
from tests import test_1614_tank_stock as history

DATA = json.loads((Path(__file__).parent / "fixtures" / "dhw_1658_shower_in_reheat.json").read_text())
T0 = 1_800_000_000.0


def reheat(flags: int = tank.HEATING | tank.OBSERVED, end: int = DATA["end"]) -> list[tank.Sample]:
    # Replay captured temperatures as simulated fresh reports; the old
    # fixture has no independent observation timestamps.
    points, out, temp = dict(map(tuple, DATA["points"])), [], 0.0
    for minute in range(end):
        temp = points.get(minute, temp)
        out.append((T0 + minute * 60, temp, flags))
    return out


def steady(minutes: list[float], start: float = 25.0) -> list[tank.Sample]:
    """One value a minute: how much the tank rises in that minute."""
    out, temp = [], start
    for i, rise in enumerate(minutes):
        temp += rise
        out.append((T0 + i * 60, round(temp, 2), tank.HEATING | tank.OBSERVED))
    return out


def test_a_shower_during_the_reheat_is_recorded() -> None:
    (draw,) = tank.draws(reheat(), 230)
    assert draw["onset_ts"] == T0 + 86 * 60                     # 13:26
    assert T0 + 90 * 60 <= draw["end_ts"] <= T0 + 100 * 60
    assert 4 <= draw["k"] <= 6 and 30 <= draw["litres_40"] <= 50


def test_the_heat_of_the_run_sizes_it() -> None:
    """After the reheat its energy no longer lands on the draws of the morning."""
    before = [(T0 - (200 - m) * 60, 50.0 if m < 60 else 21.8, 0) for m in range(200)]
    after = [(T0 + (DATA["end"] + m) * 60, 44.9 + m * .25, tank.HEATING | tank.OBSERVED) for m in range(24)]
    samples = [*before, *reheat(), *after]
    runs = [{"start_ts": T0 - 9000, "end_ts": before[0][0], "kwh": 5.0, "compressor_only": True},
            {"start_ts": T0, "end_ts": after[-1][0], "kwh": 11.0, "compressor_only": True}]
    found = balance.reconcile(tank.draws(samples, 230), samples, runs, 230, 0.5)
    assert len(found) == 2 and all(d["measured"] for d in found)
    assert found[1]["onset_ts"] == T0 + 86 * 60 and found[1]["kwh"] > 1


def test_real_reheats_without_a_shower_stay_empty() -> None:
    """Twenty reheats in 17 days, many with a tank that first mixes and falls."""
    for samples in (history.samples(), two_days._samples(two_days.DATA["end"])):
        assert not tank._reheat_draws([(ts, v, f | tank.OBSERVED) for ts, v, f in samples], 230)


@pytest.mark.parametrize("samples", [
    reheat(tank.HEATING | tank.OBSERVED | tank.DEFROSTING),
    reheat(tank.HEATING | tank.OBSERVED | tank.HOURLY),
    reheat(0),
    reheat(end=100),                                            # the run ended before the tank rose again
    steady([.05] * 30 + [0] * 20 + [.1] * 5),                   # too slow to tell
    steady([.3] * 30 + [0] * 10 + [.3] * 5),                    # too short
])
def test_what_is_no_shower(samples: list[tank.Sample]) -> None:
    assert not tank._reheat_draws(samples, 230)


def test_a_second_shower_soon_after_the_first() -> None:
    found = tank._reheat_draws(steady([.3] * 30 + [0] * 15 + [.3] * 5 + [0] * 15 + [.3] * 5), 230)
    assert [round((d["ts"] - T0) / 60) for d in found] == [29, 49]


def test_one_step_of_the_sensor_does_not_split_a_shower() -> None:
    (draw,) = tank._reheat_draws(steady([.3] * 30 + [0] * 8 + [.1] + [0] * 8 + [.3] * 5), 230)
    assert draw["ts"] == T0 + 29 * 60


def test_a_gap_starts_a_new_run() -> None:
    first = steady([.3] * 30)
    later = [(ts + 3600, temp - 2, flags) for ts, temp, flags in first]
    assert not tank._reheat_draws([*first, *later], 230)


def test_a_defrost_is_marked() -> None:
    attrs = {"DHW tank temp. (R5T)": 40.0, "3way valve(On:DHW_Off:Space)": "ON", "Defrost Operation": "ON"}
    got = sample_of(NS(attrs=attrs, state="running", mode="dhw"))
    assert got == (40.0, tank.HEATING | tank.DEFROSTING | tank.HEATER_UNKNOWN)
