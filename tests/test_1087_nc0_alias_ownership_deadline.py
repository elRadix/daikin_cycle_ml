"""One offline mock lease for independently selected HA aliases and Ask deadlines."""

import asyncio
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    DecisionStatus,
    evaluate_effective_decision,
)
from custom_components.daikin_cycle_ml.engine.native_control_intent import (
    AskConsentPreflight,
    scalar_ask_consent_preflight,
    scalar_proposal_matches,
)
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant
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


@pytest.mark.parametrize("cut", ["competing", "simultaneous", "fresh", "expired", "missing-after-mark", "sibling-after-mark"])
async def test_selected_alias_contest_uses_one_durable_mock_lease(
    hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut: str,
) -> None:
    def lane(label: str):
        entry = MockConfigEntry(domain=DOMAIN)
        mqtt = MockConfigEntry(domain="mqtt")
        entry.add_to_hass(hass)
        mqtt.add_to_hass(hass)
        token = f"nc0-joined-{label}"
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=mqtt.entry_id, identifiers={("mqtt", token)}, name="Same tank",
        )
        row = er.async_get(hass).async_get_or_create(
            "water_heater", "mqtt", token, config_entry=mqtt, device_id=device.id,
            suggested_object_id=f"shared_prefix_tank_{label}", original_name="Same tank",
        )
        binding = replace(BINDING, endpoint=replace(
            BINDING.endpoint, backend="mqtt", registry_id=row.id,
            config_entry_id=mqtt.entry_id, device_id=device.id,
        ))
        capability = replace(CAPABILITY, capability=replace(CAPABILITY.capability, binding=binding))
        prior = replace(PRIOR, header=replace(PRIOR.header, binding=binding))
        selected = replace(SELECTED_PRIOR, header=replace(SELECTED_PRIOR.header, binding=binding))
        proposal = replace(PROPOSAL, proposal_id=f"proposal-{label}", capability=capability, prior=prior)
        facts = replace(FACTS, capability=capability, current_prior=selected, guards=tuple(
            replace(guard, binding=binding) for guard in FACTS.guards
        ))
        consent = replace(CONSENT, consent_id=f"consent-{label}", proposal=proposal, ttl_s=10)
        grant = replace(GRANT, consent=consent)
        action = replace(ACTION, action_id=proposal.proposal_id, nonce=consent.consent_id, fingerprint=f"action-{label}")
        replay = replace(REPLAY, consent_id=consent.consent_id, proposal_id=proposal.proposal_id, binding=binding)
        context = replace(
            CONTEXT, action=action, proposal=proposal, facts=facts, grant=grant, replay=replay,
            backend=replace(BACKEND, binding=binding), now=replace(NOW, seconds=19 if cut == "expired" else 18),
        )
        request = replace(REQUEST, action=action, proposal=proposal, grant=grant)
        association = RegistryAssociation(entry.entry_id, row.entity_id, token, binding)
        endpoint = IndependentMockEndpoint(binding, token, lambda: context.now)
        return context, request, association, endpoint

    a, b = lane("a"), lane("b")
    assert a[2].entry_id != b[2].entry_id and a[2].binding.endpoint != b[2].binding.endpoint
    assert a[2].binding.resource == b[2].binding.resource == ACTION.owner.resource
    assert a[0].action.owner == b[0].action.owner == ACTION.owner

    active = a if cut in {"competing", "simultaneous", "sibling-after-mark"} else b
    entries = (a[2], b[2])
    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, EMPTY)
    sources = {i[2].entry_id: EndpointJournalSource(i[3]) for i in (a, b)}

    def select_scope():
        return _mock_scope(active[0])

    def gate():
        snapshot = driver.snapshot()
        assert snapshot is not None
        context = active[0]
        return FixtureEligibility(context.action, ACTION.owner, snapshot.revision, int(context.now.seconds), context.expires_at)

    final_bindings = []

    def select_binding():
        assert driver.busy
        item = b[2] if cut == "sibling-after-mark" else active[2]
        selected = select_registry_association(
            hass, entry_id=item.entry_id, entity_id=item.entity_id, role=BINDING.endpoint.role,
            source_revision=BINDING.source_revision, associations=None if cut == "missing-after-mark" else entries,
        )
        final_bindings.append(selected)
        if cut == "sibling-after-mark":
            assert active is a and selected == b[2].binding
            assert selected != a[2].binding and selected.resource == a[2].binding.resource
        return selected

    started, resume = asyncio.Event(), asyncio.Event()

    async def execute(work):
        if cut == "simultaneous" and not started.is_set():
            started.set()
            await resume.wait()
        return await hass.async_add_executor_job(work)

    driver = DetachedPrepared(
        lease, EMPTY, execute, gate, select_scope, source=sources[active[2].entry_id],
    )
    marked_bytes = []
    real_mark = driver.mark_for_final

    async def record_mark(action, scope):
        allowance = await real_mark(action, scope)
        if allowance is not None:
            marked_bytes.append(lease.path.read_bytes())
        return allowance

    reserve, mark = AsyncMock(wraps=driver.reserve), AsyncMock(wraps=record_mark)
    monkeypatch.setattr(driver, "reserve", reserve)
    monkeypatch.setattr(driver, "mark_for_final", mark)

    async def run():
        ctx, request, item, _ = active
        assert scalar_proposal_matches(ctx.proposal, request.proposal, ctx.facts.capability, ctx.facts.current_prior, ctx.now)
        assert evaluate_effective_decision(ctx.facts, ctx.proposal, request.proposal, ctx.now).status is DecisionStatus.ASK_ELIGIBLE
        assert (scalar_ask_consent_preflight(
            ctx.grant.consent, request.grant.consent, ctx.replay, ctx.facts.capability, ctx.facts.current_prior, ctx.now,
        ) is AskConsentPreflight.EXACT_PREFLIGHT_MATCH) is (cut != "expired")
        return await run_detached_mock_gateway(
            request, driver, select_scope(), lambda: active[0], sources[item.entry_id],
            collect_admission=True, select_final_binding=select_binding,
        )

    service_events: list[Event] = []

    async def observe_service(event: Event) -> None:
        service_events.append(event)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, observe_service)
    try:
        initial = lease.path.read_bytes()
        if cut == "simultaneous":
            winner = asyncio.create_task(run())
            try:
                await asyncio.wait_for(started.wait(), 5)
                active = b
                assert await run() is GatewayStatus.DENIED
                assert driver.busy and lease.path.read_bytes() == initial
                assert a[3].invocations == b[3].invocations == 0
            finally:
                active = a
                resume.set()
                first = await winner
        else:
            first = await run()
        if cut == "expired":
            assert first is GatewayStatus.DENIED and reserve.await_count == mark.await_count == 0
            assert lease.path.read_bytes() == initial and b[3].invocations == 0
        elif cut in {"missing-after-mark", "sibling-after-mark"}:
            assert first is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
            assert a[3].invocations == b[3].invocations == 0
            assert reserve.await_count == mark.await_count == 1
            assert final_bindings == ([b[2].binding] if cut == "sibling-after-mark" else [None])
            assert marked_bytes == [lease.path.read_bytes()]
            assert await run() is GatewayStatus.EXISTING
            assert a[3].invocations == b[3].invocations == 0
            assert reserve.await_count == 2 and mark.await_count == 1 and len(final_bindings) == 1
            assert marked_bytes == [lease.path.read_bytes()]
        else:
            assert first is GatewayStatus.MOCK_ADMISSION_RECORDED and active[3].invocations == 1
            assert reserve.await_count == 1 + int(cut == "simultaneous") and mark.await_count == 1
        if cut in {"competing", "simultaneous"}:
            owned = lease.path.read_bytes()
            active = b
            assert await run() is GatewayStatus.DENIED
            assert reserve.await_count == 2 + int(cut == "simultaneous") and mark.await_count == 1
            assert lease.path.read_bytes() == owned and a[3].invocations == 1 and b[3].invocations == 0
        live = driver.snapshot()
        assert live is not None
        if cut == "expired":
            assert live == EMPTY
        else:
            (row,) = live.rows
            assert row.action == (a if cut in {"competing", "simultaneous", "sibling-after-mark"} else b)[0].action
            if cut in {"missing-after-mark", "sibling-after-mark"}:
                assert row.phase is Phase.DISPATCH_RISK
                assert row.admission is None and row.confirmed_at is None and row.restore is None
            else:
                assert row.phase is Phase.ADMITTED
            assert live.in_flight == {ACTION.owner.resource}
            assert live.claims == {row.action.nonce}
        await hass.async_block_till_done()
        assert not service_events
    finally:
        unsubscribe()
        await driver.close()

    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered == live
    finally:
        await hass.async_add_executor_job(reopened.close)
