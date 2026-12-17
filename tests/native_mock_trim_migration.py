"""NC1 single-resource rehearsal. Only temporary SQLite and synthetic owners.

The fake configuration store and the phase log deliberately commit separately.
An interrupted pending operation can only be reconciled, never dispatched twice.
No HA object, actuator, service, production schema or deletion API is involved.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, field
from enum import Enum
from hashlib import sha256
from pathlib import Path

from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import ConfiguredMode
from custom_components.daikin_cycle_ml.engine.native_trim_preferences import (
    TrimPreview,
    TrimSelection,
    TrimSource,
    preview_trim,
)


class Interrupted(Exception):
    """Simulated process loss."""


class Unverified(Exception):
    """No usable record. Keep the simulated native writer fenced."""


def _encode(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, frozenset):
        return sorted(value)
    raise TypeError(type(value).__name__)


def _json(data):
    return json.dumps(data, sort_keys=True, allow_nan=False, default=_encode, separators=(",", ":"))


@dataclass(frozen=True)
class Backup:
    body: str = field(repr=False)
    digest: str

    @classmethod
    def capture(cls, source: TrimSource, selection: TrimSelection, original: dict) -> Backup:
        preview = preview_trim((source,), selection)
        if (not isinstance(preview, TrimPreview) or not original.get("id")
                or original.keys() - {"id", "alias", "description", "use_blueprint"}
                or _json(original.get("use_blueprint")) != _json({"path": source.path, "input": source.inputs})):
            raise Unverified
        body = _json({"schema": 1, "original": original, "artifact": source.blueprint.decode(),
                      "shadow": asdict(preview)})
        return cls(body, sha256(body.encode()).hexdigest())


@dataclass
class FakeOwners:
    """Independent observations. The simulated world survives a rehearsal restart."""

    original: str | None
    enabled: bool
    native: str = "off"
    qualified: bool = False
    continuity: bool = False
    can_disable: bool = True
    can_delete: bool = True
    can_recreate: bool = True
    can_enable: bool = True
    managed: bool = True
    references_clear: bool = True
    competing: bool = False
    running: bool = False
    legacy_hold: bool = False
    native_hold: bool = False
    persisted_absent: bool = False
    apply: bool = True
    fenced: bool = True
    calls: list[str] = field(default_factory=list)

    def simulate(self, operation, original, mode):
        self.calls.append(operation)
        if not self.apply:
            return
        if operation == "disable":
            self.enabled = False
        elif operation == "activate":
            self.native = mode
        elif operation == "delete":
            self.original = None
            self.persisted_absent = False
        elif operation == "fence":
            self.native = "off"
        elif operation == "recreate":
            self.original = original
            self.persisted_absent = False
        elif operation == "enable":
            self.enabled = True
        else:
            raise Unverified
        assert not (self.enabled and self.native != "off")


class Rehearsal:
    """Single test owner. Construct a new instance on every restart."""

    def __init__(self, path: Path, backup: Backup, owners: FakeOwners):
        self.path, self.backup, self.owners = path, backup, owners
        body = json.loads(backup.body)
        self.original = _json(body["original"])
        self.was_enabled = body["shadow"]["previously_enabled"]
        self.mode = body["shadow"]["requested_mode"] if self.was_enabled else ConfiguredMode.OFF.value
        if type(body["schema"]) is not int or body["schema"] != 1:
            raise Unverified

    def prepare(self):
        """One synthetic slot per selected physical resource. Never overwrite."""
        if self.owners.original != self.original or self.owners.enabled is not self.was_enabled:
            raise Unverified
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS backup (id INTEGER PRIMARY KEY, body TEXT, tip TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS history (revision INTEGER PRIMARY KEY, phase TEXT, digest TEXT)")
            if db.execute("SELECT COUNT(*) FROM history").fetchone()[0] == 0:
                first = self._link(self.backup.digest, 1, "shadow")
                db.execute("INSERT INTO backup VALUES (1, ?, ?)", (self.backup.body, first))
                db.execute("INSERT INTO history VALUES (1, 'shadow', ?)", (first,))
        return self.history()

    @staticmethod
    def _link(previous, revision, phase):
        return sha256(_json([previous, revision, phase]).encode()).hexdigest()

    def history(self, append=None):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT body, tip FROM backup").fetchall()
            phases = db.execute("SELECT revision, phase, digest FROM history ORDER BY revision").fetchall()
            if (not phases or phases[0][:2] != (1, "shadow") or phases[-1][0] != len(phases)
                    or rows != [(self.backup.body, phases[-1][2])]
                    or sha256(rows[0][0].encode()).hexdigest() != self.backup.digest):
                raise Unverified
            previous = self.backup.digest
            for revision, phase, digest in phases:
                if digest != self._link(previous, revision, phase):
                    raise Unverified
                previous = digest
            if append:
                tip = self._link(previous, len(phases) + 1, append)
                db.execute("INSERT INTO history (phase, digest) VALUES (?, ?)", (append, tip))
                db.execute("UPDATE backup SET tip = ? WHERE id = 1", (tip,))
            return [phase for _, phase, _ in phases]

    def _effect(self, name, cut):
        pending = "pending_" + name
        self.history(pending)
        if cut == "before_" + name:
            raise Interrupted
        self.owners.simulate(name, self.original, self.mode)
        if cut == "after_" + name:
            raise Interrupted
        return pending

    def advance(self, *, rollback=False, cut=None):
        """One durable boundary. No operation on an uncertain or changed owner."""
        w = self.owners
        w.fenced = True
        phases = self.history()
        phase = next(p for p in reversed(phases) if p != "rollback")
        if phase in ("paused", "deferred", "restored"):
            return phase
        if rollback and "rollback" not in phases:
            self.history("rollback")
        rollback = rollback or "rollback" in phases
        if any(type(value) is not bool for key, value in vars(w).items()
               if key not in ("native", "original", "calls")):
            raise Unverified
        intact = w.original == self.original
        absent = w.original is None
        safe = not (w.competing or w.running or w.legacy_hold or w.native_hold)
        eligible = (w.qualified and self.mode in ("advise", "ask", "act", "off")
                    and (self.mode != "act" or w.continuity))
        if rollback and phase == "shadow":
            target = "deferred"
        elif rollback and phase in ("active", "cleanup_pending", "removed", "verify_removed", "disabled"):
            # Never restore over an external edit. Fence our simulated owner first.
            if w.native != "off":
                return self._effect("fence", cut)
            target = "fenced"
        elif phase == "shadow":
            if (not eligible or not safe or not intact or w.native != "off"
                    or w.enabled is not self.was_enabled or (w.enabled and not (w.can_disable and w.can_enable))):
                target = "deferred"
            elif w.enabled:
                return self._effect("disable", cut)
            else:
                target = "disabled"
        elif phase == "pending_disable":
            target = "disabled" if intact and not w.enabled and w.native == "off" else "paused"
        elif phase == "disabled":
            if not (safe and intact and eligible and not w.enabled and w.native == "off"):
                target = "paused"
            elif self.mode == "off":
                target = "active"
            else:
                return self._effect("activate", cut)
        elif phase == "pending_activate":
            target = "active" if safe and intact and eligible and not w.enabled and w.native == self.mode else "paused"
        elif phase == "active":
            if not (safe and intact and eligible and not w.enabled and w.native == self.mode):
                target = "paused"
            elif not (w.managed and w.can_delete and w.can_recreate and w.references_clear
                      and (not self.was_enabled or w.can_enable)):
                target = "cleanup_pending"
            else:
                return self._effect("delete", cut)
        elif phase == "pending_delete":
            target = "verify_removed" if absent else "cleanup_pending"
            if not safe or not eligible or w.enabled or w.native != self.mode or not (intact or absent):
                target = "paused"
        elif phase == "verify_removed":
            if not absent or w.enabled or w.native != self.mode or not safe or not eligible:
                target = "paused"
            elif w.persisted_absent:
                target = "removed"
            else:
                w.fenced = self.mode == "off"
                return phase
        elif phase in ("removed", "cleanup_pending"):
            expected = absent and w.persisted_absent if phase == "removed" else intact
            if expected and not w.enabled and w.native == self.mode and safe and eligible:
                w.fenced = self.mode == "off"
                return phase
            target = "paused"
        elif phase == "pending_fence":
            target = "fenced" if w.native == "off" else "paused"
        elif phase == "fenced":
            if not safe or w.native != "off" or w.enabled:
                target = "paused"
            elif intact:
                target = "original_present"
            # A rollback can fence native ownership while deletion is still
            # in verify_removed, before the forward path records "removed".
            # Recreating still requires independent persisted absence now.
            elif (absent and "verify_removed" in phases and w.managed and w.can_recreate
                  and w.persisted_absent and w.references_clear and (not self.was_enabled or w.can_enable)):
                return self._effect("recreate", cut)
            else:
                target = "paused"
        elif phase == "pending_recreate":
            target = "original_present" if intact and not w.enabled and w.native == "off" else "paused"
        elif phase == "original_present":
            if not (safe and intact and w.native == "off" and not w.enabled):
                target = "paused"
            elif not self.was_enabled:
                target = "restored"
            elif w.can_enable:
                return self._effect("enable", cut)
            else:
                target = "paused"
        elif phase == "pending_enable":
            target = "restored" if safe and intact and w.enabled and w.native == "off" else "paused"
        else:
            raise Unverified
        self.history(target)
        w.fenced = rollback or self.mode == "off" or target not in ("active", "removed", "cleanup_pending", "verify_removed")
        return target
