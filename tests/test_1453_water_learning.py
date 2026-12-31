"""Held-out demand, physical evidence and Planner integration for #1453."""

import sqlite3
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import aiosqlite
import pytest

from custom_components.daikin_cycle_ml.engine import dhw_learned as planner
from custom_components.daikin_cycle_ml.engine import dhw_learning as v
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from tests.test_574_blueprint_support import _setup
from tests.test_651_dhw_profile import MON, _day
from tests.test_651_weekly import week_inputs

TODAY = date(2026, 12, 21)
DAY = 86400


def history(n=49):
    return {
        TODAY - v.ONE * i: [(420 + [-22, 0, 22][i % 3], 1.2), (1140, 0.7)] for i in range(n, 0, -1)
    }


def test_walk_forward_selection_cache_and_corrections():
    h = history()
    learner = v.Learner()
    r = learner.update(h, TODAY, UTC, 230)
    assert r["adaptive"] and r["seven"]["days"] == 7 and r["thirty"]["days"] == 30
    assert r["candidate"]["recall"] > r["baseline"]["recall"]
    assert learner.update(h, TODAY, UTC, 230) is r
    h[TODAY - v.ONE].append((1200, 4))
    changed = learner.update(h, TODAY, UTC, 230)
    assert changed["thirty"]["draws"] == r["thirty"]["draws"] + 1
    assert changed == v.learn(h, TODAY)
    assert learner.update(h, TODAY, UTC, 180) is not changed
    assert learner.update(history(5), TODAY, UTC, 180)["week"] == []
    assert v.metrics([])["precision"] is None
    assert not v.better([(1, 1, 1, 0)] * 12, [(2, 1, 1, 0)] * 12)
    assert not v.better([(1, 1, 1, 0)] * 12, [(1, 1, 1, 0)] * 12)


def test_reserve_ignores_days_without_a_forecast():
    """#1533: two weeks of a steady 6 kWh a day. The weekly forecast had no
    prediction yet, so each whole day used to count as a shortfall."""
    steady = {TODAY - v.ONE * i: [(420, 1.0), (1290, 5.0)] for i in range(14, 0, -1)}
    r = v.learn(steady, TODAY)
    assert r["adaptive"] and r["baseline"]["predictions"] == 0 and r["candidate"]["hits"] > 0
    assert r["reserve_kwh"] == 1.0


def test_reserve_covers_the_misses_of_the_forecast_in_use():
    h = {day: [(420, 1.2), (1140, 0.7)] for day in history()}
    assert v.learn(h, TODAY)["reserve_kwh"] == 1.0
    for i in range(2, 30, 6):
        h[TODAY - i * v.ONE] = [(420, 1.2), (1140, 4.7)]
    r = v.learn(h, TODAY)
    assert r["adaptive"] and r["reserve_kwh"] == pytest.approx(4.0)


def test_separate_routines_change_and_one_to_one_matching():
    h = {day: [(420, 1), (470, 2)] if day.weekday() < 5 else [(600, 1)] for day in history()}
    assert len(v.adaptive(TODAY, h)[0]) == 2
    assert v.adaptive(TODAY + 5 * v.ONE, h)[0] == [(600, 1, 1)]
    for i in (3, 4, 5):
        h[TODAY - i * v.ONE] = [(560, 1.5)]
    assert v.adaptive(TODAY, h) == ([(560, 1.5, 1.0)], True)
    h[TODAY - v.ONE] = []
    assert v.adaptive(TODAY + 5 * v.ONE, h)[0][0][0] == 600
    assert v.adaptive(TODAY, {}) == ([], False)
    assert v.match([(450, 1, 1), (490, 1, 1)], [(200, 1), (470, 1)])[0] == (2, 2, 1, 0)
    assert v.match([(450, 1, 1)], [(481, 1)])[0][2] == 0


