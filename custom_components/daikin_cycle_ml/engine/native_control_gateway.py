"""Unregistered native-control sequencing for explicitly injected inert ports.

This module supplies neither a backend nor policy, authority, persistence, or
independently selected readback. A receipt is not a measured outcome.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum, auto
from threading import get_ident


class Phase(Enum):
    """Result of one local journal step, never a dispatch permission."""

    NEW = auto()
    EXISTING = auto()
    DENIED = auto()
    UNKNOWN = auto()


@dataclass(frozen=True)
class Step[Record]:
    phase: Phase
    record: Record | None = None


class FakeReceipt(Enum):
    """A fake transport acknowledgment is not independent device readback."""

    ACK = auto()
    UNKNOWN = auto()


class GatewayStatus(Enum):
    DENIED = auto()
    EXISTING = auto()
    PREPARE_UNKNOWN = auto()
    MARKER_UNKNOWN = auto()
    HANDOFF_OUTCOME_UNKNOWN = auto()
    AWAITING_MOCK_READBACK = auto()
    MOCK_ADMISSION_RECORDED = auto()


class FinalDisposition(Enum):
    """Report only the guarded final adapter's exact result, never readback."""

    DENIED = auto()
    UNKNOWN = auto()
    CORRELATED_ADMISSION_RECORDED = auto()


@dataclass(frozen=True)
class GatewayPorts[Request, Prepared, Marker, Envelope]:
    """Synchronous injected ports; this module has no built-in adapter.

    final_handoff runs on the invoking thread, without yielding. It must call
    the supplied callback at most once and only after the
    exact newly acknowledged marker, current journal-scoped owner/nonce, and
    independent policy/authority all pass final validation under the same guard.
    It must not invoke the callback for a restored or prior marker. Its return
    value is not a readback and cannot be saved as one.
    """

    reserve: Callable[[Request], Step[Prepared]]
    mark: Callable[[Request, Prepared], Step[Marker]]
    final_handoff: Callable[[Request, Marker, Callable[[Envelope], FakeReceipt]], FinalDisposition | None]
    fake_backend: Callable[[Envelope], FakeReceipt]


@dataclass(frozen=True, slots=True)
class PreparedRecord[Record]:
    """A phase result to pass to MARK, not a durable permit."""

    record: Record


def classify_mock_prepare[Record](step: Step[Record]) -> PreparedRecord[Record] | GatewayStatus:
    """Interpret PREPARE once; detached and synchronous adapters share it."""
    if step.phase is Phase.UNKNOWN:
        return GatewayStatus.PREPARE_UNKNOWN
    if step.phase is Phase.EXISTING:
        return GatewayStatus.EXISTING
    if step.phase is not Phase.NEW or step.record is None:
        return GatewayStatus.DENIED
    return PreparedRecord(step.record)


def run_mock_gateway[Request, Prepared, Marker, Envelope](
    request: Request,
    ports: GatewayPorts[Request, Prepared, Marker, Envelope],
) -> GatewayStatus:
    """Sequence an isolated fake attempt; no automatic retry or restore."""

    prepared = classify_mock_prepare(ports.reserve(request))
    if isinstance(prepared, GatewayStatus):
        return prepared

    return complete_mock_gateway(
        request, ports.mark(request, prepared.record), ports.final_handoff, ports.fake_backend,
    )


async def run_detached_mock_gateway_steps[Request, Prepared, Marker, Envelope](
    request: Request,
    reserve: Callable[[Request], Awaitable[Step[Prepared]]],
    mark: Callable[[Request, Prepared], Awaitable[Step[Marker]]],
    final_handoff: Callable[[Request, Marker, Callable[[Envelope], FakeReceipt]], FinalDisposition | None],
    fake_backend: Callable[[Envelope], FakeReceipt],
) -> GatewayStatus:
    """Await injected preparation and verification, then finish in the same task.

    The adapters still own exact scope, mode, fresh allowances and durability.
    No extra scheduling boundary is inserted between MARK and synchronous FINAL.
    """
    prepared = classify_mock_prepare(await reserve(request))
    if isinstance(prepared, GatewayStatus):
        return prepared
    return complete_mock_gateway(
        request, await mark(request, prepared.record), final_handoff, fake_backend,
    )


def complete_mock_gateway[Request, Marker, Envelope](
    request: Request,
    marked: Step[Marker],
    final_handoff: Callable[[Request, Marker, Callable[[Envelope], FakeReceipt]], FinalDisposition | None],
    fake_backend: Callable[[Envelope], FakeReceipt],
) -> GatewayStatus:
    """Finish an injected inert attempt; a NEW step is not authority.

    Only the final adapter can consume its exact eligible fresh allowance.
    This helper does not establish a durable marker or consult recovered state.
    """
    if marked.phase is Phase.UNKNOWN:
        return GatewayStatus.MARKER_UNKNOWN
    if marked.phase is Phase.EXISTING:
        return GatewayStatus.EXISTING
    if marked.phase is not Phase.NEW or marked.record is None:
        return GatewayStatus.DENIED

    owner_thread = get_ident()
    accepting = True
    entered = False
    receipt: FakeReceipt | None = None

    def handoff_once(envelope: Envelope) -> FakeReceipt:
        nonlocal entered, receipt
        if get_ident() != owner_thread or not accepting or entered:
            return FakeReceipt.UNKNOWN
        entered = True
        receipt = fake_backend(envelope)
        return receipt

    try:
        recorded_status = final_handoff(request, marked.record, handoff_once)
    except Exception:
        # The marker is already committed and an attempted handoff is not
        # necessarily distinguishable from a lost synchronous receipt.
        return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    finally:
        accepting = False

    if recorded_status is FinalDisposition.DENIED:
        return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN if entered else GatewayStatus.DENIED
    if recorded_status is FinalDisposition.CORRELATED_ADMISSION_RECORDED:
        if entered and type(receipt) is FakeReceipt:
            # Independent correlation belongs to the final adapter. An unknown
            # transport receipt does not contradict a separate recorded event.
            return GatewayStatus.MOCK_ADMISSION_RECORDED
        return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    if recorded_status is not None:
        return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
    if not entered:
        return GatewayStatus.DENIED
    if receipt is FakeReceipt.ACK:
        return GatewayStatus.AWAITING_MOCK_READBACK
    return GatewayStatus.HANDOFF_OUTCOME_UNKNOWN
