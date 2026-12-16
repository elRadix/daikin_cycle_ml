"""Independent test-only selection for the existing absolute-LWT Act guard."""

from __future__ import annotations

from dataclasses import dataclass

from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import ScopedActGrant
from tests.native_mock_gateway import MockRequest, MockSelectedContext, _current_selected
from tests.native_mock_journal import ActEligibility, ActSelection, FixtureEligibility, SelectedMockScope
from tests.native_mock_prepared_plan import act_fixture_eligibility


@dataclass(frozen=True, slots=True)
class DetachedActSelection:
    request: MockRequest
    current: MockSelectedContext
    expected_revision: int


@dataclass(frozen=True, slots=True)
class DetachedActGate:
    eligible: FixtureEligibility
    selected: ActSelection
    scope: SelectedMockScope


def selected_act_gate(
    declared: MockRequest, chosen: DetachedActSelection, revision: int,
) -> DetachedActGate | None:
    """Derive the journal gate only after the existing full independent Act checks."""
    current = chosen.current
    if (
        type(declared) is not MockRequest or chosen.request != declared
        or type(chosen.expected_revision) is not int or chosen.expected_revision != revision
        or type(current) is not MockSelectedContext or type(declared.grant) is not ScopedActGrant
        or type(current.grant) is not ScopedActGrant
        or not _current_selected(declared, current, before_reservation=False, allow_act=True)
        or current.act_evidence is None
    ):
        return None

    exact = current.act_evidence.selection
    eligible = act_fixture_eligibility(declared.action, ActEligibility(exact, revision, current.now))
    if eligible is None:
        return None
    return DetachedActGate(eligible, exact, SelectedMockScope(exact.binding, current.backend.limits, current.now))
