"""A Planner function earns its evidence and permission also while the heating is off (#1766)."""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest

from custom_components.daikin_cycle_ml import native_observation as obs
from custom_components.daikin_cycle_ml.engine.native_heat_plan import Frame, _fresh
from custom_components.daikin_cycle_ml.native_profiles import MILD, PRICE, ROOM, SUN
from tests.test_1086_live_provider import blueprint, pilot, real_reload  # noqa: F401
from tests.test_1537_observation_days import installed  # noqa: F401
from tests.test_1553_offset_by_p1p2 import authorize, unit  # noqa: F401

OFF = dict(heating=False, running=False, run_min=None, safe_to_adjust=False)


def test_rest_never_hides_a_protection():
    now = time.time()
    frame = Frame("e", "main", 1, 1, now, 21.0, 9.0, False, None, False, False, False, False)
    assert not _fresh(frame, now) and _fresh(obs.at_rest(frame, OFF), now)
    water = obs.at_rest(Frame("e", "main", 1, 1, now, 21.0, 9.0, True, 20, False, False, False, False), dict(OFF, running=True))
    assert water.running is False           # a hot-water run is no heating run
    for auto in (dict(OFF, mode="cooling"), dict(OFF, heating=True), dict(OFF, heating=None),
                 dict(OFF, heating_schedule={"block": "eco"})):
        assert obs.at_rest(frame, auto) is frame
    assert obs.at_rest(frame, OFF, held=True) is frame
    for wrong in (dict(defrost=True), dict(learning=True), dict(manual=True), dict(observed=now - 600)):
        assert not _fresh(obs.at_rest(Frame(**{**vars_of(frame), **wrong}), OFF), now)


def vars_of(frame):
    return {name: getattr(frame, name) for name in frame.__dataclass_fields__}


def test_comfort_trim_is_judged_without_a_run_but_not_at_its_start():
    tracker, values = NS(state={"changes": []}), {"target_temp": 21.0}
    ready = dict(OFF, room_c=20.0, defrost=False, curve_learning=False)
    assert obs.trim_sample(tracker, ready, values) == (1.0, True)
    assert obs.trim_sample(tracker, dict(ready, heating=True), values) == (0, False)
    assert obs.trim_sample(tracker, dict(ready, defrost=True), values) == (0, False)


def test_solar_boost_needs_no_judged_forecast():
    assert obs.past(NS(), SUN, {}) == (0, True) and obs.past(NS(), PRICE, {}) == (0, False)     # #1982


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_functions_without_connection_are_judged_with_the_heating_off(hass, installed):  # noqa: F811
    s = installed
    coordinator = s.entry.runtime_data
    # This test supplies each independent observation itself. The actual poll
    # becomes due when the freezer advances and would replace that synthetic
    # room/heating sample with the pilot's unrelated device readings.
    coordinator.update_interval = None
    coordinator._async_unsub_refresh()
    cycle = next(state for state in hass.states.async_all("sensor") if "automation" in state.attributes)
    auto = dict(cycle.attributes["automation"], **OFF, room_c=25, outdoor_c=16, defrost=False, curve_learning=False,
                room_setpoint_c=21, room_setpoint_source="entity")
    for n in range(3):
        coordinator.data.last_sample_ts = coordinator.data.last_success_ts = time.time()
        hass.states.async_set(cycle.entity_id, cycle.state, dict(cycle.attributes, controls={}, automation=dict(auto)))
        s.runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert s.runtime.status["function_progress"][ROOM]["progress"]["last"] == coordinator.data.last_sample_ts
        if n < 2:
            s.freezer.tick(1000)
    status = s.runtime.status
    for name in (ROOM, MILD):
        assert status["function_progress"][name]["progress"]["scored"], name
    assert status["native_trim"]["progress"]["scored"]


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_permission_without_heating_and_the_change_still_waits(hass, unit):  # noqa: F811
    s = unit
    running = {k: s.auto.get(k) for k in OFF}
    s.auto.update(OFF)
    solar, s.auto["solar_boost"] = s.auto["solar_boost"], {"want": False}
    await s.scan(0, 0)
    assert s.runtime.status["native_advice"]["decisions"][SUN] == "protected_or_stale"     # the card stays honest
    assert s.runtime.rest_proposals == {SUN: "no_opportunity"}
    s.auto["solar_boost"] = solar
    with pytest.raises(AssertionError, match="idle"):         # authorized, and nothing is sent
        await authorize(s)
    assert not s.calls and SUN in s.runtime.enrolled
    s.auto.update(running, heating=True)
    await s.scan(0, 0)
    assert len(s.calls) == 1