def test_forecast_does_not_use_test_day_or_fold_twice():
    h = history()
    prior = v.learn(h, TODAY)
    h[TODAY] = [(90, 10)]
    assert prior == v.learn(h, TODAY)
    learner = v.Learner()
    learner.update(h, TODAY, UTC, 230)
    assert learner.update(h, TODAY + v.ONE, UTC, 230) == v.learn(h, TODAY + v.ONE)
    assert v.learn(h, TODAY + v.ONE)["seven"]["draws"] == 13
    assert prior["seven"]["draws"] == 14
    zone = ZoneInfo("Europe/Brussels")
    day = date(2026, 3, 29)
    ts = datetime(2026, 3, 29, tzinfo=zone).timestamp()
    report = dict(prior, date=day.isoformat(), week=[[(150, 2, 1)]])
    usage = dict(draws=[], kwh_drawn=0)
    assert "next" not in v.live(report, usage, dict(heating=False, tank_c=50), ts, zone, 230, None)


def test_live_matching_preview_and_expiry():
    report = v.learn(history(), TODAY)
    now = datetime.combine(TODAY, datetime.min.time(), UTC).timestamp()
    usage = dict(draws=[], kwh_drawn=0, standing_loss_k_per_h=0.1)
    plan = dict(heating=False, tank_c=50, learned_window=dict(target_c=55))

    def live():
        return v.live(report, usage, plan, now, UTC, 230, 4)

    first = live()
    assert first["showers"] > 0 and first["minutes"] > 0 and first["next"]["ts"] > now
    usage.update(
        draws=[dict(onset_ts=now + 420 * 60, kwh=1.2), dict(onset_ts=now + 600 * 60, kwh=0.4)],
        kwh_drawn=1.6,
    )
    now += 11 * 3600
    assert live()["matched"] == 1 and live()["unexpected"] == 1
    assert live()["next"]["ts"] > now and live()["observed"] == 1.6
    usage["pause_reason"] = "holiday"
    assert "next" not in live()
    now += DAY
    assert live() == {}


def test_adaptive_reserve_never_reduces_the_original_floor():
    d = week_inputs()
    initial = planner.choose(**d)
    d["profile"]["adaptive_reserve_kwh"] = 0.2
    assert planner.choose(**d) == initial
    d["profile"]["adaptive_reserve_kwh"] = 1.5
    assert planner.choose(**d)["target_c"] > initial["target_c"]
    d["profile"]["adaptive_reserve_kwh"] = 10
    assert planner.choose(**d) is None


async def test_meter_requires_complete_independent_comparable_runs():
    async with aiosqlite.connect(":memory:") as db:
        await db.executescript("""
        CREATE TABLE cycles(start_ts REAL,end_ts REAL,mode TEXT,is_reconstructed INTEGER DEFAULT 0);
        CREATE TABLE cop_samples(ts REAL,mode TEXT,power_basis TEXT,power_w REAL,is_transition_artifact INTEGER,
                                 is_reconstructed INTEGER DEFAULT 0, boiler_active INTEGER DEFAULT 0);
        CREATE TABLE dhw_cop_meter_gaps(ts REAL PRIMARY KEY NOT NULL);
        INSERT INTO cycles(start_ts,end_ts,mode) VALUES(0,1200,'dhw'),(1800,3000,'dhw');
        """)

        async def change():
            return await ds.meter_change(db, 0, 1800, 3600)

        assert await change() is None
        await db.executemany(
            "INSERT INTO cop_samples VALUES(?,'dhw','meter',?,0,0,0)",
            [
                (start + 300 * i, power)
                for start, power in [(0, 1500), (1800, 900)]
                for i in range(5)
            ],
        )
        assert await change() == 0.2
        for stamp in (600, 0, 3000):
            await db.execute("UPDATE cop_samples SET power_basis='from_cop' WHERE ts=?", (stamp,))
            assert await change() is None
            await db.execute("UPDATE cop_samples SET power_basis='meter'")
        # A bad sample between two closely spaced valid points must not
        # disappear into a seemingly continuous meter trace.
        await db.execute("INSERT INTO cop_samples VALUES(450,'dhw','meter',1500,0,1,0)")
        assert await change() is None
        await db.execute("DELETE FROM cop_samples WHERE ts IN (450,600)")
        assert await change() is None
        await db.execute("DELETE FROM cop_samples WHERE ts<=300")
        assert await change() is None


