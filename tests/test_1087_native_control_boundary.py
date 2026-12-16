"""Public-entry tests for pure boundary consistency, never gateway authority."""
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_boundary import (
    AdmissionBoundary,
    BoundaryDisposition,
    BoundaryMarker,
    SelectedBoundaryContext,
    boundary_context_matches,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import (
    BindingSnapshot,
)
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    EndpointRef,
    Fence,
    MonotonicStamp,
    ResourceKey,
    Role,
)

BINDING = BindingSnapshot(
    ResourceKey("test-installation", "test-component", "test-mutex"),
    EndpointRef("fake-backend", "registry", "entry", "device", "channel", Role.LWT_ABSOLUTE),
    Fence("epoch", 2, 4), "f" * 64, 5,
)
NOW = MonotonicStamp("epoch", 12)
RESERVE = SelectedBoundaryContext(
    AdmissionBoundary.RESERVE, "id", "fingerprint", BINDING, 6, 8, MonotonicStamp("epoch", 10), 3,
)
MARK = replace(RESERVE, stage=AdmissionBoundary.MARK)
MARKER = BoundaryMarker("id", "fingerprint", BINDING, 7, MonotonicStamp("epoch", 11))
FINAL = replace(RESERVE, stage=AdmissionBoundary.FINAL, marker=MARKER)
OTHER = replace(BINDING, fence=replace(BINDING.fence, owner_revision=5))
MATCH = BoundaryDisposition.EXACT_CONTEXT_MATCH
NO_MATCH = BoundaryDisposition.INCONSISTENT


@pytest.mark.parametrize("stage", [RESERVE, MARK, FINAL])
def test_exact_stage_context(stage):
    assert boundary_context_matches(stage, replace(stage), NOW) is MATCH


@pytest.mark.parametrize(("selected", "declared"), [
    (RESERVE, MARK),
    (RESERVE, replace(RESERVE, action_id="other")),
    (RESERVE, replace(RESERVE, action_fingerprint="other")),
    (RESERVE, replace(RESERVE, binding=OTHER)),
    (RESERVE, replace(RESERVE, policy_revision=7)),
    (RESERVE, replace(RESERVE, expected_ledger_revision=9)),
    (RESERVE, replace(RESERVE, selected_at=MonotonicStamp("epoch", 11))),
    (RESERVE, replace(RESERVE, expires_after_s=4)),
    (FINAL, replace(FINAL, marker=replace(MARKER, marker_revision=8))),
    (FINAL, replace(FINAL, marker=replace(MARKER, marked_at=NOW))),
])
def test_exact_current_fields_cannot_be_substituted(selected, declared):
    assert boundary_context_matches(selected, declared, NOW) is NO_MATCH
    assert boundary_context_matches(declared, selected, NOW) is NO_MATCH


@pytest.mark.parametrize("item", [
    None,
    replace(RESERVE, stage="reserve"),
    replace(RESERVE, action_id=0),
    replace(RESERVE, action_id="x" * 129),
    replace(RESERVE, action_fingerprint=" bad"),
    replace(RESERVE, binding=replace(BINDING, capability_fingerprint="invalid")),
    replace(RESERVE, policy_revision=True),
    replace(RESERVE, expected_ledger_revision=2**63),
    replace(RESERVE, selected_at=MonotonicStamp("epoch", float("nan"))),
    replace(RESERVE, selected_at=MonotonicStamp("old", 10)),
    replace(RESERVE, expires_after_s=float("inf")),
    replace(RESERVE, expires_after_s=0),
    replace(RESERVE, marker=MARKER),
    replace(MARK, marker=MARKER),
    replace(FINAL, marker=None),
    replace(FINAL, marker=replace(MARKER, action_id=0)),
    replace(FINAL, marker=replace(MARKER, action_id="other")),
    replace(FINAL, marker=replace(MARKER, action_fingerprint=True)),
    replace(FINAL, marker=replace(MARKER, action_fingerprint="other")),
    replace(FINAL, marker=replace(MARKER, binding=OTHER)),
    replace(FINAL, marker=replace(MARKER, marker_revision=True)),
    replace(FINAL, marker=replace(MARKER, marked_at=MonotonicStamp("epoch", 9))),
    replace(FINAL, marker=replace(MARKER, marked_at=MonotonicStamp("epoch", 12.5))),
    replace(FINAL, marker=replace(MARKER, marked_at=MonotonicStamp("old", 11))),
])
def test_invalid_context_fails_even_when_both_sides_agree(item):
    assert boundary_context_matches(item, item, NOW) is NO_MATCH
    assert boundary_context_matches(RESERVE, item, NOW) is NO_MATCH


@pytest.mark.parametrize("now", [
    None, MonotonicStamp("other", 12), MonotonicStamp("epoch", False),
    MonotonicStamp("epoch", 9), MonotonicStamp("epoch", 13), MonotonicStamp("epoch", 2**63),
])
def test_wrong_clock_or_exact_expiry_denied(now):
    assert boundary_context_matches(FINAL, FINAL, now) is NO_MATCH


def test_zero_age_and_exact_number_equivalence():
    instant = replace(FINAL, marker=replace(MARKER, marked_at=MonotonicStamp("epoch", 10)))
    declaration = replace(
        instant, selected_at=MonotonicStamp("epoch", 10.0), expires_after_s=3.0,
        marker=replace(MARKER, marked_at=MonotonicStamp("epoch", 10.0)),
    )
    assert boundary_context_matches(instant, declaration, MonotonicStamp("epoch", 10)) is MATCH
