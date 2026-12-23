"""#1548: a ready profile with two days per weekday gave no extra hot water advice.

Days, draws, tank and schedule replay a live install (2026-12-08 to 12-22)."""
import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.engine import dhw_comfort as comfort
from custom_components.daikin_cycle_ml.engine import dhw_extra as extra
from custom_components.daikin_cycle_ml.engine import dhw_profile as prof

ZONE = ZoneInfo("Europe/Brussels")
TODAY = dt.date(2026, 12, 23)
DRAWS = {8: [(6, .8), (9, .5), (13, 1.2), (18, .8), (21, 1.9)], 9: [(6, .8), (8, .8), (9, .9)],
         10: [(6, .3), (17, 1.1), (20, .8)], 11: [(6, 1.3), (8, 1.1), (9, 1.7), (21, 1.2), (22, 5.5)],
         12: [(8, .4), (9, .6), (20, 4.8), (21, 9.9)], 13: [(14, 2.2), (16, 5.7), (19, .8)],
         14: [(6, .5), (17, 6.5), (19, 2.4), (21, 1.4)], 15: [(17, .6), (21, 8.4)], 16: [(9, .5), (19, .9)],
         17: [(9, 1.5), (10, 4.4), (22, 8.2)], 18: [(8, .9), (9, .5), (21, 5.0), (23, .9)],
         19: [(8, 1.4), (9, 1.6), (17, 1.2), (20, 6.7)], 20: [(9, .9), (10, .8)], 21: [(8, .5), (21, .3)],
         22: [(9, .6), (21, 8.5)]}


def _at(day, hour, minute=0):
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=ZONE).timestamp()


def _profile(first=8):
    local = lambda ts: dt.datetime.fromtimestamp(ts, ZONE)  # noqa: E731
    days = {d: rows for d, rows in DRAWS.items() if d >= first}
    return prof.profile(
        [{"ts": _at(d, h, 10), "kwh": k} for d, rows in days.items() for h, k in rows],
        {f"2026-12-{d:02d}": (dt.date(2026, 12, d).weekday(), 1.0) for d in days},
        lambda ts: (local(ts).date().isoformat(), local(ts).weekday()), lambda ts: local(ts).hour * 2,
        today=TODAY.isoformat(), week_of=lambda d: (TODAY - dt.date.fromisoformat(d)).days // 7)


def test_two_days_of_each_weekday_are_enough_with_similar_days():
    learned = _profile()
    assert learned["ready"] and learned["weekdays"]["wednesday"]["days"] == 2
    assert (learned["similar"]["workday"]["days"], learned["similar"]["weekend"]["days"]) == (11, 4)
    draws, quiet = comfort._draws(_at(23, 1), _at(23, 11), ZONE, learned)
    assert quiet == 0 and [ts for ts, _ in draws] == [_at(23, 9)]
    result = extra.preview(now=_at(23, 1, 24), tank_c=18.3, litres=230.0, loss_kph=0.273, max_c=53.9,
                           draws=draws, native_ts=_at(23, 11), cop_at=lambda _: 3.8, spare_kw={})
    assert result["state"] == "preview" and result["target_c"] == 53.9 and result["partial"] is True


def _model(days, *rows):
    return {"days": days, "slots": [{"slot": s, "kwh_draw": k, "p": p} for s, k, p in rows]}


def test_the_larger_draw_counts_and_a_known_weekday_stands_alone():
    similar = _model(8, (18, 2.0, 0.9), (40, 1.0, 0.6), (42, 9.0, 0.1))
    assert comfort._routine(_model(2, (18, 0.5, 1.0), (30, 0.7, 0.5)), similar) == {18: 2.0, 30: 0.7, 40: 1.0}
    assert comfort._routine(_model(3, (18, 0.5, 1.0)), similar) == {18: 0.5}


@pytest.mark.parametrize(("model", "similar"), [
    ({}, _model(8, (18, 2.0, 0.9))),                      # weekday never observed
    (_model(2, (18, 0.5, 1.0)), None),                    # older stored profile
    (_model(2, (18, 0.5, 1.0)), _model(2, (18, 2.0, 1.0))),
    (_model(3), None), (_model(2, (18, 0.5, 1.0)), _model(4)),
    (_model(3, (18, 0.0, 1.0)), None),
])
def test_too_little_evidence_still_means_learning(model, similar):
    assert comfort._routine(model, similar) is None


def test_fewer_than_seven_days_is_still_learning():
    learned = _profile(first=17)
    assert not learned["ready"] and comfort._draws(_at(23, 1), _at(23, 11), ZONE, learned) is None


def _preview(**over):
    base = dict(now=0.0, tank_c=30.0, litres=230.0, loss_kph=0.2, max_c=50.0,
                draws=[(5 * extra.HOUR, 9.0)], native_ts=None, cop_at=lambda _: None, spare_kw={})
    return extra.preview(**{**base, **over})


def test_best_time_is_given_up_to_the_tank_setting():
    result = _preview()
    assert (result["state"], result["target_c"], result["partial"]) == ("preview", 50.0, True)
    assert _preview(draws=[(5 * extra.HOUR, 0.1)], max_c=56.0)["partial"] is False
    # Hardly any heat to add: say the limit is the problem.
    assert _preview(tank_c=46.0)["reason"] == "target_limit"
