"""One recorded weather-dependent scalar. All permissions and feedback are synthetic."""

import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from custom_components.daikin_cycle_ml.engine.readiness import act_allowed
from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    GuardKind,
    ActOptIn, ConfiguredMode, ScopedActGrant, ScopedAskGrant,
)
from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    Quantity, QuantityLimits, RequestedProposalMode, Role, Unit,
)
from custom_components.daikin_cycle_ml.engine.native_trim_advice import TrimSample, offset_advice
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import preview_trim
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_detached_restore import DetachedRestoreSelection, SelectedRestoreReserve
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import (
    GatewayStatus, MockActBudget, MockActEvidence, MockActReadiness, MockEnvelope,
    MockRequest, MockRestoreContext, _mock_scope,
)
from tests.native_mock_gateway_async import run_detached_mock_restore_admission, settle_detached_mock_restore
from tests.native_mock_journal import (
    ActClaimKey, ActSelection, FixtureEligibility, RestoreRequest, Result, SelectedRestore,
)
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedActObservation, DetachedPrepared
from tests.native_mock_selected_gateway import run_selected_mock_gateway
from tests.test_1086_nc1_trim_preferences import SELECTED, source
from tests.test_1087_native_mock_gateway_integration import (
    ACTION, BACKEND, BINDING, CAPABILITY, CONSENT, CONTEXT, EMPTY, FACTS, KEY, NOW, PROPOSAL, REPLAY,
)
from tests.test_1087_nc0_selected_gateway import _route, _veto

FEATURE = "damped_lwt_comfort_trim"
INPUTS = {"backend": "onecta", "offset_entity": SELECTED.target, "house_settings": False,
          "follow_room_setpoint": False, "follow_advice": False, "pause_while_learning": True}


def installation(mode):
    raw = Path("tests/fixtures/onecta/lwt_weather_dependent.json").read_bytes()
    record = json.loads(raw)
    assert record["unit"]["setpointMode"] == "weatherDependent"
    [number] = [e for e in record["entities"] if e["domain"] == "number" and e.get("translation_key") == "leaving_water_offset"]
    attrs = number["attributes"]
    unit = Unit.KELVIN_DELTA
    assert attrs["device_class"] == "temperature_delta"
    limits = QuantityLimits(unit, attrs["min"], attrs["max"], attrs["step"])
    resource = replace(KEY, component_id=record["unit"]["indoorUnitHydro_model"], mutex_group="lwt")
    endpoint = replace(BINDING.endpoint, backend="onecta", role=Role.LWT_OFFSET, channel=SELECTED.target)
    binding = replace(BINDING, resource=resource, endpoint=endpoint, capability_fingerprint=sha256(raw).hexdigest())
    selected = replace(SELECTED, binding=binding)
    installed = source({**INPUTS, "run_mode": mode})
    sample = TrimSample(binding, replace(NOW, seconds=20000), replace(NOW, seconds=1), limits,
                        Quantity(float(number["state"]), unit), 20, 32, True, False, False, False, False)
    return installed, selected, sample


