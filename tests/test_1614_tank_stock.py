"""#1614: the hot-water stock, small uses and old history, on the readings of a real tank.

The fixture holds 17 days of readings, nine weeks of hourly statistics and the heat of every
reheat. The heat a reheat needed tells how much was left when it started.
"""
from __future__ import annotations

import datetime as dt
import json
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_advice as advice
from custom_components.daikin_cycle_ml.engine import dhw_balance as balance
from custom_components.daikin_cycle_ml.engine import dhw_best_time as best
from custom_components.daikin_cycle_ml.engine import dhw_comfort as comfort
from custom_components.daikin_cycle_ml.engine import dhw_hourly as hourly
from custom_components.daikin_cycle_ml.engine import dhw_stock as stock
from custom_components.daikin_cycle_ml.engine import dhw_tank as tank

DATA = json.loads((Path(__file__).parent / "fixtures" / "dhw_1614_tank_history.json").read_text())
T0 = 1_800_000_000.0 // 86400 * 86400
LITRES = 230.0


def samples() -> list[tank.Sample]:
    out: list[tank.Sample] = []
    points = DATA["points"]
    for (minute, temp, flags), (after, *_) in zip(points, [*points[1:], [DATA["end"] + 1]], strict=True):
        out += [(T0 + m * 60, temp, flags) for m in range(minute, after)]
    return out


def runs() -> list[dict[str, Any]]:
    return [{"start_ts": T0 + a, "end_ts": T0 + a + n, "kwh": kw * n / 3600 if kw else None, "compressor_only": not heater}
            for a, n, kw, heater in DATA["runs"]]


def rebuilt() -> list[tank.Sample]:
    return hourly.minutes([hourly.Row(T0 + h * 3600, mean, low, high) for h, mean, low, high in DATA["hourly"]],
                          [(r["start_ts"], r["end_ts"], not r["compressor_only"]) for r in runs()])


