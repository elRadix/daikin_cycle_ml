"""#1535: the indoor unit mode tells whether space heating is on.

Live install, 16 and 17 December 2026: four times heating was switched off and on
again. The mode went Heating -> DHW -> Heating in the same second as the on/off
bit, and read "Heating + DHW" while a normal tank reheat ran."""
import time

import pytest
from homeassistant.helpers import device_registry as dr

from custom_components.daikin_cycle_ml import native_pairing as np
from custom_components.daikin_cycle_ml import native_space as space
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import observe
from tests.test_1086_device_reports import wire  # noqa: F401
from tests.test_1086_live_provider import real_reload  # noqa: F401
from tests.test_1463_route_fallback import review
from tests.test_1535_room_stop import chosen, home, room


def _mode(hass, s, value="Heating"):
    device = dr.async_get(hass).async_get(s.registry.async_get(s.bit).device_id)
    return s.role(device, "sensor", space.SPACE_MODE, "iu_mode", value)


async def test_heating_is_not_stopped_while_the_unit_mode_says_heating(hass):
    s = home(hass)
    mode = _mode(hass, s)
    await review(hass, s, s.onecta)
    route = chosen(hass, s, room(s))
    assert route.sensors == (s.bit,) and observe(hass, route, time.time())[0] == ("heat",)
    hass.states.async_set(s.climate, "off")
    hass.states.async_set(s.bit, "off")
    with pytest.raises(Blocked, match="feedback_disagrees"):
        observe(hass, route, time.time() + 1)
    hass.states.async_set(mode, "DHW")
    assert observe(hass, route, time.time() + 1)[0] == ("off",)
    hass.states.async_set(mode, "unknown")                     # just after a restart: the bit decides
    assert observe(hass, route, time.time() + 1)[0] == ("off",)


async def test_the_mode_alone_never_confirms(hass):
    """#1671: DHW or Stop says what the unit heats, not that heating is switched off."""
    s = home(hass)
    mode = _mode(hass, s, "DHW")
    s.registry.async_remove(s.bit)
    hass.states.async_remove(s.bit)
    row, = np.review_candidates(hass, s.entry, "onecta-space_heating")
    assert (row["feedback"], row["selectable"]) == ("", False)
    with pytest.raises(Blocked):
        await review(hass, s, {**s.onecta, "feedback": mode})
