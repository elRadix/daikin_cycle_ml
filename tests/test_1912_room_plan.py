"""#1912: DCM's own day plan and several targets a day for Room start/stop, and prices and solar from EMHASS."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import emhass_energy, native_observation, native_room_night
from custom_components.daikin_cycle_ml import native_profiles as profiles
from custom_components.daikin_cycle_ml import native_room_plan as own
from custom_components.daikin_cycle_ml.engine import room_compare, room_day, room_plan
from custom_components.daikin_cycle_ml.engine.native_feature_inventory import FeatureCopy
from custom_components.daikin_cycle_ml.engine.native_heat_plan import room_advice, room_target
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from custom_components.daikin_cycle_ml.native_provider import Blocked, Provider
from homeassistant.util import dt as dt_util
from tests.test_1535_room_stop import FRAME, PREFS, home, room
from tests.test_1893_emhass_follow import home as emhass_home
from tests.test_1893_emhass_follow import plan as emhass_plan

PREFS = {"min_on_minutes": 60, "house_settings": False, "setpoint_entity": "", "setpoint_unit": "auto", **PREFS}
DAY = "06:00=19,17:00=22,22:00=18"
T = datetime(2026, 12, 29, 10, tzinfo=ZoneInfo("Europe/Brussels")).timestamp()
FIT = {"published": True, "ua_w_k": 200.0, "gains_w": 300.0, "pmin": {"a_kw": 5.0, "b_kw_per_k": 0.0}}
COOLDOWN = {"published": True, "capacity_kwh_k": 10.0}
RULES = {"hysteresis": 0.5, "min_on_minutes": 60, "min_off_minutes": 45, "only_above_turnover": True, "turnover_fallback": 6,
         "frost_guard": 2, "running": False, "held_min": 600}


@pytest.fixture(autouse=True)
def brussels():
    before = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(ZoneInfo("Europe/Brussels"))
    yield
    dt_util.set_default_time_zone(before)


# ---------- the plan ----------

def made(price=lambda at: 0.25, outdoor=9.0, room_c=21.0, until=T + 86400, fit=FIT, cooldown=COOLDOWN, spare=lambda at: 0.0,
         target=21.0, **rules):
    return room_plan.build(
        now=T, room_c=room_c, target_at=lambda at, out: target, fit=fit, cooldown=cooldown,
        price_at=lambda a, b: price(a), outdoor_at=lambda a, b: outdoor, spare_at=spare, export_price=0.05,
        cop_at=lambda out: 4.0, hp_max_kw=3.0, room={**RULES, **rules}, until=until)


def on_seconds(plan, first=T, last=T + 86400):
    return sum(max(0, min(b["end"], last) - max(b["start"], first)) for b in plan["blocks"] if b["on"])


def test_the_plan_has_few_long_runs_and_keeps_the_room_warm():
    plan = made()
    runs = [b for b in plan["blocks"] if b["on"]]
    assert all(b["end"] - b["start"] >= 3600 for b in runs[:-1])
    assert all(b["end"] - b["start"] >= 2700 for b in plan["blocks"][1:-1] if not b["on"])
    # 0.2 kW/K x 12 K - 0.3 kW = 2.1 kW: 50 kWh a day at 5 kW is about 10 hours.
    assert 8 * 3600 <= on_seconds(plan) <= 12 * 3600
    assert plan["blocks"][0]["start"] == T and plan["blocks"][-1]["end"] == T + 86400
    assert all(a["end"] == b["start"] and a["on"] is not b["on"] for a, b in zip(plan["blocks"], plan["blocks"][1:], strict=False))


def test_a_start_costs_something():
    """Without that cost the same plan starts at least as often."""
    steps = [room_plan.Step(0.25, 9.0, 21.0, 5.0, 4.0)] * 48
    starts = {}
    for cost in (0.0, 0.15, 3.0):
        found = room_plan.solve(steps, room_c=21.0, ua_kw_k=0.2, capacity_kwh_k=10.0, gains_kw=0.3, margin_k=0.5,
                                start_kwh=cost, run_steps=1, rest_steps=1, running=False, held_steps=9)
        starts[cost] = sum(b and not a for a, b in zip([False, *found], found, strict=False))
    assert starts[3.0] <= starts[0.15] <= starts[0.0] and starts[3.0] < starts[0.0]


def test_expensive_hours_and_spare_solar_power_move_the_heat():
    dear = (T + 7 * 3600, T + 10 * 3600)
    plan = made(price=lambda at: 0.9 if dear[0] <= at < dear[1] else 0.2)
    assert on_seconds(plan, *dear) == 0
    sunny = (T + 2 * 3600, T + 4 * 3600)
    plan = made(spare=lambda at: 5.0 if sunny[0] <= at < sunny[1] else 0.0)
    assert on_seconds(plan, *sunny) == 7200


def test_heating_stays_on_in_the_cold():
    assert on_seconds(made(outdoor=3.0, running=True)) == 86400
    assert on_seconds(made(outdoor=3.0, only_above_turnover=False, fit={**FIT, "pmin": {"a_kw": 9.0}})) < 86400


def test_no_plan_without_what_dcm_must_know():
    assert made(room_c=None) is None and made(fit={**FIT, "published": False}) is None and made(cooldown={}) is None
    assert made(fit={**FIT, "pmin": None}) is None and made(fit={**FIT, "pmin": {"a_kw": 0.0}}) is None
    assert made(price=lambda at: None) is None and made(outdoor=None) is None and made(target=None) is None
    assert made(until=T + 2.5 * 3600) is None                                       # five steps
    assert made(price=lambda at: 0.2 if at < T + 4 * 3600 else None)["blocks"][-1]["end"] == T + 4 * 3600
    assert room_plan.solve([room_plan.Step(float("nan"), 9, 21, 5, 4)] * 9, room_c=21, ua_kw_k=.2, capacity_kwh_k=9, gains_kw=0,
                           margin_k=.5, start_kwh=0, run_steps=1, rest_steps=1, running=False, held_steps=1) is None


def test_what_the_plan_asks_now():
    plan = {"ts": T, "blocks": [{"start": T, "end": T + 7200, "on": False}, {"start": T + 7200, "end": T + 9000, "on": True},
                                {"start": T + 9000, "end": T + 20000, "on": True}]}
    ask = lambda now, held=plan: room_plan.asks({**held, "ts": now} if held else held, now, 3600, 2700)      # noqa: E731
    assert [ask(T + s) for s in (0, 7199, 7200, 9000, 20000)] == ["rest", None, None, "heat", None]
    assert ask(T, None) is None
    assert room_plan.asks(plan, T + room_plan.MAX_AGE_S + 1, 3600, 2700) is None and room_plan.asks(plan, T - 1, 3600, 2700) is None


# ---------- the connection with Room start/stop ----------

def item(**values):
    return FeatureCopy(FRAME.entry, "room", ROOM, "1", "x", True, frozenset(), tuple({**PREFS, **values}.items()), (), zone=FRAME.zone)


def test_emhass_goes_first_and_an_old_plan_never_counts():
    follow, blocks = item(follow_day_plan=True), [{"start": T, "end": T + 7200, "on": True}]
    c = NS(room_plan=None)
    assert own.room_planned(c, (follow,), T) is None and c.room_rules["setpoint"] == PREFS["setpoint"]
    c.room_plan = {"ts": T, "blocks": blocks, "rules": c.room_rules}
    assert own.room_planned(c, (follow,), T) == "heat"
    assert own.shown(c, T, 3600, 2700) == {"own_plan": True, "until": T + 7200}
    assert own.room_planned(c, (item(follow_day_plan=True, hysteresis=0.8),), T) is None          # made for other settings
    assert own.room_planned(c, (item(),), T) is None and c.room_rules is None                     # not chosen
    assert own.room_planned(c, (item(follow_day_plan=True, house_settings=True),), T) is None
    assert own.room_planned(c, (), T) is None
    both = emhass_home(emhass_plan(0, 0, 900))
    from tests.test_877_emhass_bridge import T as other
    both.room_plan = {"ts": other, "blocks": [{"start": other, "end": other + 7200, "on": True}], "rules": None}
    assert own.room_planned(both, (follow,), other) == "rest" and own.shown(both, other, 3600, 2700) == {}


def test_a_home_without_emhass_stops_at_the_target_in_a_planned_rest():
    warm = replace(FRAME, room_c=21.2, target_c=21.0, running=True)
    assert room_advice(warm, (item(follow_day_plan=True),), FRAME.observed) == "keep_native"
    assert room_advice(replace(warm, planned="rest"), (item(follow_day_plan=True),), FRAME.observed) == "consider_stop"


HOUSE = {"fit": FIT, "cooldown": COOLDOWN, "room_c": 21.0, "target_c": 21.0, "supply_c": lambda o: 35.0, "cop_at": None, "hp_max_kw": 3.0}


def rules_of(**values):
    return {key: value for key, value in {**PREFS, **values}.items() if key in own.RULES}


async def update(hass, c, **changes):
    async def run(fn):
        return fn()
    given = dict(now=T, civil_end=T + 14 * 3600, house=HOUSE, prices=[(T - 60, 0.3)], kind="fixed", listed=[], export_price=None,
                 forecast=lambda a, b: 9.0, spare={})
    await own.async_update(NS(async_add_executor_job=run), c, **{**given, **changes})
    return c.room_plan


async def test_the_plan_is_made_only_when_the_user_wants_it():
    c = NS(room_rules=None, room_targets=None, room_plan={"old": 1}, detector=None, data=None)
    assert await update(None, c) is None
    c.room_rules = rules_of()
    plan = await update(None, c)
    assert plan["rules"] == c.room_rules and plan["blocks"][-1]["end"] == T + 86400
    assert (await update(None, c, kind=None, prices=[]))["blocks"][-1]["end"] == T + 86400        # fewer starts without a price
    assert (await update(None, c, kind="entity"))["blocks"][-1]["end"] == T + 14 * 3600          # the price of now is no forecast
    listed = [(T - 60, 0.3), (T + 5 * 3600, None)]
    assert (await update(None, c, kind="entity", listed=listed))["blocks"][-1]["end"] == T + 5 * 3600
    assert await update(None, c, forecast=lambda a, b: None) is None
    c.room_rules = rules_of(follow_room_setpoint=True)
    assert await update(None, c, house={**HOUSE, "target_c": None}) is None
    c.room_rules = rules_of(follow_room_setpoint=True, day_targets=DAY)
    assert await update(None, c, house={**HOUSE, "target_c": None, "cop_at": lambda o: 4.2, "supply_c": None}, spare={T: 1.0})


def test_what_several_targets_bring():
    house = dict(ua_kw_k=0.2, capacity_kwh_k=10.0, gains_kw=0.3, max_kw=3.0, export=0.05)

    def day(target, price=lambda hour: 0.3, spare=0.0):
        return [room_compare.Slot(9.0, target(k / 2), 4.0, price(k / 2), spare) for k in range(48)]
    same = lambda c: lambda hour: c      # noqa: E731
    # One K more all day loses 0.2 kW/K x 24 h = 4.8 kWh of heat, 1.2 kWh of electricity at COP 4.
    assert room_compare.compare(day(same(22.0)), 21.0, **house) == {"base_c": 21.0, "kwh": 1.2, "cost": 0.36}
    assert room_compare.compare(day(same(20.0)), 21.0, **house) == {"base_c": 21.0, "kwh": -1.2, "cost": -0.36}
    assert room_compare.compare(day(same(21.0)), 21.0, **house) == {"base_c": 21.0, "kwh": 0.0, "cost": 0.0}
    assert room_compare.compare(day(same(22.0), price=same(None)), 21.0, **house)["cost"] is None
    assert room_compare.compare(day(same(22.0), spare=9.0), 21.0, **house)["cost"] == 0.06              # sun at the export price
    # Colder in the cheap hours and warming up in the dear ones: hardly less electricity, but more money.
    dear = room_compare.compare(day(lambda h: 21.0 if 17 <= h < 22 else 20.0, price=lambda h: 0.9 if 17 <= h < 20 else 0.1), 21.0, **house)
    assert dear["kwh"] < 0 < dear["cost"]
    assert room_compare.compare(day(same(22.0))[:47], 21.0, **house) is None


async def test_the_comparison_follows_the_settings_and_the_weather():
    c = NS(room_rules=None, room_targets=rules_of(day_targets=DAY), detector=None, data=None)
    assert await update(None, c) is None                                    # no own plan, still a comparison
    assert c.room_compare["base_c"] == PREFS["setpoint"] and c.room_compare["kwh"] < 0 and c.room_compare["cost"] < 0
    await update(None, c, forecast=lambda a, b: 1.0)
    assert (c.room_compare["kwh"], c.room_compare["cost"]) == (0, 0)        # heating does not stop in the cold
    await update(None, c, kind=None, prices=[])
    assert c.room_compare["kwh"] < 0 and c.room_compare["cost"] is None
    await update(None, c, kind="entity")
    assert c.room_compare["cost"] is None                                   # the price of now is no price of tonight
    for changes in (dict(forecast=lambda a, b: None), dict(house={**HOUSE, "fit": {**FIT, "published": False}}),
                    dict(house={**HOUSE, "cooldown": {}})):
        await update(None, c, **changes)
        assert c.room_compare is None
    c.room_targets = rules_of(day_targets=DAY, follow_room_setpoint=True)
    await update(None, c, house={**HOUSE, "target_c": None})
    assert c.room_compare is None


def test_how_long_the_heat_pump_heats_or_rests():
    cycle = lambda mode: NS(detector=NS(snapshot=lambda: {"start_ts": T - 600, "mode": mode}), data=None)      # noqa: E731
    assert own._since(cycle("heating"), T) == (True, 10) and own._since(cycle("dhw"), T) == (False, 10)
    assert own._since(NS(data=NS(last_record={"end_ts": T - 1200})), T) == (False, 20)
    assert own._since(NS(data=NS(last_record=None)), T) == (False, 1440)


# ---------- several targets a day ----------

def test_the_target_of_each_part_of_the_day():
    at = lambda clock, text=DAY: room_day.at({"day_targets": text}, clock)      # noqa: E731
    assert [at(m) for m in (0, 359, 360, 1019, 1020, 1320, 1439)] == [18, 18, 19, 19, 22, 18, 18]
    assert at(None) is None and at(0, "off") is None and room_day.at({}, 0) is None
    assert room_day.valid({}) and room_day.valid({"day_targets": DAY}) and room_day.valid({"day_targets": "06:00=20.5"})
    for bad in ("", "6:00=19", "06:00=14", "06:00=20.3", "06:00=19,06:00=20", "17:00=19,06:00=20", "24:00=19", 5, None,
                "01:00=19,02:00=19,03:00=19,04:00=19,05:00=19"):
        assert not room_day.valid({"day_targets": bad}), bad


async def test_room_control_steers_to_the_target_of_the_hour(hass):
    s = home(hass)
    prefs = dict(room(s, follow_room_setpoint=True, day_targets=DAY, night_hours="22:00-06:00", night_setpoint=17).inputs)
    frame = replace(FRAME, target_c=None, minute=1020)
    assert [room_target(replace(frame, minute=m), prefs) for m in (400, 1020, 1330)] == [19, 22, 17]
    before = room(s)
    assert before == room(s, day_targets="off", follow_day_plan=False)               # a saved profile keeps its permission
    assert not {"day_targets", "follow_day_plan"} & set(dict(before.inputs))
    assert dict(room(s, follow_day_plan=True).inputs)["follow_day_plan"] is True
    for bad in ({"day_targets": "late"}, {"follow_day_plan": 1}):
        with pytest.raises(Blocked, match="invalid_preferences"):
            room(s, **bad)
    source = profiles.Source(s.entry.entry_id, s.cycle.entity_id, "scope", None)
    row = profiles.present({ROOM: source}, dict(profiles={}, revision=1))[0]["profiles"][ROOM]
    assert (row["values"]["day_targets"], row["values"]["follow_day_plan"]) == ("off", False)


def test_comfort_trim_messages_and_past_days_use_the_same_target(monkeypatch):
    monkeypatch.setattr(native_room_night.time, "time", lambda: T)
    c = NS(room_rules={"x": 1})
    runtime = NS(tracker=NS(state={}, coordinator=c))
    row = {"values": {**PREFS, "day_targets": DAY}, "effective": "act"}
    native_room_night.update(runtime, {ROOM: row}, {ROOM: "act"}, {})
    assert c.room_day_target == 19 and c.room_rules
    assert native_room_night.lowered_auto({"room_setpoint_c": 21}, c) == {"room_setpoint_c": 19}
    from custom_components.daikin_cycle_ml.engine.native_trim_preferences import preview_trim
    from tests.native_trim_replay import installation

    installed, selected, _ = installation("act")
    trim = preview_trim((installed,), selected)
    trim = replace(trim, preferences=tuple(
        replace(p, value=True) if p.spec.name == "follow_room_setpoint" else p for p in trim.preferences))
    site = NS(native=True, runtime=runtime, plan=trim, cycle=lambda: NS(attributes={"automation": {}}))
    assert Provider.room_target(site) == 19.0
    native_room_night.update(runtime, {ROOM: {**row, "effective": "off"}}, {}, {})
    assert c.room_day_target is None and c.room_rules is None
    hour = lambda clock: dict(room=20.0, t_out=9, ts=datetime(2026, 12, 24, clock).timestamp())      # noqa: E731
    values = {**PREFS, "follow_room_setpoint": True, "day_targets": DAY}
    assert [native_observation._direction(ROOM, hour(h), values, None) for h in (9, 18)] == [-1, 0]


# ---------- prices and solar from EMHASS ----------

ROWS = [dict(unit_load_cost=p, unit_prod_price=0.04, P_PV=w, P_Load=400.0) for p, w in ((0.3, 0.0), (0.3, 1400.0), (0.1, 2400.0), (0.1, 2400.0))]
STARTS = [T + k * 1800 for k in range(4)]


def shared(rows=ROWS, **report):
    energy = emhass_energy.rows(rows, {"use_inputs": True}, STARTS)
    receipt = {"status": "captured", "validation": "monitored", "as_of": T, **report}
    return NS(emhass_active_bridge=NS(energy=energy, step=1800, closed=False, energy_report=receipt),
              emhass_report=receipt)


def test_the_values_of_the_last_checked_plan():
    found = emhass_energy.read(shared(), T + 60)
    assert found.prices == [(T, .3), (T + 1800, .3), (T + 3600, .1), (T + 5400, .1), (T + 7200, None)] and found.export == 0.04
    assert found.solar_wh([T, T + 3600, T + 7200]) == {T: 700.0, T + 3600: 2400.0}
    assert found.spare == {T: 0.0, T + 1800: 1.0, T + 3600: 2.0, T + 5400: 2.0}
    changing = [{**r, "unit_prod_price": k} for k, r in enumerate(ROWS)]
    assert emhass_energy.read(shared(changing), T).export is None
    assert emhass_energy.rows(ROWS, {}, STARTS) == {} == emhass_energy.rows([{**ROWS[0], "P_PV": None}], {"use_inputs": True}, STARTS[:1])


@pytest.mark.parametrize("report", [{"status": "unavailable"}, {"validation": "changed"}, {"as_of": None}, {"as_of": T - 1000}])
def test_no_values_from_an_old_or_unchecked_plan(report):
    assert emhass_energy.read(shared(**report), T) is None
    assert emhass_energy.read(NS(), T) is None
    closed = shared()
    closed.emhass_active_bridge.closed = True
    assert emhass_energy.read(closed, T) is None


async def test_the_day_plan_uses_them_only_without_an_own_source(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import plan_builder as pb
    from tests.test_639_savings import _with_history
    from tests.test_652_plan_builder import NOON, _wire

    c = await _with_history(hass)
    hours = await _wire(hass, c, NOON, monkeypatch)
    starts = [NOON + k * 1800 for k in range(48)]
    rows = [dict(unit_load_cost=0.5 if k < 8 else 0.2, unit_prod_price=0.04, P_PV=2000.0, P_Load=500.0) for k in range(48)]
    c.emhass_active_bridge = NS(energy=emhass_energy.rows(rows, {"use_inputs": True}, starts), step=1800, closed=False)
    c.emhass_report = {"status": "captured", "validation": "matched", "as_of": NOON}
    c.emhass_active_bridge.energy_report = c.emhass_report
    seen = {}

    async def spy(_hass, _coordinator, **given):
        seen.update(given)
    monkeypatch.setattr(own, "async_update", spy)
    first = await pb.async_refresh(hass, c, now=NOON)
    assert first["price"][13]["v"] == 0.17 and first["solar"][13]["kw"] == 3.0 and seen["export_price"] == 0.05
    c.energy_setup = {"lines": {}}
    second = await pb.async_refresh(hass, c, now=NOON)
    at = {row["ts"]: row["v"] for row in second["price"]}
    assert at[hours[13]] == 0.5 and at[hours[17]] == 0.2 and second["price_kind"] == "dynamic"
    assert second["solar"][13]["kw"] == 2.0 and second["price_evidence"]["status"] == "unconfirmed"
    assert seen["export_price"] == 0.04 and seen["spare"][NOON] == 1.5
    c.emhass_report["status"] = "unavailable"
    assert (await pb.async_refresh(hass, c, now=NOON))["price_kind"] is None
