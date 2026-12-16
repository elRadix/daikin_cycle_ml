"""Pure NC0 stage consistency; no execution, authority, or proof of durability."""

from dataclasses import dataclass
from enum import Enum, auto

from .native_control_observation import BindingSnapshot, binding_matches
from .native_control_shapes import (
    _MAX_HEADER_IDENTIFIER,
    MonotonicStamp,
    _exact,
    _header_counter,
    _header_seconds,
    _identifier,
    _stamp_for_epoch,
    sample_fresh,
    within_window,
)


class AdmissionBoundary(Enum):
    """Stages in one checked attempt, not transitions performed by this module."""

    RESERVE = auto()
    MARK = auto()
    FINAL = auto()


class BoundaryDisposition(Enum):
    """A matching declaration does not allow admission."""

    INCONSISTENT = auto()
    EXACT_CONTEXT_MATCH = auto()


@dataclass(frozen=True, slots=True)
class BoundaryMarker:
    """Shape of separately selected marker metadata; not proof it committed."""

    action_id: str
    action_fingerprint: str
    binding: BindingSnapshot
    marker_revision: int
    marked_at: MonotonicStamp


@dataclass(frozen=True, slots=True)
class SelectedBoundaryContext:
    """Independently selected context with the original immutable attempt-open stamp."""

    stage: AdmissionBoundary
    action_id: str
    action_fingerprint: str
    binding: BindingSnapshot
    policy_revision: int
    expected_ledger_revision: int
    selected_at: MonotonicStamp
    expires_after_s: int | float
    marker: BoundaryMarker | None = None


def _context_is_current(context: SelectedBoundaryContext, now: MonotonicStamp) -> bool:
    if (
        type(context) is not SelectedBoundaryContext
        or type(context.stage) is not AdmissionBoundary
        or not _identifier(context.action_id, _MAX_HEADER_IDENTIFIER)
        or not _identifier(context.action_fingerprint, _MAX_HEADER_IDENTIFIER)
        or not binding_matches(context.binding, context.binding)
        or not _header_counter(context.policy_revision)
        or not _header_counter(context.expected_ledger_revision)
    ):
        return False

    epoch = context.binding.fence.epoch
    if (
        not _stamp_for_epoch(context.selected_at, epoch)
        or not _stamp_for_epoch(now, epoch)
        or not _header_seconds(context.expires_after_s)
        or not within_window(context.selected_at, context.expires_after_s, now)
    ):
        return False

    marker = context.marker
    if context.stage is not AdmissionBoundary.FINAL:
        return marker is None
    return (
        type(marker) is BoundaryMarker
        and type(marker.action_id) is str
        and marker.action_id == context.action_id
        and type(marker.action_fingerprint) is str
        and marker.action_fingerprint == context.action_fingerprint
        and binding_matches(context.binding, marker.binding)
        and _header_counter(marker.marker_revision)
        and _stamp_for_epoch(marker.marked_at, epoch)
        and sample_fresh(context.selected_at, context.expires_after_s, marker.marked_at)
        and sample_fresh(marker.marked_at, context.expires_after_s, now)
    )


def boundary_context_matches(
    selected: SelectedBoundaryContext, declared: SelectedBoundaryContext, now: MonotonicStamp,
) -> BoundaryDisposition:
    """Compare well-formed current shapes, never admitting work or proving marker lineage."""

    if (
        not _context_is_current(selected, now)
        or not _context_is_current(declared, now)
        or selected.stage is not declared.stage
        or selected.action_id != declared.action_id
        or selected.action_fingerprint != declared.action_fingerprint
        or not binding_matches(selected.binding, declared.binding)
        or selected.policy_revision != declared.policy_revision
        or selected.expected_ledger_revision != declared.expected_ledger_revision
        or _exact(selected.selected_at.seconds) != _exact(declared.selected_at.seconds)
        or _exact(selected.expires_after_s) != _exact(declared.expires_after_s)
    ):
        return BoundaryDisposition.INCONSISTENT
    if selected.marker is not None and declared.marker is not None and (
        selected.marker.marker_revision != declared.marker.marker_revision
        or _exact(selected.marker.marked_at.seconds) != _exact(declared.marker.marked_at.seconds)
    ):
        return BoundaryDisposition.INCONSISTENT
    return BoundaryDisposition.EXACT_CONTEXT_MATCH
