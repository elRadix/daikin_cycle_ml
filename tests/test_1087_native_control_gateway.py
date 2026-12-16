"""Use only injected inert ports at the package-owned sequencing entry point."""

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_gateway import (
    FakeReceipt,
    FinalDisposition,
    GatewayPorts,
    GatewayStatus,
    Phase,
    PreparedRecord,
    Step,
    classify_mock_prepare,
    complete_mock_gateway,
    run_detached_mock_gateway_steps,
    run_mock_gateway,
)


def test_one_same_thread_handoff_and_reentrant_or_delayed_denial():
    callbacks: list[Callable[[str], FakeReceipt]] = []
    calls: list[str] = []
    order: list[str] = []

    def reserve(request: str) -> Step[str]:
        order.append("reserve")
        assert request == "request"
        return Step(Phase.NEW, "reservation")

    def mark(request: str, record: str) -> Step[int]:
        order.append("mark")
        assert (request, record) == ("request", "reservation")
        return Step(Phase.NEW, 1)

    def fake_backend(envelope: str) -> FakeReceipt:
        order.append("fake")
        calls.append(envelope)
        assert callbacks[0]("reentrant") is FakeReceipt.UNKNOWN
        return FakeReceipt.ACK

    def final(request: str, marker: int, callback: Callable[[str], FakeReceipt]) -> None:
        order.append("final")
        assert (request, marker) == ("request", 1)
        callbacks.append(callback)
        with ThreadPoolExecutor(max_workers=1) as pool:
            assert pool.submit(callback, "other thread").result(timeout=5) is FakeReceipt.UNKNOWN
        assert callback("original") is FakeReceipt.ACK
        assert callback("duplicate") is FakeReceipt.UNKNOWN

    status = run_mock_gateway("request", GatewayPorts(reserve, mark, final, fake_backend))
    assert status is GatewayStatus.AWAITING_MOCK_READBACK
    assert callbacks[0]("delayed") is FakeReceipt.UNKNOWN
    assert calls == ["original"]
    assert order == ["reserve", "mark", "final", "fake"]


def _direct_ports(final, backend):
    return GatewayPorts(lambda _: Step(Phase.NEW, 1), lambda *_: Step(Phase.NEW, 2), final, backend)


@pytest.mark.parametrize(("enter", "claimed", "receipt", "expected"), [
    (False, FinalDisposition.DENIED, FakeReceipt.ACK, GatewayStatus.DENIED),
    (False, FinalDisposition.CORRELATED_ADMISSION_RECORDED, FakeReceipt.ACK, GatewayStatus.HANDOFF_OUTCOME_UNKNOWN),
    (True, FinalDisposition.DENIED, FakeReceipt.ACK, GatewayStatus.HANDOFF_OUTCOME_UNKNOWN),
    (True, GatewayStatus.EXISTING, FakeReceipt.ACK, GatewayStatus.HANDOFF_OUTCOME_UNKNOWN),
    (False, GatewayStatus.AWAITING_MOCK_READBACK, FakeReceipt.ACK, GatewayStatus.HANDOFF_OUTCOME_UNKNOWN),
    (True, FinalDisposition.CORRELATED_ADMISSION_RECORDED, "ACK", GatewayStatus.HANDOFF_OUTCOME_UNKNOWN),
    (True, FinalDisposition.CORRELATED_ADMISSION_RECORDED, FakeReceipt.UNKNOWN, GatewayStatus.MOCK_ADMISSION_RECORDED),
    (True, FinalDisposition.UNKNOWN, FakeReceipt.ACK, GatewayStatus.HANDOFF_OUTCOME_UNKNOWN),
])
def test_final_claim_must_agree_with_the_counted_attempt(enter, claimed, receipt, expected):
    calls = []

    def final(_request, _marker, invoke):
        if enter:
            invoke("first attempt")
        return claimed

    def backend(envelope):
        calls.append(envelope)
        return receipt

    assert run_mock_gateway("request", _direct_ports(final, backend)) is expected
    assert calls == (["first attempt"] if enter else [])


@pytest.mark.parametrize("enter", [False, True])
def test_post_marker_exception_is_unknown_and_saved_callback_cannot_retry(enter):
    calls = []
    saved = []

    def final(_request, _marker, invoke):
        saved.append(invoke)
        if enter:
            invoke("first attempt")
        raise ValueError("synthetic adapter failure after marker")

    def backend(envelope):
        calls.append(envelope)
        raise ValueError("synthetic endpoint failure after possible handoff")

    assert run_mock_gateway("request", _direct_ports(final, backend)) is GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    assert saved[0]("cannot retry") is FakeReceipt.UNKNOWN
    assert calls == (["first attempt"] if enter else [])


