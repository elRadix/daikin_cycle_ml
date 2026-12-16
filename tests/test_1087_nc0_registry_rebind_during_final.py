"""Actual offline HA registry turnover while a mock action holds its MARK."""

from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, _mock_scope
from tests.native_mock_gateway_async import run_detached_mock_gateway
from tests.native_mock_journal import FixtureEligibility, Phase
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.native_mock_registry_association import RegistryAssociation, select_registry_association
from tests.test_1087_native_mock_gateway_integration import (
    ACTION,
    BACKEND,
    BINDING,
    CAPABILITY,
    CONSENT,
    CONTEXT,
    EMPTY,
    FACTS,
    GRANT,
    NOW,
    PRIOR,
    PROPOSAL,
    REPLAY,
    REQUEST,
    SELECTED_PRIOR,
)


@pytest.mark.parametrize("rebind", [False, True], ids=["stable", "same-id-rebound"])
async def test_real_registry_rebind_after_mock_mark(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rebind: bool,
) -> None:
    a, b = MockConfigEntry(domain=DOMAIN), MockConfigEntry(domain=DOMAIN)
    a.add_to_hass(hass)
    b.add_to_hass(hass)
    registry = er.async_get(hass)

    def register(entry, token, alias):
        mqtt = MockConfigEntry(domain="mqtt")
        mqtt.add_to_hass(hass)
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=mqtt.entry_id, identifiers={("mqtt", token)}, name="Same tank",
        )
        row = registry.async_get_or_create(
            "water_heater", "mqtt", token, config_entry=mqtt, device_id=device.id,
            suggested_object_id=alias, original_name="Same tank",
        )
        binding = replace(BINDING, endpoint=replace(
            BINDING.endpoint, backend="mqtt", registry_id=row.id,
            config_entry_id=mqtt.entry_id, device_id=device.id,
        ))
        hass.states.async_set(row.entity_id, "auto", {"temperature": ACTION.original.magnitude})
        return RegistryAssociation(entry.entry_id, row.entity_id, token, binding)

    selected = register(a, "nc0-before", "shared_prefix_tank_a")
    sibling = register(b, "nc0-sibling", "shared_prefix_tank_b")
    await hass.async_block_till_done()
    binding = selected.binding
    capability = replace(CAPABILITY, capability=replace(CAPABILITY.capability, binding=binding))
    proposal = replace(PROPOSAL, capability=capability, prior=replace(PRIOR, header=replace(PRIOR.header, binding=binding)))
    facts = replace(
        FACTS, capability=capability,
        current_prior=replace(SELECTED_PRIOR, header=replace(SELECTED_PRIOR.header, binding=binding)),
        guards=tuple(replace(guard, binding=binding) for guard in FACTS.guards),
    )
    grant = replace(GRANT, consent=replace(CONSENT, proposal=proposal))
    request = replace(REQUEST, proposal=proposal, grant=grant)
    current = replace(
        CONTEXT, proposal=proposal, facts=facts, grant=grant, replay=replace(REPLAY, binding=binding),
        backend=replace(BACKEND, binding=binding),
    )
    scope = _mock_scope(current)
    endpoints = (
        IndependentMockEndpoint(binding, "nc0-before", lambda: NOW),
        IndependentMockEndpoint(sibling.binding, "nc0-sibling", lambda: NOW),
    )
    source = EndpointJournalSource(endpoints[0])
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, EMPTY)

    def gate():
        snapshot = driver.snapshot()
        assert snapshot is not None
        return FixtureEligibility(ACTION, ACTION.owner, snapshot.revision, int(NOW.seconds), current.expires_at)

    def independent(item: RegistryAssociation):
        return select_registry_association(
            hass, entry_id=item.entry_id, entity_id=item.entity_id, role=BINDING.endpoint.role,
            source_revision=BINDING.source_revision, associations=(selected, sibling),
        )

    driver = DetachedPrepared(lease, EMPTY, hass.async_add_executor_job, gate, lambda: scope, source=source)
    original_mark = driver.mark_for_final
    marked = []
    changes: list[tuple[str, str]] = []
    services: list[Event] = []
    final = []

    @callback
    def registry_changed(event):
        changes.append((event.data["action"], event.data["entity_id"]))

    @callback
    def service_called(event: Event) -> None:
        services.append(event)

    async def turn_over_after_mark(action, marker_scope):
        allowance = await original_mark(action, marker_scope)
        assert allowance is not None
        snapshot = driver.snapshot()
        assert snapshot is not None and snapshot.revision == 2
        assert snapshot.rows[0].phase is Phase.DISPATCH_RISK
        marked.append(lease.path.read_bytes())
        assert independent(selected) == binding
        if rebind:
            registry.async_remove(selected.entity_id)
            hass.states.async_remove(selected.entity_id)
            replacement = register(a, "nc0-rebound", "shared_prefix_tank_a")
            assert replacement.entity_id == selected.entity_id
            assert replacement.binding.endpoint.registry_id != binding.endpoint.registry_id
            assert replacement.binding.endpoint.config_entry_id != binding.endpoint.config_entry_id
            assert replacement.binding.endpoint.device_id != binding.endpoint.device_id
            state = hass.states.get(replacement.entity_id)
            assert state is not None and state.attributes["temperature"] == ACTION.original.magnitude
        return allowance

    def choose_final():
        assert driver.busy and independent(sibling) == sibling.binding
        result = independent(selected)
        final.append(result)
        return result

    async def run():
        return await run_detached_mock_gateway(
            request, driver, scope, lambda: current, source,
            collect_admission=True, select_final_binding=choose_final,
        )

    mark = AsyncMock(wraps=turn_over_after_mark)
    monkeypatch.setattr(driver, "mark_for_final", mark)
    cleanup_registry = hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, registry_changed)
    cleanup_services = hass.bus.async_listen(EVENT_CALL_SERVICE, service_called)
    try:
        assert independent(selected) == binding
        result = await run()
        assert result is (GatewayStatus.HANDOFF_OUTCOME_UNKNOWN if rebind else GatewayStatus.MOCK_ADMISSION_RECORDED)
        assert final == ([None] if rebind else [binding])
        assert tuple(e.invocations for e in endpoints) == ((0, 0) if rebind else (1, 0))
        assert mark.await_count == 1
        if rebind:
            assert marked == [lease.path.read_bytes()]
            assert await run() is GatewayStatus.EXISTING
            assert mark.await_count == 1 and final == [None] and marked == [lease.path.read_bytes()]
            assert all(e.invocations == 0 for e in endpoints)
        await hass.async_block_till_done()
        assert changes == ([("remove", selected.entity_id), ("create", selected.entity_id)] if rebind else [])
        assert services == []
        live = driver.snapshot()
        assert live is not None and live.in_flight == {ACTION.owner.resource} and live.claims == {ACTION.nonce}
        (row,) = live.rows
        assert row.action == ACTION and row.marker_scope == scope
        assert row.phase is (Phase.DISPATCH_RISK if rebind else Phase.ADMITTED)
        assert (row.admission is None) is rebind
        assert row.confirmed_at is None and row.restore is None
    finally:
        cleanup_registry()
        cleanup_services()
        await driver.close()

    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered == live
    finally:
        await hass.async_add_executor_job(reopened.close)
