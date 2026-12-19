"""Fresh Act drill matrix. No imported owner, network, or physical qualification."""
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.native_acceptance import route_cycles
from custom_components.daikin_cycle_ml.native_enrollment import efficient_window
from tests.test_1355_routes import (
    CURVE, PRICE, ROOM, ROUTES, Standalone, route_conditions, standalone_site,
)

CASES = [(name, backend, role, tariff)
         for name, backend, role in ROUTES if (name, role) != (ROOM, "switch")
         for tariff in (("fixed", "dynamic") if name == PRICE else ("none",))]


@pytest.mark.parametrize("name,backend,role,tariff", CASES)
async def test_fresh_drills(hass, tmp_path, name, backend, role, tariff):
    site = await standalone_site(hass, tmp_path, name, role, "act")
    c = route_conditions(site, name, backend, role)
    if name == PRICE:
        day = dict(now=site.now, price_kind=tariff)
        if tariff == "fixed":
            start, end = c.slot.start, c.slot.end
            day.update(house=dict(ok=True, cop="measured", saving_kwh=.12),
                       actions=[dict(kind="preheat", start=start, end=end)],
                       delayed_heat_advice=dict(model="measured_heat_arrival", measured_cop_only=True,
                           reference_feasible=True, modeled_saving=.03, starts=[start], ends=[end],
                           room_low_c=[20.0], room_high_c=[20.5], heat_kw=[2.5]))
        c = replace(c, day=day)
    site.live = replace(site.live, conditions=c, meter_pin="simulation")
    steps = 4 if name == CURVE else 1
    assert not hass.states.async_entity_ids("automation")
    sent = []
    for index in range(3):
        # Distinct requests. Reusing the same DHW or curve token must not actuate again.
        frame = replace(c.frame, observed=site.now, revision=index + 1)
        current = replace(c, frame=frame, curve_request=f"curve-{index}",
                          tank_request=f"tank-{index}:one:two:three" if c.tank_request else "")
        site.live = replace(site.live, conditions=current, rollback=False, stopping=False)
        if tariff == "fixed":
            assert efficient_window(site.live, site.item, site.now)
        for returning in (False, True):
            for point in range(steps):
                assert await site.run(rollback=returning, stopping=returning) == (
                    "returning" if returning else "sending")
                assert await site.run() == "waiting_readback"
                if index == point == 0 and not returning:
                    # Discard the controller after dispatch. Only persisted ownership survives.
                    sent.extend(site.calls)
                    site = Standalone(hass, replace(site.journal), site.item, {}, site.live)
                    site.profiles[name] = dict(source="native", reason="")
                    assert await site.run() == "waiting_readback" and not site.calls
                    site.calls.extend(sent)
                    stale = replace(current, frame=replace(frame, observed=site.now-121))
                    assert await site.run(conditions=stale) == "unqualified"
                    assert await site.run(conditions=current, independent=False) == "unqualified"
                    assert await site.run(independent=True) == "waiting_readback"
                    assert site.calls == sent
                site.observe()
                assert await site.run(meter_at=site.now) == "confirmed"
            if not returning:
                assert site.live.conditions.readings != c.readings
        assert await site.run() == "stopped"
        assert site.live.conditions.readings == c.readings
        assert len(site.calls) == (index+1)*steps*2 and not site.history
        assert await hass.async_add_executor_job(
            route_cycles, site.journal, name, replace(site.live, stopping=False), 0) == index+1

    # A local change after confirmed Act must never be overwritten by Stop.
    current = replace(current, curve_request="manual", tank_request="manual:a:b:c" if c.tank_request else "")
    assert await site.run(conditions=current, rollback=False, stopping=False) == "sending"
    site.observe()
    assert await site.run(meter_at=site.now) == "confirmed"
    before = list(site.calls)
    assert await site.run(conditions=current) == "manual_takeover"
    assert await site.run() == "recovery_required"
    assert await site.run(rollback=True, stopping=True) == "stopped"
    assert site.calls == before and not site.history and not hass.states.async_entity_ids("automation")
