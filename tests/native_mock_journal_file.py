"""One-owner temporary file backing for the existing NC0 mock journal tests only."""

from __future__ import annotations

import fcntl
import json
import math
import os
from dataclasses import dataclass, field, fields, is_dataclass
from enum import Enum
from hashlib import sha256
from pathlib import Path
from threading import Lock
from types import UnionType
from typing import Any, BinaryIO, Self, cast, get_args, get_origin, get_type_hints
from uuid import uuid4

from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    BindingSnapshot,
    EndpointObservationHeader,
    EndpointRef,
    EndpointScalarObservation,
    Fence,
    MonotonicStamp,
    Quantity,
    QuantityLimits,
    RequestedProposalMode,
    ResourceKey,
    Role,
    ScalarSupport,
    SelectedScalarCapability,
    Unit,
    VersionedScalarCapability,
    VersionedScalarProposal,
    binding_matches,
)
from custom_components.daikin_cycle_ml.engine.native_control_journal_contract import (
    JOURNAL_SCHEMA_VERSION,
    CommitDisposition,
    JournalMarker,
    JournalSnapshot,
    ReadDisposition,
    ReadResult,
    read_status,
)
from custom_components.daikin_cycle_ml.storage import native_control_snapshot_io as snapshot_io
from tests.native_mock_apply_once_policy import ApplyOnceKey, ApplyOnceRequest
from tests.native_mock_journal import (
    ActClaimKey,
    Action,
    ActSelection,
    AdmittedEvent,
    ApplyOnceSelection,
    CorrelatedMockReadback,
    FakeReservationStore,
    Fault,
    Owner,
    PersistStatus,
    Phase,
    Reservation,
    RestorePhase,
    RestorePrepared,
    RestoreRequest,
    SelectedMockScope,
    SelectedRestore,
    Snapshot,
)

SIZE_LIMIT = snapshot_io.MAX_SNAPSHOT_BYTES
ROWS_LIMIT = 64
INITIALIZED = b"nc0-mock-journal-v1\n"
_SCOPED_ORIGIN_PREFIX = b"nc0-mock-journal-v2:"
_APPLY_ONCE_ORIGIN_PREFIX = b"nc0-mock-journal-v3:"
_LINEAGE_LEN = 32
_ORIGIN_LIMIT = len(_SCOPED_ORIGIN_PREFIX) + _LINEAGE_LEN + 1
_DATA_NAME = "mock-journal.json"
_ORIGIN_NAME = "mock-journal.initialized"
_LOCK_NAME = "mock-journal.lock"


class FixtureUnavailable(ValueError):
    """Known missing, corrupt, busy, or unsafe fixture; not a new empty journal."""


class _UnsupportedFixtureFormat(FixtureUnavailable):
    """Recognized absence of support for this on-disk fixture version."""


@dataclass(frozen=True, slots=True)
class ScopedEnrollment:
    """The test harness retains this at original enrollment, never at reopen."""

    lineage: str


@dataclass(frozen=True, slots=True)
class PendingAdmission:
    admission_id: str
    sequence: int
    observed: MonotonicStamp


@dataclass(frozen=True, slots=True)
class PendingAskClaim:
    """Persisted mock replay identity; not consent or a live nonce claim."""

    nonce: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class PendingActClaim:
    """Persisted mock replay identity; not an Act grant or a live claim."""

    key: ActClaimKey


@dataclass(frozen=True, slots=True)
class ScopedPendingRow:
    """Read-only held marker/admission facts; never a live attempt or receipt."""

    snapshot: JournalSnapshot
    phase: Phase
    action_fingerprint: str
    owner: Owner
    original: Quantity
    wanted: Quantity
    limits: QuantityLimits
    expires_at: int
    admission: PendingAdmission | None
    claim: PendingAskClaim | PendingActClaim


class AuditReason(Enum):
    """What the stored bytes establish. No state recovers a live permit."""

    PREPARED = "prepared"
    POSSIBLE_SEND = "possible_send"
    AWAITING_READBACK = "awaiting_readback"
    HELD = "held"
    RESTORE_PREPARED = "restore_prepared"
    POSSIBLE_RESTORE = "possible_restore"
    AWAITING_ORIGINAL = "awaiting_original"
    RELEASE_RECORDED = "release_recorded"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True)
