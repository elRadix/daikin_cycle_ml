"""HA service acceptance from archived blueprint inputs through verified handback."""
from dataclasses import replace
import time

import pytest

from custom_components.daikin_cycle_ml.native_acceptance import route_cycles
from custom_components.daikin_cycle_ml.native_profiles import GUARD, transact
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests.test_1086_fleet import make
from tests.test_1355_fresh import DeviceSite, native_drills
from tests.test_1355_routes import CURVE, PRICE, ROOM, ROUTES, route_conditions, standalone_site

# The imported guard addresses local HA automations regardless of equipment adapter.
IMPORTED = [*ROUTES, (GUARD, "ha", "pause")]


async def imported(hass, path, name, backend, role):
    settings = {"control_mode": role} if name == ROOM else {}
    original = await make(hass, path, name, settings=settings, move=role == "schedule")
    c = route_conditions(original, name, backend, role)
    if name == PRICE:
        c = replace(c, day={"price_kind": "dynamic"})
    site = DeviceSite(hass, original.journal, original.item, original.original,
                      replace(original.live, conditions=c, meter_pin="simulation"))
    assert await site.run(independent=False) == "unqualified"
    assert not site.calls and not site.history
    site.live = replace(site.live, independent=True)
    await site.start()
    site.register()
    if name == GUARD:
        for action in ("turn_off", "turn_on"):
            hass.services.async_register("automation", action, site.receive)
    return site


@pytest.mark.parametrize("name,backend,role", IMPORTED)
async def test_migrated_drills(hass, tmp_path, name, backend, role):
    site = await imported(hass, tmp_path, name, backend, role)
    baseline = site.live.conditions
    steps = 4 if name == CURVE else 1
    for cycle in range(3):
        frame = replace(baseline.frame, revision=cycle+1, observed=site.now)
        c = replace(baseline, frame=frame, curve_request=f"curve-{cycle}",
                    tank_request=f"tank-{cycle}:one:two:three" if baseline.tank_request else "")
        site.live = replace(site.live, conditions=c, rollback=False, stopping=False)
        for returning in (False, True):
            for point in range(steps):
                if returning and name == GUARD and cycle < 2:
                    current = site.live.conditions
                    clear = replace(current, frame=replace(current.frame, learning=False))
                    assert await site.run(conditions=clear) == "holding"
                    result = await site.run(conditions=replace(clear, settled=True))
                else:
                    result = await site.run(rollback=returning, stopping=returning and cycle == 2)
                assert result == ("returning" if returning else "sending")
                assert await site.run() == "waiting_readback"
                if cycle == point == 0:
                    # Reconstruct the controller on each side of the first cycle.
                    bridge = site
                    count = len(bridge.calls)
                    site = DeviceSite(hass, replace(bridge.journal), bridge.item, bridge.original, bridge.live)
                    site.calls, site.history, site.now = bridge.calls, bridge.history, bridge.now
                    assert await site.run() == "waiting_readback"
                    current = site.live.conditions
                    stale = replace(current, frame=replace(current.frame, observed=site.now-121))
                    assert await site.run(conditions=stale) == "unqualified"
                    if name != GUARD:
                        with pytest.raises(Blocked, match="untrusted_feedback"):
                            site.read_bridge(time.time()+121)
                    entity = current.targets[0] if name == GUARD else "sensor.bridge_report_0"
                    state = hass.states.get(entity)
                    hass.states.async_set(entity, "unavailable")
                    with pytest.raises(Blocked):
                        site.read_bridge(time.time())
                    assert await site.run(conditions=current, independent=False) == "unqualified"
                    hass.states.async_set(entity, state.state, dict(state.attributes))
                    assert await site.run(independent=True) == "waiting_readback"
                    assert len(site.calls) == count and site.history == ["disable"]
                site.observe()
                assert await site.run(meter_at=site.now) == "confirmed"
            if not returning:
                assert site.live.conditions.readings != baseline.readings
        assert site.live.conditions.readings == baseline.readings
        assert site.history == ["disable"] and len(site.calls) == (cycle+1)*steps*2
        if name == GUARD:
            assert all(target == "automation.one" for _, target, _ in site.calls)
            assert hass.states.is_state("automation.two", "off")
        if cycle < 2:
            site.live = replace(site.live, rollback=False)
            assert await hass.async_add_executor_job(route_cycles, site.journal, name, site.live, 0) == cycle+1
    assert await site.run() == "enabling"
    assert await site.run() == "restored"
    assert site.history == ["disable", "enable"]
    assert await hass.async_add_executor_job(
        route_cycles, site.journal, name, replace(site.live, stopping=False), 0) == 3

    # Separate branch of the drill. Never re-enable a competing original
    # after manual takeover, even when the new value equals the baseline.
    folder = tmp_path / "override"
    folder.mkdir()
    other = await imported(hass, folder, name, backend, role)
    assert await other.run() == "sending"
    other.observe()
    assert await other.run(meter_at=other.now) == "confirmed"
    for index, value in enumerate(baseline.readings):
        other.publish(index, value)
    other.observe()
    assert await other.run() == "manual_takeover"
    assert await other.run(rollback=True, stopping=True) == "recovery_required"
    assert len(other.calls) == 1 and other.history == ["disable"]


@pytest.mark.parametrize("backend,role", [(b, r) for n, b, r in ROUTES if n == PRICE])
async def test_migrated_fixed(hass, tmp_path, backend, role):
    # The published timing blueprint explicitly restricts fixed tariffs to advice.
    legacy = await make(hass, tmp_path, PRICE)
    c = route_conditions(legacy, PRICE, backend, role)
    fixed = replace(c, day={"price_kind": "fixed"})
    assert await legacy.run(conditions=fixed) == "release_pending"
    assert not legacy.history and not legacy.calls
    legacy.live = replace(legacy.live, conditions=replace(c, day={"price_kind": "dynamic"}))
    await legacy.start()
    assert await legacy.run() == "sending"
    legacy.observe()
    assert await legacy.run() == "confirmed"
    changed = replace(legacy.live.conditions, day=fixed.day)
    assert await legacy.run(conditions=changed) == "returning"
    legacy.observe()
    assert await legacy.run() == "confirmed"
    assert legacy.live.conditions.readings == c.readings
    assert await legacy.run() == "release_pending"
    assert await legacy.run(rollback=True) == "enabling"
    assert await legacy.run() == "restored"

    # A migrated household with no legacy timing owner may separately
    # commission fixed-rate native timing. Preserve the unrelated import.
    folder = tmp_path / "mixed"
    folder.mkdir()
    guard = await make(hass, folder, GUARD)
    await guard.start()
    before = await hass.async_add_executor_job(transact, guard.journal, {}, {})
    site = await standalone_site(hass, folder, PRICE, role, "act", existing=guard.journal, basis="fixed")
    await native_drills(hass, site, PRICE, backend, role, "fixed")
    after = await hass.async_add_executor_job(transact, guard.journal, {}, {})
    assert after["profiles"][GUARD] == before["profiles"][GUARD]
    assert await guard.run(rollback=True) == "enabling"
    assert await guard.run() == "restored"
