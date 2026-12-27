"""#652 phase 4: today's timeline for the Planner card (engine)."""
from __future__ import annotations

import datetime as dt
import zoneinfo
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine import day_plan as dp

TZ = zoneinfo.ZoneInfo("Europe/Brussels")
DAY = dt.date(2026, 12, 12)
H = 3600.0
HOURS = dp.day_hours(DAY, TZ)


def _price(i: int) -> float:
    """Evening and morning peaks, cheap night and early afternoon."""
    return 0.30 if 7 <= i <= 9 or 17 <= i <= 20 else 0.18 if 1 <= i <= 5 or 12 <= i <= 15 else 0.24


FIT = {"published": True, "ua_w_k": 180.0, "gains_w": 200.0}
COOL = {"published": True, "capacity_kwh_k": 8.0}


def _inp(**over: Any) -> dict[str, Any]:
    inp: dict[str, Any] = {
        "prices": [(h, _price(i)) for i, h in enumerate(HOURS)], "price_kind": "dynamic", "export_price": 0.05,
        "solar_wh": {h: max(0.0, 1500.0 - abs(i - 13) * 400.0) for i, h in enumerate(HOURS)},
        "measured_out": {h: 2.0 + i * 0.2 for i, h in enumerate(HOURS[:9])},
        "forecast_t": lambda ts: 4.0,
        "runs": [{"start": HOURS[2], "end": HOURS[2] + 3000, "mode": "heating"},
                 {"start": HOURS[0] - 7200, "end": HOURS[0] - 3600, "mode": "heating"}],
        "tank_samples": [(HOURS[0] + k * 900, 48 - k * 0.05) for k in range(60)],
        "dhw": {"reheats": [HOURS[19]], "cop_at": lambda t: 2.5 + 0.05 * t, "heat_kwh": 2.5, "loss_kw": 0.05,
                "tank_c": 46.0, "loss_k_per_h": 0.2, "top_c": 52.0},
        # #1839: a compressor of at least 5 kW runs longer, not hotter, so shifting costs little COP
        "house": {"fit": {**FIT, "pmin": {"a_kw": 5.0}}, "cooldown": COOL, "room_c": 20.3, "target_c": 20.5, "supply_c": lambda o: 35.0,
                  "turnover_c": 15.0, "hp_max_kw": 3.0}}
    inp.update(over)
    return inp


def _hh(ts: float) -> int:
    return dt.datetime.fromtimestamp(ts, TZ).hour


def test_day_hours_on_dst_days() -> None:
    assert len(HOURS) == 24
    assert len(dp.day_hours(dt.date(2026, 3, 29), TZ)) == 23
    assert len(dp.day_hours(dt.date(2026, 10, 25), TZ)) == 25


def test_price_levels_by_the_days_range() -> None:
    row = dp.price_row(HOURS, [(h, _price(i)) for i, h in enumerate(HOURS)])
    lv = [r["level"] for r in row]
    assert lv[3] == "cheap" and lv[8] == "expensive" and lv[0] == "normal"   # 0.24 sits in the middle third
    flat = dp.price_row(HOURS, [(HOURS[0], 0.25)])
    assert {r["level"] for r in flat} == {None} and flat[5]["v"] == 0.25      # a fixed tariff: no levels
    small = dp.price_row(HOURS, [(h, 0.25 + 0.001 * (i % 2)) for i, h in enumerate(HOURS)])
    assert {r["level"] for r in small} == {None}                             # less than 15 % spread
    late = dp.price_row(HOURS, [(HOURS[12], 0.2), (HOURS[13], 0.3), (HOURS[14], 0.1)])
    assert late[0]["v"] is None and late[0]["level"] is None and late[14]["level"] == "cheap"
    assert dp.price_row(HOURS[:2], [(HOURS[0], 0.2), (HOURS[1], 0.3)])[0]["level"] is None   # fewer than 3 hours


def test_outdoor_measured_then_forecast() -> None:
    now = HOURS[9] + 600
    row = dp.t_out_row(HOURS, now, {HOURS[1]: 1.0, HOURS[9]: 9.9}, lambda ts: 4.0 if ts < HOURS[20] else None)
    assert row[1] == {"ts": HOURS[1], "v": 1.0, "src": "measured"}
    assert row[0] == {"ts": HOURS[0], "v": None, "src": None}                # no measurement, past
    assert row[9]["src"] == "forecast" and row[10]["v"] == 4.0               # the hour running now: forecast
    assert row[21] == {"ts": HOURS[21], "v": None, "src": None}             # beyond the forecast
    nofc = dp.t_out_row(HOURS, now, {HOURS[9]: 9.9}, lambda ts: None)
    assert nofc[9] == {"ts": HOURS[9], "v": 9.9, "src": "measured"}          # the hour so far