class ColdAuditV1:
    """Private evidence for review. Even terminal bytes cannot prove receipt of an ACK."""

    schema_version: int
    audit_utc_s: int
    revision: int
    reason: AuditReason
    row: Reservation = field(repr=False)


_AUDIT_PHASE = {
    Phase.PREPARED: AuditReason.PREPARED,
    Phase.DISPATCH_RISK: AuditReason.POSSIBLE_SEND,
    Phase.ADMITTED: AuditReason.AWAITING_READBACK,
    Phase.CONFIRMED: AuditReason.HELD,
    Phase.UNRESOLVED: AuditReason.UNRESOLVED,
}
_AUDIT_RESTORE = {
    RestorePhase.PREPARED: AuditReason.RESTORE_PREPARED,
    RestorePhase.RISK: AuditReason.POSSIBLE_RESTORE,
    RestorePhase.ADMITTED: AuditReason.AWAITING_ORIGINAL,
    RestorePhase.RELEASED: AuditReason.RELEASE_RECORDED,
    RestorePhase.UNRESOLVED: AuditReason.UNRESOLVED,
}


def _valid_lineage(lineage: object) -> bool:
    return type(lineage) is str and len(lineage) == _LINEAGE_LEN and all(
        char in "0123456789abcdef" for char in lineage
    )


def _origin_bytes(lineage: str | None, *, apply_once: bool = False) -> bytes:
    if lineage is None:
        return INITIALIZED
    prefix = _APPLY_ONCE_ORIGIN_PREFIX if apply_once else _SCOPED_ORIGIN_PREFIX
    return prefix + lineage.encode("ascii") + b"\n"


# No imports, constructors or type identities are chosen by file content.
_ALLOWED = (
    ActClaimKey, ActSelection, Action, AdmittedEvent, ApplyOnceKey, ApplyOnceSelection, BindingSnapshot, CorrelatedMockReadback, EndpointRef,
    Fence, MonotonicStamp, Owner, Phase, Quantity, QuantityLimits, Reservation, ResourceKey, RestorePhase,
    RestorePrepared, RestoreRequest, Role, SelectedMockScope, SelectedRestore, Snapshot, Unit,
    ApplyOnceRequest, VersionedScalarProposal, RequestedProposalMode, VersionedScalarCapability,
    SelectedScalarCapability, ScalarSupport, EndpointScalarObservation, EndpointObservationHeader,
)
_HINTS = {cls: get_type_hints(cls) for cls in _ALLOWED if is_dataclass(cls)}


_V3_FIELDS: dict[type, dict[str, object]] = {
    Action: {"apply_once_key": None},
    Reservation: {"apply_once_selection": None},
    Snapshot: {"apply_once_claims": frozenset()},
}


def _encode(value: Any, *, apply_once: bool = False) -> Any:
    cls = type(value)
    if cls in _HINTS:
        hidden = {} if apply_once else _V3_FIELDS.get(cls, {})
        if any(getattr(value, key) != default for key, default in hidden.items()):
            raise FixtureUnavailable("Apply Once requires scoped fixture version 3")
        return {
            field.name: _encode(getattr(value, field.name), apply_once=apply_once)
            for field in fields(value) if field.name not in hidden
        }
    if isinstance(value, Enum) and cls in _ALLOWED:
        return value.name
    if isinstance(value, tuple):
        return [_encode(item, apply_once=apply_once) for item in value]
    if isinstance(value, frozenset):
        return sorted((_encode(item, apply_once=apply_once) for item in value), key=_json)
    if value is None or cls in (int, float, str, bool):
        return value
    raise FixtureUnavailable("unknown fixture field")


