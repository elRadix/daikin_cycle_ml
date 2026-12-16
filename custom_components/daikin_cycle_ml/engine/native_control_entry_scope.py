"""Inert entry/global restrictions; never grant authority or release a hold."""

from dataclasses import dataclass
from enum import Enum

from .native_control_admission_policy import ConfiguredMode
from .native_control_observation import BindingSnapshot, binding_matches
from .native_control_shapes import (
    MonotonicStamp,
    _header_counter,
    _header_seconds,
    _stamp_for_epoch,
    sample_fresh,
)


class GlobalPause(Enum):
    """Independently selected server pause observation."""

    RUNNING = "running"
    PAUSED = "paused"
    UNKNOWN = "unknown"


class EntryScopeStatus(Enum):
    """Coarse veto-only state, never an effective authorization result."""

    OFF = "off"
    PAUSED = "paused"
    UNKNOWN = "unknown"
    CHECK_EXISTING_POLICY = "check_existing_policy"


class HoldInspection(Enum):
    """Coarse observation. NONE_OBSERVED does not prove a hold was released."""

    NONE_OBSERVED = "none_observed"
    PENDING = "pending"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class EntryScope:
    """Exact scope and existing policy values, independently selected by caller."""

    binding: BindingSnapshot
    policy_revision: int
    configured_mode: ConfiguredMode


@dataclass(frozen=True, slots=True)
class EntryScopeObservation:
    scope: EntryScope
    observed_at: MonotonicStamp


@dataclass(frozen=True, slots=True)
class GlobalPauseObservation:
    state: GlobalPause
    revision: int
    observed_at: MonotonicStamp


def _fresh(
    stamp: MonotonicStamp, now: MonotonicStamp, epoch: str, max_age_s: int | float
) -> bool:
    return (
        _header_seconds(max_age_s)
        and _stamp_for_epoch(stamp, epoch)
        and _stamp_for_epoch(now, epoch)
        and sample_fresh(stamp, max_age_s, now)
    )


def _valid_scope(scope: EntryScope) -> bool:
    return (
        type(scope) is EntryScope
        and binding_matches(scope.binding, scope.binding)
        and _header_counter(scope.policy_revision)
        and type(scope.configured_mode) is ConfiguredMode
    )


def entry_scope_status(
    selected: EntryScope,
    entry: EntryScopeObservation | None,
    global_pause: GlobalPauseObservation | None,
    *,
    selected_pause_revision: int,
    now: MonotonicStamp,
    entry_max_age_s: int | float,
    pause_max_age_s: int | float,
) -> EntryScopeStatus:
    """Veto only. CHECK_EXISTING_POLICY means run every existing check unchanged.

    The caller must independently select the exact current capability binding,
    mode and policy revision, not derive selection from a proposal. Policy
    revision must change with effective configuration; source revision does not
    version options. A match does not establish selector provenance or an
    independently current result if the selected reference itself is stale.
    """
    if not _valid_scope(selected):
        return EntryScopeStatus.UNKNOWN
    epoch = selected.binding.fence.epoch
    if (
        type(global_pause) is not GlobalPauseObservation
        or not _header_counter(selected_pause_revision)
        or not _header_counter(global_pause.revision)
        or global_pause.revision != selected_pause_revision
        or not _fresh(global_pause.observed_at, now, epoch, pause_max_age_s)
    ):
        return EntryScopeStatus.UNKNOWN
    if global_pause.state is GlobalPause.PAUSED:
        return EntryScopeStatus.PAUSED
    if global_pause.state is not GlobalPause.RUNNING:
        return EntryScopeStatus.UNKNOWN
    if entry is None:
        return EntryScopeStatus.OFF
    if (
        type(entry) is not EntryScopeObservation
        or not _valid_scope(entry.scope)
        or not binding_matches(selected.binding, entry.scope.binding)
        or selected.policy_revision != entry.scope.policy_revision
        or selected.configured_mode is not entry.scope.configured_mode
        or not _fresh(entry.observed_at, now, epoch, entry_max_age_s)
    ):
        return EntryScopeStatus.UNKNOWN
    if selected.configured_mode is ConfiguredMode.OFF:
        return EntryScopeStatus.OFF
    return EntryScopeStatus.CHECK_EXISTING_POLICY


def inspect_release(observed_hold: object) -> HoldInspection:
    """Project a coarse observation; do not verify scope or change the hold."""
    if observed_hold is HoldInspection.PENDING:
        return HoldInspection.PENDING
    if observed_hold is HoldInspection.NONE_OBSERVED:
        return HoldInspection.NONE_OBSERVED
    return HoldInspection.UNKNOWN
