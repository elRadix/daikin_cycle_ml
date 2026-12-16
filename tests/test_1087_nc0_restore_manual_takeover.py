"""Authenticated same-value HA intent during the offline restore MARK."""

from dataclasses import replace
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    WriterFact,
    WriterFactKind,
    Writers,
    derive_mock_writers,
)
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import target as target_helpers
from homeassistant.setup import async_setup_component
from tests.native_mock_gateway import GatewayStatus, MockRestoreContext
from tests.native_mock_gateway_async import run_detached_mock_restore
from tests.native_mock_journal import RestorePhase, Result
from tests.native_mock_journal_file import SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
from tests.test_1087_native_mock_journal import BINDING, MARK_SCOPE
from tests.test_1087_nc0_detached_restore_final import _final_sample
from tests.test_1087_nc0_detached_restore_mark import _renew
from tests.test_1087_nc0_detached_restore_prepared import REQUEST, opened
from tests.test_1087_nc0_writer_coverage import (
    CATALOGUE,
    EXTERNAL,
    EXTERNAL_CAPTURE,
    LEGACY,
    LEGACY_CAPTURE,
)
from tests.test_nc0_fake_reservation import ACTION


@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("selected", [True, False], ids=["exact-same-value-takeover", "unrelated-sibling"])
async def test_offline_exact_manual_takeover_during_restore_mark_fences_only_selected_resource(
    hass: HomeAssistant, tmp_path: Path, hass_admin_user, monkeypatch: pytest.MonkeyPatch, selected: bool,
) -> None:
    writes = async_mock_service(hass, "number", "set_value")  # inert before HA setup through unload
    entry = await _install(hass, "nc0_restore_manual")
    other = await _install(hass, "nc0_restore_manual_sibling")
    assert await async_setup_component(hass, "automation", {"automation": {
        "id": "restore_takeover_canary", "alias": "restore takeover canary",
        "triggers": [{"trigger": "event", "event_type": "unused_nc0_test_event"}],
        "actions": [{"event": "unused_nc0_test_action"}],
    }})
    await hass.async_block_till_done()
    auto = "automation.restore_takeover_canary"
    initial_options = dict(entry.options), dict(other.options)
    initial_catalogue = frozenset(hass.services.async_services()[DOMAIN])
    initial_state = hass.states.get(auto)
    assert initial_state is not None and initial_state.state == "on"

    entities, devices = er.async_get(hass), dr.async_get(hass)

    def number(token):
        mqtt = MockConfigEntry(domain="mqtt")
        mqtt.add_to_hass(hass)
        device = devices.async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", token)})
        row = entities.async_get_or_create(
            "number", "mqtt", token, device_id=device.id, config_entry=mqtt, suggested_object_id=token,
        )
        hass.states.async_set(row.entity_id, str(ACTION.wanted.magnitude))
        return row

    a, b = number("nc0_restore_selected"), number("nc0_restore_sibling")
    sibling_resource = replace(BINDING.resource, component_id="unrelated-offline-component")
    canonical = {a.entity_id: (a.id, BINDING.resource), b.entity_id: (b.id, sibling_resource)}
    target = a if selected else b
    manual = Context(user_id=hass_admin_user.id)
    exact_events = []
    equipment_events = []
    marked = []

    @callback
    def capture(event: Event) -> None:
        domain, service = event.data["domain"], event.data["service"]
        if domain in {"number", "climate", "water_heater", "mqtt", "switch", "select", "daikin_onecta"}:
            equipment_events.append((domain, service))
        if (domain, service, event.context.id, event.context.user_id) != (
            "number", "set_value", manual.id, hass_admin_user.id,
        ):
            return
        payload = event.data["service_data"]
        resolved = target_helpers.async_extract_referenced_entity_ids(hass, target_helpers.TargetSelection(payload))
        assert resolved.referenced == {target.entity_id} and not resolved.indirectly_referenced
        current = entities.async_get(target.entity_id)
        assert current is not None
        registered_id, resource = canonical[current.entity_id]
        assert current.id == registered_id  # Fixture pairing is explicit and exact, never a physical inference.
        exact_events.append((resource, payload["value"], current.id, live.scope.now))

    cleanup = hass.bus.async_listen(EVENT_CALL_SERVICE, capture)
    saved = None
    driver_in_test = []
    try:
        async def execute(work):
            snapshot = driver_in_test[0].snapshot() if driver_in_test else None
            if snapshot is not None and snapshot.revision == 6 and not marked:
                assert snapshot == fixture.snapshot()
                (row,) = snapshot.rows
                assert row.confirmed_at == confirmed.confirmed_at and row.restore is not None
                assert row.restore.phase is RestorePhase.RISK and row.restore.mark_revision == 6
                assert fixture.busy and fixture._final_phase.name == "VERIFYING" and endpoint.invocations == 1
                marked.append(fixture._lease.path.read_bytes())
                await hass.services.async_call(
                    "number", "set_value", {"entity_id": target.entity_id, "value": ACTION.wanted.magnitude},
                    blocking=True, context=manual,
                )
                assert exact_events == [(canonical[target.entity_id][1], ACTION.wanted.magnitude, target.id, live.scope.now)]
                assert hass.states.get(target.entity_id).state == str(ACTION.wanted.magnitude)
            return await hass.async_add_executor_job(work)

        async with opened(hass, tmp_path, run=execute) as (fixture, live, endpoint, source, confirmed):
            driver_in_test.append(fixture)
            states: list[Writers] = []

            def selected_restore():
                snapshot = fixture.snapshot()
                assert snapshot is not None and live.restore is not None
                (row,) = snapshot.rows
                if snapshot.revision == 5 and live.restore.current_revision != 5:
                    live.restore = _renew(live, endpoint, source, row)
                if snapshot.revision == 6 and live.restore.current_revision != 6:
                    live.restore = _final_sample(live, endpoint, source, row)
                return live.restore

            def wrapper():
                selection = selected_restore()
                assert selection.held is not None and selection.current_scope is not None
                facts = tuple(WriterFact(WriterFactKind.EXTERNAL_TAKEOVER, resource) for resource, _, _, _ in exact_events)
                observed = exact_events[0][3] if facts else MARK_SCOPE.now
                watch = replace(EXTERNAL, latest_sequence=9 if facts else 8, latest_observed=observed, latest_facts=facts)
                observation = replace(
                    EXTERNAL_CAPTURE, binding=BINDING, sequence=watch.latest_sequence, observed=observed, facts=facts,
                )
                catalogue = replace(CATALOGUE, binding=BINDING, watches=(replace(LEGACY, latest_observed=MARK_SCOPE.now), watch))
                writers = derive_mock_writers(
                    BINDING, catalogue.policy_revision, catalogue,
                    (replace(LEGACY_CAPTURE, binding=BINDING, observed=MARK_SCOPE.now), observation),
                    now=selection.current_scope.now, max_age_s=20,
                )
                states.append(writers)
                return MockRestoreContext(
                    selection.permit, selection.current_scope, selection.held,
                    replace(selection.backend, writers=writers), selection.backend_max_age_s,
                )

            monkeypatch.setattr(fixture, "_select_restore", selected_restore)
            status = await run_detached_mock_restore(confirmed, REQUEST, fixture, wrapper, source)
            assert status is (
                GatewayStatus.HANDOFF_OUTCOME_UNKNOWN if selected else GatewayStatus.MOCK_ADMISSION_RECORDED
            )
            assert states[0] is Writers.MOCK_EXCLUSIVE
            assert states[-1] is (Writers.EXTERNAL_OWNER if selected else Writers.MOCK_EXCLUSIVE)
            assert len(marked) == 1 and endpoint.invocations == (1 if selected else 2)
            saved = fixture.snapshot()
            assert saved is not None and saved.in_flight == {ACTION.owner.resource}
            assert saved.claims == {ACTION.nonce, REQUEST.nonce}
            (row,) = saved.rows
            assert row.confirmed_at == confirmed.confirmed_at and row.restore is not None
            assert row.restore.request.value == ACTION.original and row.restore.released_reading is None
            assert row.restore.phase is (RestorePhase.RISK if selected else RestorePhase.ADMITTED)
            assert (row.restore.event is None) is selected
            if selected:
                assert marked == [fixture._lease.path.read_bytes()]

        lease, reopened = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
        reader = DetachedPrepared(
            lease, reopened, hass.async_add_executor_job, lambda: live.gate, lambda: live.scope,
            source=source, select_restore=live.select_restore,
        )
        try:
            assert saved == reopened
            assert await reader.prepare_detached_restore(reopened.rows[0], REQUEST) == (Result.UNKNOWN, None)
            assert endpoint.invocations == (1 if selected else 2)
        finally:
            await reader.close()
        assert equipment_events == [("number", "set_value")]
        assert [dict(call.data) for call in writes] == [{"entity_id": target.entity_id, "value": ACTION.wanted.magnitude}]
        assert (dict(entry.options), dict(other.options)) == initial_options
        assert hass.states.get(auto) == initial_state
        assert frozenset(hass.services.async_services()[DOMAIN]) == initial_catalogue
    finally:
        cleanup()
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert await hass.config_entries.async_unload(other.entry_id)
        await hass.async_block_till_done()
    assert len(writes) == 1