def _json(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _decode(value: Any, expected: Any, *, apply_once: bool = False) -> Any:
    origin, args = get_origin(expected), get_args(expected)
    if origin is UnionType:
        for option in args:
            try:
                return _decode(value, option, apply_once=apply_once)
            except FixtureUnavailable:
                pass
        raise FixtureUnavailable("invalid fixture alternative")
    if origin in (tuple, frozenset):
        if type(value) is not list or len(value) > 2 * ROWS_LIMIT:
            raise FixtureUnavailable("invalid fixture collection")
        items = [_decode(item, args[0], apply_once=apply_once) for item in value]
        if origin is frozenset:
            unique = frozenset(items)
            if len(unique) != len(items):
                raise FixtureUnavailable("duplicate fixture claim")
            return unique
        return tuple(items)
    if expected in _HINTS:
        hidden = {} if apply_once else _V3_FIELDS.get(expected, {})
        hints = {key: annotation for key, annotation in _HINTS[expected].items() if key not in hidden}
        if type(value) is not dict or set(value) != set(hints):
            raise FixtureUnavailable("invalid fixture record")
        return expected(**{
            field: _decode(value[field], annotation, apply_once=apply_once)
            for field, annotation in hints.items()
        })
    if type(expected) is type(Enum) and issubclass(expected, Enum) and expected in _ALLOWED:
        if type(value) is not str or value not in expected.__members__:
            raise FixtureUnavailable("invalid fixture phase")
        return expected[value]
    if type(value) is expected and (
        value is None or type(value) is bool
        or (type(value) is str and len(value) <= 512)
        or (type(value) is int and abs(value) <= 2**63 - 1)
        or (type(value) is float and math.isfinite(value) and abs(value) <= 2**63 - 1)
    ):
        return value
    raise FixtureUnavailable("invalid fixture value")


def _possible_revisions(snapshot: Snapshot) -> bool:
    """Check that the retained transitions fit distinct commits, allowing gaps.

    A mark consumes its recorded revision and admission consumes the very next
    revision. Other owners may advance between reserve, confirmation and restore.
    Bounded interval matching avoids iterating up to an untrusted revision.
    """
    last = snapshot.revision
    slots: list[tuple[int, int]] = []
    for row in snapshot.rows:
        mark = row.marker_revision
        if mark is None:
            slots.append((last, 1))
            continue
        slots.extend(((mark - 1, 1), (mark, mark)))
        if row.admission is not None:
            slots.append((mark + 1, mark + 1))
        saved = row.restore
        if row.phase in (Phase.CONFIRMED, Phase.UNRESOLVED):
            deadline = last if saved is None else saved.authorization.expected_revision
            if type(deadline) is not int:
                return False
            slots.append((deadline, mark + 1 + int(row.admission is not None)))
        if saved is None:
            continue
        prepared = saved.authorization.expected_revision + 1
        slots.append((prepared, prepared))
        if (row.confirmed_at is None or saved.checked_at.seconds <= row.confirmed_at.seconds
                or saved.authorization.scope.limits != row.admission_limits):
            return False
        restored = saved.mark_revision
        if restored is None:
            continue
        if restored <= prepared or saved.marked is None or saved.marked.limits != row.admission_limits:
            return False
        slots.append((restored, restored))
        if saved.event is not None:
            slots.append((restored + 1, restored + 1))
        if saved.phase in (RestorePhase.RELEASED, RestorePhase.UNRESOLVED):
            slots.append((last, restored + 1 + int(saved.event is not None)))

    used: set[int] = set()
    for deadline, first in sorted(slots):
        while first in used:
            first += 1
        if not 1 <= first <= deadline <= last:
            return False
        used.add(first)
    return True


def _validate(snapshot: Snapshot) -> None:
    if (
        not 0 <= snapshot.revision <= 2**63 - 1 or not 1 <= snapshot.capacity <= ROWS_LIMIT
        or not len(snapshot.current_owners) <= ROWS_LIMIT
        or not FakeReservationStore._lineage_valid(snapshot)
        or not _possible_revisions(snapshot)
    ):
        raise FixtureUnavailable("unknown fixture lineage")


def _pack(snapshot: Snapshot, *, lineage: str | None = None, apply_once: bool = False) -> bytes:
    if apply_once and not _valid_lineage(lineage):
        raise FixtureUnavailable("Apply Once requires scoped fixture version 3")
    _validate(snapshot)
    payload = _encode(snapshot, apply_once=apply_once)
    # Round-trip shape validation, not just validation of the assembled row indexes.
    _decode(payload, Snapshot, apply_once=apply_once)
    if lineage is None:
        envelope = {"version": 1, "sha256": sha256(_json(payload)).hexdigest(), "snapshot": payload}
    else:
        if not _valid_lineage(lineage):
            raise FixtureUnavailable("invalid scoped fixture lineage")
        body = {"version": 3 if apply_once else 2, "lineage": lineage, "snapshot": payload}
        envelope = {**body, "sha256": sha256(_json(body)).hexdigest()}
    blob = _json(envelope)
    if len(blob) > SIZE_LIMIT:
        raise FixtureUnavailable("fixture exceeds byte bound")
    return blob


def _unpack_record(blob: bytes, *, allow_apply_once: bool = True) -> tuple[str | None, Snapshot]:
    if len(blob) > SIZE_LIMIT:
        raise FixtureUnavailable("fixture exceeds byte bound")
    try:
        envelope = json.loads(blob)
        if type(envelope) is not dict or type(version := envelope.get("version")) is not int:
            raise FixtureUnavailable("invalid fixture envelope")
        lineage: str | None = None
        keys = {"version", "sha256", "snapshot"}
        if version == 3 and not allow_apply_once:
            raise _UnsupportedFixtureFormat("no scoped read for Apply Once fixtures")
        if version in (2, 3):
            keys.add("lineage")
            lineage = envelope.get("lineage")
            if not _valid_lineage(lineage):
                raise FixtureUnavailable("invalid scoped fixture lineage")
        elif version != 1:
            raise _UnsupportedFixtureFormat("unsupported fixture version")
        if set(envelope) != keys:
            raise FixtureUnavailable("invalid fixture fields")
        snapshot = cast(Snapshot, _decode(envelope["snapshot"], Snapshot, apply_once=version == 3))
        if _pack(snapshot, lineage=lineage, apply_once=version == 3) != blob:
            raise FixtureUnavailable("corrupt or noncanonical fixture")
    except _UnsupportedFixtureFormat:
        raise
    except (UnicodeError, RecursionError, TypeError, ValueError) as err:
        raise FixtureUnavailable("invalid fixture bytes") from err
    return lineage, snapshot


def _unpack(blob: bytes) -> Snapshot:
    lineage, snapshot = _unpack_record(blob)
    if lineage is not None:
        raise _UnsupportedFixtureFormat("scoped fixture has no writer reopen")
    return snapshot


def _cooperative_lock(directory: Path, *, create: bool) -> BinaryIO:
    lock: BinaryIO = (directory / _LOCK_NAME).open("a+b" if create else "rb")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as err:
        lock.close()
        raise FixtureUnavailable("fixture already has a writer") from err
    return lock


class SnapshotFile:
    """Lifetime-exclusive cooperative fixture lease, no production process guarantee."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._lineage: str | None = None
        self._apply_once = False
        self._closed = False
        self._poisoned = False
        self._driver_lock = Lock()
        self._sync_attached = False
        self._detached_driver: object | None = None
        self._saving = False
        self._lease = _cooperative_lock(directory, create=True)

    @property
    def path(self) -> Path:
        return self.directory / _DATA_NAME

    @property
    def _initialized(self) -> Path:
        return self.directory / _ORIGIN_NAME

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def attach_sync(self) -> None:
        with self._driver_lock:
            if self._closed or self._sync_attached or self._detached_driver is not None or self._saving:
                raise FixtureUnavailable("fixture already has a driver or is closed")
            self._sync_attached = True

    def attach_detached(self) -> object:
        with self._driver_lock:
            if self._closed or self._sync_attached or self._detached_driver is not None or self._saving:
                raise FixtureUnavailable("fixture already has a driver or is closed")
            self._detached_driver = object()
            return self._detached_driver

    def _close(self) -> None:
        if self._saving:
            raise FixtureUnavailable("fixture writer is still draining")
        if not self._closed:
            self._closed = True
            self._lease.close()

    def close(self) -> None:
        with self._driver_lock:
            if self._detached_driver is not None:
                raise FixtureUnavailable("detached driver must close its own fixture")
            self._close()

    def close_detached(self, driver: object) -> None:
        with self._driver_lock:
            if self._detached_driver is None or driver is not self._detached_driver:
                raise FixtureUnavailable("fixture driver mismatch")
            self._close()

    @classmethod
    def create_pristine(cls, directory: Path, base: Snapshot) -> Self:
        return cls._create_pristine(directory, base, lineage=None)

    @classmethod
    def enroll_scoped_pristine(cls, directory: Path, base: Snapshot) -> tuple[Self, ScopedEnrollment]:
        enrollment = ScopedEnrollment(uuid4().hex)
        return cls._create_pristine(directory, base, lineage=enrollment.lineage), enrollment

    @classmethod
    def enroll_apply_once_pristine(cls, directory: Path, base: Snapshot) -> tuple[Self, ScopedEnrollment]:
        """Opt into a new scoped v3 fixture; no legacy migration or cold writer."""
        enrollment = ScopedEnrollment(uuid4().hex)
        return cls._create_pristine(directory, base, lineage=enrollment.lineage, apply_once=True), enrollment

    @classmethod
    def _create_pristine(
        cls, directory: Path, base: Snapshot, *, lineage: str | None, apply_once: bool = False,
    ) -> Self:
        store = cls(directory)
        store._lineage = lineage
        store._apply_once = apply_once
        try:
            if base.revision != 0 or base.rows or store.path.exists():
                raise FixtureUnavailable("pristine fixture requires an unused slot")
            payload = _pack(base, lineage=lineage, apply_once=apply_once)
            with store._initialized.open("xb") as sentinel:
                sentinel.write(_origin_bytes(lineage, apply_once=apply_once))
                sentinel.flush()
                os.fsync(sentinel.fileno())
            store._sync_dir()
            if store._replace(payload, Fault.NONE) is not PersistStatus.COMMITTED:
                raise FixtureUnavailable("fixture initialization uncertain")
            return store
        except (FixtureUnavailable, OSError):
            store.close()
            raise

    @classmethod
    def reopen_expected(cls, directory: Path) -> tuple[Self, Snapshot]:
        store = cls(directory)
        try:
            if not store._has_origin():
                raise FixtureUnavailable("fixture origin missing or invalid")
            return store, _unpack(store._read())
        except (FixtureUnavailable, OSError) as err:
            store.close()
            raise FixtureUnavailable("known fixture cannot be reopened") from err

    @staticmethod
    def inspect_audit(
        directory: Path, enrollment: ScopedEnrollment, expected: Action, binding: BindingSnapshot,
        audit_utc_s: int, *, apply_once: ApplyOnceSelection | None = None,
    ) -> ColdAuditV1 | None:
        """Read a scoped V2 or V3 record without opening a writer or adopting its claims.

        The clock dates this inspection only. A matching record, including a
        recorded release, never proves the original worker returned an ACK.
        """
        if (type(enrollment) is not ScopedEnrollment or not _valid_lineage(enrollment.lineage)
                or type(expected) is not Action or type(binding) is not BindingSnapshot
                or type(audit_utc_s) is not int or not 0 <= audit_utc_s <= 2**63 - 1
                or (expected.apply_once_key is None) != (apply_once is None)
                or (apply_once is not None and not FakeReservationStore._apply_once_selection_valid(expected, apply_once))):
            return None
        once = apply_once is not None
        try:
            with _cooperative_lock(directory, create=False):
                origin = snapshot_io.read_capped(directory / _ORIGIN_NAME, _ORIGIN_LIMIT)
                if origin != _origin_bytes(enrollment.lineage, apply_once=once):
                    return None
                blob = snapshot_io.read_capped(directory / _DATA_NAME, SIZE_LIMIT)
                observed, state = _unpack_record(blob, allow_apply_once=once)
                if observed != enrollment.lineage:
                    return None
                row = next((item for item in state.rows if item.action == expected), None)
                if (row is None or row.apply_once_selection != apply_once
                        or not FakeReservationStore._current_owner(state, row.action)):
                    return None
                # Ask PREPARED has no saved binding. Never supply it from the caller.
                if row.marker_scope is not None:
                    recorded = row.marker_scope.binding
                elif row.apply_once_selection is not None:
                    recorded = row.apply_once_selection.binding
                elif row.act_selection is not None:
                    recorded = row.act_selection.binding
                else:
                    return None
                if not binding_matches(recorded, binding):
                    return None
                reason = _AUDIT_PHASE[row.phase] if row.restore is None else _AUDIT_RESTORE[row.restore.phase]
                return ColdAuditV1(1, audit_utc_s, state.revision, reason, row)
        except (FixtureUnavailable, OSError):
            return None

    @staticmethod
    def inspect_scoped(
        directory: Path, enrollment: ScopedEnrollment, resource: ResourceKey, action_id: str,
    ) -> ReadResult:
        """Cold observation only: no store/lease handle, bootstrap, ACK or permit."""
        return SnapshotFile._inspect_scoped(directory, enrollment, resource, action_id, include_pending=False)[0]

    @staticmethod
    def inspect_scoped_pending(
        directory: Path, enrollment: ScopedEnrollment, resource: ResourceKey, action_id: str,
    ) -> ScopedPendingRow | None:
        """Project the exact held row, not enough authority to send or resolve it."""
        return SnapshotFile._inspect_scoped(directory, enrollment, resource, action_id, include_pending=True)[1]

    @staticmethod
    def _inspect_scoped(
        directory: Path, enrollment: ScopedEnrollment, resource: ResourceKey, action_id: str, *, include_pending: bool,
    ) -> tuple[ReadResult, ScopedPendingRow | None]:
        unknown = ReadResult(ReadDisposition.UNKNOWN)
        if (
            type(enrollment) is not ScopedEnrollment or not _valid_lineage(enrollment.lineage)
            or type(resource) is not ResourceKey or type(action_id) is not str
        ):
            return unknown, None
        try:
            with _cooperative_lock(directory, create=False):
                origin = snapshot_io.read_capped(directory / _ORIGIN_NAME, _ORIGIN_LIMIT)
                if origin != _origin_bytes(enrollment.lineage):
                    return unknown, None
                try:
                    blob = snapshot_io.read_capped(directory / _DATA_NAME, SIZE_LIMIT)
                except FileNotFoundError:
                    return ReadResult(ReadDisposition.MISSING), None
                try:
                    observed, snapshot = _unpack_record(blob, allow_apply_once=False)
                except _UnsupportedFixtureFormat:
                    return unknown, None
                except FixtureUnavailable:
                    return ReadResult(ReadDisposition.CORRUPT), None
                if observed is None or origin != _origin_bytes(observed):
                    return unknown, None
                rows = tuple(row for row in snapshot.rows if row.action.action_id == action_id)
                if len(rows) != 1:
                    return unknown, None
                row, = rows
                if (
                    row.action.owner.resource != resource
                    or not FakeReservationStore._current_owner(snapshot, row.action)
                    or row.marker_scope is None or row.marker_revision is None
                ):
                    return unknown, None
                # A scope and marker must be persisted. Do not copy the expected
                # resource, action identity or lineage into a recovered row.
                projection = JournalSnapshot(
                    JOURNAL_SCHEMA_VERSION, observed, snapshot.revision, row.marker_scope.binding,
                    row.action.action_id, JournalMarker(row.marker_revision, row.marker_scope.now),
                )
                result = ReadResult(ReadDisposition.PRESENT, projection)
                if read_status(enrollment.lineage, resource, result) is not ReadDisposition.PRESENT:
                    return unknown, None
                if (
                    not include_pending
                    or row.phase not in (Phase.DISPATCH_RISK, Phase.ADMITTED)
                    or row.restore is not None
                    or row.action.owner.resource not in snapshot.in_flight
                    or not FakeReservationStore._claim_text(row.action.fingerprint)
                    or not FakeReservationStore._claim_text(row.action.owner.principal_scope)
                ):
                    return result, None
                # Select only the recorded exact typed identity in its own
                # replay namespace. The projection is not a new claim/grant.
                nonce, act_key = row.action.nonce, row.action.act_key
                claim: PendingAskClaim | PendingActClaim
                if row.act_selection is None and act_key is None and type(nonce) is str and nonce in snapshot.claims:
                    claim = PendingAskClaim(nonce)
                elif row.act_selection is not None and type(act_key) is ActClaimKey and nonce is None and act_key in snapshot.act_claims:
                    claim = PendingActClaim(act_key)
                else:
                    return result, None
                # Canonical decoding already validated ownership, exact action,
                # marker and any admitted event together, under this read lock.
                event = row.admission
                return result, ScopedPendingRow(
                    projection, row.phase, row.action.fingerprint, row.action.owner,
                    row.restore_original, row.action.wanted, row.marker_scope.limits, row.expires_at,
                    PendingAdmission(event.admission_id, event.sequence, event.observed) if event is not None else None,
                    claim,
                )
        except (FixtureUnavailable, OSError):
            return unknown, None

    def _has_origin(self) -> bool:
        expected = _origin_bytes(self._lineage, apply_once=self._apply_once)
        return snapshot_io.read_capped(self._initialized, len(expected)) == expected

    def _read(self) -> bytes:
        return snapshot_io.read_capped(self.path, SIZE_LIMIT)

    def current(self, snapshot: Snapshot) -> bool:
        return self._current_for(None, snapshot)

    def current_detached(self, driver: object, snapshot: Snapshot) -> bool:
        return driver is not None and self._current_for(driver, snapshot)

    def _current_for(self, driver: object | None, snapshot: Snapshot) -> bool:
        with self._driver_lock:
            if self._detached_driver is not driver or self._saving:
                return False
            self._saving = True
        try:
            return self._current(snapshot)
        finally:
            with self._driver_lock:
                self._saving = False

    def _current(self, snapshot: Snapshot) -> bool:
        if self._closed or self._poisoned:
            return False
        try:
            if self._has_origin() and self._read() == _pack(snapshot, lineage=self._lineage, apply_once=self._apply_once):
                return True
        except (FixtureUnavailable, OSError):
            pass
        self._poisoned = True
        return False

    def _sync_dir(self) -> None:
        snapshot_io.sync_directory(self.directory)

    def _replace(self, blob: bytes, fault: Fault) -> PersistStatus:
        if fault is Fault.BEFORE_COMMIT:
            return PersistStatus.REFUSED_BEFORE_COMMIT
        result = snapshot_io.replace_bytes(self.path, blob)
        if result.disposition is CommitDisposition.UNKNOWN or not result.cleanup_ok:
            self._poisoned = True
        if result.disposition is CommitDisposition.BEFORE_COMMIT_FAILURE:
            return PersistStatus.REFUSED_BEFORE_COMMIT
        if result.disposition is CommitDisposition.UNKNOWN:
            return PersistStatus.UNKNOWN
        return PersistStatus.COMMITTED_ACK_LOST if fault is Fault.LOSE_ACK else PersistStatus.COMMITTED

    def save(self, before: Snapshot, after: Snapshot, fault: Fault) -> PersistStatus:
        return self._save_for(None, before, after, fault)

    def save_detached(self, driver: object, before: Snapshot, after: Snapshot) -> PersistStatus:
        if driver is None:
            return PersistStatus.UNKNOWN
        return self._save_for(driver, before, after, Fault.NONE)

    def _save_for(self, driver: object | None, before: Snapshot, after: Snapshot, fault: Fault) -> PersistStatus:
        with self._driver_lock:
            if self._detached_driver is not driver or self._saving:
                return PersistStatus.UNKNOWN
            self._saving = True
        try:
            return self._save(before, after, fault)
        finally:
            with self._driver_lock:
                self._saving = False

    def _save(self, before: Snapshot, after: Snapshot, fault: Fault) -> PersistStatus:
        if not self._current(before) or after.revision != before.revision + 1:
            return PersistStatus.UNKNOWN
        try:
            blob = _pack(after, lineage=self._lineage, apply_once=self._apply_once)
        except (FixtureUnavailable, ValueError, TypeError):
            return PersistStatus.REFUSED_BEFORE_COMMIT
        return self._replace(blob, fault)
