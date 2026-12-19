"""An actual installed legacy YAML hold vetoes the detached mock FINAL."""

import asyncio
import shutil
import time
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import readiness
from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    WriterFact,
    WriterFactKind,
    Writers,
    derive_mock_writers,
)
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from tests import test_574_blueprints as blueprint
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, _mock_scope
from tests.native_mock_gateway_async import run_detached_mock_gateway
from tests.native_mock_journal import FixtureEligibility, Phase
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.native_mock_registry_association import RegistryAssociation, select_registry_association
from tests.test_574_control import _eid
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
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
from tests.test_1087_nc0_legacy_dhw_restore import _ARCHIVE, _SHA
from tests.test_1087_nc0_writer_coverage import (
    CATALOGUE,
    EXTERNAL,
    EXTERNAL_CAPTURE,
    LEGACY,
    LEGACY_CAPTURE,
)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_installed_legacy_tank_hold_fences_mock_final(
    hass: HomeAssistant, tmp_path: Path, freezer, monkeypatch,
) -> None:
    freezer.move_to("2026-12-14 12:01:15+00:00")
    writes = async_mock_service(hass, "number", "set_value")  # inert before any setup
    auto, dcm = "automation.bp", "sensor.nc0_shared_legacy_cycle"
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=mqtt.entry_id, identifiers={("mqtt", "nc0-legacy-tank")},
    )
    reg = er.async_get(hass).async_get_or_create(
        "number", "mqtt", "nc0-legacy-tank-target", config_entry=mqtt, device_id=device.id,
        suggested_object_id="espaltherma_nc0_dhw_target",
    )
    entity = reg.entity_id
    hass.states.async_set(entity, "40", {"min": 35, "max": 60, "step": 1, "unit_of_measurement": "°C",
                                         "ram_only": True, "restoring": False, "held": -1})
    # #646: a matching target name does not pair the tank to this installation.
    telemetry = er.async_get(hass).async_get_or_create(
        "sensor", "mqtt", "nc0-legacy-tank-source", config_entry=mqtt, device_id=device.id,
        suggested_object_id="altherma_nc0_installed_competing_tank",
    )
    entry = await _install(hass, "nc0_installed_competing_tank")
    assert entry.runtime_data.data.source_entity_ids == (telemetry.entity_id,)
    coord = entry.runtime_data
    attrs = blueprint._automation_attrs(automation={"dhw_boost": {"want": True, "target_c": 45}})
    attrs["configured_entry_id"] = entry.entry_id
    attrs["controls"]["espaltherma_v2"] = {"dhw_target": entity}
    sensor = _eid(hass, entry, "control")
    attrs["entity_map"]["sensor"]["control"] = sensor
    hass.states.async_set(dcm, "running", attrs)
    assert sha256(_ARCHIVE.read_bytes()).hexdigest() == _SHA
    dest = Path(hass.config.config_dir) / "blueprints" / "automation" / "daikin_cycle_ml"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_ARCHIVE, dest / "smart_hot_water.yaml")
    tracker = control.tracker_of(coord)
    assert tracker is not None
    bp = "smart_hot_water"
    legacy_calls, command_calls, post_hold = [], [], []

    @callback
    def capture(event):
        domain, service = event.data["domain"], event.data["service"]
        if (domain, service) == (DOMAIN, "write_dhw_control"):
            legacy_calls.append((event.context, dict(event.data["service_data"])))
        elif (domain, service) == ("number", "set_value"):
            command_calls.append((event.context, dict(event.data["service_data"])))

    cleanup = hass.bus.async_listen(EVENT_CALL_SERVICE, capture)
    started = False
    try:
        # Provide historical model inputs only. The real readiness gate and sensor
        # publication, installed automation and guarded service remain unchanged.
        coord.backtest = {"history_days": 16}
        coord.dhw_schedule = {"cop_model": {"fixtures": 16}}
        now = time.time()
        readiness.note_advise(tracker.state, auto, bp, now - 15 * 86400)
        readiness.note_advise(tracker.state, auto, bp, now)
        tracker.report({
            "automation": auto, "blueprint": bp, "kind": "advice", "action": "Historical tank observation",
            "entity": entity, "old": 40, "new": 45,
        })
        (historical,) = tracker.state["advice"]
        historical["outcome"] = {"right": True}
        started = await async_setup_component(hass, "automation", {"automation": {
            "id": "bp", "alias": "bp", "use_blueprint": {
                "path": "daikin_cycle_ml/smart_hot_water.yaml", "input": {
                    "dcm_sensor": dcm, "strategy": "extra", "run_mode": "act", "method": "target",
                    "control_entity": entity, "notify_changes": False,
                },
            },
        }})
        assert started
        await hass.async_block_till_done()
        coord.async_update_listeners()
        await hass.async_block_till_done()
        installed = control.discover_instances(hass)[auto]
        before_state, before_options = hass.states.get(auto).state, dict(entry.options)
        assert before_state == "on" and installed["enabled"] and installed["source_entry_id"] == entry.entry_id
        published_gate = hass.states.get(sensor).attributes["act_gate"][auto]
        assert not published_gate["allowed"] and published_gate["reasons"] == ["native_only"]
        assert tracker.summary()["act_gate"][auto]["allowed"]
        await blueprint._run(hass)
        await hass.async_block_till_done()
        assert not command_calls and not legacy_calls and not writes

        # Reproduce the competing pre-upgrade writer separately. Only the v2
        # registry policy is absent in this historical fixture. All readiness,
        # pairing, dispatcher and FINAL safety checks still run.
        monkeypatch.setattr(control, "registered", lambda _hass, entity_id: False)
        coord.async_update_listeners()
        await hass.async_block_till_done()
        assert hass.states.get(sensor).attributes["act_gate"][auto]["allowed"]
        assert not tracker.state["held"] and not writes

        binding = replace(BINDING, endpoint=replace(
            BINDING.endpoint, backend="mqtt", registry_id=reg.id,
            config_entry_id=mqtt.entry_id, device_id=device.id,
        ))
        association = RegistryAssociation(entry.entry_id, entity, reg.unique_id, binding)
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
        endpoint = IndependentMockEndpoint(binding, "nc0-test-native-only", lambda: NOW)
        source = EndpointJournalSource(endpoint)
        lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, EMPTY)

        def gate():
            snapshot = driver.snapshot()
            assert snapshot is not None
            return FixtureEligibility(ACTION, ACTION.owner, snapshot.revision, int(NOW.seconds), current.expires_at)

        def exact_binding():
            return select_registry_association(
                hass, entry_id=entry.entry_id, entity_id=entity, role=BINDING.endpoint.role,
                source_revision=BINDING.source_revision, associations=(association,),
            )

        seen_writer_states = []

        def selected_current():
            assert exact_binding() == binding
            # The physical association and complete observer catalogue are
            # explicit synthetic inputs; the installed hold is not synthetic.
            hold = tracker.state["held"].get(entity)
            fact = ()
            if hold is not None:
                assert hold["automation"] == auto and hold["blueprint"] == bp and hold["dhw_dispatched"] is True
                fact = (WriterFact(WriterFactKind.LEGACY_ACTIVE, binding.resource),)
            legacy = replace(LEGACY, latest_sequence=2 if fact else 1, latest_facts=fact)
            catalogue = replace(CATALOGUE, binding=binding, watches=(legacy, EXTERNAL))
            captures = (replace(LEGACY_CAPTURE, binding=binding, sequence=legacy.latest_sequence, facts=fact),
                        replace(EXTERNAL_CAPTURE, binding=binding))
            writers = derive_mock_writers(
                binding, FACTS.policy_revision, catalogue, captures, now=NOW, max_age_s=20,
            )
            seen_writer_states.append(writers)
            return replace(current, backend=replace(current.backend, writers=writers))

        marked = []
        submissions = 0

        async def turn_on_installed_after_mark():
            snapshot = driver.snapshot()
            assert driver.busy and snapshot is not None and snapshot.revision == 2
            assert snapshot.rows[0].phase is Phase.DISPATCH_RISK
            marked.append(lease.path.read_bytes())
            assert selected_current().backend.writers is Writers.MOCK_EXCLUSIVE
            trigger = asyncio.create_task(blueprint._run(hass))
            try:
                for _ in range(600):
                    if trigger.done():
                        break
                    freezer.tick(0.01)  # advance the real legacy solar-grace timer, off /2 schedule
                    await asyncio.sleep(0)
                assert trigger.done(), (legacy_calls, command_calls)
                await trigger
            finally:
                if not trigger.done():
                    trigger.cancel()
                    await asyncio.gather(trigger, return_exceptions=True)
            await hass.async_block_till_done()
            _, event = legacy_calls[0]
            assert len(legacy_calls) == 1
            assert (event["entry_id"], event["automation"], event["entity"], event["method"], event["operation"]) == (
                entry.entry_id, auto, entity, "target", "start",
            )
            assert len(command_calls) == 1 and command_calls[0][0].parent_id == legacy_calls[0][0].id
            assert command_calls[0][1] == {"entity_id": entity, "value": 45.0}
            assert [dict(call.data) for call in writes] == [command_calls[0][1]]
            hold = tracker.state["held"][entity]
            assert (hold["normal"], hold["value"], hold["dhw_method"], hold["dhw_dispatched"]) == (40, 45, "target", True)
            assert selected_current().backend.writers is Writers.LEGACY_ACTIVE
            post_hold.append(dict(hold))

        async def executor(work):
            nonlocal submissions
            submissions += 1
            if submissions == 3:  # Existing durable MARK verification worker, not a second authority.
                await turn_on_installed_after_mark()
            return await hass.async_add_executor_job(work)

        driver = DetachedPrepared(lease, EMPTY, executor, gate, lambda: scope, source=source)

        async def run():
            return await run_detached_mock_gateway(
                request, driver, scope, selected_current, source, collect_admission=True, select_final_binding=exact_binding,
            )

        try:
            assert await run() is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
            assert submissions == 3 and endpoint.invocations == 0
            assert seen_writer_states[-2:] == [Writers.LEGACY_ACTIVE, Writers.LEGACY_ACTIVE]
            assert marked == [lease.path.read_bytes()]
            live = driver.snapshot()
            (row,) = live.rows
            assert row.action == ACTION and row.phase is Phase.DISPATCH_RISK and row.admission is None
            assert live.claims == {ACTION.nonce} and live.in_flight == {ACTION.owner.resource}
            assert tracker.state["held"][entity] == post_hold[0]
            assert hass.states.get(auto).state == before_state and dict(entry.options) == before_options
            assert control.discover_instances(hass)[auto] == installed
            # The inert command never updates hardware/readback.
            assert hass.states.get(entity).state == "40"
            assert len(writes) == 1
        finally:
            await driver.close()
    finally:
        try:
            if started:
                await blueprint._stop(hass)
        finally:
            cleanup()
            assert await hass.config_entries.async_unload(entry.entry_id)
            await hass.async_block_till_done()
    assert len(writes) == 1  # Setup/teardown did not issue another inert target command.
