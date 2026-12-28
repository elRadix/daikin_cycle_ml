"""Fourth native audit: independent feedback must remain trustworthy."""
from __future__ import annotations

import pytest

from custom_components.daikin_cycle_ml.native_provider import Blocked
from homeassistant.core import Context
from homeassistant.helpers import entity_registry as er
from tests.test_1086_live_provider import BUDGET, blueprint, call, pilot, real_reload  # noqa: F401
from tests.test_1545_on_change_reports import house  # noqa: F401


async def test_disabled_peer_cannot_extend_feedback(hass, house):  # noqa: F811
    bit, water = house.add("bit", "on"), house.add("water", "30")
    house.tick(121)
    er.async_get(hass).async_update_entity(water, disabled_by=er.RegistryEntryDisabler.USER)
    # A lingering state/report during entity disable cannot certify an actuator.
    house.say(water, "31")
    assert not house.ok(bit)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("backend", ["onecta", "p1p2", "espaltherma_v2"])
@pytest.mark.parametrize("evidence", ["retained", "manual", "automation"])
async def test_commission_rejects_nonindependent_report(hass, tmp_path, monkeypatch, freezer, backend, evidence):
    entry, runtime, sensor, publish, writes, _gate = await pilot(hass, tmp_path, monkeypatch, freezer, backend, "ask")
    try:
        await call(hass, entry, "review", feedback=sensor)
        site = runtime.provider
        # Keep the actuator and observed value equal: only provenance is invalid.
        state = hass.states.get(sensor)
        attrs = dict(state.attributes)
        context = None
        if evidence == "retained":
            attrs["retained"] = True
        elif evidence == "manual":
            context = Context(user_id="operator")
        else:
            context = Context(parent_id="automation")
        hass.states.async_set(sensor, state.state, attrs, force_update=True, context=context)
        with pytest.raises(Blocked, match="feedback_disagrees_or_stale"):
            site.value()
        assert not writes
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("evidence", ["retained", "manual", "automation"])
async def test_bridge_quota_rejects_nonindependent_report(hass, tmp_path, monkeypatch, freezer, evidence):
    entry, runtime, sensor, publish, writes, _gate = await pilot(hass, tmp_path, monkeypatch, freezer, "p1p2", "ask")
    try:
        await call(hass, entry, "review", feedback=sensor)
        site = runtime.provider
        attrs = {"retained": True} if evidence == "retained" else {}
        context = Context(user_id="operator") if evidence == "manual" else (
            Context(parent_id="automation") if evidence == "automation" else None)
        hass.states.async_set(BUDGET, "100", attrs, force_update=True, context=context)
        with pytest.raises(Blocked, match="write_budget"):
            site.budget(2)
        assert not writes
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
