"""Price, solar, COP, comfort and native readback for one learned window."""
from dataclasses import replace
from datetime import UTC
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import native_actions, native_decisions, native_profiles, native_routes
from custom_components.daikin_cycle_ml.engine import dhw_learned as learned
from homeassistant.core import State
from tests.test_651_dhw_profile import MON
from tests.test_1355_routes import HOT, route_conditions, standalone_site

H = 3600


def inputs():
    rows = [{"ts": MON + h * H, "t": 5} for h in range(10)]
    profile = {"ready": True, "weekdays": {"monday": {"days": 4, "slots": [
        {"slot": 14, "p": 1, "kwh_draw": 1.2}]}}}
    return dict(now=MON, zone=UTC, forecast={"ok_ts": MON, "rows": rows}, profile=profile,
                water={"litres": 230, "comfort_plan": {"tank_c": 46, "heating": False, "status": "enough"},
                       "standing_loss_k_per_h": 0.05, "hp_max_tank_c": 56, "hp_max_proven_tank_c": 56},
                schedule={"ts": MON, "source": "schedule", "current": {"enabled": True, "id": "a"},
                          "reheats": [dict(weekday="daily", time_s=h*H, schedule="a") for h in (5, 15)],
                          "legionella": {"status": "ok", "scheduled": {"enabled": 1, "interval": 3, "start_hour": 3, "duration_min": 40}}, "learned_kw": 4,
                          "learned_cop": dict(a=2, b=0.1, t_min=0, t_max=15)},
                prices=[{"ts": MON + h * H, "v": 0.3} for h in range(10)], spare={}, previous={}, export_rate=0.05)


def test_price_solar_efficiency_and_expiry():
    data = inputs()
    scheduled = learned.choose(**data)
    assert scheduled["reason"] == "schedule" and scheduled["draw_ts"] == MON + 7 * H
    assert scheduled["reserve_kwh"] == 1 and scheduled["target_c"] == 51
    data["prices"][2]["v"] = 0.1
    data["water"]["standing_loss_k_per_h"] = 0
    assert learned.choose(**data)["reason"] == "price"
    data["spare"] = {MON + H: 3}
    best = learned.choose(**data)
    assert best["start_ts"] == MON + H and best["reason"] == "solar" and best["saving_cost"] > 0
    data["previous"] = dict(best, as_of=MON + H - 30)
    data["now"] += H
    data["water"]["comfort_plan"]["heating"] = True
    assert learned.choose(**data)["start_ts"] == best["start_ts"]
    data["previous"] = {}
    assert learned.choose(**data) is None
    data = inputs()
    for r in data["forecast"]["rows"][:2]:
        r["t"] = 14
    assert learned.choose(**data)["reason"] == "cop"
    assert learned.choose(**{**data, "prices": []})["reason"] == "schedule"
    data["forecast"]["rows"][2]["t"] = 100
    assert learned.choose(**data)["compared"] < 6
    data["water"]["hp_max_tank_c"] = 46
    assert learned.choose(**data) is None


def test_reject_incomplete_or_conflicting_windows():
    single = inputs()
    single["schedule"]["reheats"] = [dict(weekday="monday", time_s=H, schedule="a")]
    assert learned.choose(**single) is None
    d = inputs()
    d["schedule"]["reheats"].append(dict(weekday="friday", time_s=H, schedule="a"))
    d["schedule"]["reheats"].append(dict(weekday="monday", time_s=90000, schedule="a"))
    d["schedule"]["reheats"] = d["schedule"]["reheats"][1:]
    assert learned.choose(**d) is None
    d = inputs()
    d["profile"]["weekdays"]["monday"]["days"] = 1
    assert learned.choose(**d) is None
    d = inputs()
    d["profile"]["weekdays"]["monday"]["slots"][0]["slot"] = 11
    assert learned.choose(**d) is None
    d = inputs()
    d["profile"]["weekdays"]["monday"]["slots"].append(dict(slot=4, p=1, kwh_draw=0.25))
    assert learned.choose(**d)["compared"] == 3
    d["schedule"]["legionella"]["status"] = "overdue"
    assert learned.choose(**d) is None
    assert learned._cost(1800, 1, [], {0: 2}) == (None, 0)
    assert learned._cost(1800, 1, [], {0: 2, H: 2}) == (None, 1)


def test_strategy_exposed_only_to_native_profiles():
    src = native_profiles.Source("one", "sensor.cycle", "scope", None)
    view, _ = native_profiles.present({HOT: src}, {"profiles": {}, "revision": 0})
    assert "learned" in view["profiles"][HOT]["fields"]["strategy"]["choices"]
    assert view["profiles"][HOT]["values"]["strategy"] == "move"