def consent(plan, sample, mode):
    """Supply a separate test principal, explicit consent and readiness evidence."""
    act = mode == "act"
    assert mode in ("ask", "act") and plan.requested_mode is ConfiguredMode(mode)
    binding, limits = sample.binding, sample.limits
    old, stamp = sample.offset, sample.observed
    now = replace(stamp, seconds=stamp.seconds + 2)
    issued = replace(now, seconds=now.seconds - 1)
    wanted = offset_advice(plan, sample, now)
    assert wanted is not None
    capability = replace(CAPABILITY, capability=replace(CAPABILITY.capability, binding=binding, limits=limits))
    prior = replace(PROPOSAL.prior, header=replace(PROPOSAL.prior.header, binding=binding, observed_at=stamp), value=old)
    live = replace(FACTS.current_prior, value=old, limits=limits,
                   header=replace(FACTS.current_prior.header, binding=binding, observed_at=stamp))
    facts = replace(FACTS, capability=capability, current_prior=live, feature=FEATURE,
                    configured_mode=ConfiguredMode(mode),
                    guards=tuple(replace(g, binding=binding, observed_at=stamp) for g in FACTS.guards))
    proposal = replace(PROPOSAL, capability=capability, prior=prior, issued=issued, requested=wanted,
                       mode=RequestedProposalMode.ACT if act else RequestedProposalMode.ASK)
    action = replace(ACTION, owner=replace(ACTION.owner, resource=binding.resource), original=old, wanted=wanted,
                     fingerprint=sha256(repr(proposal).encode()).hexdigest(),
                     nonce=None if act else CONSENT.consent_id,
                     act_key=ActClaimKey(binding.resource, proposal.proposal_id) if act else None)
    budget = MockActBudget(action, 1, stamp, 3, 5, 3, 2)
    if act:
        grant = ScopedActGrant(FEATURE, 1, facts.principal_scope, capability, ActOptIn.EXPLICIT, issued, 11)
        readiness = MockActReadiness(binding, 1, True, True, stamp, stamp, 3)
        evidence = MockActEvidence(ActSelection(action, binding, FEATURE, 1, issued, 11), readiness, budget)
    else:
        grant = ScopedAskGrant(FEATURE, 1, replace(CONSENT, proposal=proposal, approved_at=issued))
        evidence = None
    common = replace(CONTEXT, action=action, facts=facts, proposal=proposal, grant=grant,
                     replay=None if act else replace(REPLAY, binding=binding),
                     backend=replace(BACKEND, binding=binding, limits=limits, observed=stamp),
                     now=now, expires_at=issued.seconds + 11, act_evidence=evidence)
    route = _route(common, common, budget)
    route = replace(route, entry=replace(route.entry, observed_at=now), pause=replace(route.pause, observed_at=now),
                    captures=tuple(replace(c, observed=now) for c in route.captures),
                    catalogue=replace(route.catalogue, watches=tuple(
                        replace(w, latest_observed=now) for w in route.catalogue.watches)))
    return MockRequest(action, proposal, grant), route


