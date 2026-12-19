"""Fresh Act drill matrix. No imported owner, network, or physical qualification."""
from dataclasses import replace
import time

import pytest

from custom_components.daikin_cycle_ml.native_acceptance import route_cycles
from custom_components.daikin_cycle_ml.native_enrollment import efficient_window
from custom_components.daikin_cycle_ml.native_profiles import Source, transact
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import Route, observe
from tests.test_1355_routes import (
    CURVE, PRICE, ROOM, ROUTES, Standalone, route_conditions, standalone_site,
)

CASES = [(name, backend, role, tariff)
         for name, backend, role in ROUTES if (name, role) != (ROOM, "switch")
         for tariff in (("fixed", "dynamic") if name == PRICE else ("none",))]


class DeviceSite(Standalone):
    """The simulated bridge retains state while HA controller objects are discarded."""

    def register(self):
        for index, value in enumerate(self.live.conditions.readings):
            self.publish(index, value)
        for service in ("climate.set_hvac_mode", "climate.set_temperature", "select.select_option",
                        "number.set_value", "switch.turn_on", "switch.turn_off",
                        "water_heater.set_operation_mode", "daikin_onecta.set_schedule_data"):
            self.hass.services.async_register(*service.split("."), self.receive)

    def publish(self, index, value):
        c = self.live.conditions
        unit = {"curve": "°C", "room": "°C", "target": "°C", "offset": "K"}.get(c.role)
        state = "ok" if c.role == "schedule" else str(value)
        meta = {"schedules": value} if c.role == "schedule" else {"unit_of_measurement": unit}
        self.hass.states.async_set(c.targets[index], state, dict(
            temperature=value, operation_list=["heat_pump", "performance"], supported_features=2))
        self.hass.states.async_set(f"sensor.bridge_report_{index}", state, meta, force_update=True)

    def read_bridge(self, now):
        c = self.live.conditions
        sensors = tuple(f"sensor.bridge_report_{i}" for i in range(len(c.targets)))
        return observe(self.hass, Route(c.backend, c.role, c.targets, sensors, "", "simulation"), now)[0]

    async def receive(self, call):
        target = call.data["entity_id"]
        index = self.live.conditions.targets.index(target)
        if call.domain in ("switch", "automation"):
            value = {"turn_on": "on", "turn_off": "off"}[call.service]
        else:
            field = {"set_hvac_mode": "hvac_mode", "set_temperature": "temperature",
                     "select_option": "option", "set_value": "value",
                     "set_operation_mode": "operation_mode", "set_schedule_data": "schedules"}[call.service]
            value = call.data[field]
        self.publish(index, value)
        self.calls.append((call.service, target, value))

    async def send(self, service, payload):
        await self.adapter.send(service, payload)

    def observe(self):
        self.now += 1
        c = self.live.conditions
        readings = self.read_bridge(time.time())
        self.live = replace(self.live, generation=self.live.generation+1, conditions=replace(
            c, frame=replace(c.frame, observed=self.now), readings=readings))


@pytest.mark.parametrize("name,backend,role,tariff", CASES)
async def test_fresh_drills(hass, tmp_path, name, backend, role, tariff):
    site = await standalone_site(hass, tmp_path, name, role, "act", basis=tariff)
    await native_drills(hass, site, name, backend, role, tariff)


async def native_drills(hass, site, name, backend, role, tariff):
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
    site = DeviceSite(hass, site.journal, site.item, {}, replace(site.live, conditions=c, meter_pin="simulation"))
    site.profiles[name] = dict(source="native", reason="")
    site.register()
    steps = 4 if name == CURVE else 1
    assert not hass.states.async_entity_ids("automation")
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
                assert await site.run(rollback=returning) == (
                    "returning" if returning else "sending")
                assert await site.run() == "waiting_readback"
                if index == point == 0 and not returning:
                    # Discard the controller after dispatch. Only persisted ownership survives.
                    sent = list(site.calls)
                    bridge = site
                    site = DeviceSite(hass, replace(site.journal), site.item, {}, site.live)
                    site.calls = bridge.calls
                    site.profiles[name] = dict(source="native", reason="")
                    assert await site.run() == "waiting_readback" and site.calls == sent
                    stale = replace(current, frame=replace(frame, observed=site.now-121))
                    assert await site.run(conditions=stale) == "unqualified"
                    with pytest.raises(Blocked, match="untrusted_feedback"):
                        site.read_bridge(time.time()+121)
                    report = hass.states.get("sensor.bridge_report_0")
                    hass.states.async_set(report.entity_id, "unavailable")
                    with pytest.raises(Blocked, match="untrusted_feedback"):
                        site.read_bridge(time.time())
                    assert await site.run(conditions=current, independent=False) == "unqualified"
                    hass.states.async_set(report.entity_id, report.state, dict(report.attributes))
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
            route_cycles, site.journal, name, site.live, 0) == index+1

    # A local change after confirmed Act must never be overwritten by Stop.
    current = replace(current, curve_request="manual", tank_request="manual:a:b:c" if c.tank_request else "")
    assert await site.run(conditions=current, rollback=False, stopping=False) == "sending"
    site.observe()
    assert await site.run(meter_at=site.now) == "confirmed"
    before = list(site.calls)
    for index, value in enumerate(c.readings):
        site.publish(index, value)
    site.observe()
    assert await site.run() == "manual_takeover"
    assert await site.run() == "recovery_required"
    found = {name: Source("one", "sensor.cycle", "scope", None)}
    saved = await hass.async_add_executor_job(transact, site.journal, found, {})
    request = dict(action="stop_function", feature=name, revision=saved["revision"])
    stopping = await hass.async_add_executor_job(transact, site.journal, found, request)
    assert stopping["profiles"][name]["permit"]["stopping"]
    assert await site.run(rollback=True, stopping=True) == "stopped"
    restored = await hass.async_add_executor_job(transact, site.journal, found, {})
    assert "permit" not in restored["profiles"][name]
    assert restored["profiles"][name]["current"]["mode"] == "advise"
    assert site.calls == before and not site.history and not hass.states.async_entity_ids("automation")
