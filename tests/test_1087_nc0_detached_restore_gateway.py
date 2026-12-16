"""One detached restore uses the enrolled offline endpoint; admission is not release."""

from dataclasses import replace
from pathlib import Path

import pytest
from tests.native_mock_gateway import GatewayStatus, MockRestoreContext
from tests.native_mock_journal_file import SnapshotFile
from tests.test_nc0_fake_reservation import ACTION

from custom_components.daikin_cycle_ml.engine.native_backend_contract import Writers
from homeassistant.core import HomeAssistant
from tests.native_mock_gateway_async import run_detached_mock_restore
from tests.native_mock_journal import RestorePhase
from tests.test_1087_nc0_detached_restore_final import _final_sample
from tests.test_1087_nc0_detached_restore_mark import _renew
from tests.test_1087_nc0_detached_restore_prepared import REQUEST, opened


@pytest.mark.parametrize("changed_writer", [False, True])
async def test_whole_detached_restore_wrapper_records_only_separate_causal_admission(
    hass: HomeAssistant, tmp_path: Path, changed_writer: bool, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with opened(hass, tmp_path) as (fixture, live, endpoint, source, confirmed):
        def select_restore():
            state = fixture.snapshot()
            assert state is not None and live.restore is not None
            (row,) = state.rows
            if state.revision == 5 and live.restore.current_revision != 5:
                live.restore = _renew(live, endpoint, source, row)
            if state.revision == 6 and live.restore.current_revision != 6:
                live.restore = _final_sample(live, endpoint, source, row)
            return live.restore

        def select_wrapper():
            selection = select_restore()
            scope = selection.current_scope
            assert scope is not None and selection.held is not None
            backend = selection.backend
            if changed_writer and selection.current_revision == 6:
                assert selection.held.value == ACTION.wanted
                backend = replace(backend, writers=Writers.EXTERNAL_OWNER)
            return MockRestoreContext(selection.permit, scope, selection.held, backend, selection.backend_max_age_s)

        monkeypatch.setattr(fixture, "_select_restore", select_restore)
        status = await run_detached_mock_restore(confirmed, REQUEST, fixture, select_wrapper, source)
        expected = GatewayStatus.HANDOFF_OUTCOME_UNKNOWN if changed_writer else GatewayStatus.MOCK_ADMISSION_RECORDED
        assert status is expected
        saved = fixture.snapshot()
        assert saved is not None
        assert endpoint.invocations == (1 if changed_writer else 2)
        assert saved.in_flight == {ACTION.owner.resource} and saved.claims == {ACTION.nonce, REQUEST.nonce}

    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        assert recovered == saved
        (held,) = recovered.rows
        assert held.confirmed_at == confirmed.confirmed_at and held.restore is not None
        restore = held.restore
        assert restore.phase is (RestorePhase.RISK if changed_writer else RestorePhase.ADMITTED)
        assert restore.released_reading is None
        if changed_writer:
            assert restore.event is None
        else:
            assert restore.event is not None and held.admission is not None
            assert restore.event.admission_id != held.admission.admission_id
            assert restore.event.action.nonce == REQUEST.nonce != ACTION.nonce
            assert restore.event.action.wanted == ACTION.original
    finally:
        await hass.async_add_executor_job(reopened.close)