async def replay(hass, folder, mode, cut="exact", *, installation_data=None, recheck=None, transport=None, read_held=None):
    """Return the number of fake requests and the durable state after reopening."""
    installed, selected, sample = installation_data or installation(mode)
    plan = preview_trim((installed,), selected)
    request, route = consent(plan, sample, mode)
    action, common = request.action, route.current
    if cut == "expired":
        common = replace(common, now=replace(common.now, seconds=common.expires_at))
        route = replace(route, current=common)
    binding, clock = sample.binding, common.now
    endpoint = IndependentMockEndpoint(binding, "trim-replay", lambda: clock, lose_transport_ack=cut == "lost")
    source_port = EndpointJournalSource(endpoint)
    initial = replace(EMPTY, current_owners=(action.owner,))
    lease, enrollment = await hass.async_add_executor_job(SnapshotFile.enroll_scoped_pristine, folder, initial)
    observation = restore = None
    scope = _mock_scope(common)

    def select():
        if recheck is not None and not recheck():
            return None
        readiness = act_allowed({"complete": cut != "incomplete"}, cut != "backtest",
                                13 if cut == "early" else 14, cut != "unscored")
        if not readiness["allowed"]:
            return _veto(route, common, GuardKind.READINESS)
        if cut in ("manual", "legacy", "sibling", "reserve", "off", "pause", "stale"):
            return _veto(route, common, cut)
        live = replace(sample, defrost=True) if cut == "defrost" and journal.snapshot().revision else sample
        return route if offset_advice(plan, live, clock) == action.wanted else None

    def gate():
        return FixtureEligibility(action, action.owner, journal.snapshot().revision, clock.seconds, common.expires_at)

    def select_restore():
        nonlocal restore, clock, scope
        revision = journal.snapshot().revision
        if restore and revision in (5, 6) and restore.current_revision != revision:
            clock = replace(clock, seconds=clock.seconds + 1)
            scope = replace(scope, now=clock)
            update = endpoint.observe(event, action.wanted)
            reading = source_port.select_readback(row.admission, update.sequence)
            restore = renew(restore, reading, revision)
        return restore

    def renew(previous, reading, revision):
        budget = previous.budget_revision + 1
        return replace(previous, scope=scope, current_revision=revision, held=reading,
                       backend=replace(previous.backend, observed=clock), budget_revision=budget,
                       reserve=replace(previous.reserve, observed=clock, budget_revision=budget))

    def wrapper():
        current = select_restore()
        return MockRestoreContext(current.permit, current.current_scope, current.held, current.backend, 5)

    journal = DetachedPrepared(
        lease, initial, hass.async_add_executor_job, gate, lambda: scope, source=source_port,
        select_act=lambda: DetachedActSelection(request, common, journal.snapshot().revision) if mode == "act" else None,
        select_act_observation=lambda: observation, select_restore=select_restore,
    )
    try:
        status = await run_selected_mock_gateway(request, journal, select, source_port)
        if cut in ("manual", "legacy", "sibling", "reserve", "off", "pause", "stale", "defrost",
                   "incomplete", "backtest", "early", "unscored", "expired", "rebind"):
            assert status is not GatewayStatus.MOCK_ADMISSION_RECORDED and endpoint.invocations == 0
            return 0, journal.snapshot()
        assert status is GatewayStatus.MOCK_ADMISSION_RECORDED, status
        assert await run_selected_mock_gateway(request, journal, select, source_port) is GatewayStatus.EXISTING
        (row,) = journal.snapshot().rows
        event = endpoint.select_admission(MockEnvelope(action, binding, row.marker_revision))
        clock = replace(clock, seconds=clock.seconds + 1)
        scope = replace(scope, now=clock)
        actual = await transport(action.wanted) if transport else action.wanted
        if actual is None or cut == "no_feedback":
            return endpoint.invocations, journal.snapshot()
        result = endpoint.observe(event, action.original if cut == "contrary" else actual)
        reading = source_port.select_readback(row.admission, result.sequence)
        observation = DetachedActObservation(action, action.owner, scope, 3,
                                             replace(common.backend, observed=clock), 5, reading)
        confirm = journal.confirm_detached_act if mode == "act" else journal.confirm_detached
        outcome, confirmed = await confirm(row, reading)
        if cut == "contrary":
            assert outcome is not Result.CONFIRMED
            return endpoint.invocations, journal.snapshot()
        assert outcome is Result.CONFIRMED
        clock = replace(clock, seconds=clock.seconds + 1)
        scope = replace(scope, now=clock)
        current = read_held() if read_held else action.wanted
        if current is None or (recheck is not None and not recheck()):
            return endpoint.invocations, journal.snapshot()
        update = endpoint.observe(event, action.original if cut == "takeover" else current)
        held = source_port.select_readback(row.admission, update.sequence)
        undo = RestoreRequest(action, "return-trim", "separate-nonce", action.original)
        permit = SelectedRestore(undo, scope, 4, clock.seconds + (0 if cut == "expired_return" else 6), "separate-permit")
        reserve = SelectedRestoreReserve(undo, permit.permit_id, binding, row.admission.admission_id,
                                         confirmed.confirmed_sequence, confirmed.confirmed_at, 1, 5,
                                         clock, 5, protected_ticks=2, required_ticks=2, earmarked=cut != "spent")
        restore = DetachedRestoreSelection(permit, held, action.owner, replace(common.backend, observed=clock),
                                           5, 1, 5, reserve)
        admission = await run_detached_mock_restore_admission(confirmed, undo, journal, wrapper, source_port)
        if current != action.wanted or cut in ("takeover", "spent", "expired_return"):
            assert admission.admitted is None
            return endpoint.invocations, journal.snapshot()
        assert admission.status is GatewayStatus.MOCK_ADMISSION_RECORDED, admission
        saved = admission.admitted.restore
        clock = replace(clock, seconds=clock.seconds + 1)
        scope = replace(scope, now=clock)
        returned = endpoint.select_admission(MockEnvelope(saved.action, binding, saved.mark_revision))
        restored = await transport(action.original) if transport else action.original
        if restored is None:
            return endpoint.invocations, journal.snapshot()
        sample_after = endpoint.observe(returned, action.wanted if cut == "unrestored" else restored)
        reading = source_port.select_readback(saved.event, sample_after.sequence)
        restore = renew(restore, reading, 7)
        status, _ = await settle_detached_mock_restore(admission, reading.sequence, journal, source_port)
        assert (status is Result.RELEASED) is (cut != "unrestored")
    finally:
        state = journal.snapshot()
        await journal.close()
    audit = await hass.async_add_executor_job(SnapshotFile.inspect_audit, folder, enrollment, action, binding, 123)
    assert audit.row == state.rows[0] and audit.revision == state.revision
    assert audit.reason.value == ("awaiting_original" if cut == "unrestored" else "release_recorded")
    return endpoint.invocations, state
