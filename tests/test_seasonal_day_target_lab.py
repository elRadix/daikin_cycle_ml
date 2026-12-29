"""Private new room-plan tests against real DCM policies and mock fixtures."""

from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml import native_room_night
from custom_components.daikin_cycle_ml.engine.native_heat_plan import (
    room_release,
    room_target,
)
from custom_components.daikin_cycle_ml.engine.native_trim_advice import offset_advice
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import preview_trim
from custom_components.daikin_cycle_ml.native_actions import plan
from custom_components.daikin_cycle_ml.native_profiles import ROOM
from custom_components.daikin_cycle_ml.native_provider import Blocked, Provider
from homeassistant.util import dt as dt_util
from tests.native_trim_replay import installation
from tests.test_1086_fleet import scenario
from tests.test_1535_room_stop import chosen, home, room
from tests.test_1912_room_plan import FRAME, PREFS, T, item


@pytest.mark.parametrize(
    "local,fold,target",
    [
        ((2027, 3, 28, 1, 59), 0, 18),
        ((2027, 3, 28, 3, 0), 0, 20),
        ((2027, 10, 31, 2, 15), 0, 19),
        ((2027, 10, 31, 2, 15), 1, 19),
        ((2027, 10, 31, 3, 0), 0, 20),
    ],
)
def test_four_targets_use_civil_time_across_both_dst_transitions(local, fold, target):
    zone = ZoneInfo("Europe/Brussels")
    previous = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(zone)
    try:
        now = datetime(*local, tzinfo=zone, fold=fold).timestamp()
        from custom_components.daikin_cycle_ml.native_quiet import local_minute

        values = {
            **PREFS,
            "follow_room_setpoint": True,
            "day_targets": "00:00=18,02:00=19,03:00=20,17:00=22",
        }
        assert (
            room_target(replace(FRAME, minute=local_minute(now), target_c=None), values) == target
        )
    finally:
        dt_util.set_default_time_zone(previous)


@pytest.mark.parametrize(
    "fault",
    [
        {"outdoor_c": 2},
        {"outdoor_c": -7},
        {"defrost": True},
        {"learning": True},
        {"manual": True},
        {"protections_clear": False},
        {"elapsed_minutes": 59},
        {"observed": -21},
    ],
)
def test_planned_rest_cannot_override_frost_dhw_or_other_native_gates(fault):
    selected = item(follow_day_plan=True, day_targets="00:00=20,06:00=21,17:00=22,22:00=19")
    frame = replace(FRAME, planned="rest", room_c=22.5, minute=600, **fault)
    _, conditions = scenario(ROOM, "act", False)
    assert plan(selected, replace(conditions, frame=frame, stop_only=True), FRAME.observed) == ()


def test_only_own_stop_can_be_released_even_when_the_day_plan_demands_heat():
    selected = item(follow_day_plan=True, day_targets="00:00=21,06:00=22")
    frame = replace(FRAME, planned="heat", room_c=20, minute=600, running=False, elapsed_minutes=90)
    _, conditions = scenario(ROOM, "act", False)
    assert (
        plan(
            selected,
            replace(conditions, frame=frame, stop_only=True, readings=("off",)),
            FRAME.observed,
        )
        == ()
    )
    p = dict(selected.inputs)
    assert room_release(frame, p, 2699) == ""
    assert room_release(frame, p, 2700) == "demand"
    assert room_release(replace(frame, outdoor_c=-7), p, 1) == "frost"


async def test_four_targets_never_create_unverified_route(hass):
    site = home(hass, onecta=False, bridge=False)
    feature = room(site, follow_day_plan=True, day_targets="00:00=20,06:00=21,17:00=22,22:00=19")
    with pytest.raises(Blocked, match="missing_target"):
        chosen(hass, site, feature)


