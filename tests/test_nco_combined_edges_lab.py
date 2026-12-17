"""Exploratory combined edge cases on a fake HA services installation."""
import time

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from tests.test_1086_live_routes import PRICE, SUN, site


def change_inputs(hass, s, **updates):
    attrs = dict(s.cycle.attributes)
    attrs["automation"] = dict(attrs["automation"], **updates)
    hass.states.async_set(s.cycle.entity_id, s.cycle.state, attrs, force_update=True)
    s.cycle = hass.states.get(s.cycle.entity_id)
    s.coordinator.data.last_sample_ts = time.time()


@pytest.mark.parametrize("role", [SUN, PRICE])
async def test_protection_priority_and_manual_takeover_in_one_session(hass, tmp_path, freezer, role):
    s = await site(hass, tmp_path, freezer, role)
    async_mock_service(hass, "automation", "turn_off")
    writes = async_mock_service(hass, "number", "set_value")
    assert await s.scan() == "disabling"
    s.legacy("off")
    assert await s.scan() == "native"

    change_inputs(hass, s, defrost=True)
    defrost = await s.scan()
    assert defrost in ("idle", "protected")
    assert len(writes) == 0

    change_inputs(hass, s, defrost=False, dhw_boost={"want": True})
    assert await s.scan() == "hot_water_priority"
    assert len(writes) == 0

    freezer.tick(121)
    change_inputs(hass, s, dhw_boost={"want": False})
    assert await s.scan() == "untrusted_feedback"
    assert len(writes) == 0

    s.publish((0,))
    assert await s.scan() == "qualification_required"
    assert len(writes) == 0
    s.certify()
    assert await s.scan() == "sending"
    assert [call.data["value"] for call in writes] == [2]
    assert await s.scan() == "waiting_readback"
    freezer.tick(1)
    change_inputs(hass, s)
    s.publish((2,))
    assert await s.scan() == "confirmed"

    freezer.tick(1)
    change_inputs(hass, s)
    s.publish((3,))
    assert await s.scan() == "manual_takeover"
    s.certify(rollback=True)
    assert await s.scan() == "recovery_required"
    assert [call.data["value"] for call in writes] == [2]
    assert hass.states.get("number.hp").state == "3"
