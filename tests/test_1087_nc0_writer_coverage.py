"""Bounded synthetic writer coverage at the same detached fake FINAL entry."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, TypeVar

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, MockSelectedContext, _mock_scope
from tests.native_mock_gateway_async import run_detached_mock_gateway
from tests.native_mock_journal import FixtureEligibility, Phase
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
from tests.test_1087_native_mock_gateway_integration import (
    ACTION,
    BINDING,
    CONTEXT,
    EMPTY,
    NOW,
    REQUEST,
)

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    MockWriterCapture,
    MockWriterCatalogue,
    WriterFact,
    WriterFactKind,
    WriterObserver,
    Writers,
    WriterWatch,
    derive_mock_writers,
)
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import target as target_helpers

_T = TypeVar("_T")
REVISION = CONTEXT.facts.policy_revision
LEGACY = WriterWatch("selected-legacy-tracker", WriterObserver.LEGACY_LEDGER, 1, NOW, ())
EXTERNAL = WriterWatch("selected-owner-source", WriterObserver.EXTERNAL_OWNER, 8, NOW, ())
CATALOGUE = MockWriterCatalogue(BINDING, 1, REVISION, (LEGACY, EXTERNAL))
LEGACY_CAPTURE = MockWriterCapture(LEGACY.identifier, LEGACY.observer, BINDING, 1, REVISION, 1, NOW, ())
EXTERNAL_CAPTURE = MockWriterCapture(EXTERNAL.identifier, EXTERNAL.observer, BINDING, 1, REVISION, 8, NOW, ())
CLEAR = (LEGACY_CAPTURE, EXTERNAL_CAPTURE)
SIBLING = replace(BINDING.resource, component_id="sibling-not-an-alias")


def classify(catalogue: MockWriterCatalogue | None, captures: tuple[MockWriterCapture, ...]) -> Writers:
    return derive_mock_writers(BINDING, REVISION, catalogue, captures, now=NOW, max_age_s=20)


@pytest.mark.parametrize(("catalogue", "captures", "expected"), [
    (CATALOGUE, CLEAR, Writers.MOCK_EXCLUSIVE),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, facts=(
        WriterFact(WriterFactKind.EXTERNAL_TAKEOVER, SIBLING),
    ))), Writers.MOCK_EXCLUSIVE),
    (CATALOGUE, (replace(LEGACY_CAPTURE, facts=(
        WriterFact(WriterFactKind.LEGACY_ACTIVE, BINDING.resource),
    )), EXTERNAL_CAPTURE), Writers.LEGACY_ACTIVE),
    (CATALOGUE, (replace(LEGACY_CAPTURE, facts=(
        WriterFact(WriterFactKind.LEGACY_UNRESOLVED, BINDING.resource),
    )), EXTERNAL_CAPTURE), Writers.LEGACY_UNRESOLVED),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, facts=(
        WriterFact(WriterFactKind.EXTERNAL_TAKEOVER, BINDING.resource),
    ))), Writers.EXTERNAL_OWNER),
    (None, CLEAR, Writers.UNKNOWN),
    (CATALOGUE, (), Writers.UNKNOWN),
    (CATALOGUE, (EXTERNAL_CAPTURE, LEGACY_CAPTURE), Writers.UNKNOWN),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, sequence=7)), Writers.UNKNOWN),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, sequence=9)), Writers.UNKNOWN),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, sequence=True)), Writers.UNKNOWN),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, observed=replace(NOW, seconds=100))), Writers.UNKNOWN),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, observed=replace(NOW, epoch="other"))), Writers.UNKNOWN),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, binding=replace(BINDING, source_revision=3))), Writers.UNKNOWN),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, catalogue_revision=2)), Writers.UNKNOWN),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, policy_revision=REVISION + 1)), Writers.UNKNOWN),
    (replace(CATALOGUE, policy_revision=REVISION + 1), CLEAR, Writers.UNKNOWN),
    (replace(CATALOGUE, watches=(LEGACY, LEGACY)), (LEGACY_CAPTURE, LEGACY_CAPTURE), Writers.UNKNOWN),
    (replace(CATALOGUE, watches=(LEGACY, replace(EXTERNAL, observer=WriterObserver.LEGACY_LEDGER))),
     (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, observer=WriterObserver.LEGACY_LEDGER)), Writers.UNKNOWN),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, facts=(
        WriterFact(WriterFactKind.UNRESOLVED_FOOTPRINT, None),
    ))), Writers.UNKNOWN),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, facts=(
        WriterFact(WriterFactKind.LEGACY_ACTIVE, BINDING.resource),
    ))), Writers.UNKNOWN),
    (CATALOGUE, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, facts=(
        WriterFact(WriterFactKind.EXTERNAL_TAKEOVER, BINDING.resource),
        WriterFact(WriterFactKind.EXTERNAL_TAKEOVER, BINDING.resource),
    ))), Writers.UNKNOWN),
])
def test_writers_need_bounded_current_coverage(
    catalogue: MockWriterCatalogue | None, captures: tuple[MockWriterCapture, ...], expected: Writers,
) -> None:
    if catalogue is CATALOGUE and expected is not Writers.UNKNOWN:
        legacy, external = captures
        catalogue = replace(CATALOGUE, watches=(
            replace(LEGACY, latest_facts=legacy.facts), replace(EXTERNAL, latest_facts=external.facts),
        ))
    assert classify(catalogue, captures) is expected


@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize(("cut", "expected"), [
    ("complete", Writers.MOCK_EXCLUSIVE),
    ("selected-device", Writers.EXTERNAL_OWNER),
    ("selected-entity", Writers.EXTERNAL_OWNER),
    ("sibling-device", Writers.MOCK_EXCLUSIVE),
    ("unknown-device", Writers.UNKNOWN),
    ("unresolved-legacy", Writers.LEGACY_UNRESOLVED),
    ("dropped-capture", Writers.UNKNOWN),
])
async def test_offline_writer_coverage_is_reselected_after_durable_mark(
    hass: HomeAssistant, hass_admin_user: Any, tmp_path: Path, cut: str, expected: Writers,
) -> None:
    entry = await _install(hass, "writer_coverage")
    tracker = control.tracker_of(entry.runtime_data)
    assert tracker is not None and tracker.state["held"] == {}
    config = MockConfigEntry(domain="mqtt")
    config.add_to_hass(hass)
    entities = er.async_get(hass)
    devices = dr.async_get(hass)
    selected_device = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("mqtt", "selected-box")})
    sibling_device = devices.async_get_or_create(config_entry_id=config.entry_id, identifiers={("mqtt", "sibling-box")})
    selected_entity = entities.async_get_or_create("number", "mqtt", "selected-value", device_id=selected_device.id).entity_id
    sibling_entity = entities.async_get_or_create("number", "mqtt", "sibling-value", device_id=sibling_device.id).entity_id
    canonical = {selected_entity: BINDING.resource, sibling_entity: SIBLING}
    hass.states.async_set(selected_entity, str(ACTION.wanted.magnitude))
    hass.states.async_set(sibling_entity, str(ACTION.wanted.magnitude))
    manual = Context(user_id=hass_admin_user.id)
    mocked_number = async_mock_service(hass, "number", "set_value")
    observed_targets: list[set[str]] = []
    external_watch = EXTERNAL
    external_capture: MockWriterCapture | None = EXTERNAL_CAPTURE
    legacy_watch = LEGACY
    legacy_capture = LEGACY_CAPTURE

    @callback
    def select_from_actual_event(event: Event) -> None:
        nonlocal external_watch, external_capture
        if (
            event.data["domain"] != "number" or event.data["service"] != "set_value"
            or event.context.id != manual.id or event.context.user_id != hass_admin_user.id
        ):
            return
        selected = target_helpers.async_extract_referenced_entity_ids(
            hass, target_helpers.TargetSelection(event.data["service_data"]),
        )
        referenced = selected.referenced | selected.indirectly_referenced
        observed_targets.append(referenced)
        # Exact alias/registry pairing is supplied by the fixture catalogue;
        # production HA target resolution is not an authoritative pairing.
        if selected.missing_devices or not referenced or not referenced <= canonical.keys():
            facts = (WriterFact(WriterFactKind.UNRESOLVED_FOOTPRINT, None),)
        else:
            resources = sorted({canonical[entity] for entity in referenced},
                               key=lambda res: (res.installation_id, res.component_id, res.mutex_group))
            facts = tuple(WriterFact(WriterFactKind.EXTERNAL_TAKEOVER, resource) for resource in resources)
        external_watch = replace(
            external_watch, latest_sequence=external_watch.latest_sequence + 1, latest_facts=facts,
        )
        external_capture = replace(EXTERNAL_CAPTURE, sequence=external_watch.latest_sequence, facts=facts)

    unlisten = hass.bus.async_listen(EVENT_CALL_SERVICE, select_from_actual_event)
    source = EndpointJournalSource(IndependentMockEndpoint(BINDING, "writer-veto-test", lambda: NOW))
    scope = _mock_scope(CONTEXT)
    submissions = 0

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal submissions, external_capture, legacy_watch, legacy_capture
        submissions += 1
        if submissions == 3:
            snapshot = driver.snapshot()
            assert snapshot is not None and snapshot.rows[0].phase is Phase.DISPATCH_RISK
            assert snapshot.rows[0].marker_revision == 2 and source.endpoint.invocations == 0
            if cut in {"selected-device", "selected-entity", "unknown-device", "unresolved-legacy"}:
                result = await hass.services.async_call(
                    DOMAIN, "report_action", {
                        "entry_id": entry.entry_id, "automation": "automation.writer_coverage",
                        "blueprint": "damped_lwt_comfort_trim", "kind": "step",
                        "entity": selected_entity, "old": ACTION.original.magnitude, "new": ACTION.wanted.magnitude,
                    }, blocking=True, return_response=True,
                )
                assert result["recorded"] and set(tracker.state["held"]) == {selected_entity}
            params = {
                "selected-device": {"device_id": selected_device.id},
                "selected-entity": {"entity_id": selected_entity},
                "sibling-device": {"device_id": sibling_device.id},
                "unknown-device": {"device_id": "unregistered-offline-device"},
            }.get(cut)
            if params is not None:
                await hass.services.async_call(
                    "number", "set_value", {"value": ACTION.wanted.magnitude},
                    target=params, context=manual, blocking=True,
                )
                await hass.async_block_till_done()
            elif cut == "dropped-capture":
                external_capture = None
            if cut in {"selected-device", "selected-entity", "unknown-device", "unresolved-legacy"}:
                expected_held = set() if cut == "selected-entity" else {selected_entity}
                # Direct same-value service intent retires only an exact
                # entity_id hold. Indirect selection remains a real held row.
                assert set(tracker.state["held"]) == expected_held
                facts = tuple(WriterFact(WriterFactKind.LEGACY_UNRESOLVED, canonical[entity])
                              for entity in tracker.state["held"])
                legacy_watch = replace(LEGACY, latest_sequence=2, latest_facts=facts)
                legacy_capture = replace(LEGACY_CAPTURE, sequence=2, facts=facts)
        return await hass.async_add_executor_job(work)

    def select_gate() -> FixtureEligibility:
        snapshot = driver.snapshot()
        assert snapshot is not None
        return FixtureEligibility(ACTION, ACTION.owner, snapshot.revision, int(NOW.seconds), CONTEXT.expires_at)

    def select_current() -> MockSelectedContext:
        catalogue = replace(CATALOGUE, watches=(legacy_watch, external_watch))
        captures = (legacy_capture,) if external_capture is None else (legacy_capture, external_capture)
        return replace(CONTEXT, backend=replace(CONTEXT.backend, writers=classify(catalogue, captures)))

    lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, EMPTY)
    driver = DetachedPrepared(lease, EMPTY, executor, select_gate, lambda: scope)
    try:
        # The complete test fixture's initial coverage, not an injected
        # BackendEvidence flag, allows the authoritative journal to mark.
        assert (await run_detached_mock_gateway(REQUEST, driver, scope, select_current, source)) is (
            GatewayStatus.AWAITING_MOCK_READBACK if expected is Writers.MOCK_EXCLUSIVE else GatewayStatus.DENIED
        )
        assert select_current().backend.writers is expected
        assert source.endpoint.invocations == (1 if expected is Writers.MOCK_EXCLUSIVE else 0)
        if cut.startswith("selected"):
            assert observed_targets == [{selected_entity}]
        elif cut == "sibling-device":
            assert observed_targets == [{sibling_entity}]
        elif cut == "unknown-device":
            assert observed_targets == [set()]
        else:
            assert observed_targets == []
        assert len(mocked_number) == len(observed_targets)
        assert hass.states.get(selected_entity).state == str(ACTION.wanted.magnitude)
    finally:
        unlisten()
        await driver.close()

    reopened, persisted = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert persisted.claims == {ACTION.nonce} and persisted.in_flight == {ACTION.owner.resource}
        row, = persisted.rows
        assert row.phase is Phase.DISPATCH_RISK and row.admission is None and row.restore is None
    finally:
        await hass.async_add_executor_job(reopened.close)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def test_selected_writer_head_cannot_be_restamped_to_appear_fresh() -> None:
    receipt = replace(EXTERNAL_CAPTURE, observed=replace(NOW, seconds=100))
    selected = replace(CATALOGUE, watches=(replace(LEGACY, latest_observed=receipt.observed), EXTERNAL))
    assert derive_mock_writers(
        BINDING, REVISION, selected, (replace(LEGACY_CAPTURE, observed=receipt.observed), receipt),
        now=receipt.observed, max_age_s=20,
    ) is Writers.UNKNOWN


def test_selected_writer_head_facts_cannot_be_replaced_by_an_empty_capture() -> None:
    blocking = WriterFact(WriterFactKind.EXTERNAL_TAKEOVER, BINDING.resource)
    retained = replace(CATALOGUE, watches=(LEGACY, replace(EXTERNAL, latest_facts=(blocking,))))
    assert classify(retained, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, facts=(blocking,)))) is Writers.EXTERNAL_OWNER
    assert classify(retained, CLEAR) is Writers.UNKNOWN



@pytest.mark.parametrize("facts", [
    (object(),),
    (WriterFact(WriterFactKind.EXTERNAL_TAKEOVER, BINDING.resource),) * 17,
    (WriterFact(WriterFactKind.EXTERNAL_TAKEOVER, BINDING.resource),) * 2,
    (WriterFact(WriterFactKind.EXTERNAL_TAKEOVER, None),),
    (WriterFact(WriterFactKind.LEGACY_ACTIVE, BINDING.resource),),
    (WriterFact(WriterFactKind.UNRESOLVED_FOOTPRINT, BINDING.resource),),
])
def test_even_matching_invalid_inventory_evidence_is_unknown(facts: tuple[WriterFact, ...]) -> None:
    retained = replace(CATALOGUE, watches=(LEGACY, replace(EXTERNAL, latest_facts=facts)))
    assert classify(retained, (LEGACY_CAPTURE, replace(EXTERNAL_CAPTURE, facts=facts))) is Writers.UNKNOWN