@pytest.mark.parametrize(
    "effective,own_target", [("advise", True), ("advise", False), ("act", True)]
)
def test_room_day_advice_or_fixed_trim_cannot_change_independent_control_target(
    monkeypatch, effective, own_target
):
    previous = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(ZoneInfo("Europe/Brussels"))
    try:
        monkeypatch.setattr(native_room_night.time, "time", lambda: T)
        coordinator = NS(room_rules=None)
        runtime = NS(tracker=NS(state={}, coordinator=coordinator))
        row = {"values": {**PREFS, "day_targets": "00:00=24"}, "effective": effective}
        native_room_night.update(runtime, {ROOM: row}, {ROOM: effective}, {})
        installed, selected, sample = installation("act")
        trim = preview_trim((installed,), selected)
        trim = replace(
            trim,
            preferences=tuple(
                replace(p, value=20.0)
                if p.spec.name == "target_temp"
                else replace(p, value=not own_target)
                if p.spec.name == "follow_room_setpoint"
                else p
                for p in trim.preferences
            ),
        )
        auto = {"room_setpoint_c": 20.0, "room_setpoint_source": "entity"}
        site = NS(
            native=True,
            runtime=runtime,
            plan=trim,
            cycle=lambda: NS(attributes={"automation": auto}),
        )
        site.room_target = lambda: Provider.room_target(site)
        current = Provider.current_plan(site)
        assert site.room_target() == 20.0
        assert offset_advice(current, replace(sample, room_c=20), sample.observed) is None
    finally:
        dt_util.set_default_time_zone(previous)


def test_room_day_act_can_share_target_when_trim_explicitly_follows_main(monkeypatch):
    prior = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(ZoneInfo("Europe/Brussels"))
    try:
        monkeypatch.setattr(native_room_night.time, "time", lambda: T)
        coordinator = NS(room_rules=None)
        runtime = NS(tracker=NS(state={}, coordinator=coordinator))
        native_room_night.update(
            runtime,
            {ROOM: {"values": {**PREFS, "day_targets": "00:00=24"}, "effective": "act"}},
            {ROOM: "act"},
            {},
        )
        installed, selected, sample = installation("act")
        trim = preview_trim((installed,), selected)
        trim = replace(
            trim,
            preferences=tuple(
                replace(p, value=True) if p.spec.name == "follow_room_setpoint" else p
                for p in trim.preferences
            ),
        )
        site = NS(
            native=True,
            runtime=runtime,
            plan=trim,
            cycle=lambda: NS(
                attributes={
                    "automation": {"room_setpoint_c": 20.0, "room_setpoint_source": "entity"}
                }
            ),
        )
        site.room_target = lambda: Provider.room_target(site)
        assert site.room_target() == 24.0
        assert offset_advice(Provider.current_plan(site), sample, sample.observed) is not None
    finally:
        dt_util.set_default_time_zone(prior)


def test_active_shared_day_target_cannot_replace_live_installation_verification():
    installed, selected, _ = installation("act")
    trim = preview_trim((installed,), selected)
    trim = replace(
        trim,
        preferences=tuple(
            replace(p, value=True) if p.spec.name == "follow_room_setpoint" else p
            for p in trim.preferences
        ),
    )

    def lost():
        raise Blocked("installation_changed")

    site = NS(
        native=True,
        runtime=NS(tracker=NS(coordinator=NS(room_day_target=24.0))),
        plan=trim,
        cycle=lost,
    )
    with pytest.raises(Blocked, match="installation_changed"):
        Provider.room_target(site)


def test_day_target_remains_available_for_advice_and_disappears_when_permission_drops(monkeypatch):
    prior = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(ZoneInfo("Europe/Brussels"))
    try:
        monkeypatch.setattr(native_room_night.time, "time", lambda: T)
        coordinator = NS(room_rules=None)
        runtime = NS(tracker=NS(state={}, coordinator=coordinator))
        heard = []

        def observe_advice(values, target, learned, **kwargs):
            heard.append(target)

        monkeypatch.setattr(native_room_night.room_night, "advice", observe_advice)
        row = {
            "values": {
                **PREFS,
                "day_targets": "00:00=24",
                "night_hours": "22:00-06:00",
                "night_setpoint": 18,
                "follow_room_setpoint": False,
            },
            "effective": "advise",
        }
        for mode, expected in (("act", 24), ("ask", 24), ("advise", None), ("off", None)):
            # Stored effective value is often 'advise' before enrollment;
            # actual function mode is derived from admission/outcome.
            native_room_night.update(runtime, {ROOM: row}, {ROOM: mode}, {})
            assert coordinator.room_day_target == expected
            assert coordinator.room_night["acts"] is (mode in ("act", "ask"))
        assert heard == []  # the whole-day comparison now replaces the old night advice
        assert coordinator.room_targets["day_targets"] == "00:00=24"
    finally:
        dt_util.set_default_time_zone(prior)
