"""Offline entry reload and journal reopen never adopt a stored mock handoff."""

from dataclasses import replace
from pathlib import Path

import pytest
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Event, HomeAssistant, callback

from custom_components.daikin_cycle_ml.const import DOMAIN
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_journal import FixtureEligibility, Phase, RestorePhase, Result
from tests.native_mock_journal_file import FixtureUnavailable, SnapshotFile
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1012_card_settings_persistence import _install, real_reload  # noqa: F401
from tests.test_1087_nc0_detached_restore_prepared import REQUEST, opened
from tests.test_1087_nc0_detached_restore_release import _admitted, _readback
from tests.test_1087_native_mock_journal import MARK, MARK_SCOPE
from tests.test_nc0_fake_reservation import ACTION, BASE, ELIGIBLE


@pytest.mark.usefixtures("real_reload")
@pytest.mark.parametrize("cut", ["empty", "missing", "corrupt", "risk", "admitted", "terminal"])
async def test_offline_startup_does_not_inherit_a_mock_handoff(
    hass: HomeAssistant, tmp_path: Path, cut: str,
) -> None:
    entry = await _install(hass, "nc0_reopen")
    runtime = entry.runtime_data
    catalogue = frozenset(hass.services.async_services()[DOMAIN])
    equipment_calls = []

    @callback
    def collect(event: Event) -> None:
        if event.data["domain"] in {"climate", "water_heater", "switch", "number", "input_number", "mqtt", "daikin_onecta"}:
            equipment_calls.append(event.data["service"])

    unsub = hass.bus.async_listen(EVENT_CALL_SERVICE, collect)
    run = hass.async_add_executor_job
    expected = BASE
    endpoint = source = selected_restore = None
    if cut in {"admitted", "terminal"}:
        async with opened(hass, tmp_path) as (writer, live, endpoint, source, confirmed):
            admitted = await _admitted(writer, live, endpoint, source, confirmed)
            if cut == "terminal":
                reading = _readback(live, endpoint, source, admitted)
                assert (await writer.settle_detached_restore(admitted, reading))[0] is Result.RELEASED
            expected = writer.snapshot()
            assert expected is not None and endpoint.invocations == 2
            selected_restore = live.select_restore
    else:
        lease = await run(SnapshotFile.create_pristine, tmp_path, BASE)
        path = lease.path
        if cut == "risk":
            gate = ELIGIBLE
            writer = DetachedPrepared(lease, BASE, run, lambda: gate, lambda: MARK_SCOPE)
            try:
                assert (await writer.reserve(ACTION))[0] is Result.PREPARED
                gate = MARK
                assert (await writer.mark(ACTION, MARK_SCOPE))[0] is Result.DISPATCH_RISK
                expected = writer.snapshot()
                assert expected is not None
            finally:
                await writer.close()
        else:
            await run(lease.close)
        if cut == "missing":
            await run(path.unlink)
        elif cut == "corrupt":
            await run(path.write_bytes, b"not-a-journal")

    try:
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert entry.runtime_data is not runtime
        if cut in {"missing", "corrupt"}:
            with pytest.raises(FixtureUnavailable, match="known fixture cannot be reopened"):
                await run(SnapshotFile.reopen_expected, tmp_path)
            assert await run(path.exists) is (cut == "corrupt")
            if cut == "corrupt":
                assert await run(path.read_bytes) == b"not-a-journal"
            return

        lease, recovered = await run(SnapshotFile.reopen_expected, tmp_path)
        fresh = replace(ACTION, action_id="startup-fresh", nonce="startup-fresh", fingerprint="startup-fresh")
        gate = FixtureEligibility(ACTION, ACTION.owner, recovered.revision, int(MARK_SCOPE.now.seconds), MARK.expires_at)
        cold_endpoint = IndependentMockEndpoint(MARK_SCOPE.binding, "startup", lambda: MARK_SCOPE.now)
        reopen_source = source if source is not None else EndpointJournalSource(cold_endpoint)
        reader = DetachedPrepared(lease, recovered, run, lambda: gate, lambda: MARK_SCOPE,
                                  source=reopen_source, select_restore=selected_restore)
        try:
            assert recovered == expected and not reader.busy
            if cut == "empty":
                assert recovered.rows == () and not recovered.claims and not recovered.in_flight
            else:
                [row] = recovered.rows
                assert await reader.mark_for_final(ACTION, MARK_SCOPE) is None
                assert (await reader.confirm_detached(row, None))[0] is Result.UNKNOWN
                assert await reader.prepare_detached_restore(row, REQUEST) == (Result.UNKNOWN, None)
                assert await reader.mark_restore_for_final(row) is None
                assert await reader.settle_detached_restore(row, None) == (Result.UNKNOWN, None)
                gate = replace(gate, selected_action=fresh)
                assert await reader.reserve(fresh) == (Result.DENIED, None)
                if cut == "risk":
                    assert row.phase is Phase.DISPATCH_RISK and recovered.claims == {ACTION.nonce}
                else:
                    assert row.restore is not None
                    expected_phase = RestorePhase.RELEASED if cut == "terminal" else RestorePhase.ADMITTED
                    assert row.restore.phase is expected_phase and recovered.claims == {ACTION.nonce, REQUEST.nonce}
                    assert endpoint is not None and endpoint.invocations == 2
                assert recovered.in_flight == (set() if cut == "terminal" else {ACTION.owner.resource})
            assert cold_endpoint.invocations == 0
            assert reader.snapshot() is recovered
        finally:
            await reader.close()
    finally:
        assert frozenset(hass.services.async_services()[DOMAIN]) == catalogue
        assert equipment_calls == []
        unsub()
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