def test_full_day_plan() -> None:
    now = HOURS[9] + 600
    r = dp.build(day=DAY, tz=TZ, now=now, inp=_inp())
    totals = r["estimates"]
    assert totals["heat_kwh"] > 0 and totals["dhw_kwh"] == 2.7
    assert 1 <= totals["cop"] <= 8 and totals["heating_cost"] == r["house"]["plan_cost"]
    assert r["day"] == "2026-12-12" and r["hours"] == 24 and r["end"] == HOURS[-1] + H
    kinds = {(a["kind"], _hh(a["start"]), _hh(a["end"])) for a in r["actions"]}
    assert ("cheap", 1, 6) in kinds and ("expensive", 17, 21) in kinds and ("solar", 12, 15) in kinds
    assert not any(k[0] == "mild" for k in kinds)                            # 4 °C stays below the turnover
    dhw = next(a for a in r["actions"] if a["kind"] == "dhw_reheat")
    assert dhw["moved"] and _hh(dhw["start"]) == 15 and _hh(dhw["planned"]) == 19
    assert dhw["basis"] == "modelled" and dhw["saving_cost"] > 0
    assert any(a["kind"] == "coast" and _hh(a["start"]) == 17 for a in r["actions"])  # idles through the peak
    assert any(a["kind"] == "preheat" for a in r["actions"])
    assert r["house"]["ok"] and r["house"]["plan_cost"] < r["house"]["flat_cost"]
    assert r["next"]["kind"] == "preheat" and r["saving_cost"] > dhw["saving_cost"]
    assert len(r["hp_plan"]) == 14 and len(r["room_plan"]) == 14             # 10:00 to midnight, next whole slot
    assert all(20.0 - 1e-9 <= p["v"] <= 21.5 + 1e-9 for p in r["room_plan"])
    assert r["tank"][-1]["ts"] < now and len(r["tank"]) == 37                # the samples before now
    tp = r["tank_plan"]
    assert tp[0] == {"ts": now, "v": 46.0} and max(p["v"] for p in tp) == 52.0
    assert len(r["runs"]) == 1                                               # yesterday's run left out
    assert r["solar"][13]["kw"] == 1.5 and r["price_kind"] == "dynamic"


def test_plan_without_inputs() -> None:
    r = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp={})
    assert all(value is None for value in r["estimates"].values())
    assert r["actions"] == [] and r["next"] is None and r["house"] is None
    assert r["solar"] == [] and r["tank_plan"] == [] and r["saving_cost"] == 0.0
    assert {p["v"] for p in r["price"]} == {None}
    after = dp.build(day=DAY, tz=TZ, now=HOURS[-1] + 2 * H, inp=_inp())    # the day is over
    assert after["house"] is None and after["tank_plan"] == [] and after["next"] is None
    assert not any(a["kind"] == "dhw_reheat" for a in after["actions"])



@pytest.mark.parametrize(("change", "reason"), [
    ({"room_c": None}, "room_missing"),
    ({"target_c": None}, "room_missing"),
    ({"fit": {}}, "heat_loss_learning"),
    ({"fit": {"published": True}}, "heat_loss_learning"),
    ({"cooldown": {"room_sensor": False}}, "room_history_missing"),
    ({"cooldown": {"room_sensor": True, "nights": 0, "published": False}}, "cooldown_learning"),
    ({"cooldown": {"published": True, "capacity_kwh_k": None}}, "capacity_unknown"),
])
def test_house_waiting_is_not_a_plan(change: dict[str, Any], reason: str) -> None:
    inp = _inp(dhw={})
    inp["house"].update(change)
    result = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp=inp)
    assert result["house"] is None and result["house_waiting"] == reason
    assert result["hp_plan"] == [] and result["room_plan"] == []
    assert result["estimates"]["heat_kwh"] is None
    assert all(a["kind"] not in ("preheat", "coast") for a in result["actions"])


def test_house_waiting_forecast_is_not_a_plan() -> None:
    result = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp=_inp(forecast_t=lambda _: None))
    assert result["house"] is None and result["house_waiting"] == "forecast_missing"
    ready = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp=_inp())
    assert ready["house"]["ok"] and ready["house_waiting"] is None

