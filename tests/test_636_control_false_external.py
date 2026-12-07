"""#636: prod-1 showed "blueprint + manual" with no manual change.

The control sensor's changes (2026-12-07) had two "external" writes that
nobody made:

- Sun 15:47 ``climate.bridge0_lwt_deviation_heating`` ``heat/None`` ->
  ``heat/-2.0``: the P1/P2 bridge reconnecting, its target unknown for a
  while and then back at the value it had;
- Sun 13:00 ``number.daikin_leaving_water_offset`` -3 -> -2: Onecta's
  number catching up with the bridge more than 90 min after the write.

A climate whose target appears is not a change; a value the other entity
of the same role already holds is a readback, however late.
"""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from homeassistant.core import HomeAssistant, State
from tests.test_574_blueprint_support import _setup

CLIMATE = "climate.bridge0_lwt_deviation_heating"
NUMBER = "number.daikin_leaving_water_offset"
ROLES = {CLIMATE: "lwt_offset", NUMBER: "lwt_offset"}


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    bs._cache.clear()


async def test_prod1_changes_are_not_external(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = await _setup(hass)
    tracker = control.tracker_of(entry.runtime_data)
    hass.states.async_set(CLIMATE, "heat", {"temperature": None})
    hass.states.async_set(NUMBER, "-3")
    for ent in (CLIMATE, NUMBER):
        tracker.report({"automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim",
                        "entity": ent, "old": -3, "new": -2})
    for act in tracker.state["controllers"]["automation.trim"]["actions"]:
        act["ts"] -= 6 * 3600                                  # long before: no readback window
    tracker.state["entity_roles"] = dict(ROLES)
    tracker.state["changes"] = []
    hass.states.async_set(CLIMATE, "heat", {"temperature": -2.0})     # 15:47: the bridge back
    hass.states.async_set(NUMBER, "-2")                                # Onecta catching up
    hass.states.async_set(NUMBER, "1")                                 # a value nobody holds
    await hass.async_block_till_done()
    by = [(c["entity"], c["new"], c["by"]) for c in tracker.state["changes"]]
    assert by == [(NUMBER, -2, "readback"), (NUMBER, 1, "pending")]   # old code: 3 pending
    later = control.time.time() + ct.MATCH_S + 5
    monkeypatch.setattr(control.time, "time", lambda: later)
    out = control.control_summary(entry.runtime_data)
    assert out["external_changes_24h"] == 1 and out["readbacks_24h"] == 1


def test_target_appeared_only_for_the_same_climate_mode() -> None:
    def st(eid: str, state: str, temp: float | None) -> State:
        return State(eid, state, {"temperature": temp})
    assert control.target_appeared(st(CLIMATE, "heat", None), st(CLIMATE, "heat", -2.0))
    assert not control.target_appeared(st(CLIMATE, "off", None), st(CLIMATE, "heat", -2.0))
    assert not control.target_appeared(st(CLIMATE, "heat", -3.0), st(CLIMATE, "heat", -2.0))
    assert not control.target_appeared(State(NUMBER, "1"), State(NUMBER, "2"))
    assert not control.target_appeared(None, st(CLIMATE, "heat", -2.0))


def test_matches_sibling() -> None:
    assert ct.matches_sibling(ROLES, NUMBER, "-2", {CLIMATE: "heat/-2.0"})
    assert not ct.matches_sibling(ROLES, NUMBER, "-2", {CLIMATE: "heat/-3.0"})
    assert not ct.matches_sibling(ROLES, NUMBER, "-2", {NUMBER: "-2"})            # itself
    assert not ct.matches_sibling(ROLES, "number.other", "-2", {CLIMATE: "heat/-2.0"})
    assert not ct.matches_sibling(ROLES, NUMBER, "on", {CLIMATE: "heat/-2.0"})
    assert not ct.matches_sibling({**ROLES, "climate.room": "room_climate"}, NUMBER, "-2",
                                  {"climate.room": "heat/-2.0"})
