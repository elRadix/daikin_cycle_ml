"""An accelerated seven-day run of two Planner routes against an Onecta device double."""
import time

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from tests.ha_container_trace import emit
from tests.ha_upstream_devices import Cloud
from tests.test_1086_live_routes import PRICE, SUN, site
from tests.test_nco_combined_edges_lab import change_inputs


@pytest.mark.parametrize("role", [SUN, PRICE])
async def test_seven_day_scenario(hass, tmp_path, freezer, role):
    s = await site(hass, tmp_path, freezer, role)
    device = Cloud(tmp_path)
    device.manual(0)
    writes = []

    async def dispatch(call):
        assert call.data["entity_id"] in ("number.hp", ["number.hp"])
        value = call.data["value"]
        await device.read()
        await device.write(hass, value)
        writes.append(value)
        emit(role, "setpoint_command", value=value)

    hass.services.async_register("number", "set_value", dispatch)
    async_mock_service(hass, "automation", "turn_off")
    assert await s.scan() == "disabling"
    s.legacy("off")
    assert await s.scan() == "native"

    async def observed():
        value = await device.read()
        s.publish((value,))
        emit(role, "independent_readback", value=value, source="onecta_in_memory_http")
        return value

    async def scan(case, **inputs):
        state = await s.scan()
        emit(role, "control_decision", case_name=case, result=state, write_count=len(writes),
             device_value=await device.read(), **inputs)
        return state

    for day in range(7):
        if day:
            freezer.tick(86400)
        now = time.time()
        s.coordinator.day_plan.update(now=now, house={"cap": day == 1})
        solar = {"want": role == SUN and day != 0,
                 "boost": {"start": now-30, "end": now+60, "extra_k": .6,
                           "heat_kwh": 6, "boost_kwh": 1.5, "window_spare_kwh": 4.2}}
        price = {"want": "preheat" if day else "hold", "window": {"start": now-30, "end": now+60}}
        change_inputs(hass, s, defrost=day == 3, room_c=20, outdoor_c=12,
                      solar_boost=solar, price_shift=price, dhw_boost={"want": day == 4})
        await observed()
        s.certify(expires=now+180)
        count = len(writes)
        if day == 0:
            assert await scan("no_opportunity", day=day) == "idle"
        elif day == 1:
            assert await scan("peak_cap", day=day) in ("idle", "protected")
        elif day in (2, 6):
            assert await scan("eligible_window", day=day) == "sending"
            assert len(writes) == count + 1 and await device.read() == 2
            freezer.tick(1)
            change_inputs(hass, s)
            await observed()
            assert await scan("adjustment_confirmed", day=day) == "confirmed"
            if day == 2:
                freezer.tick(61)
                change_inputs(hass, s)
                await observed()
                assert await scan("window_ended", day=day) == "returning"
                freezer.tick(1)
                change_inputs(hass, s)
                await observed()
                assert await scan("return_confirmed", day=day) == "confirmed"
                assert writes[count:] == [2, 0] and await device.read() == 0
            else:
                device.manual(3)
                freezer.tick(1)
                change_inputs(hass, s)
                await observed()
                assert await scan("manual_takeover", day=day) == "manual_takeover"
                s.certify(rollback=True, expires=time.time()+180)
                assert await scan("rollback_does_not_overwrite_user", day=day) == "recovery_required"
                assert len(writes) == count + 1 and await device.read() == 3
            continue
        elif day == 3:
            assert await scan("defrost", day=day) in ("idle", "protected")
        elif day == 4:
            assert await scan("hot_water_priority", day=day) == "hot_water_priority"
        else:
            freezer.tick(121)
            change_inputs(hass, s)
            assert await scan("stale_readback", day=day) == "untrusted_feedback"
            await observed()
            assert await scan("fresh_but_not_requalified", day=day) == "qualification_required"
        assert len(writes) == count and await device.read() == 0
