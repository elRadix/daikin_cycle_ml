"""One-owner temporary file backing for the existing NC0 mock journal tests only."""

from __future__ import annotations

import fcntl
import json
import math
import os
from dataclasses import fields, is_dataclass
from enum import Enum
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import UnionType
from typing import Any, BinaryIO, Self, cast, get_args, get_origin, get_type_hints

from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    BindingSnapshot, EndpointRef, Fence, MonotonicStamp, Quantity, QuantityLimits, ResourceKey, Role, Unit,
)
from tests.native_mock_journal import (
    ActClaimKey, ActSelection, Action, AdmittedEvent, CorrelatedMockReadback, FakeReservationStore,
    Fault, Owner, PersistStatus, Phase, Reservation, RestorePhase, RestorePrepared, RestoreRequest,
    SelectedMockScope, SelectedRestore, Snapshot,
)

SIZE_LIMIT = 256 * 1024
ROWS_LIMIT = 64
INITIALIZED = b"nc0-mock-journal-v1\n"


class FixtureUnavailable(ValueError):
    """Known missing, corrupt, busy, or unsafe fixture; not a new empty journal."""


# No imports, constructors or type identities are chosen by file content.
_ALLOWED = (
    ActClaimKey, ActSelection, Action, AdmittedEvent, BindingSnapshot, CorrelatedMockReadback, EndpointRef,
    Fence, MonotonicStamp, Owner, Phase, Quantity, QuantityLimits, Reservation, ResourceKey, RestorePhase,
    RestorePrepared, RestoreRequest, Role, SelectedMockScope, SelectedRestore, Snapshot, Unit,
)
_HINTS = {cls: get_type_hints(cls) for cls in _ALLOWED if is_dataclass(cls)}


