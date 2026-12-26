"""A DHW stall is not evidence of use unless observed throughout."""
from __future__ import annotations

import datetime as dt

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_profile as profile
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank

DAY = 1800000000 // 86400 * 86400
START = DAY + 13 * 3600
FLAGS = tank.HEATING | tank.OBSERVED


def rising() -> list[tank.Sample]:
    return [(START + i * 60, 30 + .3 * i, FLAGS) for i in range(30)]


def scenario(kind: str) -> list[tank.Sample]:
    initial = rising()
    top = initial[-1][1]
    plateau = [(START + i * 60, top, FLAGS) for i in range(30, 42)]
    if kind == "missing":
        plateau = []
    elif kind == "held":
        plateau = [(ts, value, tank.HEATING) for ts, value, _ in plateau]
    elif kind == "defrost":
        plateau[6] = (plateau[6][0], top, FLAGS | tank.DEFROSTING)
    elif kind == "mode":
        plateau[6] = (plateau[6][0], top, tank.OBSERVED)
    elif kind == "coarse":
        plateau = plateau[1::2]
    return initial + plateau + [(START + 42 * 60, top + .3, FLAGS)]


@pytest.mark.parametrize("kind", ["missing", "held", "defrost", "mode"])
def test_unsupported_stall_never_counts(kind):
    rows = scenario(kind)
    assert tank.draws(rows, 230) == []
    usage = tank.usage(rows, 230, DAY, week_start=DAY)
    assert usage["draws_today"] == usage["kwh_drawn"] == usage["kwh_counter"] == usage["litres_40_today"] == 0


@pytest.mark.parametrize("kind", ["observed", "coarse"])
def test_observed_stall_and_coarse_reporting(kind):
    (draw,) = tank.draws(scenario(kind), 230)
    assert draw["k"] == 3.9
    assert draw["kwh"] == 1.04 and draw["litres_40"] == 30


def test_gap_recovery_requires_steady_observed_rise():
    initial = scenario("missing")
    at, top, _ = initial[-1]
    later = [(at + i * 60, top + .3 * i, FLAGS) for i in range(1, 21)]
    still = [(at + i * 60, later[-1][1], FLAGS) for i in range(21, 33)]
    (draw,) = tank.draws(initial + later + still + [(at + 33 * 60, later[-1][1] + .3, FLAGS)], 230)
    assert draw["onset_ts"] == later[-1][0]


def test_daily_and_weekly_learners_do_not_assign_missing_stall():
    # A fully covered day with a genuine morning event, and a 13-minute hole
    # inside a later reheat. The day remains eligible for learning.
    before = [(DAY + i * 60, 50.0 if i < 480 else 47.0 if i < 720 else 30.0, tank.OBSERVED)
              for i in range(13 * 60)]
    after = [(DAY + i * 60, 39.0, tank.OBSERVED) for i in range(13 * 60 + 43, 1440)]
    rows = before + scenario("missing") + after
    draws = tank.draws(rows, 230)
    assert len(draws) == 2 and all(d["onset_ts"] < START for d in draws)
    # A heat counter is not evidence of a third draw at a missing time.
    assert balance.reconcile(draws, rows, [], 230, 0.5) == draws

    def day_of(ts):
        date = dt.datetime.fromtimestamp(ts, dt.UTC)
        return date.date().isoformat(), date.weekday()
    covered = profile.days_of(rows, day_of)
    day, wd = day_of(DAY)
    learned = profile.profile(draws, covered, day_of, lambda ts: int((ts - DAY) // 1800),
                              today=day_of(DAY + 86400)[0], week_of=lambda _: 0)
    assert learned["days"] == 1
    assert all(slot["slot"] < 26 for slot in learned["weekdays"][profile.WEEKDAYS[wd]]["slots"])


@pytest.mark.parametrize("kind", ["missing", "held", "observed"])
def test_balance_does_not_assign_unknown_reheat_energy_to_a_known_draw(kind):
    before = [(DAY + i * 60, 50.0 if i < 480 else 47.0 if i < 720 else 30.0, tank.OBSERVED)
              for i in range(13 * 60)]
    reheat = scenario(kind)
    last, temp, _ = reheat[-1]
    reheat += [(last + i * 60, min(50.0, temp + .3 * i), FLAGS) for i in range(1, 38)]
    rows = before + reheat
    runs = [{"start_ts": DAY - 3600, "end_ts": DAY, "kwh": 5.0, "compressor_only": True},
            {"start_ts": START, "end_ts": rows[-1][0], "kwh": 10.0, "compressor_only": True}]
    raw = tank.draws(rows, 230)
    sized = balance.reconcile(raw, rows, runs, 230, 0)
    if kind == "observed":
        assert len(sized) == 3 and all(d.get("measured") for d in sized)
        assert sum(d["kwh"] for d in sized) == pytest.approx(10.0, abs=.05)
    else:
        assert len(raw) == 2 and sized == raw
        assert not any(d.get("measured") for d in sized)
    assert runs[-1]["kwh"] == 10.0
