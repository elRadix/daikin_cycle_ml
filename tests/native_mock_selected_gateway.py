"""One offline entry point. The caller cannot supply a service, endpoint or payload."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    MockWriterCapture,
    MockWriterCatalogue,
    Writers,
    derive_mock_writers,
)
from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import (
    ConfiguredMode,
    SelectedDecisionFacts,
)
from custom_components.daikin_cycle_ml.engine.native_control_contracts import (
    BindingSnapshot,
    Role,
    binding_matches,
)
from custom_components.daikin_cycle_ml.engine.native_control_entry_scope import (
    EntryScope,
    EntryScopeObservation,
    EntryScopeStatus,
    GlobalPauseObservation,
    entry_scope_status,
)
from tests.native_mock_endpoint import IndependentMockEndpoint
from tests.native_mock_endpoint_journal import EndpointJournalSource
from tests.native_mock_gateway import (
    GatewayStatus,
    MockActBudget,
    MockRequest,
    MockSelectedContext,
    _current_selected,
    _trim_channel,
    _mock_scope,
    _protected_reserve_matches,
)
from tests.native_mock_gateway_async import (
    MockApplyOnceContext,
    MockApplyOnceRequest,
    run_detached_mock_act,
    run_detached_mock_apply_once,
    run_detached_mock_gateway,
    select_mock_apply_once,
)
from tests.native_mock_journal import MAX_MOCK_EVIDENCE_AGE_S, Action
from tests.native_mock_prepared_async import DetachedPrepared


@dataclass(frozen=True, slots=True)
class SelectedMockRoute:
    """Server-side fixture facts. Missing entry or pause evidence vetoes every mode."""

    binding: BindingSnapshot
    current: MockSelectedContext | MockApplyOnceContext
    budget: MockActBudget
    catalogue: MockWriterCatalogue | None
    captures: tuple[MockWriterCapture, ...]
    pause_revision: int
    max_age_s: int
    entry: EntryScopeObservation | None = None
    pause: GlobalPauseObservation | None = None


def _eligible(
    request: MockRequest | MockApplyOnceRequest, route: SelectedMockRoute | None,
    binding: BindingSnapshot, revision: int,
) -> MockSelectedContext | MockApplyOnceContext | None:
    if type(route) is not SelectedMockRoute or not binding_matches(binding, route.binding):
        return None
    current = route.current
    once = type(request) is MockApplyOnceRequest
    if once != (type(current) is MockApplyOnceContext):
        return None
    common = current.common if type(current) is MockApplyOnceContext else current
    if type(common) is not MockSelectedContext or type(common.facts) is not SelectedDecisionFacts:
        return None
    facts = common.facts
    act = facts.configured_mode is ConfiguredMode.ACT
    if (
        facts.configured_mode not in (ConfiguredMode.ASK, ConfiguredMode.ACT)
        or (facts.feature == "damped_lwt_comfort_trim" and not _trim_channel(binding, facts.feature))
        or (binding.endpoint.role is not (Role.LWT_ABSOLUTE if act else Role.DHW_TARGET)
            and (once or not _trim_channel(binding, facts.feature)))
        or type(route.max_age_s) is not int or not 0 < route.max_age_s <= MAX_MOCK_EVIDENCE_AGE_S
        or entry_scope_status(
            EntryScope(binding, facts.policy_revision, facts.configured_mode), route.entry, route.pause,
            selected_pause_revision=route.pause_revision, now=common.now,
            entry_max_age_s=route.max_age_s, pause_max_age_s=route.max_age_s,
        ) is not EntryScopeStatus.CHECK_EXISTING_POLICY
        or derive_mock_writers(binding, facts.policy_revision, route.catalogue, route.captures,
                               now=common.now, max_age_s=route.max_age_s) is not Writers.MOCK_EXCLUSIVE
        or not _protected_reserve_matches(route.budget, request.action, common)
    ):
        return None
    if type(request) is MockApplyOnceRequest:
        if type(current) is not MockApplyOnceContext or route.budget != current.reserve:
            return None
        if select_mock_apply_once(request, current, revision) is None:
            return None
    elif (type(request) is not MockRequest or not _current_selected(request, common, before_reservation=True, allow_act=act)
          or (act and (common.act_evidence is None or common.act_evidence.budget != route.budget))):
        return None
    return current if binding_matches(binding, _mock_scope(common).binding) else None


async def run_selected_mock_gateway(
    request: MockRequest | MockApplyOnceRequest, journal: DetachedPrepared,
    select: Callable[[], SelectedMockRoute | None], source: EndpointJournalSource,
) -> GatewayStatus:
    """Fail closed before reserve and reselect at MARK and synchronous FINAL."""
    if (type(request) not in (MockRequest, MockApplyOnceRequest) or type(request.action) is not Action
            or type(source) is not EndpointJournalSource or type(source.endpoint) is not IndependentMockEndpoint
            or not journal.owns_source(source) or journal.busy):
        return GatewayStatus.DENIED
    binding = source.endpoint.binding

    def current() -> MockSelectedContext | MockApplyOnceContext | None:
        try:
            route = select()
            state = journal.snapshot()
            if state is None:
                return None
            return _eligible(request, route, binding, state.revision)
        except (ValueError, TypeError, LookupError, OSError, RuntimeError):
            return None

    initial = current()
    if type(request) is MockApplyOnceRequest:
        if type(initial) is not MockApplyOnceContext:
            return GatewayStatus.DENIED

        def manual() -> MockApplyOnceContext | None:
            value = current()
            return value if type(value) is MockApplyOnceContext else None

        return await run_detached_mock_apply_once(request, journal, manual, source)
    if type(request) is not MockRequest or type(initial) is not MockSelectedContext:
        return GatewayStatus.DENIED
    stopped = replace(initial, stopped=True)

    def scoped() -> MockSelectedContext:
        value = current()
        return value if type(value) is MockSelectedContext else stopped

    if initial.facts.configured_mode is ConfiguredMode.ACT:
        return await run_detached_mock_act(request, journal, scoped, source)
    return await run_detached_mock_gateway(
        request, journal, _mock_scope(initial), scoped, source, collect_admission=True,
    )
