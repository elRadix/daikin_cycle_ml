"""#643 PR 3: the house plan decides on price / COP, with solar first and
the capacity tariff as a hard limit.

Engine (``engine/day_plan.py``): an hour with spare solar is priced at the
export price for the share it covers; ``hp_max_kw`` caps the heat pump.
Home Assistant (``plan_builder``): the measured space-heating COP bands of
the forecast (#547) instead of Carnot, the capacity limit from the option
or a P1 monthly-peak entity. Replay: prod-1's real days (outdoor
temperature per hour, the heat-loss fit and COP bands built by production
code from its database) through the planner with a day-ahead price shape:
every plan is feasible, stays in the comfort band, never costs more than
holding the room flat, pre-heats where price / COP is lowest and keeps
under the cap. The prices are a shape, not a provider's history
(blocked-data, see #643 PR 1); the house's heat storage (9 kWh/K) is the
value test_652 uses, the cool-down learner needs night room samples the
fixture does not hold.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import advice as adv
from custom_components.daikin_cycle_ml.engine import day_expect as de
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from custom_components.daikin_cycle_ml.engine import price_shift as ps
from custom_components.daikin_cycle_ml.storage import building_query as bq
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from tests.test_639_savings import _with_history
from tests.test_652_plan_builder import NOON, _wire

H = 3600.0
FIT = {"published": True, "ua_w_k": 190.0, "gains_w": 250.0}
COOL = {"published": True, "capacity_kwh_k": 9.0}


def _shape(i: int) -> float:
    """A winter day-ahead shape: morning and evening peaks, a cheap midday."""
    return 0.32 if 7 <= i <= 9 else 0.34 if 17 <= i <= 20 else 0.15 if 11 <= i <= 15 else 0.22


def _rows(hours: list[float], price: Any, t: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return ([{"ts": h, "v": price(k)} for k, h in enumerate(hours)],
            [{"ts": h, "v": t(k), "src": "forecast"} for k, h in enumerate(hours)])


def _plan(hours: list[float], price: Any, t: Any, **kw: Any) -> dict[str, Any] | None:
    pr, to = _rows(hours, price, t)
    args: dict[str, Any] = {"fit": FIT, "cooldown": COOL, "room_c": 20.5, "target_c": 20.5,
                            "supply_c": lambda o: 35.0, "cop_at": None, "hp_max_kw": 3.0, "max_heat_kw": None} | kw
    return dp.house_plan(hours=hours, now=hours[0], price=pr, t_out=to, **args)


def test_solar_price() -> None:
    assert dp.solar_price(0.30, None, 0.05, 3.0) == 0.30
    assert dp.solar_price(0.30, 3.0, 0.05, 3.0) == pytest.approx(0.05)          # covered: what export would earn
    assert dp.solar_price(0.30, 1.5, None, 3.0) == pytest.approx(0.15)          # half, no export price: free half
    assert dp.solar_price(0.30, -1.0, 0.05, 3.0) == 0.30 and dp.solar_price(0.30, 2.0, 0.05, 0.0) == 0.30


def test_solar_beats_a_cheap_grid_hour() -> None:
    hours = [i * H for i in range(24)]
    cheap_night = lambda k: 0.12 if k < 4 else 0.30                                      # noqa: E731
    base = _plan(hours, cheap_night, lambda k: 3.0)
    assert base is not None and base["ok"] and base["solar_hours"] == 0
    pre = {a["start"] for a in base["actions"] if a["kind"] == "preheat"}
    assert pre and max(pre) < 4 * H                                                     # the cheap night
    sun = _plan(hours, cheap_night, lambda k: 3.0, spare={12 * H: 3.0, 13 * H: 3.0}, export_price=0.02)
    assert sun is not None and sun["solar_hours"] == 2
    assert any(a["kind"] == "preheat" and 12 * H <= a["start"] < 14 * H for a in sun["actions"])   # solar wins
    assert sun["plan_cost"] < base["plan_cost"]


def test_measured_cop_and_the_cap() -> None:
    hours = [i * H for i in range(24)]
    flat = lambda k: 0.25                                                                # noqa: E731
    warm = lambda k: 12.0 if 12 <= k <= 15 else 0.0                                     # noqa: E731
    cop = lambda o: 2.5 + 0.2 * o                                                       # noqa: E731
    fit = {**FIT, "pmin": {"a_kw": 8.0}}         # #1839: a large compressor, so more heat costs little COP
    res = _plan(hours, flat, warm, cop_at=cop, fit=fit)
    assert res is not None and res["ok"]                                                # one price: COP alone decides
    assert all(12 * H <= a["start"] < 16 * H for a in res["actions"] if a["kind"] == "preheat")
    capped = _plan(hours, flat, warm, cop_at=cop, hp_max_kw=1.5, fit=fit)
    assert capped is not None and capped["hp_max_kw"] == 1.5
    assert max(r["kw"] for r in res["hp_plan"]) > 1.5 >= max(r["kw"] for r in capped["hp_plan"]) - 1e-6
    assert _plan(hours, flat, warm, cop_at=cop, hp_max_kw=0.5) == {"ok": False, "reason": "infeasible"}   # cannot hold


async def test_cop_and_capacity_in_home_assistant(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    await _wire(hass, c, NOON, monkeypatch)
    res = await pb.async_refresh(hass, c, now=NOON)
    assert res["house"]["cop"] == "carnot" and res["house"]["cap"] is None and res["house"]["hp_max_kw"] == 3.0
    assert len(c.control.state["dynamic_price_hours"]) == 24           # only dynamic quotes score timing
    first = list(c.control.state["dynamic_price_hours"])

    async def fixed(_hass: HomeAssistant, _c: Any, start: float) -> tuple[list[tuple[float, float]], str]:
        return [(start, 0.25)], "fixed"

    with monkeypatch.context() as mp:
        mp.setattr(pb, "prices", fixed)
        assert (await pb.async_refresh(hass, c, now=NOON))["price_kind"] == "fixed"
    c.control.report({"kind": "advice", "blueprint": "cheap_hours_preheat", "automation": "automation.shift",
                      "action": "Pre-heat", "ask": True, "price_kind": "dynamic"})
    fixed_advice = c.control.state["advice"][-1]
    assert fixed_advice["price_kind"] == "fixed" and not fixed_advice.get("ask")
    assert c.control.state["dynamic_price_hours"] == first             # not overwritten with €0.25
    keep, c.control = c.control, None
    await pb.async_refresh(hass, c, now=NOON)                           # no control tracker: the plan alone
    c.control = keep
    c._expect_models = await rb.expect_models(c.db._require(), "2026-12-06")            # the forecast's bands (#547)
    cop = pb.house_cop(c)
    assert cop is not None and cop(0.0) == pytest.approx(de.cop_at(c._expect_models["cop"], 0.0))
    c.options = {**c.options, pb.CONF_CAPACITY_LIMIT_KW: 2.5}
    res = await pb.async_refresh(hass, c, now=NOON)
    assert res["house"]["cop"] == "measured" and res["house"]["cap"] == {"limit_kw": 2.5, "source": "option"}
    assert res["house"]["hp_max_kw"] == 2.0 and max(r["kw"] for r in res["hp_plan"]) <= 2.0 + 1e-6
    # no option: the month's peak so far from the P1 meter, never below 2.5 kW; a live demand entity is no limit
    c.options = {**c.options, pb.CONF_CAPACITY_LIMIT_KW: None}
    for eid, state, unit, expect in (("sensor.p1_maximum_demand_current_month", "4.2", "kW", 4.2),
                                     ("sensor.hw_monthly_power_peak_w", "1800", "W", 2.5),
                                     ("sensor.p1_current_average_demand", "4.2", "kW", None),
                                     ("sensor.hw_monthly_power_peak_w", "unknown", "W", None)):
        hass.states.async_set(eid, state, {"unit_of_measurement": unit})
        c.energy_setup["lines"]["p1_peak"] = {"status": "found", "entity": eid}
        cap = pb.capacity(hass, c)
        assert (cap or {}).get("limit_kw") == expect, eid
    c._expect_models = {"cop": {}}
    assert pb.house_cop(c) is None


async def test_replay_on_prod1_days(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/Brussels")
    c = await _with_history(hass)
    conn = c.db._require()
    tz = dt_util.get_default_time_zone()
    models = await rb.expect_models(conn, "2026-12-06")                                 # production code, real data
    fit = await bq.heat_loss(conn, "2026-12-06", comfort_max_c=24.0)
    assert fit["published"] and models["cop"]
    rows = await pb._hourly_rows(conn, 0.0)
    supply = pb.supply_fit(rows)
    t_by_h = {h: o for h, _m, o, _l in rows if o is not None}
    days = sorted({dt.datetime.fromtimestamp(h, tz).date() for h in t_by_h})
    replayed = cheaper = 0
    for day in days:
        hours = dp.day_hours(day, tz)
        if len(hours) != 24 or any(h not in t_by_h for h in hours):
            continue
        pr, to = _rows(hours, _shape, lambda k: t_by_h[hours[k]])
        for cap in (3.0, 2.0):
            res = dp.house_plan(hours=hours, now=hours[0], price=pr, t_out=to, fit=fit, cooldown=COOL, room_c=20.5,
                                target_c=20.5, supply_c=supply, cop_at=lambda o: float(de.cop_at(models["cop"], o) or 0),
                                hp_max_kw=cap, max_heat_kw=None)
            assert res is not None and res["ok"], (day, cap)
            assert res["plan_cost"] <= res["flat_cost"] + 1e-9, day                   # never dearer than flat
            assert all(20.5 - dp.BAND_LO_K - 0.05 <= r["v"] <= 20.5 + dp.BAND_HI_K + 0.05 for r in res["room_plan"])
            assert max(r["kw"] for r in res["hp_plan"]) <= cap + 1e-6
            if cap == 3.0:
                replayed += 1
                unit = {h: _shape(k) / float(de.cop_at(models["cop"], t_by_h[h]) or 1) for k, h in enumerate(hours)}
                pre = [unit[h] for a in res["actions"] if a["kind"] == "preheat" for h in hours if a["start"] <= h < a["end"]]
                coast = [unit[h] for a in res["actions"] if a["kind"] == "coast" for h in hours if a["start"] <= h < a["end"]]
                if pre and coast:
                    assert sum(pre) / len(pre) < sum(coast) / len(coast), day             # price / COP decides
                    cheaper += 1
    assert replayed >= 20 and cheaper >= 10, (replayed, cheaper)


def test_modelled_fixed_tariff_shift_survives_but_settles_unscored() -> None:
    hours = [k * H for k in range(12, 22)]
    model = _plan(hours, lambda _: 0.25, lambda k: 12.0 if k < 4 else 0.0,
                  cop_at=lambda outdoor: 4.5 if outdoor > 0 else 2.5)
    assert model is not None and model["saving_kwh"] > 0
    day = {"price_kind": "fixed", "house": {"ok": True}, **model}
    shifts = ps.windows(day)
    assert [(w["kind"], w["start"]) for w in shifts] == [("preheat", 12 * H), ("coast", 16 * H)]     # #1839: spread, not one hot hour
    pre = ps.decide(day, now=15 * H, defrost=False, solar_want=False)
    assert pre["want"] == "preheat" and "model" in pre["window"]["text"]
    book: dict[str, Any] = {}
    adv.record(book, now=15 * H, automation="automation.shift", blueprint="cheap_hours_preheat", role="price_shift",
               data={"action": "Pre-heat", "price_kind": "fixed", "slot_ts": 15 * H, "check_ts": 16 * H,
                     "comfort_k": 1.0, "expires_h": 1})
    assert adv.settle(book, 17 * H) == 2
    assert book["advice"][0]["outcome"] == {"right": None, "unscored": True}
    assert adv.score(book, 17 * H, 7)["scored"] == 0
