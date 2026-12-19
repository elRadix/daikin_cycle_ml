"""Exercise imported route contracts with isolated HA services and real journals."""
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.native_actions import supported
from tests.test_1086_fleet import CURVE, HOT, MILD, PRICE, ROOM, SUN, make

ROUTES = [
    *((ROOM, backend, role) for backend in ("onecta", "p1p2", "espaltherma_v2")
      for role in ("climate", "switch")),
    (MILD, "p1p2", "quiet_mode"),
    (CURVE, "p1p2", "curve"),
    (HOT, "onecta", "performance"),
    (HOT, "onecta", "schedule"),
    (HOT, "espaltherma_v2", "target"),
    (HOT, "p1p2", "switch"),
    *((name, backend, role) for name in (SUN, PRICE)
      for backend, role in (("onecta", "offset"), ("onecta", "room"), ("p1p2", "offset"))),
]


@pytest.mark.parametrize("mode", ["ask", "act"])
@pytest.mark.parametrize("name,backend,role", ROUTES)
async def test_route(hass, tmp_path, name, backend, role, mode):
    settings = {"control_mode":role} if name == ROOM else {}
    s = await make(hass, tmp_path, name, mode=mode, settings=settings, move=role == "schedule")
    c = replace(s.live.conditions, backend=backend, role=role)
    if name == ROOM and role == "switch":
        c = replace(c, targets=("switch.hp",), readings=("on",))
    if name == HOT and role in ("switch", "performance"):
        target, initial = ("switch.tank", "off") if role == "switch" else ("water_heater.tank", "heat_pump")
        c = replace(c, targets=(target,), readings=(initial,), tank_request="tank:one:two:three",
                    boost_limit_c=60, slot=replace(c.slot, backend=backend, role=role, bridge_budget=100))
    if name in (SUN, PRICE) and (role == "room" or backend == "p1p2"):
        room = role == "room"
        c = replace(c, targets=("climate.hp",), readings=(20 if room else 0,),
                    slot=replace(c.slot, backend=backend, role=role, bridge_budget=100, current=20 if room else 0,
                                 minimum=15 if room else -10, maximum=26 if room else 10))
    assert supported(s.item, c)
    assert not supported(s.item, replace(c, backend="espaltherma_v1"))
    s.live = replace(s.live, conditions=c)
    assert await s.run(independent=False) == "unqualified"
    assert not s.history and not s.calls
    s.live = replace(s.live, independent=True)
    await s.start()
    steps = 4 if name == CURVE else 1
    for rollback in (False, True):
        for _ in range(steps):
            response = await s.run(rollback=rollback)
            if mode == "ask":
                assert response.startswith("ask:")
                assert await s.run(approved=response[4:], approved_at=s.now-31) == response
                response = await s.run(approved_at=s.now)
            assert response == ("returning" if rollback else "sending")
            assert await s.run() == "waiting_readback"
            s.observe()
            assert await s.run() == "confirmed"
    assert s.live.conditions.readings == c.readings
    assert len(s.calls) == 2*steps
    assert await s.run() == "enabling"
    assert await s.run() == "restored"