@pytest.mark.parametrize("role,backend", [("target", "espaltherma_v2"), ("switch", "p1p2"), ("performance", "onecta")])
@pytest.mark.parametrize("mode", ["ask", "act"])
async def test_window_readback_and_restore(hass, tmp_path, role, backend, mode):
    site = await standalone_site(hass, tmp_path, HOT, role, mode, strategy="learned")
    site.item = replace(site.item, zone="main")
    c = route_conditions(site, HOT, backend, role)
    now = site.now
    c = replace(c, slot=None, tank_request="", boost_limit_c=50)
    slot = dict(start_ts=now, end_ts=now+H, target_c=50, reheat_ts=now, as_of=now)
    water = dict(status="enough", tank_c=46, tank_sample_ts=now, learned_window=slot)
    coord = SimpleNamespace(dhw_usage={"comfort_plan": water, "hp_max_tank_c": 55, "hp_max_proven_tank_c": 55})
    target = State(c.targets[0], str(c.readings[0]), {"min": 30, "max": 60, "step": 1})

    def evaluate(revision=None):
        return native_routes.window(site.item, c, {}, target, now, 100, coord, revision)

    assert evaluate("emhass").veto
    actual = evaluate()
    def review(view):
        return native_decisions.review(c.frame, now, (site.item,), frozenset(), {}, {}, {}, view, {}, (),
                                       "joint_model_unverified")["decisions"][HOT]

    assert review(water) == "review_boost"
    assert review(dict(status="enough")) == "keep_schedule"
    assert not actual.veto and actual.slot.maximum == 50
    assert not native_actions.plan(site.item, replace(actual, tank_request=""), now)
    coord.dhw_usage["hp_max_proven_tank_c"] = None          # #2042: without proof not above the own setting
    water["scheduled_reheat"] = {"target_c": 48}
    assert evaluate().veto
    water["scheduled_reheat"] = {"target_c": 50}
    assert bool(evaluate().veto) is (role == "target")      # that route reads the own setting from its control
    coord.dhw_usage["hp_max_proven_tank_c"] = 55
    if role == "target":
        assert not native_actions.plan(site.item, replace(actual, readings=(50,)), now)
        slot["reheat_ts"] = now+H
        assert evaluate().veto
        slot["reheat_ts"] = now
        slot["target_c"] = 53
        assert native_actions.plan(site.item, evaluate(), now)[0].after == 53
    else:
        slot["target_c"] = 53
        assert evaluate().veto
    slot["target_c"] = 50
    slot["as_of"] = now-121
    assert evaluate().veto
    slot["as_of"] = now
    site.live = replace(site.live, conditions=actual)
    for returning in (False, True):
        reply = await site.run(return_due=returning, approved="", approved_at=0)
        if mode == "ask" and not returning:
            assert reply.startswith("ask:")
            reply = await site.run(approved=reply[4:], approved_at=site.now)
        assert reply == ("returning" if returning else "sending")
        site.observe()
        assert await site.run() == "confirmed"
    assert site.live.conditions.readings == c.readings
    assert len(site.calls) == 2


async def test_window_on_usage_sensor(hass):
    from tests.test_574_blueprint_support import _setup

    await hass.config.async_set_time_zone("UTC")
    entry = await _setup(hass)
    c = entry.runtime_data
    data = inputs()
    c.dhw_usage = data["water"]
    c.dhw_schedule = data["schedule"]
    c.dhw_tank.profile = data["profile"]
    c._weather = data["forecast"]
    c.day_plan = {"price": data["prices"], "ts": MON}
    c.energy_setup = {"lines": {"tank": {"litres": 230}}}
    c.dhw_tank._refresh_window(MON)
    assert c.dhw_usage["comfort_plan"]["learned_window"]["target_c"] == 51


def test_solar_export_cost_and_missing_tariffs():
    data = inputs()
    data["water"]["standing_loss_k_per_h"] = 0
    data["spare"] = {MON: 5}
    assert learned.choose(**data)["reason"] == "solar"
    data["export_rate"] = 0.4
    assert learned.choose(**data)["reason"] == "schedule"
    data["export_rate"] = None
    assert learned.choose(**data)["reason"] == "schedule"
    data["prices"][0]["v"] = None
    assert learned.choose(**data)["reason"] == "schedule"


async def test_onecta_real_shape_and_selector(hass):
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    from tests.test_574_blueprint_support import _setup
    from tests.test_642_dhw_schedule import REAL, _with_onecta

    entry = await _setup(hass)
    c = entry.runtime_data
    tank = c.dhw_tank
    reg = er.async_get(hass)
    platform = "daikin_onecta"
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id,
                                                    identifiers={(platform, "water")})
    heater = reg.async_get_or_create("water_heater", platform, "gateway_tank", device_id=device.id, config_entry=entry)
    hass.states.async_set(heater.entity_id, "auto")
    assert tank._selected_schedule() is None
    select = reg.async_get_or_create("select", platform, "gateway_tank_schedule", device_id=device.id, config_entry=entry)
    await _with_onecta(hass, {heater.entity_id: REAL["water_heater.water_heater"]})
    hass.states.async_set(select.entity_id, "off")
    assert not (await tank.async_judge_schedule(MON))["current"]["enabled"]
    hass.states.async_set(select.entity_id, "User defined")
    plan = await tank.async_judge_schedule(MON)
    assert plan["current"]["enabled"] and plan["current"]["id"] == "scheduleHeatingMode1"
    assert plan["reheats"][0]["time_s"] == 11 * H
    hass.states.async_set(select.entity_id, "Other")
    assert tank._selected_schedule() != tank._selection
    assert not (await tank.async_judge_schedule(MON))["current"]["enabled"]
