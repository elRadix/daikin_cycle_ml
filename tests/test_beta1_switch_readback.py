"""prod-1 on 2.0.0-beta.1 (2026-12-13): the control sensor said ``external``
with six external changes, while only the blueprints had acted.

Every one was ``switch.bridge0_mode_altherma_on`` (P1/P2 bridge, role
heat_pump_switch) turning off / on about 1.5 s after the room start / stop
blueprint wrote ``off`` / ``on`` on Onecta's climate. An on / off value has
no number, so the readback check gave up and the switch was counted as an
outside change. Timestamps and values below are the user's control log.
"""
from __future__ import annotations

from custom_components.daikin_cycle_ml.engine import control_tracker as ct

SS = "automation.daikin_cycle_ml_room_temperature_start_stop"
ONECTA = "climate.altherma_leaving_water_offset"
SWITCH = "switch.bridge0_mode_altherma_on"
BRIDGE = "climate.bridge0_lwt_deviation_heating"
ROLES = {SWITCH: "heat_pump_switch", BRIDGE: "lwt_offset", ONECTA: "lwt_offset",
         "number.daikin_leaving_water_offset": "lwt_offset"}

# (blueprint write ts, kind, old, new), (switch change ts, old, new)
LOG = [((1797168300.7364478, "stop", "heat", "off"), (1797168303.1876564, "on", "off")),
       ((1797171301.144819, "start", "off", "on"), (1797171303.213852, "off", "on")),
       ((1797174900.8259814, "stop", "heat", "off"), (1797174902.2732103, "on", "off")),
       ((1797180600.8792114, "start", "off", "on"), (1797180602.3019063, "off", "on"))]


def _state() -> dict:
    st = ct.new_state()
    st["entity_roles"] = dict(ROLES)
    return st


def test_switch_following_the_start_stop_blueprint_is_a_readback() -> None:
    st = _state()
    for (wts, kind, old, new), (sts, sold, snew) in LOG:
        ct.record_action(st, now=wts, automation=SS, blueprint="room_temp_climate_start_stop",
                         kind=kind, entity=ONECTA, old=old, new=new)
        ct.record_change(st, now=sts, entity=SWITCH, old=sold, new=snew, by="pending")
    end = LOG[-1][1][0] + ct.MATCH_S + 1
    ct.resolve_changes(st, end)
    assert [c["by"] for c in st["changes"]] == ["readback"] * 4          # old code: 4 x external
    out = ct.summary(st, end)
    assert out["external_changes_24h"] == 0 and out["state"] != "external"


def test_switch_against_the_last_write_stays_external() -> None:
    st = _state()
    (wts, kind, old, new), _ = LOG[1]                                     # the blueprint started it
    ct.record_action(st, now=wts, automation=SS, blueprint="room_temp_climate_start_stop",
                     kind=kind, entity=ONECTA, old=old, new=new)
    ct.record_change(st, now=wts + 600, entity=SWITCH, old="on", new="off", by="pending")   # someone else
    ct.record_change(st, now=wts + ct.READBACK_S + 600, entity=SWITCH, old="off", new="on", by="pending")  # too late
    ct.resolve_changes(st, wts + ct.READBACK_S + 600 + ct.MATCH_S + 1)
    assert [c["by"] for c in st["changes"]] == ["external", "external"]


def test_a_setpoint_write_says_nothing_about_on_off() -> None:
    assert ct._on_off({"kind": "step", "entity": "number.daikin_leaving_water_offset", "new": 1}) is None
    assert ct._on_off({"kind": "step", "entity": "climate.x", "new": "heat/1.0"}) == "on"
    assert ct._on_off({"by": "user", "entity": "switch.x", "new": "turn_off"}) == "off"


async def test_restart_keeps_ownership_until_the_automation_was_off(hass) -> None:
    """prod-1 after installing beta.1: ``controlled_entities`` was empty
    because the restart gave every automation a new ``last_changed`` after
    the last write; the summary fell back to "external"."""
    from custom_components.daikin_cycle_ml import control
    from tests.test_574_blueprint_support import _setup
    from tests.test_683_control_ownership import A, OFFSET, TRIM, _add, _sensor

    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    _sensor(hass, "sensor.hp1", entry.entry_id, {"backends": ["onecta"], "onecta": {"lwt_offset": OFFSET}})
    tracker.report({"automation": A, "blueprint": TRIM, "kind": "step", "entity": OFFSET, "old": 1, "new": 0})
    tracker.state["controllers"][A]["actions"][-1]["ts"] -= 3600          # written an hour before the restart
    _add(hass, [(A, TRIM, {"dcm_sensor": "sensor.hp1"})])                 # restored "on" at the restart
    assert tracker.summary()["controlled_entities"] == {OFFSET: A}       # old code: {}
    hass.states.async_set(A, "off")                                       # turned off ...
    tracker.summary()
    hass.states.async_set(A, "on")                                        # ... and on again: a fresh start
    assert tracker.summary()["controlled_entities"] == {}
    assert tracker.state["off_seen"][A] > 0
