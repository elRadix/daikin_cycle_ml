"""NC0 in-memory journal fixture. No Home Assistant, production storage, or dispatch."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum, auto
from threading import Lock
from typing import Protocol

from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    BindingSnapshot, Fence, MonotonicStamp, Quantity, QuantityLimits, ResourceKey,
    binding_matches, sample_fresh, valid_quantity,
)

MAX_MOCK_EVIDENCE_AGE_S = 30
MAX_MOCK_EVENT_SEQ = 2**63 - 1

@dataclass(frozen=True)
class Owner:
    resource: ResourceKey
    principal_scope: str
    fence: Fence


@dataclass(frozen=True)
class ActClaimKey:
    resource: ResourceKey
    server_action_id: str


@dataclass(frozen=True)
class Action:
    action_id: str
    nonce: str | None
    fingerprint: str
    owner: Owner
    original: Quantity
    wanted: Quantity
    act_key: ActClaimKey | None = None


@dataclass(frozen=True)
class ActSelection:
    """An independently selected Act fixture; not a request claim or an Ask grant."""

    action: Action
    binding: BindingSnapshot
    feature: str
    policy_revision: int
    issued: MonotonicStamp
    ttl_s: int


@dataclass(frozen=True)
class ActEligibility:
    selection: ActSelection
    expected_revision: int
    now: MonotonicStamp
    paused: bool = False



class Phase(Enum):
    PREPARED = auto()
    DISPATCH_RISK = auto()
    ADMITTED = auto()
    CONFIRMED = auto()
    UNRESOLVED = auto()


@dataclass(frozen=True)
class Readback:
    """Independently selected fake evidence; adapter ACK is not evidence."""
    owner: Owner
    observed: Quantity
    observed_at: int
    independently_observed: bool


@dataclass(frozen=True)
class AdmittedEvent:
    """An independently issued synthetic event, not the marker or transport ACK."""

    action: Action
    binding: BindingSnapshot
    marker_revision: int
    admission_id: str
    sequence: int
    observed: MonotonicStamp


@dataclass(frozen=True)
class SelectedMockScope:
    """Separate fixture selection of the authoritative route, limits and clock."""

    binding: BindingSnapshot
    limits: QuantityLimits
    now: MonotonicStamp


@dataclass(frozen=True)
class CorrelatedMockReadback:
    """Fixture-issued readback of an exact admitted event, never an ACK echo."""

    action: Action
    binding: BindingSnapshot
    admission_id: str
    admitted_sequence: int
    sequence: int
    observed: MonotonicStamp
    value: Quantity
    independently_observed: bool


@dataclass(frozen=True)
class RestoreRequest:
    """Distinct independently authorized test-only request for the typed undo."""

    held_action: Action
    restore_action_id: str
    nonce: str
    value: Quantity


@dataclass(frozen=True)
class SelectedRestore:
    request: RestoreRequest
    scope: SelectedMockScope
    expected_revision: int
    expires_at: int
    permit_id: str


@dataclass(frozen=True)
class FixtureAuthority:
    """Independent synthetic fixtures injected at store construction, not by the command caller."""

    scopes: tuple[SelectedMockScope, ...] = ()
    admissions: tuple[AdmittedEvent, ...] = ()
    readings: tuple[CorrelatedMockReadback, ...] = ()
    restore_permits: tuple[SelectedRestore, ...] = ()
    act_selections: tuple[ActSelection, ...] = ()


class FixtureSource(Protocol):
    """Read-only independently owned mock endpoint event selectors."""

    def select_admission(self, action: Action, binding: BindingSnapshot,
                         marker_revision: int) -> AdmittedEvent | None: ...

    def select_readback(self, admission: AdmittedEvent, sequence: int) -> CorrelatedMockReadback | None: ...


class RestorePhase(Enum):
    PREPARED = auto()
    RISK = auto()
    ADMITTED = auto()
    UNRESOLVED = auto()
    RELEASED = auto()


@dataclass(frozen=True)
class RestorePrepared:
    request: RestoreRequest
    binding: BindingSnapshot
    independent_sequence: int
    checked_at: MonotonicStamp
    expires_at: int
    permit_id: str
    authorization: SelectedRestore
    phase: RestorePhase = RestorePhase.PREPARED
    marked: SelectedMockScope | None = None
    mark_revision: int | None = None
    event: AdmittedEvent | None = None
    released_reading: CorrelatedMockReadback | None = None

    @property
    def action(self) -> Action:
        hold = self.request.held_action
        return Action(self.request.restore_action_id, self.request.nonce, self.permit_id,
                      hold.owner, hold.wanted, self.request.value)


@dataclass(frozen=True)
class Reservation:
    """A PREPARED row; release obligation is to restore the typed original."""

    action: Action
    restore_original: Quantity
    reserved_at: int
    expires_at: int
    phase: Phase = Phase.PREPARED
    marked_at: int | None = None
    marker_revision: int | None = None
    marker_scope: SelectedMockScope | None = None
    admission: AdmittedEvent | None = None
    admission_limits: QuantityLimits | None = None
    confirmed_sequence: int | None = None
    confirmed_at: MonotonicStamp | None = None
    restore: RestorePrepared | None = None
    act_selection: ActSelection | None = None


@dataclass(frozen=True)
class Snapshot:
    revision: int = 0
    current_owners: tuple[Owner, ...] = ()
    rows: tuple[Reservation, ...] = ()
    claims: frozenset[str] = frozenset()
    in_flight: frozenset[ResourceKey] = frozenset()
    lineage_known: bool = True
    retention_complete: bool = True
    capacity: int = 1
    act_claims: frozenset[ActClaimKey] = frozenset()


@dataclass(frozen=True)
class FixtureEligibility:
    """Independent sample input, not a pure-preflight match or permission proof."""

    selected_action: Action | None
    current_owner: Owner
    expected_revision: int
    now: int
    expires_at: int


class Fault(Enum):
    NONE = auto()
    BEFORE_COMMIT = auto()
    LOSE_ACK = auto()


class PersistStatus(Enum):
    COMMITTED = auto()
    REFUSED_BEFORE_COMMIT = auto()
    COMMITTED_ACK_LOST = auto()
    UNKNOWN = auto()


class FixturePersistence(Protocol):
    """Optional test fixture; never a production storage interface."""

    def current(self, snapshot: Snapshot) -> bool: ...

    def save(self, before: Snapshot, after: Snapshot, fault: Fault) -> PersistStatus: ...



class Result(Enum):
    PREPARED = auto()
    DISPATCH_RISK = auto()
    ADMITTED = auto()
    CONFIRMED = auto()
    UNRESOLVED = auto()
    RESTORE_PREPARED = auto()
    RESTORE_RISK = auto()
    RESTORE_ADMITTED = auto()
    RESTORE_UNRESOLVED = auto()
    RELEASED = auto()
    EXISTING = auto()
    ACTION_CONFLICT = auto()
    CLAIMED = auto()
    DENIED = auto()
    BEFORE_COMMIT_FAILURE = auto()
    UNKNOWN = auto()


class FakeReservationStore:
    """Test-side model only: all rows and indices share one immutable snapshot."""

    def __init__(self, snapshot: Snapshot, *, authority: FixtureAuthority = FixtureAuthority(),
                 source: FixtureSource | None = None, persistence: FixturePersistence | None = None):
        self._snapshot = snapshot
        self._authority = authority
        self._source = source
        self._persistence = persistence
        self._lock = Lock()
        self._handoff_permits: dict[str, int] = {}
        self._restore_handoff_permits: dict[str, int] = {}

    @property
    def snapshot(self) -> Snapshot:
        with self._lock:
            return self._snapshot

    def _save(self, before: Snapshot, after: Snapshot, fault: Fault) -> Result | None:
        if self._persistence is None:
            status = (PersistStatus.REFUSED_BEFORE_COMMIT if fault is Fault.BEFORE_COMMIT else
                      PersistStatus.COMMITTED_ACK_LOST if fault is Fault.LOSE_ACK else PersistStatus.COMMITTED)
        else:
            status = self._persistence.save(before, after, fault)
        if status is PersistStatus.REFUSED_BEFORE_COMMIT:
            return Result.BEFORE_COMMIT_FAILURE
        if status is PersistStatus.UNKNOWN:
            self._snapshot = replace(before, lineage_known=False)
            self._handoff_permits.clear()
            self._restore_handoff_permits.clear()
            return Result.UNKNOWN
        self._snapshot = after
        return Result.UNKNOWN if status is PersistStatus.COMMITTED_ACK_LOST else None

    def _current_fixture_bytes(self) -> bool:
        return self._persistence is None or self._persistence.current(self._snapshot)

    def reserve(
        self, action: Action, gate: FixtureEligibility, fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        if action.act_key is not None or not self._claim_text(action.nonce):
            return Result.DENIED, None
        return self._reserve(action, gate, fault, None)

    def reserve_act(
        self, action: Action, gate: ActEligibility, fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        legacy_gate = self._act_gate(action, gate)
        if legacy_gate is None:
            return Result.DENIED, None
        return self._reserve(action, legacy_gate, fault, gate.selection)

    def _reserve(
        self, action: Action, gate: FixtureEligibility, fault: Fault, act: ActSelection | None,
    ) -> tuple[Result, Reservation | None]:
        with self._lock:
            state = self._snapshot
            owners = tuple(owner for owner in state.current_owners if owner.resource == action.owner.resource)
            if (not self._lineage_valid(state)
                    or owners != (action.owner,) or gate.current_owner != action.owner
                    or gate.selected_action != action
                    or type(gate.now) is not int or type(gate.expires_at) is not int
                    or not 0 <= gate.now < gate.expires_at):
                return Result.DENIED, None

            for existing in state.rows:
                if existing.restore is not None and existing.restore.request.restore_action_id == action.action_id:
                    return Result.ACTION_CONFLICT, None
                if existing.action.action_id == action.action_id:
                    if existing.action == action and existing.act_selection == act:
                        return Result.EXISTING, existing
                    return Result.ACTION_CONFLICT, None
            if action.nonce in state.claims or action.act_key in state.act_claims:
                return Result.CLAIMED, None
            if (gate.expected_revision != state.revision
                    or action.owner.resource in state.in_flight or len(state.rows) >= state.capacity):
                return Result.DENIED, None

            prepared = Reservation(action, action.original, gate.now, gate.expires_at, act_selection=act)
            pending = replace(
                state,
                revision=state.revision + 1,
                rows=(*state.rows, prepared),
                claims=state.claims | ({action.nonce} if action.nonce is not None else set()),
                act_claims=state.act_claims | ({action.act_key} if action.act_key is not None else set()),
                in_flight=state.in_flight | {action.owner.resource},
            )
            error = self._save(state, pending, fault)
            return (error, None) if error is not None else (Result.PREPARED, prepared)

    @staticmethod
    def _claim_text(text: object) -> bool:
        return type(text) is str and 0 < len(text) <= 128 and all(c.isprintable() and not c.isspace() for c in text)

    @staticmethod
    def _act_selection_valid(action: Action, selected: ActSelection) -> bool:
        key = action.act_key
        return (
            type(key) is ActClaimKey and action.nonce is None
            and FakeReservationStore._claim_text(key.server_action_id)
            and key.server_action_id == action.action_id and key.resource == action.owner.resource
            and type(selected) is ActSelection and selected.action == action
            and FakeReservationStore._claim_text(selected.feature) and selected.feature != "*"
            and type(selected.policy_revision) is int and 0 <= selected.policy_revision <= MAX_MOCK_EVENT_SEQ
            and binding_matches(selected.binding, selected.binding)
            and selected.binding.resource == key.resource and selected.binding.fence == action.owner.fence
            and type(selected.issued) is MonotonicStamp and type(selected.issued.seconds) is int
            and selected.issued.epoch == action.owner.fence.epoch
            and 0 <= selected.issued.seconds <= MAX_MOCK_EVENT_SEQ
            and type(selected.ttl_s) is int and 0 < selected.ttl_s <= MAX_MOCK_EVIDENCE_AGE_S
        )

    def _act_gate(self, action: Action, gate: ActEligibility) -> FixtureEligibility | None:
        if (
            type(gate) is not ActEligibility or gate.paused is not False
            or not self._act_selection_valid(action, gate.selection)
            or not self._selected(self._authority.act_selections, gate.selection)
            or type(gate.now) is not MonotonicStamp or type(gate.now.seconds) is not int
            or not sample_fresh(gate.selection.issued, gate.selection.ttl_s, gate.now)
        ):
            return None
        expiry = int(gate.selection.issued.seconds) + gate.selection.ttl_s
        if gate.now.seconds >= expiry:
            return None
        return FixtureEligibility(action, action.owner, gate.expected_revision, gate.now.seconds, expiry)

    @staticmethod
    def _scope_valid(action: Action, selected: SelectedMockScope) -> bool:
        return (
            type(selected) is SelectedMockScope and type(selected.now) is MonotonicStamp
            and binding_matches(selected.binding, selected.binding)
            and selected.binding.resource == action.owner.resource and selected.binding.fence == action.owner.fence
            and selected.now.epoch == action.owner.fence.epoch and sample_fresh(selected.now, 0, selected.now)
            and valid_quantity(selected.binding.endpoint.role, action.wanted, selected.limits)
            and valid_quantity(selected.binding.endpoint.role, action.original, selected.limits)
        )

    @staticmethod
    def _selected(values: tuple[object, ...], candidate: object) -> bool:
        return type(values) is tuple and len(values) <= 64 and sum(value == candidate for value in values) == 1

    def _selected_event(self, event: AdmittedEvent) -> bool:
        if self._source is None:
            return self._selected(self._authority.admissions, event)
        try:
            return self._source.select_admission(event.action, event.binding, event.marker_revision) == event
        except Exception:
            return False

    def _selected_reading(self, event: AdmittedEvent, reading: CorrelatedMockReadback) -> bool:
        if self._source is None:
            return self._selected(self._authority.readings, reading)
        try:
            return self._source.select_readback(event, reading.sequence) == reading
        except Exception:
            return False

    @staticmethod
    def _admission_valid(row: Reservation) -> bool:
        event = row.admission
        if row.phase in (Phase.PREPARED, Phase.DISPATCH_RISK):
            return event is None and row.admission_limits is None and row.confirmed_sequence is None and row.confirmed_at is None
        if event is None:
            return row.phase is Phase.UNRESOLVED and row.admission_limits is None and row.confirmed_sequence is None and row.confirmed_at is None
        return (
            type(event) is AdmittedEvent and type(event.binding) is BindingSnapshot
            and type(event.observed) is MonotonicStamp and row.marker_scope is not None
            and binding_matches(row.marker_scope.binding, event.binding)
            and row.marker_scope.limits == row.admission_limits
            and row.admission_limits is not None
            and valid_quantity(event.binding.endpoint.role, row.action.wanted, row.admission_limits)
            and valid_quantity(event.binding.endpoint.role, row.restore_original, row.admission_limits)
            and event.action == row.action and event.binding.resource == row.action.owner.resource
            and event.binding.fence == row.action.owner.fence
            and binding_matches(event.binding, event.binding)
            and type(event.admission_id) is str and 0 < len(event.admission_id) <= 128
            and type(event.sequence) is int and 0 <= event.sequence <= MAX_MOCK_EVENT_SEQ
            and type(event.marker_revision) is int and event.marker_revision == row.marker_revision
            and event.observed.epoch == row.action.owner.fence.epoch
            and sample_fresh(event.observed, 0, event.observed)
            and row.marked_at is not None and row.marked_at <= event.observed.seconds < row.expires_at
            and (type(row.confirmed_sequence) is int and event.sequence < row.confirmed_sequence <= MAX_MOCK_EVENT_SEQ
                 and type(row.confirmed_at) is MonotonicStamp
                 and sample_fresh(event.observed, MAX_MOCK_EVIDENCE_AGE_S, row.confirmed_at)
                 and row.confirmed_at.seconds > event.observed.seconds
                 if row.phase is Phase.CONFIRMED else row.confirmed_sequence is None and row.confirmed_at is None)
        )

    @staticmethod
    def _admission_ids(state: Snapshot) -> tuple[str, ...]:
        """One namespace for original and restore events, including released tombstones."""
        original = (row.admission.admission_id for row in state.rows if row.admission is not None)
        restores = (row.restore.event.admission_id for row in state.rows
                    if row.restore is not None and row.restore.event is not None)
        return (*original, *restores)

    @staticmethod
    def _lineage_valid(state: Snapshot) -> bool:
        if not state.lineage_known or not state.retention_complete or len(state.rows) > state.capacity:
            return False
        # The mock deliberately does not evict terminal or unresolved
        # records. Capacity pressure denies new admission rather than losing
        # an idempotency tombstone, claim or restore obligation.
        if any(type(row) is not Reservation or type(row.action) is not Action
               or type(row.action.owner) is not Owner
               or (row.restore is not None and (type(row.restore) is not RestorePrepared
                                                or type(row.restore.request) is not RestoreRequest))
               for row in state.rows):
            return False
        restores = [row.restore for row in state.rows if row.restore is not None]
        keys = {row.action.action_id for row in state.rows} | {r.request.restore_action_id for r in restores}
        act_keys = [row.action.act_key for row in state.rows if row.action.act_key is not None]
        nonces = {row.action.nonce for row in state.rows if row.action.nonce is not None} | {r.request.nonce for r in restores}
        active_rows = [row for row in state.rows
                       if row.restore is None or row.restore.phase is not RestorePhase.RELEASED]
        resources = {row.action.owner.resource for row in active_rows}
        permits = {restore.permit_id for restore in restores}
        return (
            len(permits) == len(restores) and len(keys) == len(state.rows) + len(restores)
            and len(nonces) + len(act_keys) == len(keys) and len(resources) == len(active_rows)
            and nonces == state.claims and resources == state.in_flight
            and len(set(act_keys)) == len(act_keys) and set(act_keys) == state.act_claims
            and all(row.restore_original == row.action.original
                    and type(row.reserved_at) is int and type(row.expires_at) is int
                    and 0 <= row.reserved_at < row.expires_at
                    and isinstance(row.phase, Phase) and FakeReservationStore._admission_valid(row)
                    and (FakeReservationStore._claim_text(row.action.nonce) and row.action.act_key is None
                         if row.act_selection is None else (
                             FakeReservationStore._act_selection_valid(row.action, row.act_selection)
                             and row.reserved_at >= row.act_selection.issued.seconds
                             and row.expires_at == row.act_selection.issued.seconds + row.act_selection.ttl_s
                             and (row.marker_scope is None or binding_matches(row.act_selection.binding, row.marker_scope.binding))
                         ))
                    and (row.restore is None or (
                        row.phase is Phase.CONFIRMED and row.admission is not None and row.confirmed_sequence is not None
                        and row.restore.independent_sequence > row.confirmed_sequence
                        and row.restore.request.held_action == row.action
                        and row.restore.request.value == row.restore_original
                        and type(row.restore.authorization) is SelectedRestore
                        and row.restore.authorization.request == row.restore.request
                        and row.restore.authorization.permit_id == row.restore.permit_id
                        and row.restore.authorization.expires_at == row.restore.expires_at
                        and FakeReservationStore._scope_valid(row.action, row.restore.authorization.scope)
                        and binding_matches(row.restore.binding, row.restore.authorization.scope.binding)
                        and binding_matches(row.admission.binding, row.restore.binding)
                        and type(row.restore.checked_at) is MonotonicStamp
                        and row.confirmed_at is not None and sample_fresh(row.confirmed_at, MAX_MOCK_EVIDENCE_AGE_S, row.restore.checked_at)
                        and row.restore.checked_at.epoch == row.admission.observed.epoch
                        and sample_fresh(row.restore.checked_at, 0, row.restore.checked_at)
                        and type(row.restore.expires_at) is int
                        and row.admission.observed.seconds <= row.restore.checked_at.seconds < row.restore.expires_at
                        and FakeReservationStore._restore_lineage_valid(row, state)
                    ))
                    and (row.marker_scope is None or (
                        FakeReservationStore._scope_valid(row.action, row.marker_scope)
                        and row.marker_scope.now.seconds == row.marked_at
                    ))
                    and (row.marked_at is None and row.marker_revision is None and row.marker_scope is None
                         if row.phase is Phase.PREPARED
                         else type(row.marked_at) is int and row.reserved_at <= row.marked_at < row.expires_at
                         and type(row.marker_revision) is int and 0 < row.marker_revision <= state.revision)
                    for row in state.rows)
            and len(set(FakeReservationStore._admission_ids(state))) == len(FakeReservationStore._admission_ids(state))
        )

    @staticmethod
    def _restore_lineage_valid(row: Reservation, state: Snapshot) -> bool:
        saved = row.restore
        if saved is None or not isinstance(saved.phase, RestorePhase):
            return False
        if saved.phase is RestorePhase.PREPARED:
            return saved.marked is None and saved.mark_revision is None and saved.event is None and saved.released_reading is None
        if (
            saved.marked is None or not FakeReservationStore._scope_valid(saved.action, saved.marked)
            or not binding_matches(saved.binding, saved.marked.binding)
            or not saved.checked_at.seconds <= saved.marked.now.seconds < saved.expires_at
            or type(saved.mark_revision) is not int or not 0 < saved.mark_revision <= state.revision
        ):
            return False
        event = saved.event
        if event is None:
            return saved.phase in (RestorePhase.RISK, RestorePhase.UNRESOLVED) and saved.released_reading is None
        if (
            type(event) is not AdmittedEvent or event.action != saved.action
            or not binding_matches(event.binding, saved.binding) or event.marker_revision != saved.mark_revision
            or type(event.sequence) is not int or not saved.independent_sequence < event.sequence <= MAX_MOCK_EVENT_SEQ
            or type(event.admission_id) is not str or not 1 <= len(event.admission_id) <= 128
            or not sample_fresh(saved.marked.now, MAX_MOCK_EVIDENCE_AGE_S, event.observed)
            or not event.observed.seconds < saved.expires_at
        ):
            return False
        if saved.phase is not RestorePhase.RELEASED:
            return saved.phase in (RestorePhase.ADMITTED, RestorePhase.UNRESOLVED) and saved.released_reading is None
        reading = saved.released_reading
        return (
            type(reading) is CorrelatedMockReadback and reading.independently_observed is True
            and FakeReservationStore._value_links_to_event(event, reading, saved.marked.limits)
            and sample_fresh(event.observed, MAX_MOCK_EVIDENCE_AGE_S, reading.observed)
        )

    @staticmethod
    def _value_links_to_event(
        event: AdmittedEvent, reading: CorrelatedMockReadback, limits: QuantityLimits,
    ) -> bool:
        return (
            reading.action == event.action and binding_matches(event.binding, reading.binding)
            and reading.admission_id == event.admission_id and type(reading.admitted_sequence) is int
            and reading.admitted_sequence == event.sequence and type(reading.sequence) is int
            and event.sequence < reading.sequence <= MAX_MOCK_EVENT_SEQ
            and type(reading.observed) is MonotonicStamp and type(event.observed) is MonotonicStamp
            and reading.observed.epoch == event.observed.epoch and reading.observed.seconds > event.observed.seconds
            and valid_quantity(event.binding.endpoint.role, reading.value, limits) and reading.value == event.action.wanted
        )

    @staticmethod
    def _current_owner(state: Snapshot, action: Action) -> bool:
        return tuple(owner for owner in state.current_owners
                     if owner.resource == action.owner.resource) == (action.owner,)

    def _commit_row(
        self, state: Snapshot, previous: Reservation, row: Reservation, result: Result, fault: Fault,
    ) -> tuple[Result, Reservation | None]:
        next_snapshot = replace(
            state, revision=state.revision + 1,
            rows=tuple(row if known is previous else known for known in state.rows),
        )
        error = self._save(state, next_snapshot, fault)
        return (error, None) if error is not None else (result, row)

    def mark_dispatch_risk(
        self, action: Action, gate: FixtureEligibility, fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        """Uncorrelated compatibility marker; it can never confirm an outcome."""
        return self._mark(action, gate, fault, None, None)

    def mark_correlated_dispatch_risk(
        self, action: Action, gate: FixtureEligibility, selected: SelectedMockScope,
        fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        if (not self._scope_valid(action, selected) or not self._selected(self._authority.scopes, selected)
                or selected.now.seconds != gate.now):
            return Result.DENIED, None
        return self._mark(action, gate, fault, selected, None)

    def mark_act_dispatch_risk(
        self, action: Action, gate: ActEligibility, selected: SelectedMockScope, fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        legacy_gate = self._act_gate(action, gate)
        if (legacy_gate is None or not self._scope_valid(action, selected)
                or not self._selected(self._authority.scopes, selected)
                or selected.now != gate.now or not binding_matches(gate.selection.binding, selected.binding)):
            return Result.DENIED, None
        return self._mark(action, legacy_gate, fault, selected, gate.selection)

    def _mark(
        self, action: Action, gate: FixtureEligibility, fault: Fault, selected: SelectedMockScope | None,
        act: ActSelection | None,
    ) -> tuple[Result, Reservation | None]:
        with self._lock:
            state = self._snapshot
            if (not self._lineage_valid(state) or not self._current_owner(state, action)
                    or gate.current_owner != action.owner or gate.selected_action != action
                    or type(gate.now) is not int or type(gate.expires_at) is not int
                    or not 0 <= gate.now < gate.expires_at):
                return Result.DENIED, None
            previous = next((row for row in state.rows if row.action == action), None)
            if previous is None or previous.act_selection != act:
                return Result.DENIED, None
            if previous.phase is not Phase.PREPARED:
                return Result.EXISTING, previous
            if (gate.expected_revision != state.revision or gate.expires_at != previous.expires_at
                    or not previous.reserved_at <= gate.now < previous.expires_at):
                return Result.DENIED, None
            row = replace(previous, phase=Phase.DISPATCH_RISK, marked_at=gate.now, marker_revision=state.revision + 1,
                          marker_scope=selected)
            result = self._commit_row(state, previous, row, Result.DISPATCH_RISK, fault)
            if result[0] is Result.DISPATCH_RISK:
                self._handoff_permits[action.action_id] = self._snapshot.revision
            return result

    def with_current_dispatch_risk(
        self, action: Action, expected_revision: int, callback: Callable[[Snapshot, Reservation], bool],
    ) -> bool:
        """Consume this live fake acknowledgement exactly once under the same lock.

        Callback must be synchronous, non-reentrant and fake-only; it owns the
        final independent authority/policy/stopping checks. A decline or error
        does not reopen the consumed permit. Reload has no volatile permits.
        """
        with self._lock:
            state = self._snapshot
            permit = self._handoff_permits.get(action.action_id)
            if (permit is None or permit != expected_revision or state.revision != permit
                    or not self._lineage_valid(state) or not self._current_owner(state, action)
                    or not self._current_fixture_bytes()):
                return False
            row = next((known for known in state.rows if known.action == action), None)
            if row is None or row.phase is not Phase.DISPATCH_RISK or row.act_selection is not None:
                return False
            del self._handoff_permits[action.action_id]
            return callback(state, row) is True

    def with_correlated_dispatch_risk(
        self, action: Action, expected_revision: int, selected: SelectedMockScope,
        callback: Callable[[Snapshot, Reservation], AdmittedEvent | None],
        fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        """Run the test-only callback once; persist its exact independently issued event."""
        with self._lock:
            state = self._snapshot
            permit = self._handoff_permits.get(action.action_id)
            if (permit is None or permit != expected_revision or state.revision != permit
                    or not self._lineage_valid(state) or not self._current_owner(state, action)
                    or not self._current_fixture_bytes()):
                return Result.DENIED, None
            previous = next((row for row in state.rows if row.action == action), None)
            if previous is None or previous.phase is not Phase.DISPATCH_RISK:
                return Result.DENIED, None
            # Only the exact marker may consume the permit, but a failed
            # final scope check cannot reopen that same already-armed attempt.
            del self._handoff_permits[action.action_id]
            if (not self._scope_valid(action, selected) or not self._selected(self._authority.scopes, selected)
                    or previous.marker_scope is None
                    or not binding_matches(previous.marker_scope.binding, selected.binding)
                    or previous.marker_scope.limits != selected.limits
                    or previous.marked_at is None or not previous.marked_at <= selected.now.seconds < previous.expires_at):
                return Result.DENIED, None
            try:
                event = callback(state, previous)
            except Exception:
                return Result.UNKNOWN, None
            if (type(event) is not AdmittedEvent or not self._selected_event(event)
                    or not binding_matches(selected.binding, event.binding)
                    or event.marker_revision != expected_revision
                    or not sample_fresh(event.observed, 0, selected.now)
                    or event.admission_id in self._admission_ids(state)):
                return Result.UNKNOWN, None
            row = replace(previous, phase=Phase.ADMITTED, admission=event, admission_limits=selected.limits)
            if not self._admission_valid(row):
                return Result.UNKNOWN, None
            committed = self._commit_row(state, previous, row, Result.ADMITTED, fault)
            # Even a definitely failed admission-event save is ambiguous
            # after the actual mock callback may have run.
            return (Result.UNKNOWN, None) if committed[0] is Result.BEFORE_COMMIT_FAILURE else committed

    def _reading_matches(
        self, row: Reservation, selected: SelectedMockScope, reading: CorrelatedMockReadback | None,
    ) -> bool:
        event = row.admission
        return (
            event is not None and type(reading) is CorrelatedMockReadback and reading.independently_observed is True
            and self._scope_valid(row.action, selected) and self._selected(self._authority.scopes, selected)
            and self._selected_reading(event, reading)
            and row.admission_limits == selected.limits
            and reading.action == row.action and binding_matches(selected.binding, event.binding)
            and binding_matches(selected.binding, reading.binding)
            and reading.admission_id == event.admission_id and type(reading.admitted_sequence) is int
            and reading.admitted_sequence == event.sequence and type(reading.sequence) is int
            and event.sequence < reading.sequence <= MAX_MOCK_EVENT_SEQ
            and selected.now.epoch == row.action.owner.fence.epoch
            and sample_fresh(event.observed, MAX_MOCK_EVIDENCE_AGE_S, selected.now)
            and sample_fresh(reading.observed, MAX_MOCK_EVIDENCE_AGE_S, selected.now)
            and reading.observed.seconds > event.observed.seconds
            and valid_quantity(selected.binding.endpoint.role, reading.value, selected.limits)
            and reading.value == row.action.wanted
        )

    def record_correlated_outcome(
        self, action: Action, expected_revision: int, selected: SelectedMockScope,
        reading: CorrelatedMockReadback | None, fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        """Confirmation describes admitted/event-linked mock observation only."""
        with self._lock:
            state = self._snapshot
            if not self._lineage_valid(state):
                return Result.DENIED, None
            row = next((known for known in state.rows if known.action == action), None)
            if row is None or row.phase is Phase.PREPARED or state.revision != expected_revision:
                return Result.DENIED, None
            if row.phase in (Phase.UNRESOLVED, Phase.CONFIRMED):
                return Result.EXISTING, row
            if row.phase is Phase.ADMITTED and self._current_owner(state, action) and self._reading_matches(row, selected, reading):
                assert reading is not None
                next_row = replace(row, phase=Phase.CONFIRMED, confirmed_sequence=reading.sequence,
                                   confirmed_at=reading.observed)
                result = Result.CONFIRMED
            else:
                next_row, result = replace(row, phase=Phase.UNRESOLVED), Result.UNRESOLVED
            committed = self._commit_row(state, row, next_row, result, fault)
            if committed[0] is not Result.BEFORE_COMMIT_FAILURE:
                self._handoff_permits.pop(action.action_id, None)
            return committed

    def prepare_typed_restore(
        self, request: RestoreRequest, selected: SelectedRestore,
        held_reading: CorrelatedMockReadback | None, fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        """Reserve a mock-only typed restore, not permission to invoke or release."""
        with self._lock:
            state = self._snapshot
            held = request.held_action
            if (not self._lineage_valid(state) or not self._current_owner(state, held)
                    or type(selected) is not SelectedRestore or selected.request != request
                    or not self._selected(self._authority.restore_permits, selected)
                    or not self._scope_valid(held, selected.scope)
                    or type(selected.permit_id) is not str or not 1 <= len(selected.permit_id) <= 128
                    or type(selected.expires_at) is not int or not selected.scope.now.seconds < selected.expires_at
                    or type(request.restore_action_id) is not str or not 1 <= len(request.restore_action_id) <= 128
                    or type(request.nonce) is not str or not 1 <= len(request.nonce) <= 128):
                return Result.DENIED, None
            row = next((known for known in state.rows if known.action == held), None)
            if row is None or row.phase is not Phase.CONFIRMED or row.confirmed_sequence is None:
                return Result.DENIED, None
            if row.restore is not None:
                return (Result.EXISTING, row) if row.restore.request == request else (Result.ACTION_CONFLICT, None)
            if (request.nonce in state.claims or any(
                    known.action.action_id == request.restore_action_id
                    or (known.restore is not None and (
                        known.restore.request.restore_action_id == request.restore_action_id
                        or known.restore.permit_id == selected.permit_id
                    ))
                    for known in state.rows)):
                return Result.ACTION_CONFLICT, None
            if (selected.expected_revision != state.revision or request.value != row.restore_original
                    or request.value == held.wanted
                    or not valid_quantity(selected.scope.binding.endpoint.role, request.value, selected.scope.limits)
                    or not self._reading_matches(row, selected.scope, held_reading)
                    or held_reading is None or held_reading.sequence <= row.confirmed_sequence
                    or row.confirmed_at is None or held_reading.observed.seconds <= row.confirmed_at.seconds):
                return Result.DENIED, None
            restore = RestorePrepared(request, selected.scope.binding, held_reading.sequence,
                                      held_reading.observed, selected.expires_at, selected.permit_id, selected)
            prepared = replace(row, restore=restore)
            next_snapshot = replace(
                state, revision=state.revision + 1, claims=state.claims | {request.nonce},
                rows=tuple(prepared if known is row else known for known in state.rows),
            )
            error = self._save(state, next_snapshot, fault)
            return (error, None) if error is not None else (Result.RESTORE_PREPARED, prepared)

    def _restore_current(
        self, row: Reservation, selected: SelectedMockScope, reading: CorrelatedMockReadback | None,
    ) -> bool:
        saved = row.restore
        return (
            saved is not None and self._selected(self._authority.restore_permits, saved.authorization)
            and self._reading_matches(row, selected, reading)
            and reading is not None and reading.sequence > saved.independent_sequence
            and reading.observed.seconds > saved.checked_at.seconds
            and selected.now.seconds < saved.expires_at
        )

    def mark_restore_risk(
        self, action: Action, expected_revision: int, selected: SelectedMockScope,
        held_reading: CorrelatedMockReadback | None, fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        """Risk is durable but grants only a volatile, single test handoff on ACK."""
        with self._lock:
            state = self._snapshot
            if (not self._lineage_valid(state) or not self._current_owner(state, action)
                    or state.revision != expected_revision):
                return Result.DENIED, None
            row = next((known for known in state.rows if known.action == action), None)
            if (row is None or row.restore is None or row.restore.phase is not RestorePhase.PREPARED
                    or not self._restore_current(row, selected, held_reading)):
                return Result.DENIED, None
            next_row = replace(row, restore=replace(row.restore, phase=RestorePhase.RISK,
                                                   marked=selected, mark_revision=state.revision + 1))
            status, recorded = self._commit_row(state, row, next_row, Result.RESTORE_RISK, fault)
            if status is Result.RESTORE_RISK:
                self._restore_handoff_permits[action.action_id] = self._snapshot.revision
            return status, recorded

    def with_current_restore_risk(
        self, action: Action, expected_revision: int, selected: SelectedMockScope,
        held_reading: CorrelatedMockReadback | None,
        callback: Callable[[Snapshot, Reservation, Action], AdmittedEvent | None],
        fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        """Use the same injected mock endpoint, after fresh under-lock held-state validation."""
        with self._lock:
            state = self._snapshot
            permit = self._restore_handoff_permits.get(action.action_id)
            if (permit is None or permit != expected_revision or state.revision != permit
                    or not self._lineage_valid(state) or not self._current_owner(state, action)
                    or not self._current_fixture_bytes()):
                return Result.DENIED, None
            row = next((known for known in state.rows if known.action == action), None)
            if row is None or row.restore is None or row.restore.phase is not RestorePhase.RISK:
                return Result.DENIED, None
            # This one volatile attempt cannot be retried after failed validation.
            del self._restore_handoff_permits[action.action_id]
            saved = row.restore
            if (saved.marked is None or not self._restore_current(row, selected, held_reading)
                    or held_reading is None or held_reading.observed.seconds <= saved.marked.now.seconds):
                return Result.DENIED, None
            try:
                event = callback(state, row, saved.action)
            except Exception:
                return Result.UNKNOWN, None
            if (
                type(event) is not AdmittedEvent or event.action != saved.action
                or not binding_matches(event.binding, saved.binding) or event.marker_revision != expected_revision
                or type(event.sequence) is not int or not held_reading.sequence < event.sequence <= MAX_MOCK_EVENT_SEQ
                or type(event.admission_id) is not str or not 1 <= len(event.admission_id) <= 128
                or not sample_fresh(event.observed, 0, selected.now) or not self._selected_event(event)
                or event.admission_id in self._admission_ids(state)
            ):
                return Result.UNKNOWN, None
            admitted = replace(row, restore=replace(saved, phase=RestorePhase.ADMITTED, event=event))
            status, result = self._commit_row(state, row, admitted, Result.RESTORE_ADMITTED, fault)
            return (Result.UNKNOWN, None) if status is Result.BEFORE_COMMIT_FAILURE else (status, result)

    def settle_restore(
        self, action: Action, expected_revision: int, selected: SelectedMockScope,
        reading: CorrelatedMockReadback | None, fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        """Clear only the exact active fence and keep all consumed keys as tombstones."""
        with self._lock:
            state = self._snapshot
            if not self._lineage_valid(state) or state.revision != expected_revision:
                return Result.DENIED, None
            row = next((known for known in state.rows if known.action == action), None)
            if row is None or row.restore is None or row.restore.phase is RestorePhase.PREPARED:
                return Result.DENIED, None
            saved = row.restore
            if saved.phase in (RestorePhase.RELEASED, RestorePhase.UNRESOLVED):
                return Result.EXISTING, row
            event = saved.event
            restored = (
                saved.phase is RestorePhase.ADMITTED and event is not None
                and self._current_owner(state, action) and self._scope_valid(saved.action, selected)
                and self._selected(self._authority.scopes, selected)
                and binding_matches(saved.binding, selected.binding) and saved.marked is not None
                and saved.marked.limits == selected.limits
                and type(reading) is CorrelatedMockReadback and reading.independently_observed is True
                and self._selected_reading(event, reading) and self._value_links_to_event(event, reading, selected.limits)
                and sample_fresh(event.observed, MAX_MOCK_EVIDENCE_AGE_S, selected.now)
                and sample_fresh(reading.observed, MAX_MOCK_EVIDENCE_AGE_S, selected.now)
            )
            outcome = replace(row, restore=replace(
                saved, phase=RestorePhase.RELEASED if restored else RestorePhase.UNRESOLVED,
                released_reading=reading if restored else None,
            ))
            next_snapshot = replace(
                state, revision=state.revision + 1, rows=tuple(outcome if known is row else known for known in state.rows),
                in_flight=(state.in_flight - {action.owner.resource}) if restored else state.in_flight,
            )
            error = self._save(state, next_snapshot, fault)
            if error is not Result.BEFORE_COMMIT_FAILURE:
                self._restore_handoff_permits.pop(action.action_id, None)
            return ((error, None) if error is not None else
                    (Result.RELEASED if restored else Result.RESTORE_UNRESOLVED, outcome))

    def record_outcome(
        self, action: Action, expected_revision: int, proof: Readback | None,
        fault: Fault = Fault.NONE,
    ) -> tuple[Result, Reservation | None]:
        """Withhold confirmation until durable action-correlated admission exists.

        A typed-looking readback is not tied to an actual admitted event
        or trusted bounded clock in this tranche, even after a fake handoff.
        Keep the proof parameter so callers can exercise the fail-closed seam.
        """
        del proof
        with self._lock:
            state = self._snapshot
            if not self._lineage_valid(state):
                return Result.DENIED, None
            previous = next((row for row in state.rows if row.action == action), None)
            if previous is None or previous.phase is Phase.PREPARED:
                return Result.DENIED, None
            if previous.phase not in (Phase.DISPATCH_RISK, Phase.ADMITTED):
                return Result.EXISTING, previous
            if expected_revision != state.revision:
                return Result.DENIED, None
            committed = self._commit_row(
                state, previous, replace(previous, phase=Phase.UNRESOLVED), Result.UNRESOLVED, fault,
            )
            if committed[0] is not Result.BEFORE_COMMIT_FAILURE:
                self._handoff_permits.pop(action.action_id, None)
            return committed

    def read_exact(self, action: Action) -> Reservation | None:
        """Reread known durable lineage only, never treat a row as a send permit."""
        with self._lock:
            state = self._snapshot
            if not self._lineage_valid(state) or not self._current_fixture_bytes():
                return None
            return next((row for row in state.rows if row.action == action), None)