def test_mild_band_and_solar_band() -> None:
    r = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp=_inp(forecast_t=lambda ts: 16.0, house={"turnover_c": 15.0}))
    mild = [a for a in r["actions"] if a["kind"] == "mild"]
    assert mild and mild[0]["turnover_c"] == 15.0 and _hh(mild[0]["start"]) == 9
    assert r["house"] is None                                                # no fit, no house plan
    assert dp.info_bands(HOURS, dp.price_row(HOURS, []), [], dp.t_out_row(HOURS, 0, {}, lambda ts: None), None) == []


def test_dhw_reheat_stays_when_it_is_cheapest() -> None:
    flat = _inp(prices=[(HOURS[0], 0.25)], solar_wh={})
    r = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp=flat)
    dhw = next(a for a in r["actions"] if a["kind"] == "dhw_reheat")
    assert dhw["moved"] is False and dhw["start"] == HOURS[19] and dhw["saving_cost"] == 0.0
    assert r["tank_plan"][-1]["v"] < 52.0 or max(p["v"] for p in r["tank_plan"]) == 52.0


def _moves(reheats: list[float], now: float, **kw: Any) -> list[dict[str, Any]]:
    inp = _inp()
    price = dp.price_row(HOURS, kw.pop("prices", inp["prices"]))
    solar = dp.solar_row(HOURS, kw.pop("solar_wh", inp["solar_wh"]))
    t_out = dp.t_out_row(HOURS, now, {}, kw.pop("forecast", lambda ts: 4.0))
    args = {"cop_at": lambda t: 3.0, "heat_kwh": 2.5, "loss_kw": 0.05, "export_price": 0.05, **kw}
    return dp.dhw_moves(reheats, hours=HOURS, now=now, price=price, solar=solar, t_out=t_out, **args)


def test_dhw_moves_edge_cases() -> None:
    now = HOURS[9]
    assert _moves([HOURS[5]], now) == []                                     # already past
    assert _moves([HOURS[-1] + 2 * H], now) == []                            # not today
    blind = _moves([HOURS[19]], now, forecast=lambda ts: None)               # no outdoor temperature: it still runs
    assert [(a["start"], a["moved"], a["saving_cost"]) for a in blind] == [(HOURS[19], False, None)]
    early = _moves([HOURS[11]], now)                                         # 2 h of lead only, 09 and 10 cost more
    assert early[0]["moved"] is False
    m = _moves([HOURS[19]], now, solar_wh={}, export_price=None,
               forecast=lambda ts: None if HOURS[15] <= ts < HOURS[16] else 4.0)
    assert m[0]["moved"] and _hh(m[0]["start"]) == 14                        # 15:00 has no forecast: skipped
    tiny = [(h, 0.25 - (0.001 if i == 18 else 0.0)) for i, h in enumerate(HOURS)]
    assert _moves([HOURS[19]], now, prices=tiny, solar_wh={})[0]["moved"] is False   # below 3 %
    sunny = _moves([HOURS[19]], now, solar_wh={HOURS[13]: 2500.0}, export_price=0.02)
    assert _hh(sunny[0]["start"]) == 13 and sunny[0]["saving_kwh"] < 0       # more standing loss, much cheaper
    late = _moves([HOURS[19]], HOURS[18] + 600, solar_wh={})
    assert late[0]["moved"] is False                                        # earlier hours are gone


def test_tank_plan() -> None:
    assert dp.tank_plan(now=0, tank_c=None, loss_k_per_h=0.2, reheats=[], top_c=50, end=H) == []
    out = dp.tank_plan(now=0, tank_c=50.0, loss_k_per_h=0.2, reheats=[{"start": 1800.0}], top_c=48.0, end=H)
    assert [p["v"] for p in out] == [50.0, 49.9, 49.9]                        # already hotter than the top