async def test_live_observations_only_and_ha_rebuild(hass, monkeypatch):
    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass, options={"energy_tank": 230})
    c = entry.runtime_data
    tank = c.dhw_tank
    now = MON + 35 * DAY
    samples = [
        (ts, temp, f | v.tank.OBSERVED)
        for i in range(35)
        for ts, temp, f in _day(MON + i * DAY, [(7 + [-0.35, 0, 0.35][i % 3], 4), (19, 3)])
    ]
    await ds.insert(tank._conn(), samples)
    await tank.async_learn(now)
    r = tank.learner.report
    assert r["days"] == 35
    assert r["adaptive"] and r["reserve_kwh"] >= 1
    assert "adaptive_reserve_kwh" not in tank.profile  # replay alone is not prospective proof
    tank.cache = samples[-7 * 1440 :]
    tank.refresh(now)
    assert c.dhw_usage["learning_v2"]["days"] == 35
    assert c.dhw_usage["learning_v2"]["meter_change"] is None

    async def unavailable(*args):
        raise sqlite3.OperationalError("comparison unavailable")

    monkeypatch.setattr(ds, "meter_change", unavailable)
    await tank.async_learn(now)
    assert tank.meter_change is None and tank.learner.report == r
    assert (
        v.facts(samples[:1440], [dict(onset_ts=MON + DAY - 60, end_ts=MON + DAY)], TODAY, UTC) == {}
    )
    await ds.insert(tank._conn(), [(MON, 43, v.tank.HOLIDAY)])
    await tank.async_learn(now)
    assert tank.learner.report["days"] == 34
    assert v.facts(samples[:100], [], TODAY, UTC) == {}
    assert v.facts([(MON + i * 60, 40, 0) for i in range(1440)], [], TODAY, UTC) == {}
    await ds.prune(tank._conn(), now)
    await tank.async_learn(now)
    assert not tank.learner.report["days"]


def test_display_only_stratification_cannot_raise_the_usable_estimate():
    report = v.learn(history(), TODAY)
    now = datetime.combine(TODAY, datetime.min.time(), UTC).timestamp()
    usage = dict(draws=[], kwh_drawn=0)
    plan = dict(
        tank_c=52,
        heating=False,
        tank_layout_r8t_upper=True,
        second_probe_display=dict(temp_c=47, reported_ts=now),
    )
    fresh = v.live(report, usage, plan, now, UTC, 230, None)
    older = v.live(report, usage, plan, now + 121, UTC, 230, None)
    assert fresh["gradient_k"] == -5 and fresh["showers"] < older["showers"]
    assert "gradient_k" not in older and plan["tank_c"] == 52


def test_sustained_shift_between_routines_survives_the_fourth_day():
    days = sorted(history())
    h = {day: [(435 if day < TODAY - 7 * v.ONE else 525, 1.2), (1140, 0.9)] for day in days}
    assert v.adaptive(TODAY, h)[0][0][0] == 525
    for day in days[-7:]:
        h[day] = [(480, 1.2), (1140, 0.9)]
    assert v.adaptive(TODAY, h)[0][0][0] == 480
    for day in days[-17:]:
        h[day] = [(525, 1.2), (1140, 0.9)]
    assert v.adaptive(TODAY, h)[0][0][0] == 525


def panel_report():
    day = date(2026, 12, 14)
    now = datetime.combine(day, datetime.min.time(), UTC).timestamp() + 11 * 3600
    forecasts = v.learn({d - 7 * v.ONE: events for d, events in history().items()}, day)
    usage = dict(
        draws=[dict(onset_ts=now - 4 * 3600, kwh=1.2)], kwh_drawn=1.2, standing_loss_k_per_h=0.07
    )
    plan = dict(tank_c=47.3, heating=False, learned_window=dict(target_c=51))
    return v.live(forecasts, usage, plan, now, UTC, 230, 4)