def per_day(series: list[tank.Sample], first: float) -> dict[int, float]:
    found = tank.draws(series, LITRES)
    loss = tank.standing_loss(series, found)
    assert loss
    out: dict[int, float] = {}
    for d in balance.reconcile(found, series, runs(), LITRES, tank.kwh(loss["k_per_h"], LITRES) * 24):
        day = int((d["onset_ts"] - T0) // 86400)
        if d["onset_ts"] >= first:
            out[day] = out.get(day, 0.0) + d["kwh"]
    return out


def test_the_stock_follows_what_the_reheats_measured() -> None:
    series = samples()
    learned = stock.learn(series, runs(), LITRES)
    assert learned and learned["runs"] >= stock.MIN_RUNS and 0.3 < learned["share"] <= learned["typical"] < 0.65
    model = stock.of(LITRES, {**learned, "full_c": 53.5})
    # (lower probe, upper probe, kWh the next reheat found in the tank)
    for low, up, left in ((49.2, 52.3, 6.0), (43.3, 46.3, 4.7), (41.3, 45.4, 4.3), (40.5, 46.2, 3.0), (39.2, 44.5, 3.8), (37.5, 44.5, 3.1)):
        assert left * 0.6 < model.usable(low, up) < left * 1.35
    old = stock.Stock(LITRES)
    assert old.usable(43.3) < 1 and old.usable(39.2) == 0         # before #1614: "almost empty"
    assert model.usable(31.8, 38.8) == model.usable(39.0) == 0    # nothing above 40 °C comes out
    assert model.usable(53.5) == pytest.approx(tank.kwh(43.5, LITRES) * stock.USABLE_SHARE)
    # Legacy capture predates OBSERVED; it can calibrate shares, not certify
    # current full stock. A genuine fresh endpoint is separately demonstrated.
    assert stock.last_full(series, runs()) is None
    end = runs()[-1]["end_ts"]
    assert stock.last_full([*series[:1], (end, 58., tank.OBSERVED)], runs()) == 58.0


def test_too_little_evidence_keeps_the_old_rule() -> None:
    series = samples()
    assert stock.learn([], [], LITRES) is None and stock.last_full([], []) is None
    assert stock.learn(series, runs()[-4:], LITRES) is None
    assert stock.learn([(ts, t, f | tank.HOURLY) for ts, t, f in series], runs(), LITRES) is None
    plain = stock.of(LITRES, None)
    assert plain == stock.Stock(LITRES) and plain.base_c == 40 and plain.missing(45, 55) is None
    assert plain.usable(45) == pytest.approx(tank.kwh(5, LITRES) * .8)
    assert stock.Stock(LITRES, .5).usable(50) == pytest.approx(tank.kwh(40, LITRES) * .5)


def test_an_end_rebuilt_from_statistics_proves_no_stock() -> None:
    """The start was read, the end came from the hourly statistics (review of #1615)."""
    ends = {r["end_ts"] for r in runs()}
    mixed = [(ts, t, f | tank.HOURLY if any(end - 600 <= ts <= end + 60 for end in ends) else f) for ts, t, f in samples()]
    assert stock.learn(mixed, runs(), LITRES) is None and stock.last_full(mixed, runs()) is None
    real = stock.learn(samples(), runs(), LITRES)
    last = max(ends)
    one = [(ts, t, f | tank.HOURLY if last - 600 <= ts <= last + 60 else f) for ts, t, f in samples()]
    kept = stock.learn(one, runs(), LITRES)
    assert real and kept and real["runs"] - 1 <= kept["runs"] <= real["runs"]


def test_the_length_of_a_run_counts_the_cold_lower_half() -> None:
    """A tank at 40.5 °C took 9.6 kWh, not the 4.7 kWh of a mixed tank."""
    model = stock.of(LITRES, {"share": .42, "typical": .5, "full_c": 58.0})
    missing = model.missing(40.5, 58)
    assert missing is not None and 8 < missing < 10
    assert model.missing(58, 58) == 0
    common: dict[str, Any] = dict(since=0, tank_c=40.5, target_c=58, kwh_k=tank.kwh(1, LITRES), loss_k_per_h=.26, draws=())
    assert best.tank_heat(3600, **common) < 5 < best.tank_heat(3600, **common, missing=missing)


def test_days_with_only_small_uses_count_in_full() -> None:
    """The heat said 5 to 6 kWh, the detected draws less than a quarter of it."""
    series = samples()
    found = tank.draws(series, LITRES)
    loss = tank.standing_loss(series, found)
    assert loss
    sized = balance.reconcile(found, series, runs(), LITRES, tank.kwh(loss["k_per_h"], LITRES) * 24)
    small = [d for d in sized if d.get("small")]
    assert small and all(d["measured"] and d["litres_40"] >= 0 for d in small)
    assert sized == sorted(sized, key=lambda d: d["ts"])
    ends = [r["end_ts"] for r, t in balance.ends(series, runs()) if t is not None]
    whole = [sum(d["kwh"] for d in sized if a <= d["onset_ts"] < b) for a, b in pairwise(ends)]
    assert sum(k >= 5 for k in whole) >= 16 and len(whole) == 18


def test_a_use_too_slow_for_a_draw_is_still_found() -> None:
    temps = [50 - max(0, m - 200) * .012 if m < 400 else 47.6 - (m - 400) * .001 for m in range(700)]
    series = [(T0 + m * 60, t, 0) for m, t in enumerate(temps)] + [(T0 + (700 + m) * 60, 50.0, tank.HEATING) for m in range(60)]
    first = {"start_ts": T0 - 3600, "end_ts": T0 + 60, "kwh": 5.0, "compressor_only": True}
    last = {"start_ts": T0 + 700 * 60, "end_ts": T0 + 759 * 60, "kwh": 1.5, "compressor_only": True}
    assert tank.draws(series, LITRES) == []
    sized = balance.reconcile([], series, [first, last], LITRES, .5)
    assert len(sized) >= 5 and sum(d["kwh"] for d in sized) == pytest.approx(1.5 - .5 * 758 / 1440, abs=.05)
    level = [(ts, 50.0, f) for ts, _, f in series]
    assert balance.reconcile([], level, [first, last], LITRES, .5) == []


def test_hourly_statistics_give_the_same_days_as_the_readings() -> None:
    real, old = samples(), rebuilt()
    first = real[0][0]
    a, b = per_day(real, first), per_day([s for s in old if s[0] >= first], first)
    assert sum(b.values()) == pytest.approx(sum(a.values()), rel=.04)
    # #1668: a small use around midnight can land on the other day; the total does not change.
    assert all(abs(a[day] - b.get(day, 0)) < 2 for day in a)
    whole = per_day(old, T0)
    assert len(whole) > 60          # nine weeks instead of seventeen days


def test_an_hour_becomes_a_step_a_slope_or_a_rise() -> None:
    row = hourly.Row
    step = hourly.minutes([row(0, 48, 40, 50)], [])
    assert [t for _, t, _ in step].count(50) == 48 and step[-1] == (3540, 40, tank.HOURLY)
    slope = hourly.minutes([row(0, 49.8, 49.6, 50)], [])
    assert slope[0][1] == 50 and slope[30][1] == pytest.approx(49.8)
    flat = hourly.minutes([row(0, 45, 45, 45)], [])
    assert {t for _, t, _ in flat} == {45}
    heated = hourly.minutes([row(0, 45, 40, 55)], [(600, 1800, True)])
    assert heated[5][1:] == (40, tank.HOURLY) and heated[20][2] == tank.HOURLY | tank.HEATING | tank.HEATER
    assert heated[40][1] == 55
    warming = hourly.minutes([row(0, 45, 40, 50), row(3600, 52, 51, 53)], [])
    assert warming[0][1] == 40 and warming[59][1] > 49
    apart = hourly.minutes([row(0, 48, 40, 50), row(9 * 3600, 55, 55, 55)], [])
    assert len(apart) == 120 and apart[59][1] == 40       # a gap says nothing about the hour before it
    assert hourly.minutes([row(0, 50, 60, 40), row(0, float("nan"), 1, 2), row(0, 95, 95, 95)], []) == []


@pytest.mark.parametrize("lang", ["en", "nl", "fr", "it", "de", "pl", "xx"])
def test_the_advice_never_names_an_impossible_temperature(lang: str) -> None:
    prof = {"ready": True, "days": 6, "weekdays": {"thursday": {"days": 6, "confidence": "high", "kwh_day": 18.0, "slots": [
        {"slot": 40, "time": "20:00", "kwh": 18.0, "p": 1.0, "kwh_draw": 18.0}]}}}
    res = advice.advise(prof, litres=LITRES, setpoint_c=58.0, loss={"hp_max_tank_c": 58.0, "standing_loss_k_per_h": .26},
                        reheats={"daily": [39600]}, last_reheat_s=None, cop=3.0, cop_per_k=-.02, price=None,
                        stock=stock.of(LITRES, {"share": .42}))
    said = advice.text(res, lang)
    assert res["reason"] == "insufficient_capacity" and said and "58 °C" in said and "20:00" in said
    assert f"{res['needed_c']:g} °C" not in said and "{" not in said


def test_the_needed_temperature_counts_the_whole_tank() -> None:
    learned = stock.of(LITRES, {"share": .42})
    new = advice.needed_c(9, LITRES, loss_k_per_h=.2, hours=10, cap_c=None, stock=learned)
    assert new == pytest.approx(10 + 9 / learned.per_k + 2, abs=.06) and new < 58
    assert advice.needed_c(9, LITRES, loss_k_per_h=.2, hours=10, cap_c=None) > 80        # the old, impossible answer
    assert learned.target_c(.1) == stock.MIN_USE_C


@pytest.mark.parametrize(("tank_c", "upper_c", "learned", "level"), [
    (43.3, 46.3, True, "medium"), (43.3, None, False, "low"), (57.0, 57.0, True, "high"),
])
def test_the_level_follows_the_learned_stock(tank_c: float, upper_c: float | None, learned: bool, level: str) -> None:
    model = stock.of(LITRES, {"share": .42, "typical": .5, "full_c": 58.0}) if learned else stock.Stock(LITRES)
    got = comfort.plan(now=T0, tz=dt.UTC, has_tank=True, tank_c=tank_c, tank_ts=T0 - 60, litres=LITRES, loss_kph=.26, setpoint_c=58.0,
                       hp_max_c=58.0, learned={}, schedule={}, stock=model, upper_c=upper_c)
    assert got["last_observation"]["reserve_level"] == level
