"""#2038: automatic DHW commands must respect current bounds at transport."""
from types import SimpleNamespace as NS

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import dhw_follow as df
from tests.test_1614_tank_target import heat_pump  # noqa: F401
from tests.test_1957_follow_advice import DAY, NUMBER, RUN, tank  # noqa: F401
from tests.test_v2_restart_open_cycle_e2e import _mk_db


@pytest.mark.parametrize(("scenario", "base", "by", "short", "learned", "reach", "ceiling", "solar", "expected", "upper"), [
    ("normal_safe", 51, "set", False, 57, 59, 61, "off", 57, 59),
    ("busy_safe", 51, "set", True, 59, 59, 61, "off", 59, 59),
    ("live_lower", 51, "set", False, 57, 59, 55, "off", None, 55),
    ("lost_history", 51, "set", False, 57, None, 61, "off", None, 51),
    ("downward", 51, "set", False, 46, None, 61, "off", 46, 51),
    ("manual_held", 60, "set", True, 59, 59, 59, "off", 60, 59),
    ("curve_not_held", 60, "curve", True, 59, 59, 59, "off", None, 59),
    ("solar_live_bound", 51, "set", False, 53, 59, 59, "act", None, 59),
    ("solar_positive", 51, "set", False, 53, 59, 61, "act", 60, 60),
    ("commit_then_shrink", 51, "set", False, 59, 59, 61, "off", None, 55),
    ("unknown_live", 51, "set", False, 57, 59, -1, "off", None, None),
    ("commit_then_lost_history", 51, "set", False, 57, 59, 61, "off", None, 51),
    ("commit_then_solar_off", 51, "set", False, 53, 59, 61, "act", None, 53),
    ("commit_then_installer_lower", 51, "set", False, 57, 59, 61, "off", None, 55),
    ("commit_then_solar_history_lost", 51, "set", False, 53, 59, 61, "act", None, 51),
    ("commit_then_water_off", 51, "set", False, 57, 59, 61, "off", None, 51),
])
async def test_real_journal_then_actual_send_rule_a(
    tank, tmp_path, monkeypatch, scenario, base, by, short, learned, reach, ceiling, solar, expected, upper,  # noqa: F811
):
    db = await _mk_db(tmp_path)
    tank.coordinator.db = db
    c = tank.coordinator
    now = RUN - 600
    c.dhw_usage |= {"litres": 230, "hp_max_proven_tank_c": 59.0}
    c.control = NS(native=NS(status={"requested_modes": {"solar_boost": solar},
                                    "function_modes": {"solar_boost": solar}}))
    c.data = NS(attrs={"BSH": 0})
    c.solar_plan = {"ts": now - 60, "plan": {"base_src": "learned", "rows": [
        {"ts": RUN, "spare": 5.0}, {"ts": RUN + 3600, "spare": 5.0}]}}
    tank.found.update(target_c=float(base), by=by)
    tank.hold(base, ceiling=float(ceiling))
    f = tank.follow
    try:
        await f.async_load()
        assert await f.turn(True, tank.found)
        assert (await db.async_get_model_state(df.KEY))["base"] == base
        f.days.clear()
        row = {"reheat_ts": RUN, "target_c": None, "short": True, "best_c": float(learned)} if short else {
            "reheat_ts": RUN, "target_c": float(learned)}
        f.learn([row, {"reheat_ts": RUN + DAY, "target_c": 46.0}], RUN - DAY)
        c.dhw_usage["hp_max_proven_tank_c"] = reach
        tank.live(now)
        tank.hold(base, ceiling=float(ceiling))
        # Capture the actual committed pending state, not an in-memory guess.
        commit = db.async_set_model_state
        committed = []
        async def record_then_change(key, state):
            await commit(key, state)
            pending = state.get("pending") if key == df.KEY and isinstance(state, dict) else None
            if isinstance(pending, dict) and pending.get("sent") is False:
                readback = await db.async_get_model_state(key)
                assert readback["pending"] == pending
                committed.append(pending["goal"])
                if len(committed) == 1:
                    if scenario == "commit_then_shrink":
                        assert pending["goal"] == 59.0
                        tank.hold(base, ceiling=55.0)
                    elif scenario == "commit_then_lost_history":
                        c.dhw_usage["hp_max_proven_tank_c"] = None
                    elif scenario == "commit_then_solar_off":
                        c.control.native.status["function_modes"]["solar_boost"] = "off"
                    elif scenario == "commit_then_installer_lower":
                        tank.found["max"] = 55.0
                    elif scenario == "commit_then_solar_history_lost":
                        c.dhw_usage["hp_max_proven_tank_c"] = None
                    elif scenario == "commit_then_water_off":
                        tank.water_off = lambda now: ("water_heater.test", True)
        monkeypatch.setattr(db, "async_set_model_state", record_then_change)
        calls = async_mock_service(tank.hass, "number", "set_value")
        await f.async_tick(now)
        values = [call.data["value"] for call in calls]
        if values:
            # Every emitted command had its matching durable journal written first.
            assert values[0] in committed
        if scenario == "commit_then_shrink":
            assert committed and tank.hass.states.get(NUMBER).attributes["ceiling"] == 55.0
        if expected is not None:
            assert values == ([] if expected == base and by == "set" else [float(expected)])
        if upper is None:
            assert not values
        else:
            assert all(value <= upper for value in values), (scenario, values, upper, committed)
        # Actual persistent state is readable after the attempted command.
        saved = await db.async_get_model_state(df.KEY)
        assert isinstance(saved, dict)
        if scenario.startswith("commit_then_"):
            assert committed and not values and saved["pending"]["sent"] is False
            tank.live(now + 1)
            tank.hold(base, ceiling=55.0 if scenario == "commit_then_shrink" else float(ceiling))
            await f.async_tick(now + 1)
            assert not calls and (await db.async_get_model_state(df.KEY)).get("pending") is None
    finally:
        f.close()
        tank.target_change.close()
        await db.async_close()


@pytest.mark.parametrize("reason", ["blocked", "off_grid", "offline"])
async def test_current_bound_gate_refuses_invalid_control(tank, reason):  # noqa: F811
    now = RUN - 600
    f = tank.follow
    tank.coordinator.dhw_usage["hp_max_proven_tank_c"] = 59.0
    try:
        await f.async_load()
        assert await f.turn(True, tank.found)
        found = dict(tank.found)
        goal = 53.0
        assert f._automatic_target_allowed(found, goal, now, solar=False)
        if reason == "blocked":
            found["reason"] = "smart"
        elif reason == "off_grid":
            goal = 53.5
        else:
            tank.hass.states.async_remove(NUMBER)
        assert not f._automatic_target_allowed(found, goal, now, solar=False)
    finally:
        f.close()
        tank.target_change.close()
