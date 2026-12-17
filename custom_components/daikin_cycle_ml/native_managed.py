"""Reversible retirement through a configuration owner with atomic conditional edits."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol

from .native_journal import Record, digest, encode
from .native_provider import require


@dataclass(frozen=True)
class Snapshot:
    """One durable, reloaded configuration revision from the installation's owner.

    An absent record needs the owner's tombstone for this exact source.
    A denied removal is final only if the owner guarantees no delayed effect.
    """
    entry: str
    instance: str
    scope: str
    revision: str
    state: str
    config: str
    source: str
    permissions: frozenset[str]
    references: tuple[str, ...] | None
    synchronized: bool
    drained: bool
    refused: bool = False


class ConfigurationOwner(Protocol):
    """The owner compares the entire snapshot atomically and persists before reload.

    It must reject stale or duplicate requests and restore the same HA identity
    disabled. A missing HA state or an administrator HTTP endpoint cannot do this.
    """
    def inspect(self, instance: str) -> Snapshot: ...
    async def compare_and_apply(self, expected: Snapshot, operation: str, original: str, transaction: str) -> None: ...


REMOVE = frozenset({"remove_disabled", "recreate_disabled", "preserve_identity"})


@dataclass(frozen=True)
class Managed:
    owner: ConfigurationOwner
    entry: str
    instance: str
    scope: str
    config: str
    artifact: str

    @property
    def source(self) -> str:
        return digest(encode([self.entry, self.instance, self.scope, self.config, self.artifact]))

    def snapshot(self) -> Snapshot:
        snap = self.owner.inspect(self.instance)
        require((snap.entry, snap.instance, snap.scope, snap.source) ==
                (self.entry, self.instance, self.scope, self.source) and snap.revision
                and snap.synchronized is True and snap.drained is True
                and snap.state in ("enabled", "disabled", "absent")
                and snap.config == ("" if snap.state == "absent" else self.config), "managed_source_changed")
        return snap

    def state(self, instance: str, scope: str) -> str:
        require((self.instance, self.scope) == (instance, scope), "editor_scope_changed")
        return self.snapshot().state

    def pending(self) -> str:
        snap = self.snapshot()
        if snap.refused:
            return "removal_denied"
        if snap.references != ():
            return "references_unresolved"
        if not REMOVE <= snap.permissions:
            return "recreation_unproven"
        return ""

    async def apply(self, operation: str) -> None:
        before = self.snapshot()
        prior, after = {"disable": ("enabled", "disabled"), "enable": ("disabled", "enabled"),
                        "remove_disabled": ("disabled", "absent"),
                        "recreate_disabled": ("absent", "disabled")}[operation]
        require(before.state == prior and operation in before.permissions, "editor_unavailable")
        if operation == "disable":
            require("enable" in before.permissions, "script_recovery_unproven")
        if operation == "remove_disabled":
            require(not self.pending() and self.snapshot() == before, "cleanup_pending")
        if operation == "recreate_disabled":
            require("preserve_identity" in before.permissions, "identity_unproven")
        token = digest(encode([self.source, before.revision, operation]))
        await self.owner.compare_and_apply(before, operation, self.config, token)
        confirmed = self.snapshot()
        require(confirmed.revision != before.revision and confirmed.state == after, "edit_unconfirmed")

    async def edit(self, operation: str, archive: dict[str, Any]) -> None:
        require((archive["entry"], archive["instance"], archive["scope"], encode(archive["original"]),
                 archive["digest"]) == (self.entry, self.instance, self.scope, self.config, self.artifact)
                and archive["enabled"] is True, "archive_changed")
        await self.apply(operation)

    @classmethod
    def trim(cls, owner: ConfigurationOwner, row: Record) -> Managed:
        data = json.loads(row.original)
        return cls(owner, row.entry, data["entity"], digest(row.original), encode(data["config"]),
                   digest(data["artifact"]))

    def removable(self, row: Record) -> bool:
        return (self == self.trim(self.owner, row) and not row.command and row.phase in ("active", "deleting")
                and self.snapshot().state == "disabled" and not self.pending())

    def absent(self, row: Record) -> bool:
        return self == self.trim(self.owner, row) and self.snapshot().state == "absent"

    async def remove_disabled(self, row: Record) -> None:
        require(row.phase == "deleting" and self.removable(row), "cleanup_pending")
        await self.apply("remove_disabled")

    async def recreate_disabled(self, row: Record) -> None:
        require(row.phase == "recreating" and not row.command and self.absent(row), "recreation_unproven")
        await self.apply("recreate_disabled")