def test_house_plan_edge_cases() -> None:
    now = HOURS[9]
    price = dp.price_row(HOURS, [(h, _price(i)) for i, h in enumerate(HOURS)])
    t_out = dp.t_out_row(HOURS, now, {}, lambda ts: 4.0)
    base = {"hours": HOURS, "now": now, "price": price, "t_out": t_out, "fit": FIT, "cooldown": COOL,
            "room_c": 20.3, "target_c": 20.5, "supply_c": lambda o: 35.0, "cop_at": None, "hp_max_kw": 3.0,
            "max_heat_kw": None}
    assert dp.house_plan(**{**base, "room_c": None}) is None
    assert dp.house_plan(**{**base, "now": HOURS[22]}) is None               # fewer than 3 hours left
    assert dp.house_plan(**{**base, "cooldown": {"published": False}}) is None
    weak = dp.house_plan(**{**base, "hp_max_kw": 0.2})
    assert weak == {"ok": False, "reason": "infeasible"}
    flat_price = dp.price_row(HOURS, [(HOURS[0], 0.25)])
    calm = dp.house_plan(**{**base, "price": flat_price, "cop_at": lambda o: 3.5})
    assert calm["ok"] and calm["actions"] == []                              # nothing to gain on a flat price
    gap = dp.t_out_row(HOURS, now, {}, lambda ts: None if HOURS[14] <= ts < HOURS[15] else 4.0)
    cut = dp.house_plan(**{**base, "t_out": gap})
    assert cut["ok"] and len(cut["hp_plan"]) == 5                            # 09..13: the run up to the gap
    warm = dp.house_plan(**{**base, "fit": {**FIT, "gains_w": 2000.0}, "t_out": dp.t_out_row(HOURS, now, {},
                                                                                         lambda ts: 19.0)})
    assert warm["ok"] and warm["flat_cost"] == 0 and warm["actions"] == []  # free heat covers the loss


def test_house_plan_shown_in_build_only_when_it_saves() -> None:
    inp = _inp(prices=[(HOURS[0], 0.25)], dhw={})
    r = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp=inp)
    assert r["house"]["ok"] and r["saving_cost"] == 0.0 and r["hp_plan"]
    bad = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp=_inp(house={**_inp()["house"], "hp_max_kw": 0.2}))
    assert bad["house"] == {"ok": False, "reason": "infeasible", "saving_cost": None, "saving_kwh": None,
                            "flat_cost": None, "plan_cost": None,
                            "hp_max_kw": None, "solar_hours": None, "band_k": None, "target_c": None,   # #672
                            "cop": "carnot", "cap": None, "room_c": 20.3}   # #643 PR 3 keys, #672 room_c
    assert bad["hp_plan"] == [] and not any(a["kind"] in ("preheat", "coast") for a in bad["actions"])
    defaults = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp=_inp(
        house={"fit": FIT, "cooldown": COOL, "room_c": 20.3, "target_c": 20.5},
        dhw={"reheats": [HOURS[19]], "cop_at": lambda t: 3.0}))
    assert defaults["house"]["ok"]                                          # 35 °C supply, 3 kW
    assert defaults["tank_plan"] == []                                      # no tank temperature


@pytest.mark.parametrize("flags,expect", [([True, True, False], [(0, 2)]), ([False, True, True], [(1, 3)]),
                                          ([False, False, False], [])])
def test_bands(flags: list[bool], expect: list[tuple[int, int]]) -> None:
    hrs = [0.0, H, 2 * H]
    got = dp._bands(hrs, flags, "x")
    assert [(int(b["start"] // H), int(b["end"] // H)) for b in got] == expect


def test_idle_slots_have_no_planned_cop(monkeypatch: pytest.MonkeyPatch) -> None:
    solve = dp.hdp.solve

    def idle(*args: Any, **kwargs: Any) -> dict[str, Any]:
        plan = solve(*args, **kwargs)
        return {**plan, "hp_kw": [0.0] * len(plan["cop"]), "cost": 0.0}

    monkeypatch.setattr(dp.hdp, "solve", idle)
    result = dp.build(day=DAY, tz=TZ, now=HOURS[9], inp=_inp())
    assert result["estimates"]["cop"] is None
    assert result["estimates"]["heat_kwh"] == result["estimates"]["heating_cost"] == 0


def test_a_reheat_follows_the_best_time_comparison() -> None:
    """#1581: the Plan tab names the same hour as the Hot water tab, also when it is later."""
    at = HOURS[11]
    pick = {at: {"start": HOURS[13], "saving_cost": 0.12, "saving_kwh": 0.1}}
    moved = _moves([at], now=HOURS[9], best_time=pick)[0]
    assert (moved["start"], moved["planned"], moved["moved"], moved["saving_cost"], moved["by"]) == (
        HOURS[13], at, True, 0.12, "best_time")
    stays = _moves([at], now=HOURS[9], best_time={at: {"start": at, "saving_cost": 0.0, "saving_kwh": 0.0}})[0]
    assert (stays["start"], stays["moved"], stays["by"]) == (at, False, "best_time")
    late = _moves([at], now=at - 60, best_time={at: {"start": HOURS[8], "saving_cost": 1.0, "saving_kwh": 0.0}})[0]
    assert (late["start"], late["moved"], late["saving_cost"]) == (at, False, 0.0)          # its moment has passed
