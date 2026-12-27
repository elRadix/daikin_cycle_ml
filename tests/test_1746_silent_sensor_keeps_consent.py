"""A source sensor without a value for a moment must not take a native function out of charge.

The consent carried a fingerprint of the sensors that answered at that moment."""
from dataclasses import replace

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.daikin_cycle_ml import native_routes
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.native_journal import digest, encode
from custom_components.daikin_cycle_ml.native_pairing import reviewed_alternate
from custom_components.daikin_cycle_ml.native_profiles import SUN, identity
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests.test_1461_p1p2_review import confirm
from tests.test_1463_route_fallback import item, review
from tests.test_1535_room_stop import chosen, home, room


async def _connected(hass):
    s = home(hass)
    await review(hass, s, s.onecta)
    device = dr.async_get(hass).async_get(er.async_get(hass).async_get(s.source).device_id)
    s.second = s.role(device, "sensor", "second_reading", "second_reading", "21")
    s.coordinator.data.source_entity_ids = (s.source, s.second)
    return s


@pytest.mark.parametrize("silent", [lambda s: (s.source,), lambda s: (s.second,), lambda s: ()])
async def test_room_consent_survives_a_silent_sensor(hass, silent):
    s = await _connected(hass)
    given = chosen(hass, s, room(s))
    s.coordinator.data.source_entity_ids = silent(s)
    assert chosen(hass, s, room(s), pinned=given.binding) == given


async def test_reviewed_offset_and_direct_route_survive_too(hass):
    s = await _connected(hass)
    await confirm(hass, s)
    args = (hass, s.entry, s.cycle, item(s, SUN), "scope", s.coordinator, set())
    before = native_routes._bind(*args)
    s.coordinator.data.source_entity_ids = (s.source,)
    assert before.reviewed and native_routes._bind(*args) == before


async def test_consent_given_before_the_update_stays_valid(hass):
    s = await _connected(hass)
    copy = room(s)
    pair = reviewed_alternate(hass, s.entry, "onecta", "space_heating")
    # The exact fingerprint of the previous version.
    old = digest(encode([s.entry.entry_id, "main", "scope", copy.instance, pair["binding"],
                         [identity(hass, ref) for ref in sorted((s.source, s.second))],
                         [identity(hass, ref) for ref in (s.cycle.entity_id, *(v for _, v in copy.references))]]))
    assert chosen(hass, s, copy, pinned=old).binding == old       # recognised with all its sensors
    s.coordinator.data.source_entity_ids = (s.source,)
    assert chosen(hass, s, copy, pinned=old).binding == old       # and kept when one is silent
    hass.data.pop(DOMAIN + "_route_consents")
    with pytest.raises(Blocked, match="binding_changed"):         # never accepted without having seen it whole
        chosen(hass, s, copy, pinned=old)


async def test_a_sensor_of_another_unit_still_blocks(hass):
    s = await _connected(hass)
    given = chosen(hass, s, room(s))
    s.coordinator.data.source_entity_ids = (s.source, s.climate)
    with pytest.raises(Blocked):
        chosen(hass, s, room(s), pinned=given.binding)
    s.coordinator.data.source_entity_ids = (s.source,)
    with pytest.raises(Blocked, match="binding_changed"):
        chosen(hass, s, room(s), pinned="another")


async def test_imported_blueprint_keeps_its_fingerprint(hass):
    s = home(hass)
    linked, refs = [identity(hass, s.source)], [identity(hass, s.cycle.entity_id)]
    parts = [s.entry.entry_id, "main", "scope", "automation.legacy", "pair", linked, refs]
    copy = replace(room(s), instance="automation.legacy")
    assert native_routes._fingerprint(copy, [], parts) == (digest(encode(parts)), "")
