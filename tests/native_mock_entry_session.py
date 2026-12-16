"""One offline owner per selected mock resource. No production config or services."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import ConfiguredMode
from custom_components.daikin_cycle_ml.engine.native_control_entry_scope import (
    EntryScope,
    EntryScopeObservation,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    BindingSnapshot,
    binding_matches,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    ResourceKey,
    _header_counter,
    _identifier,
)
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import GatewayStatus, MockRequest
from tests.native_mock_gateway_async import MockApplyOnceRequest
from tests.native_mock_journal_file import ROWS_LIMIT
from tests.native_mock_prepared_async import DetachedPrepared
from tests.native_mock_selected_gateway import SelectedMockRoute, run_selected_mock_gateway


@dataclass(frozen=True, slots=True)
class MockEntryPolicy:
    entry_id: str
    binding: BindingSnapshot
    revision: int
    mode: ConfiguredMode = ConfiguredMode.OFF
    schema_version: int = 1


@dataclass(frozen=True, slots=True)
class _Owner:
    policy: MockEntryPolicy
    journal: DetachedPrepared
    source: EndpointJournalSource


class MockEntrySession:
    """Loop-local fixture for a fixed generation. A pause permanently retires it.

    A binding is independently selected by the test. The session owns no journal
    bytes and cannot migrate, replace, unlock or resume an unresolved owner.
    """

    def __init__(self) -> None:
        self._owners: dict[ResourceKey, _Owner] = {}
        self._paused = False

    def attach(
        self, entry_id: str, policy: MockEntryPolicy | None, journal: DetachedPrepared,
        source: EndpointJournalSource,
    ) -> bool:
        if (
            self._paused or len(self._owners) >= ROWS_LIMIT or type(policy) is not MockEntryPolicy
            or type(policy.schema_version) is not int or policy.schema_version != 1
            or not _identifier(entry_id, 128) or type(policy.entry_id) is not str
            or policy.entry_id != entry_id or not _header_counter(policy.revision)
            or type(policy.mode) is not ConfiguredMode
            or policy.mode not in (ConfiguredMode.ASK, ConfiguredMode.ACT)
            or type(source) is not EndpointJournalSource or not journal.owns_source(source)
            or not binding_matches(source.endpoint.binding, policy.binding)
            or policy.binding.resource in self._owners or journal.busy
        ):
            return False
        state = journal.snapshot()
        if state is None or not state.lineage_known or not state.retention_complete or state.in_flight:
            return False
        matches = [owner for owner in state.current_owners if owner.resource == policy.binding.resource]
        if len(matches) != 1 or matches[0].fence != policy.binding.fence:
            return False
        self._owners[policy.binding.resource] = _Owner(policy, journal, source)
        return True

    def retire(self, entry_id: str) -> None:
        """Keep the resource occupied even after the journal is fenced."""
        if not _identifier(entry_id, 128):
            return
        for owner in self._owners.values():
            if owner.policy.entry_id == entry_id:
                owner.journal.fence()

    def pause(self) -> None:
        self._paused = True
        for owner in self._owners.values():
            owner.journal.fence()

    def status(self, entry_id: str) -> dict[str, int | bool]:
        """Only coarse counts. A missing live view cannot establish release."""
        states = [(resource, owner.journal.snapshot()) for resource, owner in self._owners.items()
                  if _identifier(entry_id, 128) and owner.policy.entry_id == entry_id]
        return {
            "schema_version": 1, "paused": self._paused,
            "unknown": sum(state is None for _, state in states) if states else 1,
            "pending": sum(key in state.in_flight for key, state in states if state is not None),
        }

    async def run(
        self, entry_id: str, binding: BindingSnapshot, request: MockRequest | MockApplyOnceRequest,
        select: Callable[[], SelectedMockRoute | None],
    ) -> GatewayStatus:
        if self._paused or not _identifier(entry_id, 128) or not binding_matches(binding, binding):
            return GatewayStatus.DENIED
        owner = self._owners.get(binding.resource)
        if owner is None or owner.policy.entry_id != entry_id or owner.policy.binding != binding:
            return GatewayStatus.DENIED

        def current() -> SelectedMockRoute | None:
            route = select()
            if (
                self._paused or type(route) is not SelectedMockRoute
                or type(route.entry) is not EntryScopeObservation
                or type(route.entry.scope) is not EntryScope
                or route.entry.scope.configured_mode is not owner.policy.mode
                or route.entry.scope.policy_revision != owner.policy.revision
            ):
                return None
            return route

        return await run_selected_mock_gateway(request, owner.journal, current, owner.source)