def test_model_choice_compares_errors_before_display_rounding():
    assert not v.better([(2, 2, 1, 0.001)] * 7, [(2, 2, 2, 0.004)] * 7)
    assert not v.better([(200, 21, 20, 1)] * 7, [(201, 21, 20, 0)] * 7)


def test_dst_gap_is_not_counted_as_a_false_prediction():
    zone = ZoneInfo("Europe/Brussels")
    day = date(2026, 3, 29)
    h = {day - i * v.ONE: [(150, 1.0)] for i in range(1, 50)}
    learner = v.Learner()
    assert learner.update(h, day, zone, 230)["week"][0] == []
    h[day] = []
    scores = learner.update(h, day + v.ONE, zone, 230)["seven"]
    assert scores["predictions"] == scores["hits"] == 6 and scores["mae"] == 0
    assert learner.update(h, day + v.ONE, UTC, 230)["seven"]["predictions"] == 7
    fold = date(2026, 10, 25)
    h = {fold - i * v.ONE: [(150, 1.0)] for i in range(1, 50)}
    assert len(learner.update(h, fold, zone, 230)["week"][0]) == 1


def _observed_days(days):
    """Complete days with these draws, oldest first, up to yesterday."""
    today = date(2026, 12, 23)
    history = {today - timedelta(days=len(days) - i): [(h * 60, k) for h, k in rows]
               for i, rows in enumerate(days)}
    return history, today


def test_one_exceptional_day_does_not_set_the_reserve():
    """#1533: 15 observed days of a live install (hour, kWh). One 8 kWh evening made the reserve 11.2 kWh."""
    history, today = _observed_days([
        [(6, .8), (9, .5), (13, 1.2), (18, .8), (21, 1.9)], [(6, .8), (8, .8), (9, .9)], [(6, .3), (17, 1.1), (20, .8)],
        [(6, 1.3), (8, 1.1), (9, 1.7), (20, .4), (21, 1.2), (22, 5.5), (23, 1.2)],
        [(8, .4), (9, .6), (10, .8), (19, .9), (20, 4.8), (21, 9.9)], [(14, 2.2), (16, 5.7), (17, .3), (19, .8), (20, .3)],
        [(0, .9), (6, .5), (8, .3), (17, 6.8), (19, 2.4), (21, 1.4)], [(17, .6), (18, .3), (19, .3), (21, 8.4)],
        [(9, .5), (19, .9)], [(9, 1.5), (10, 4.4), (21, .5), (22, 8.2)], [(8, .9), (9, .5), (20, .7), (21, 5.0), (22, .5), (23, .9)],
        [(8, 1.4), (9, 1.6), (17, 1.2), (20, 6.7), (22, .7), (23, 1.2)], [(9, .9), (10, .8), (22, .5)],
        [(8, .5), (10, .3), (21, .3)], [(9, .6), (21, 8.5)]])
    replay = v.Replay()
    report = v.learn(history, today, replay)
    misses = sorted(max(0.0, s[3]) for s in replay.new if s[0])
    assert report["adaptive"] and 7 <= len(misses) < 20
    assert misses[-1] > 10 and report["reserve_kwh"] == misses[-2] < 8


@pytest.mark.parametrize("count, left_out", [(7, 1), (10, 1), (19, 1), (20, 2), (30, 3)])
def test_the_reserve_covers_nine_days_in_ten(monkeypatch, count, left_out):
    today = date(2026, 12, 23)
    replay = v.Replay()
    days = [today - timedelta(days=count - i) for i in range(count)]
    replay.prior = {day: [(600, 2.0)] for day in days}
    replay.new = [(1, 1, 1, float(i + 2)) for i in range(count)]
    replay.old = list(replay.new)
    replay.scores = dict(zip(days, replay.new))
    monkeypatch.setattr(v, "better", lambda *_: True)
    report = v.learn(dict(replay.prior), today, replay)
    assert report["reserve_kwh"] == count + 1 - left_out