def _encode(value: Any) -> Any:
    cls = type(value)
    if cls in _HINTS:
        return {field.name: _encode(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Enum) and cls in _ALLOWED:
        return value.name
    if isinstance(value, tuple):
        return [_encode(item) for item in value]
    if isinstance(value, frozenset):
        return sorted((_encode(item) for item in value), key=_json)
    if value is None or cls in (int, float, str, bool):
        return value
    raise FixtureUnavailable("unknown fixture field")


def _json(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _decode(value: Any, expected: Any) -> Any:
    origin, args = get_origin(expected), get_args(expected)
    if origin is UnionType:
        for option in args:
            try:
                return _decode(value, option)
            except FixtureUnavailable:
                pass
        raise FixtureUnavailable("invalid fixture alternative")
    if origin in (tuple, frozenset):
        if type(value) is not list or len(value) > 2 * ROWS_LIMIT:
            raise FixtureUnavailable("invalid fixture collection")
        items = [_decode(item, args[0]) for item in value]
        if origin is frozenset:
            unique = frozenset(items)
            if len(unique) != len(items):
                raise FixtureUnavailable("duplicate fixture claim")
            return unique
        return tuple(items)
    if expected in _HINTS:
        hints = _HINTS[expected]
        if type(value) is not dict or set(value) != set(hints):
            raise FixtureUnavailable("invalid fixture record")
        return expected(**{field: _decode(value[field], annotation) for field, annotation in hints.items()})
    if type(expected) is type(Enum) and issubclass(expected, Enum) and expected in _ALLOWED:
        if type(value) is not str or value not in expected.__members__:
            raise FixtureUnavailable("invalid fixture phase")
        return expected[value]
    if type(value) is expected and (
        value is None or type(value) is bool
        or type(value) is str and len(value) <= 512
        or type(value) is int and abs(value) <= 2**63 - 1
        or type(value) is float and math.isfinite(value) and abs(value) <= 2**63 - 1
    ):
        return value
    raise FixtureUnavailable("invalid fixture value")


def _validate(snapshot: Snapshot) -> None:
    if (
        not 0 <= snapshot.revision <= 2**63 - 1 or not 1 <= snapshot.capacity <= ROWS_LIMIT
        or not len(snapshot.current_owners) <= ROWS_LIMIT
        or not FakeReservationStore._lineage_valid(snapshot)
    ):
        raise FixtureUnavailable("unknown fixture lineage")


def _pack(snapshot: Snapshot) -> bytes:
    _validate(snapshot)
    payload = _encode(snapshot)
    # Round-trip shape validation, not just validation of the assembled row indexes.
    _decode(payload, Snapshot)
    blob = _json({"version": 1, "sha256": sha256(_json(payload)).hexdigest(), "snapshot": payload})
    if len(blob) > SIZE_LIMIT:
        raise FixtureUnavailable("fixture exceeds byte bound")
    return blob


def _unpack(blob: bytes) -> Snapshot:
    if len(blob) > SIZE_LIMIT:
        raise FixtureUnavailable("fixture exceeds byte bound")
    try:
        envelope = json.loads(blob)
        if type(envelope) is not dict or set(envelope) != {"version", "sha256", "snapshot"} or envelope["version"] != 1:
            raise FixtureUnavailable("unknown fixture format")
        snapshot = _decode(envelope["snapshot"], Snapshot)
        if _pack(snapshot) != blob:
            raise FixtureUnavailable("corrupt or noncanonical fixture")
    except (UnicodeError, RecursionError, TypeError, ValueError) as err:
        raise FixtureUnavailable("invalid fixture bytes") from err
    return cast(Snapshot, snapshot)


class SnapshotFile:
    """Lifetime-exclusive cooperative fixture lease, no production process guarantee."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._closed = False
        self._poisoned = False
        self._lease: BinaryIO = (directory / "mock-journal.lock").open("a+b")
        try:
            fcntl.flock(self._lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as err:
            self._lease.close()
            raise FixtureUnavailable("fixture already has a writer") from err

    @property
    def path(self) -> Path:
        return self.directory / "mock-journal.json"

    @property
    def _initialized(self) -> Path:
        return self.directory / "mock-journal.initialized"

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._lease.close()

    @classmethod
    def create_pristine(cls, directory: Path, base: Snapshot) -> Self:
        store = cls(directory)
        try:
            if base.revision != 0 or base.rows or store.path.exists():
                raise FixtureUnavailable("pristine fixture requires an unused slot")
            payload = _pack(base)
            with store._initialized.open("xb") as sentinel:
                sentinel.write(INITIALIZED)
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

    def _has_origin(self) -> bool:
        with self._initialized.open("rb") as sentinel:
            return sentinel.read(len(INITIALIZED) + 1) == INITIALIZED

    def _read(self) -> bytes:
        with self.path.open("rb") as state:
            return state.read(SIZE_LIMIT + 1)

    def current(self, snapshot: Snapshot) -> bool:
        if self._closed or self._poisoned:
            return False
        try:
            if self._has_origin() and self._read() == _pack(snapshot):
                return True
        except (FixtureUnavailable, OSError):
            pass
        self._poisoned = True
        return False

    def _sync_dir(self) -> None:
        fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _replace(self, blob: bytes, fault: Fault) -> PersistStatus:
        attempted = False
        path: Path | None = None
        try:
            with NamedTemporaryFile(dir=self.directory, prefix=".mock-journal-", delete=False) as out:
                path = Path(out.name)
                out.write(blob)
                out.flush()
                os.fsync(out.fileno())
            if fault is Fault.BEFORE_COMMIT:
                return PersistStatus.REFUSED_BEFORE_COMMIT
            attempted = True
            os.replace(path, self.path)
            self._sync_dir()
            return PersistStatus.COMMITTED_ACK_LOST if fault is Fault.LOSE_ACK else PersistStatus.COMMITTED
        except OSError:
            self._poisoned = attempted
            return PersistStatus.UNKNOWN if attempted else PersistStatus.REFUSED_BEFORE_COMMIT
        finally:
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    self._poisoned = True

    def save(self, before: Snapshot, after: Snapshot, fault: Fault) -> PersistStatus:
        if not self.current(before) or after.revision != before.revision + 1:
            return PersistStatus.UNKNOWN
        try:
            blob = _pack(after)
        except (FixtureUnavailable, ValueError, TypeError):
            return PersistStatus.REFUSED_BEFORE_COMMIT
        return self._replace(blob, fault)
