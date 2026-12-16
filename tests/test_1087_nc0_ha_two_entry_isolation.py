"""Offline HA lifecycle with independently mapped, explicitly invoked fake controls."""

from dataclasses import replace

import pytest
from homeassistant.core import HomeAssistant

from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
from tests.test_1087_native_mock_gateway_act import ACT, ACT_CONTEXT, _run, _scenario
from tests.test_1087_native_mock_gateway_integration import ACTION, CONTEXT, _run as _run_ask
from tests.native_mock_gateway import GatewayStatus


@pytest.mark.usefixtures("real_reload")
async def test_two_entry_reload_fences_stale_fixture_and_preserves_sibling(
    hass: HomeAssistant,
) -> None:
    """HA only changes fixture selection; the mock gateway is not registered."""
    a = await _install(hass, "nc0_fake_a")
    b = await _install(hass, "nc0_fake_b")
    a_before, b_before = a.runtime_data, b.runtime_data
    # The test supplies this mapping; HA has no native gateway registration.
    scoped_bindings = {a.entry_id: CONTEXT, b.entry_id: ACT_CONTEXT}
    a_fixture, b_fixture = scoped_bindings[a.entry_id], scoped_bindings[b.entry_id]
    assert ACTION.owner.resource != ACT.owner.resource
    assert await hass.config_entries.async_reload(a.entry_id)
    await hass.async_block_till_done()
    assert a.runtime_data is not a_before
    assert b.runtime_data is b_before

    stale_owner = a_fixture.action.owner
    successor = replace(stale_owner, fence=replace(stale_owner.fence, generation=stale_owner.fence.generation + 1))
    # Independent mocked selection reflects reload; do not mutate old proposal,
    # grant or observation to retrofit a stale attempt into the new generation.
    after_reload = replace(a_fixture, action=replace(a_fixture.action, owner=successor))
    denied, journal_a, calls_a = _run_ask(after_reload)
    assert denied is GatewayStatus.DENIED and not calls_a
    assert not journal_a.snapshot.rows and not journal_a.snapshot.claims

    _, source_b, _, journal_b = _scenario()
    assert _run(journal_b, source_b, contexts=(b_fixture,) * 4) is GatewayStatus.MOCK_ADMISSION_RECORDED
    assert source_b.endpoint.invocations == 1
    assert _run(journal_b, source_b) is GatewayStatus.EXISTING
    assert source_b.endpoint.invocations == 1
    assert await hass.config_entries.async_unload(a.entry_id)
    assert await hass.config_entries.async_unload(b.entry_id)
    await hass.async_block_till_done()
