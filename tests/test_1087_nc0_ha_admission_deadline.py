"""Actual offline HA stop after one counted inert handoff, before ADMITTED ACK."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path
from typing import TypeVar, cast
from unittest.mock import patch

import pytest
from homeassistant.core import STOPPING_STAGE_SHUTDOWN_TIMEOUT, CoreState, HassJob, HomeAssistant

from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    CommitDisposition, CommitResult, JournalCompare, ReadDisposition, ReadResult, commit_status,
)
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, MockEnvelope
from tests.native_mock_gateway_async import run_detached_mock_gateway
from tests.native_mock_journal import Fault, FixtureEligibility, PersistStatus, Phase
from tests.native_mock_journal_file import FixtureUnavailable, ScopedEnrollment, SnapshotFile, _unpack_record
from tests.native_mock_prepared_async import DetachedPrepared
from tests.test_1087_native_mock_gateway_integration import ACTION, BINDING, CONTEXT, EMPTY, NOW, REQUEST
from tests.test_1087_native_mock_journal import MARK_SCOPE
from tests.test_1087_nc0_ha_shutdown_deadline import _FutureStatus

_T = TypeVar("_T")


async def _run_child(root: Path, cut: str) -> None:
    hass = HomeAssistant(str(root))
    await hass.async_start()
    loop = asyncio.get_running_loop()
    loop_thread = threading.get_ident()
    entered, exited, early_fenced = asyncio.Event(), asyncio.Event(), asyncio.Event()
    release = threading.Event()
    admission_futures: list[_FutureStatus] = []
    effects: list[str] = []
    submissions = 0

    class BlockedAdmission(SnapshotFile):
        def _replace(self, blob: bytes, fault: Fault) -> PersistStatus:
            if submissions != 4:
                return super()._replace(blob, fault)
            assert self._saving and threading.get_ident() != loop_thread
            _, planned = _unpack_record(blob)
            assert planned.revision == 3 and planned.rows[0].phase is Phase.ADMITTED
            result: PersistStatus | None = None
            if cut == "after-commit":
                result = super()._replace(blob, fault)
                assert result is PersistStatus.COMMITTED
                effects.append("admitted-written")
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(5)
            if result is None:
                result = super()._replace(blob, Fault.BEFORE_COMMIT)
                assert result is PersistStatus.REFUSED_BEFORE_COMMIT
                effects.append("admitted-refused")
            return result

    async def executor(work: Callable[[], _T]) -> _T:
        nonlocal submissions
        submissions += 1
        attempt = submissions

        def run() -> _T:
            try:
                return work()
            finally:
                if attempt == 4:
                    loop.call_soon_threadsafe(exited.set)

        future = hass.async_add_executor_job(run)
        if attempt == 4:
            admission_futures.append(future)
        return await future

    lease, enrollment = await hass.async_add_executor_job(BlockedAdmission.enroll_scoped_pristine, root, EMPTY)
    endpoint = IndependentMockEndpoint(BINDING, "deadline-inert-admission", lambda: NOW)
    source = EndpointJournalSource(endpoint)
    scope = replace(MARK_SCOPE, binding=BINDING, now=NOW, limits=CONTEXT.backend.limits)

    def select() -> FixtureEligibility:
        area = driver.snapshot()
        assert area is not None
        return FixtureEligibility(ACTION, ACTION.owner, area.revision, int(NOW.seconds), CONTEXT.expires_at)

    driver = DetachedPrepared(lease, EMPTY, executor, select, lambda: scope, source=source)

    async def attempt_handoff() -> GatewayStatus:
        return await run_detached_mock_gateway(REQUEST, driver, scope, lambda: CONTEXT, source, collect_admission=True)

    async def early_shutdown() -> None:
        driver.fence()
        early_fenced.set()
        await exited.wait()

    hass.async_add_shutdown_job(HassJob(early_shutdown))
    attempt = asyncio.create_task(attempt_handoff())
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert endpoint.invocations == 1 and submissions == 4 and driver.busy
        event = endpoint.select_admission(MockEnvelope(ACTION, BINDING, 2))
        assert event is not None
        assert len(admission_futures) == 1 and not admission_futures[0].done()
        real_timeout = hass.timeout.async_timeout
        deadline = asyncio.timeout(None)

        def stage_timeout(seconds: float) -> object:
            return deadline if seconds == STOPPING_STAGE_SHUTDOWN_TIMEOUT else real_timeout(seconds)

        with patch.object(hass.timeout, "async_timeout", side_effect=stage_timeout):
            stopping = asyncio.create_task(hass.async_stop())
            await asyncio.wait_for(early_fenced.wait(), 5)
            assert driver.snapshot() is None and not exited.is_set()
            deadline.reschedule(loop.time())
            await asyncio.wait_for(stopping, 5)

        assert hass.state is CoreState.stopped and admission_futures[0].cancelled()
        with pytest.raises(asyncio.CancelledError):
            await attempt
        assert driver.busy and not exited.is_set()
        with pytest.raises(FixtureUnavailable, match="still draining"):
            await driver.close()
        assert await asyncio.to_thread(
            SnapshotFile.inspect_scoped, root, enrollment, ACTION.owner.resource, ACTION.action_id,
        ) == ReadResult(ReadDisposition.UNKNOWN)
        assert await attempt_handoff() is GatewayStatus.PREPARE_UNKNOWN
        assert endpoint.invocations == 1 and submissions == 4
    finally:
        release.set()
        await asyncio.wait_for(exited.wait(), 5)
        assert not driver.busy
        await driver.close()

    assert await attempt_handoff() is GatewayStatus.PREPARE_UNKNOWN
    assert endpoint.invocations == 1 and submissions == 5
    print(json.dumps({"ha": version("homeassistant"), "lineage": enrollment.lineage, "handoffs": endpoint.invocations,
                      "event": event.admission_id, "effect": effects[0], "future": "cancelled"}))


@pytest.mark.parametrize("cut", ["before-commit", "after-commit"])  # type: ignore[untyped-decorator]
def test_real_ha_stop_after_one_handoff_cannot_ack_or_replay_admission(tmp_path: Path, cut: str) -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "tests.test_1087_nc0_ha_admission_deadline", str(tmp_path), cut],
        capture_output=True, text=True, timeout=25, check=False,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert completed.returncode == 0, (completed.stdout, completed.stderr)
    report = json.loads(completed.stdout.splitlines()[-1])
    assert report["ha"] == version("homeassistant") and report["future"] == "cancelled" and report["handoffs"] == 1
    has_admission = cut == "after-commit"
    assert report["effect"] == ("admitted-written" if has_admission else "admitted-refused")
    blob = (tmp_path / "mock-journal.json").read_bytes()
    observed = SnapshotFile.inspect_scoped(
        tmp_path, ScopedEnrollment(report["lineage"]), ACTION.owner.resource, ACTION.action_id,
    )
    assert observed.disposition is ReadDisposition.PRESENT and observed.snapshot is not None
    assert observed.snapshot.revision == (3 if has_admission else 2) and observed.snapshot.marker is not None
    assert observed.snapshot.marker.revision == 2 and observed.snapshot.binding == BINDING
    compare = JournalCompare(replace(observed.snapshot, revision=1, marker=None), replace(observed.snapshot, revision=2))
    assert commit_status(compare, cast(CommitResult, observed)) is CommitDisposition.UNKNOWN
    with pytest.raises(FixtureUnavailable, match="known fixture"):
        SnapshotFile.reopen_expected(tmp_path)
    assert blob == (tmp_path / "mock-journal.json").read_bytes()
    _, saved = _unpack_record(blob)  # Test evidence only, not a writer recovery route.
    row, = saved.rows
    assert row.phase is (Phase.ADMITTED if has_admission else Phase.DISPATCH_RISK)
    assert row.confirmed_at is None and row.restore is None
    assert saved.claims == {ACTION.nonce} and saved.in_flight == {ACTION.owner.resource}
    if has_admission:
        assert row.admission is not None and row.admission.admission_id == report["event"]
    else:
        assert row.admission is None


if __name__ == "__main__":
    asyncio.run(_run_child(Path(sys.argv[1]), sys.argv[2]))
