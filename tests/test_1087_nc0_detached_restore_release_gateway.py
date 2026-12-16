"""One real offline HA restore sequence; release is a separate readback-only step."""

import asyncio
from dataclasses import replace
from pathlib import Path
from threading import Event

import pytest
from tests.native_mock_gateway import GatewayStatus, MockRestoreContext
from tests.native_mock_journal_file import SnapshotFile
from tests.test_nc0_fake_reservation import ACTION

from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    CommitDisposition,
)
from homeassistant.core import HomeAssistant
from tests import native_mock_prepared_async as detached
from tests.native_mock_gateway_async import (
    run_detached_mock_restore_admission,
    settle_detached_mock_restore,
)
from tests.native_mock_journal import RestorePhase, Result
from tests.test_1087_nc0_detached_restore_final import _final_sample
from tests.test_1087_nc0_detached_restore_mark import _renew
from tests.test_1087_nc0_detached_restore_prepared import REQUEST, opened
from tests.test_1087_nc0_detached_restore_release import _readback


@pytest.mark.parametrize("cut", ["exact", "owner-turnover", "late-ack-lost"])
async def test_release_wrapper_only_consumes_new_independent_restore_readback(
    hass: HomeAssistant, tmp_path: Path, cut: str, monkeypatch: pytest.MonkeyPatch,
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
            assert scope is not None
            return MockRestoreContext(
                selection.permit, scope, selection.held, selection.backend, selection.backend_max_age_s,
            )

        monkeypatch.setattr(fixture, "_select_restore", select_restore)
        admission = await run_detached_mock_restore_admission(confirmed, REQUEST, fixture, select_wrapper, source)
        assert admission.status is GatewayStatus.MOCK_ADMISSION_RECORDED and admission.admitted is not None
        assert endpoint.invocations == 2  # one original and one distinct synthetic restore
        later = _readback(live, endpoint, source, admission.admitted)
        assert later.value == ACTION.original

        if cut == "owner-turnover":
            loop = asyncio.get_running_loop()
            worker_entered = asyncio.Event()
            allow_return = Event()

            def reject_before_write(_lease, _driver, _plan):
                loop.call_soon_threadsafe(worker_entered.set)
                assert allow_return.wait(5)
                return detached.ByteReplaceResult(CommitDisposition.BEFORE_COMMIT_FAILURE, True)

            monkeypatch.setattr(detached, "_save_transition", reject_before_write)
            task = asyncio.create_task(settle_detached_mock_restore(admission, later.sequence, fixture, source))
            try:
                await asyncio.wait_for(worker_entered.wait(), 5)
                assert live.restore is not None
                owner = replace(ACTION.owner, fence=replace(ACTION.owner.fence, generation=ACTION.owner.fence.generation + 1))
                live.restore = replace(live.restore, current_owner=owner)
            finally:
                allow_return.set()
                result, row = await task
        else:
            if cut == "late-ack-lost":
                persist = detached._save_transition

                def drop_reply(lease, driver, plan):
                    assert persist(lease, driver, plan).disposition is CommitDisposition.ACKED
                    return detached.ByteReplaceResult(CommitDisposition.UNKNOWN, False)

                monkeypatch.setattr(detached, "_save_transition", drop_reply)
            result, row = await settle_detached_mock_restore(admission, later.sequence, fixture, source)

        if cut == "exact":
            assert result is Result.RELEASED and row is not None
        else:
            assert (result, row) == (Result.UNKNOWN, None)
        assert await settle_detached_mock_restore(admission, later.sequence, fixture, source) == (Result.UNKNOWN, None)
        assert endpoint.invocations == 2

    reopened, recovered = await hass.async_add_executor_job(SnapshotFile.reopen_expected, tmp_path)
    try:
        (held,) = recovered.rows
        assert held.restore is not None and recovered.claims == {ACTION.nonce, REQUEST.nonce}
        if cut == "owner-turnover":
            assert held.restore.phase is RestorePhase.ADMITTED
            assert recovered.in_flight == {ACTION.owner.resource}
        else:
            # Lost acknowledgement is unknown to the caller, even if exact
            # terminal bytes were committed. It never allows another handoff.
            assert held.restore.phase is RestorePhase.RELEASED and held.restore.released_reading == later
            assert not recovered.in_flight
    finally:
        await hass.async_add_executor_job(reopened.close)
