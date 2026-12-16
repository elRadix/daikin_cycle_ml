"""Existing guarded mock Act refuses actual installed legacy ownership evidence."""

import json
import shutil
import time
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    WriterFact,
    WriterFactKind,
    Writers,
    derive_mock_writers,
)
from custom_components.daikin_cycle_ml.storage.migration import _per_entry_db_path
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import target as target_helpers
from homeassistant.setup import async_setup_component
from tests import test_574_blueprints as blueprint
from tests.native_mock_detached_act import DetachedActSelection
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_entry_session import MockEntryPolicy, MockEntrySession
from tests.native_mock_gateway import GatewayStatus, _mock_scope
from tests.native_mock_journal import Phase
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_574_control import _eid
from tests.test_1012_card_settings_persistence import FIX, real_reload  # noqa: F401
from tests.test_1087_native_mock_gateway_act import (
    ACT,
    ACT_BINDING,
    ACT_CONTEXT,
    ACT_EMPTY,
    ACT_KEY,
    ACT_REQUEST,
    NOW,
)
from tests.test_1087_nc0_legacy_trim_parity import _ARCHIVED_ROOT, _ARCHIVED_SHA256
from tests.test_1087_nc0_previous_db_preservation import _rows, _seed
from tests.test_1087_nc0_selected_gateway import _route
from tests.test_1087_nc0_writer_coverage import (
    CATALOGUE,
    EXTERNAL,
    EXTERNAL_CAPTURE,
    LEGACY,
    LEGACY_CAPTURE,
)
from tests.test_nc0_fake_reservation import ELIGIBLE


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("cut", ["legacy", "manual", "ambiguous", "sibling"])
async def test_existing_mock_act_refuses_installed_legacy_or_uncertain_writer(
    hass: HomeAssistant, tmp_path: Path, freezer, hass_admin_user, cut: str,
) -> None:
    freezer.move_to("2026-12-10 09:01:15+00:00")
    Path(hass.config.path(".storage")).mkdir(exist_ok=True)
    writes = async_mock_service(hass, "number", "set_value")  # inert before setup through teardown
    dcm = "sensor.nc0_legacy_act_cycle"
    # This pinned HA version may expose only expanded Trim raw_config. Give
    # discovery its exact default as well as the YAML's explicit DCM input.
    hass.states.async_set(dcm, "running", blueprint._automation_attrs())
    assert await async_setup_component(hass, "persistent_notification", {})
    fixture = json.loads(await hass.async_add_executor_job(FIX.read_text))
    history = []
    entries = []
    for index, tag in enumerate(("a", "b")):
        name = f"nc0_legacy_act_{tag}"
        sensor = f"sensor.altherma_{name}"
        hass.states.async_set(sensor, "Online", fixture["source"]["attributes"])
        item = MockConfigEntry(domain=DOMAIN, title=name, data={"source_sensor": sensor, "model": "erga08evh7"},
                               options={"compressor_rps_threshold": 3})
        item.add_to_hass(hass)
        original = tmp_path / f"prior-{tag}.sqlite"
        path = _per_entry_db_path(hass, item.entry_id)
        ts = float(int(time.time()) - 3600 + index * 120)
        cycle = (42, ts, ts + 900, 900, "heating", 4.5 + index, 3.25)
        sample = (43, ts + 300, 3.5 + index, 34.0, 7.0, 12.0, "heating")
        prior = await hass.async_add_executor_job(_seed, original, path, cycle, sample)
        history.append((original, prior, path, (cycle, sample)))
        assert await hass.config_entries.async_setup(item.entry_id)
        await hass.async_block_till_done()
        entries.append(item)
    entities, devices = er.async_get(hass), dr.async_get(hass)
    auto = "automation.bp"
    manual = Context(user_id=hass_admin_user.id)

    def number(token):
        mqtt = MockConfigEntry(domain="mqtt")
        mqtt.add_to_hass(hass)
        device = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", token)}, name="Same label")
        row = entities.async_get_or_create(
            "number", "mqtt", token, device_id=device.id, config_entry=mqtt,
            suggested_object_id=token, original_name="Same label",
        )
        hass.states.async_set(row.entity_id, "29", {"min": 20, "max": 60, "step": 1})
        return row

    a, b = number("nc0_same_prefix_lwt_a"), number("nc0_same_prefix_lwt_b")
    native_alias = number("nc0_same_prefix_native_lwt")
    resource_b = replace(ACT_BINDING.resource, component_id="distinct-synthetic-device")
    canonical = {
        a.entity_id: (a.id, ACT_BINDING.resource),
        native_alias.entity_id: (native_alias.id, ACT_BINDING.resource),
        b.entity_id: (b.id, resource_b),
    }
    assert a.id != native_alias.id and a.entity_id != native_alias.entity_id
    idx = 0 if cut == "legacy" else 1
    entry, target = entries[idx], (a, b)[idx]
    track = [control.tracker_of(e.runtime_data) for e in entries]
    tracker, other = track[idx], track[1 - idx]
    assert tracker is not None and other is not None
    attrs = blueprint._automation_attrs()
    attrs["configured_entry_id"] = entry.entry_id
    attrs["entity_map"]["sensor"]["control"] = _eid(hass, entry, "control")
    hass.states.async_set(dcm, "running", attrs)
    archive = _ARCHIVED_ROOT / "automation" / "daikin_cycle_ml" / blueprint.TRIM
    assert sha256(archive.read_bytes()).hexdigest() == _ARCHIVED_SHA256
    dest = Path(hass.config.config_dir) / "blueprints" / "automation" / "daikin_cycle_ml"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(archive, dest / blueprint.TRIM)
    freezer.tick(4 * 3600)  # legacy cooldown elapsed, still outside /10 tick

    actual_reports, actual_commands, manual_facts, marked = [], [], [], []
    found_writer_states: list[Writers] = []
    hold_at_mark, unrelated_calls = [], []

    @callback
    def capture(event: Event) -> None:
        domain, service = event.data["domain"], event.data["service"]
        if (domain, service) == (DOMAIN, "report_action"):
            actual_reports.append((event.context, dict(event.data["service_data"])))
        elif (domain, service) == ("number", "set_value"):
            if event.context.id != manual.id:
                actual_commands.append((event.context, dict(event.data["service_data"])))
                return
            assert event.context.user_id == hass_admin_user.id
            selected = target_helpers.async_extract_referenced_entity_ids(
                hass, target_helpers.TargetSelection(event.data["service_data"]),
            )
            if selected.missing_devices or not selected.referenced or selected.indirectly_referenced:
                assert cut == "ambiguous" and not selected.referenced
                manual_facts.append(WriterFact(WriterFactKind.UNRESOLVED_FOOTPRINT, None))
                return
            assert selected.referenced == {a.entity_id}
            entity = entities.async_get(a.entity_id)
            assert entity is not None
            expected_id, resource = canonical[entity.entity_id]
            assert entity.id == expected_id
            manual_facts.append(WriterFact(WriterFactKind.EXTERNAL_TAKEOVER, resource))

        elif domain in {"climate", "water_heater", "mqtt", "switch", "select", "daikin_onecta"}:
            unrelated_calls.append((domain, service))

    cleanup = hass.bus.async_listen(EVENT_CALL_SERVICE, capture)
    started = False
    try:
        started = await async_setup_component(hass, "automation", {"automation": {
            "id": "bp", "alias": "bp", "use_blueprint": {
                "path": f"daikin_cycle_ml/{blueprint.TRIM}", "input": {
                    "dcm_sensor": dcm, "backend": "espaltherma_v2",
                    "esp_target_entity": target.entity_id, "esp_working_memory": True, "notify_steps": False,
                },
            },
        }})
        assert started
        await hass.async_block_till_done()
        installed = control.discover_instances(hass)[auto]
        before_state = hass.states.get(auto).state
        before_options = [dict(e.options) for e in entries]
        assert before_state == "on" and installed["enabled"] and installed["source_entry_id"] == entry.entry_id
        assert not tracker.state["held"] and not other.state["held"] and not writes

        endpoint = IndependentMockEndpoint(ACT_BINDING, "nc0-test-native-only", lambda: NOW)
        source = EndpointJournalSource(endpoint)
        lease = await hass.async_add_executor_job(SnapshotFile.create_pristine, tmp_path, ACT_EMPTY)
        start_scope = _mock_scope(ACT_CONTEXT)

        def selected_route():
            # Actual registry identities are selected in the fixture; the shared
            # opaque mock key is declared, not derived from labels or equipment.
            native = entities.async_get(native_alias.entity_id)
            assert native is not None and canonical[native.entity_id] == (native.id, ACT_BINDING.resource)
            legacy_facts = []
            for eid, hold in tracker.state["held"].items():
                row = entities.async_get(eid)
                assert row is not None
                expected_id, resource = canonical[eid]
                assert row.id == expected_id and hold["automation"] == auto
                assert hold["blueprint"] == "damped_lwt_comfort_trim"
                legacy_facts.append(WriterFact(WriterFactKind.LEGACY_ACTIVE, resource))
            legacy_w, external_w = (
                replace(w, latest_sequence=w.latest_sequence + int(bool(facts)), latest_facts=tuple(facts))
                for w, facts in ((LEGACY, legacy_facts), (EXTERNAL, manual_facts))
            )
            catalogue = replace(CATALOGUE, binding=ACT_BINDING, watches=(legacy_w, external_w))
            captures = tuple(
                replace(old, binding=ACT_BINDING, sequence=watch.latest_sequence, facts=watch.latest_facts)
                for old, watch in ((LEGACY_CAPTURE, legacy_w), (EXTERNAL_CAPTURE, external_w))
            )
            writers = derive_mock_writers(
                ACT_BINDING, ACT_CONTEXT.facts.policy_revision, catalogue, captures, now=NOW, max_age_s=20,
            )
            found_writer_states.append(writers)
            current = replace(ACT_CONTEXT, backend=replace(ACT_CONTEXT.backend, writers=writers))
            route = _route(current, current, current.act_evidence.budget)
            return replace(route, catalogue=catalogue, captures=captures)

        def selected_current():
            return selected_route().current

        def select_act():
            snapshot = driver.snapshot()
            assert snapshot is not None
            return DetachedActSelection(ACT_REQUEST, selected_current(), snapshot.revision)

        async def execute(work):
            snapshot = driver.snapshot()
            if snapshot is not None and snapshot.revision == 2 and not marked:
                assert driver.busy and driver._final_phase.name == "VERIFYING"
                assert snapshot.rows[0].phase is Phase.DISPATCH_RISK and endpoint.invocations == 0
                marked.append(lease.path.read_bytes())
                await blueprint._run(hass)
                await hass.async_block_till_done()
                [command] = actual_commands
                [report] = actual_reports
                assert command[1] == {"entity_id": [target.entity_id], "value": 30}
                assert (report[1]["entry_id"], report[1]["automation"], report[1]["entity"], report[1]["kind"]) == (
                    entry.entry_id, auto, target.entity_id, "step",
                )
                assert report[1]["old"] == 0 and report[1]["new"] == 1
                assert len(writes) == 1
                assert tracker.state["held"][target.entity_id]["automation"] == auto
                hold_at_mark.append(dict(tracker.state["held"][target.entity_id]))
                # Offset metadata in this historical report is not a typed LWT restore original.
                if cut == "manual":
                    await hass.services.async_call(
                        "number", "set_value", {"entity_id": a.entity_id, "value": 29},
                        blocking=True, context=manual,
                    )
                elif cut == "ambiguous":
                    await hass.services.async_call(
                        "number", "set_value", {"value": 29},
                        target={"device_id": "unregistered-offline-device"}, blocking=True, context=manual,
                    )
                assert hass.states.get(a.entity_id).state == "29" and hass.states.get(b.entity_id).state == "29"
            return await hass.async_add_executor_job(work)

        driver = DetachedPrepared(lease, ACT_EMPTY, execute, lambda: ELIGIBLE, lambda: start_scope,
                                  source=source, select_act=select_act)
        try:
            assert selected_current().backend.writers is Writers.MOCK_EXCLUSIVE
            session = MockEntrySession()
            facts = ACT_CONTEXT.facts
            policy = MockEntryPolicy(entry.entry_id, ACT_BINDING, facts.policy_revision, facts.configured_mode)
            assert session.attach(entry.entry_id, policy, driver, source)
            status = await session.run(entry.entry_id, ACT_BINDING, ACT_REQUEST, selected_route)
            expected = {
                "legacy": Writers.LEGACY_ACTIVE, "manual": Writers.EXTERNAL_OWNER,
                "ambiguous": Writers.UNKNOWN, "sibling": Writers.MOCK_EXCLUSIVE,
            }[cut]
            assert found_writer_states[-1] is expected
            assert status is (GatewayStatus.MOCK_ADMISSION_RECORDED if cut == "sibling" else GatewayStatus.MARKER_UNKNOWN)
            assert endpoint.invocations == int(cut == "sibling")
            assert len(marked) == 1
            if cut != "sibling":
                assert marked == [lease.path.read_bytes()]
            live = driver.snapshot()
            assert set(tracker.state["held"]) == {target.entity_id} and not other.state["held"]
            assert hold_at_mark == [tracker.state["held"][target.entity_id]]
            assert not unrelated_calls
            assert [dict(e.options) for e in entries] == before_options
            assert hass.states.get(auto).state == before_state and control.discover_instances(hass)[auto] == installed
        finally:
            await driver.close()

        reopened, persisted = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
        try:
            if live is not None:
                assert persisted == live
            assert persisted.act_claims == {ACT_KEY} and not persisted.claims
            assert persisted.in_flight == {ACT.owner.resource}
            (row,) = persisted.rows
            assert row.action == ACT and row.phase is (Phase.ADMITTED if cut == "sibling" else Phase.DISPATCH_RISK)
            assert (row.admission is not None) is (cut == "sibling") and row.restore is None
        finally:
            await hass.async_add_executor_job(reopened.close)
        expected_legacy_writes = 1 + int(cut in {"manual", "ambiguous"})
    finally:
        try:
            if started:
                await blueprint._stop(hass)
        finally:
            await hass.async_block_till_done(wait_background_tasks=True)
            cleanup()
            for item in entries:
                assert await hass.config_entries.async_unload(item.entry_id)
            await hass.async_block_till_done()
    assert len(writes) == expected_legacy_writes
    assert sha256((dest / blueprint.TRIM).read_bytes()).hexdigest() == _ARCHIVED_SHA256
    for original, prior, path, expected_rows in history:
        assert await hass.async_add_executor_job(original.read_bytes) == prior
        assert await hass.async_add_executor_job(_rows, path) == expected_rows
