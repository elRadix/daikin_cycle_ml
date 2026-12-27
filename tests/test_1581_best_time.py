"""The best start of the hot-water run: own solar, price, COP, water needed (#1581).

House, tank and COP numbers are those of Prod 1 on 23 December: 11.3 kWh of heat at
6.07 kW, COP 3.77 whatever the weather, 0.2547 a kWh, comfort block 11:00-15:00.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import dhw_best_inputs as inputs
from custom_components.daikin_cycle_ml.engine import dhw_best_time as best
from custom_components.daikin_cycle_ml.engine import dhw_boost as boost
from custom_components.daikin_cycle_ml.engine import dhw_move, dhw_schedule
from tests.test_beta2_dhw_move import RAW, SID

H, DAY = 3600.0, 86400.0
FLAT = {"a": 3.774, "b": 0.0023, "t_min": -4.6, "t_max": 13.2}
ITEMS = [{"weekday": d, "time_s": 11 * 3600} for d in ("monday", "tuesday")]
WINTER = {h * H: v for h, v in {10: .2, 11: .4, 12: .9, 13: 1.1, 14: .6, 15: .1}.items()}


def plan(**kw):
    base = dict(days=[(0.0, "monday"), (DAY, "tuesday")], now=7 * H, t_at=lambda _: 6.0, model=FLAT, kwh_heat=11.26,
                kw=6.07, solar=WINTER, price=lambda _: 0.2547, currency="EUR", lang="nl",
                fits=lambda day, a, b: dhw_move.moved(next(iter(RAW.values()))["schedules"], mode="heating", sched_id=SID,
                                                      weekday=day, from_s=a, to_s=b)[0] is not None)
    return best.plan(ITEMS, **{**base, **kw})


def test_a_flat_price_and_cop_follow_the_winter_sun():
    out = plan()
    b, c = out["boost"], out["compare"]
    # 11.26 kWh / 6.07 kW: a run of 1 h 51. Its hours after 12:00 see the most sun.
    assert c["minutes"] == 111 and (b["start"], b["reheat"]) == ("12:00", "11:00")
    assert b["solar_kwh"] == pytest.approx((.9 + 1.1 * .855) / 1.2, abs=.01)
    assert b["reheat_solar_kwh"] == pytest.approx((.4 + .9 * .855) / 1.2, abs=.01)
    assert b["saving_kwh"] == 0 and b["saving_cost"] == 0         # the feed-in price is unknown: no money claimed
    assert "12:00" in b["text"] and "goedkoper" not in b["text"]
    assert c["solar_known"] and c["price_known"] and c["best"] == "12:00" and c["usual"] == "11:00"
    assert [r["start"] for r in c["starts"]][:4] == ["09:00", "10:00", "11:00", "12:00"]
    assert plan(currency="EUR", lang="xx")["boost"]["text"].startswith("Move")


def test_every_day_is_worked_out_again():
    cloudy = plan(solar={h: .05 for h in WINTER})
    assert cloudy["boost"] is None and cloudy["reason"] == "no_gain" and cloudy["compare"]["best"] == "11:00"
    early = plan(solar={9 * H: 2.0, 10 * H: 2.0})
    assert early["boost"]["start"] == "09:00"


def test_with_a_feed_in_price_free_solar_is_worth_money():
    b = plan(export=WINTER, export_rate=.03)["boost"]
    assert b["saving_cost"] == pytest.approx((b["solar_kwh"] - b["reheat_solar_kwh"]) * (.2547 - .03), abs=.011)
    assert "goedkoper" in b["text"] and "EUR 0.1" in b["text"]


def test_a_cheap_hour_wins_from_a_little_sun_and_an_unknown_price_is_never_chosen():
    price = {h * H: .10 if h in (14, 15, 16) else .30 for h in range(24)}
    b = plan(price=price.get)["boost"]
    assert b["start"] == "14:00" and b["saving_cost"] == pytest.approx(2.96 * .2, abs=.03)
    del price[15 * H]
    assert plan(price=price.get, solar={})["boost"]["start"] != "14:00"
    none = plan(price=lambda _: None)
    assert none["boost"]["saving_cost"] is None and none["boost"]["start"] == "12:00"      # solar still counts
    dear = {h * H: .2 if h < 13 else .9 for h in range(24)}
    assert plan(price=dear.get, solar={14 * H: 1.0})["boost"] is None                      # more sun, but dearer


def test_warmer_hours_count_when_the_unit_shows_a_better_cop():
    warm = {"a": 2.5, "b": .12, "t_min": -5, "t_max": 15}
    b = plan(model=warm, solar={}, t_at=lambda ts: 12.0 if 14 * H <= ts < 17 * H else 2.0)["boost"]
    assert b["cop"] == 3.94 and b["reheat_cop"] == 2.74 and b["saving_kwh"] > 1 and b["saving_cost"] > .25


def test_water_that_is_needed_keeps_the_run_early():
    shower = plan(draws=[(12 * H, 2.0)])
    assert shower["boost"] is None
    assert {r["why"] for r in shower["compare"]["starts"] if r["ts"] > 12 * H} >= {"water_needed"}
    assert plan(draws=[(12 * H, .2)])["boost"]["start"] == "12:00"                        # washing hands


def test_only_times_that_can_still_be_written_and_fit():
    late = plan(now=10.9 * H, solar={9 * H: 3.0, 10 * H: 3.0})
    why = {r["start"]: r["why"] for r in late["compare"]["starts"]}
    assert late["boost"] is None and why["09:00"] == "passed" and why["20:00"] == "no_room" and why["11:00"] is None
    two = best.plan([*ITEMS, {"weekday": "monday", "time_s": 14 * 3600}], days=[(0.0, "monday"), (DAY, "tuesday")],
                    now=7 * H, t_at=lambda _: 6.0, model=FLAT, kwh_heat=5.0, solar={15 * H: 3.0})
    assert two["compare"]["usual"] == "14:00" and two["boost"]["start"] == "15:00"


def test_every_run_is_as_long_as_the_tank_is_cold():
    tank = {"tank_c": 40.0, "target_c": 53.0, "kwh_k": .2675}
    one = plan(tank=tank, loss_k_per_h=.4)["compare"]
    assert one["heat_kwh"] == pytest.approx(.2675 * (13 + .4 * 4), abs=.05) and one["minutes"] == 39
    used = plan(tank=tank, loss_k_per_h=.4, draws=[(8 * H, 4.0)])["compare"]
    assert used["heat_kwh"] == pytest.approx(one["heat_kwh"] + 4, abs=.1) and used["minutes"] > 75
    full = plan(tank={**tank, "tank_c": 53.0}, loss_k_per_h=0)["compare"]
    empty = plan(tank=tank, draws=[(8 * H, 40.0)])["compare"]
    assert full["heat_kwh"] == 1.3 and empty["heat_kwh"] == pytest.approx(.2675 * 38, abs=.05)
    # an earlier start also pays for the heat the tank loses while it waits
    early = plan(solar={9 * H: 3.0, 10 * H: 3.0}, loss_kw=.1)["boost"]
    assert early["start"] == "09:00" and early["saving_kwh"] == -.05


def test_nothing_to_plan():
    assert plan(model=None)["reason"] == "few_runs"
    assert best.plan([], days=[(0.0, "monday")], now=0, t_at=lambda _: 1.0, model=FLAT, kwh_heat=5)["reason"] == "no_reheats"
    assert plan(t_at=lambda _: None) == {"boost": None, "reason": "no_gain", "next_reheat": {"ts": 11 * H, "time": "11:00"},
                                         "compare": None}


def home(**kw):
    solar = {"ts": 100.0, "plan": {"base_src": "learned", "rows": [
        {"ts": 0.0, "pv": .1, "base": 0, "spare": .1}, {"ts": H, "pv": 2.0, "base": .5, "hp": 1.0, "spare": .2}]},
        "tomorrow": [{"ts": DAY, "pv": 1.0, "base": .4}]}
    return NS(**{"solar_plan": solar, "energy_setup": {"lines": {}}, "options": {}, "day_plan": None, "dhw_schedule": None, **kw})


def test_what_the_house_leaves_over():
    own, sold = inputs.solar(home(), 200)
    assert own == {H: 1.5, DAY: .6} and sold == own                 # the running hour is not whole: left out
    own, sold = inputs.solar(home(energy_setup={"lines": {"battery": {"soc": "sensor.x"}}}), 200)
    assert own == {H: 1.5, DAY: .6} and sold == {H: .2}             # the rest would charge the battery
    assert inputs.solar(home(), 100 + 3 * H) == inputs.solar(home(solar_plan=None), 200) == ({}, {})


def test_prices():
    assert inputs.price(home(energy_setup={"lines": {"import_price": {"number": .25}}}), 0)(5e9) == .25
    day = {"ts": 0.0, "price": [{"ts": H, "v": .3}]}
    ask = inputs.price(home(day_plan=day), 60)
    assert ask(H) == .3 and ask(2 * H) is None
    assert inputs.price(home(day_plan=day), 10 * DAY)(H) is None


def test_it_is_compared_again_when_the_sun_or_price_is_known(hass):
    compare = {"usual_ts": 11 * H, "solar_known": False}
    c = home(dhw_schedule={"move_plan": {"compare": compare}})
    assert not inputs.due(hass, c, 0, 200) and inputs.due(hass, c, 0, 400)        # solar arrived after the first plan
    compare["solar_known"] = True
    assert not inputs.due(hass, c, 0, 400) and inputs.due(hass, c, 0, 3700)       # then every hour
    assert not inputs.due(hass, home(), 0) and not inputs.due(hass, home(dhw_schedule=c.dhw_schedule, solar_plan=None), 0, 3700)


@pytest.mark.parametrize(("month", "day"), [(3, 29), (10, 25)])
def test_hot_water_schedule_uses_civil_times_on_dst_change(month, day):
    tz = ZoneInfo("Europe/Brussels")
    midnight = datetime(2026, month, day, tzinfo=tz)
    following = midnight + timedelta(days=1)
    days = [(midnight.timestamp(), "sunday"), (following.timestamp(), "monday")]
    expected = midnight.replace(hour=11).timestamp()
    items = [{"weekday": "sunday", "time_s": 11 * 3600}]
    # The forecast is only available at 11 in the actual home timezone.
    args = dict(days=days, now=midnight.timestamp(), t_at=lambda ts: 6.0 if ts == expected else None,
                model=FLAT, kwh_heat=2, zone=tz)
    assert boost.plan(items, **args)["next_reheat"]["ts"] == expected
    got = best.plan(items, **args)
    assert got["next_reheat"] == {"ts": expected, "time": "11:00"}
    assert got["compare"]["usual"] == "11:00"
    assert dhw_schedule.judge(items, day_start=midnight.timestamp(), t_at=args["t_at"], model=FLAT, kwh_heat=2, zone=tz)[0]["time"] == "11:00"
    ambiguous = [{"weekday": "sunday", "time_s": 2.5 * 3600}]
    assert best.plan(ambiguous, **args)["boost"] is None
    assert boost.plan(ambiguous, **args)["next_reheat"] is None
    assert dhw_schedule.judge(ambiguous, day_start=midnight.timestamp(), t_at=lambda _: 6.0, model=FLAT, kwh_heat=2, zone=tz) == []
    # An ambiguous candidate is skipped even when the real reheat is well defined.
    skip = {**args, "window": (9000, 9000)}
    assert boost.plan(items, **skip)["boost"] is None
    assert best.plan(items, **skip)["boost"] is None
    assert dhw_schedule.judge(items, day_start=midnight.timestamp(), t_at=args["t_at"], model=FLAT, kwh_heat=2, zone=tz, window=(9000, 9000))[0]["best_time"] == "11:00"
    noon = midnight.replace(hour=12).timestamp()
    choices = []
    proposed = best.plan(items, **{**args, "t_at": lambda ts: 6.0 if ts in (expected, noon) else None,
        "price": lambda ts: .1 if ts == noon else .5, "window": (11*3600, 12*3600),
        "fits": lambda weekday, old, new: choices.append((weekday, old, new)) or True})
    assert proposed["boost"]["start_ts"] == noon
    assert proposed["boost"]["start"] == "12:00" and proposed["boost"]["reheat"] == "11:00"
    assert choices == [("sunday", 11*3600, 12*3600)]