def test_detached_marker_is_not_an_authority_and_uses_same_final_guard():
    attempted = object()
    called = []

    def final(_request, marker, _invoke):
        assert marker is attempted
        called.append(marker)
        return FinalDisposition.DENIED

    def fake_backend(_envelope):
        pytest.fail("A marker is not a fake handoff entitlement")

    assert complete_mock_gateway("request", Step(Phase.EXISTING, attempted), final, fake_backend) is GatewayStatus.EXISTING
    assert called == []
    assert complete_mock_gateway("request", Step(Phase.NEW, attempted), final, fake_backend) is GatewayStatus.DENIED
    assert called == [attempted]


@pytest.mark.parametrize(("phase", "record", "expected"), [
    (Phase.UNKNOWN, None, GatewayStatus.PREPARE_UNKNOWN),
    (Phase.UNKNOWN, object(), GatewayStatus.PREPARE_UNKNOWN),
    (Phase.EXISTING, None, GatewayStatus.EXISTING),
    (Phase.EXISTING, object(), GatewayStatus.EXISTING),
    (Phase.DENIED, object(), GatewayStatus.DENIED),
    (Phase.NEW, None, GatewayStatus.DENIED),
])
def test_shared_prepare_refusal_never_reaches_mark_or_final(phase, record, expected):
    def forbidden(*_args):
        pytest.fail("A non-new or incomplete PREPARE reached a later port")

    prepared = Step(phase, record)
    assert classify_mock_prepare(prepared) is expected
    assert run_mock_gateway("request", GatewayPorts(lambda _: prepared, forbidden, forbidden, forbidden)) is expected


def test_new_record_is_carried_by_a_distinct_tag_even_if_payload_looks_like_a_status():
    record = GatewayStatus.EXISTING
    answer = classify_mock_prepare(Step(Phase.NEW, record))
    assert type(answer) is PreparedRecord and answer.record is record


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("prepare_step", "mark_step", "expected", "ordered"),
    [
        (Step(Phase.UNKNOWN), Step(Phase.NEW, 1), GatewayStatus.PREPARE_UNKNOWN, ("reserve",)),
        (Step(Phase.EXISTING), Step(Phase.NEW, 1), GatewayStatus.EXISTING, ("reserve",)),
        (Step(Phase.DENIED), Step(Phase.NEW, 1), GatewayStatus.DENIED, ("reserve",)),
        (Step(Phase.NEW), Step(Phase.NEW, 1), GatewayStatus.DENIED, ("reserve",)),
        (Step(Phase.NEW, "row"), Step(Phase.UNKNOWN), GatewayStatus.MARKER_UNKNOWN, ("reserve", "mark")),
        (Step(Phase.NEW, "row"), Step(Phase.EXISTING), GatewayStatus.EXISTING, ("reserve", "mark")),
        (Step(Phase.NEW, "row"), Step(Phase.DENIED), GatewayStatus.DENIED, ("reserve", "mark")),
        (Step(Phase.NEW, "row"), Step(Phase.NEW), GatewayStatus.DENIED, ("reserve", "mark")),
        (Step(Phase.NEW, "row"), Step(Phase.NEW, 1), GatewayStatus.AWAITING_MOCK_READBACK,
         ("reserve", "mark", "final", "fake")),
    ],
)
async def test_detached_sequence_preserves_status_and_final_in_same_task(
    prepare_step: Step[str], mark_step: Step[int], expected: GatewayStatus, ordered: tuple[str, ...],
) -> None:
    trace: list[str] = []
    callbacks: list[Callable[[str], FakeReceipt]] = []
    task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    marker_live = False

    def expire() -> None:
        nonlocal marker_live
        marker_live = False

    async def reserve(request: str) -> Step[str]:
        assert request == "request"
        trace.append("reserve")
        await asyncio.sleep(0)
        return prepare_step

    async def mark(request: str, record: str) -> Step[int]:
        nonlocal marker_live
        trace.append("mark")
        assert (request, record) == ("request", "row")
        await asyncio.sleep(0)
        marker_live = True
        loop.call_soon(expire)
        return mark_step

    def final(request: str, marker: int, invoke: Callable[[str], FakeReceipt]) -> None:
        trace.append("final")
        assert (request, marker, asyncio.current_task(), marker_live) == ("request", 1, task, True)
        callbacks.append(invoke)
        assert invoke("inert") is FakeReceipt.ACK

    def fake_backend(envelope: str) -> FakeReceipt:
        trace.append("fake")
        assert envelope == "inert"
        assert callbacks[0]("reentrant") is FakeReceipt.UNKNOWN
        return FakeReceipt.ACK

    assert await run_detached_mock_gateway_steps(request="request", reserve=reserve, mark=mark,
                                                final_handoff=final, fake_backend=fake_backend) is expected
    await asyncio.sleep(0)
    assert not marker_live
    if callbacks:
        assert callbacks[0]("late") is FakeReceipt.UNKNOWN
    assert tuple(trace) == ordered
