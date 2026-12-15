"""Synthetic-only NC0 backend authorization-independent evidence."""

from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml.engine.native_backend_contract import (
    BackendEvidence,
    Pairing,
    Readback,
    ReadbackOrigin,
    ReadbackVerdict,
    RestoreVerdict,
    ScalarRestoreEvidence,
    Writers,
    assess_mock_readback,
    assess_mock_restore,
    matches_mock_backend,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import BindingSnapshot
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    EndpointRef,
    Fence,
    MonotonicStamp,
    Quantity,
    QuantityLimits,
    ResourceKey,
    Role,
    Unit,
)

RESOURCE = ResourceKey("home", "heat-pump", "lwt")
ENDPOINT = EndpointRef("fake", "registry", "entry", "device", "channel", Role.LWT_OFFSET)
SELECTED = BindingSnapshot(RESOURCE, ENDPOINT, Fence("fixture", 2, 3), "a" * 64, 5)
OTHER = replace(SELECTED, resource=replace(RESOURCE, installation_id="other"))
NOW = MonotonicStamp("fixture", 100)
ISSUED = MonotonicStamp("fixture", 90)
OBSERVED = MonotonicStamp("fixture", 99)
INITIAL = Quantity(0, Unit.KELVIN_DELTA)
TARGET = Quantity(1, Unit.KELVIN_DELTA)
LIMITS = QuantityLimits(Unit.KELVIN_DELTA, -5, 5, 1)
BACKEND = BackendEvidence(
    SELECTED, LIMITS, OBSERVED, Pairing.MOCK_CORROBORATED, Writers.MOCK_EXCLUSIVE
)
READBACK = Readback(SELECTED, "action", OBSERVED, TARGET, ReadbackOrigin.MOCK_INDEPENDENT, 10)
HOLD = ScalarRestoreEvidence(INITIAL, TARGET, "action", ISSUED, 9, SELECTED)


@pytest.mark.parametrize("writers", list(Writers))
def test_backend_requires_explicit_exclusivity(writers):
    result = matches_mock_backend(
        SELECTED, replace(BACKEND, writers=writers), TARGET, now=NOW, max_age_s=20
    )
    assert result is (writers is Writers.MOCK_EXCLUSIVE)


@pytest.mark.parametrize(
    ("evidence", "value"),
    [
        (None, TARGET),
        (replace(BACKEND, pairing=Pairing.UNKNOWN), TARGET),
        (replace(BACKEND, binding=OTHER), TARGET),
        (
            replace(
                BACKEND, binding=replace(SELECTED, endpoint=replace(ENDPOINT, channel="alias"))
            ),
            TARGET,
        ),
        (
            replace(
                BACKEND, binding=replace(SELECTED, fence=replace(SELECTED.fence, owner_revision=4))
            ),
            TARGET,
        ),
        (replace(BACKEND, observed=MonotonicStamp("old", 99)), TARGET),
        (replace(BACKEND, observed=MonotonicStamp("fixture", 101)), TARGET),
        (replace(BACKEND, observed=MonotonicStamp("fixture", 79)), TARGET),
        (BACKEND, Quantity(1, Unit.CELSIUS)),
        (BACKEND, Quantity(0.5, Unit.KELVIN_DELTA)),
        (BACKEND, Quantity(6, Unit.KELVIN_DELTA)),
    ],
)
def test_backend_rejects_unqualified_selection(evidence, value):
    assert not matches_mock_backend(SELECTED, evidence, value, now=NOW, max_age_s=20)


@pytest.mark.parametrize("origin", list(ReadbackOrigin))
def test_only_independent_readback_can_corroborate(origin):
    result = assess_mock_readback(
        SELECTED,
        BACKEND,
        TARGET,
        "action",
        ISSUED,
        9,
        replace(READBACK, origin=origin),
        now=NOW,
        max_age_s=20,
    )
    expected = (
        ReadbackVerdict.MOCK_CORROBORATED
        if origin is ReadbackOrigin.MOCK_INDEPENDENT
        else ReadbackVerdict.UNKNOWN
    )
    assert result is expected


@pytest.mark.parametrize(
    "reading",
    [
        None,
        replace(READBACK, binding=OTHER),
        replace(READBACK, binding=replace(SELECTED, source_revision=6)),
        replace(READBACK, action_id="different"),
        replace(READBACK, action_id=True),
        replace(READBACK, observed=ISSUED),
        replace(READBACK, observed=MonotonicStamp("old", 99)),
        replace(READBACK, observed=MonotonicStamp("fixture", 101)),
        replace(READBACK, observed=MonotonicStamp("fixture", 79)),
        replace(READBACK, sequence=9),
        replace(READBACK, sequence=True),
        replace(READBACK, sequence=2**63),
        replace(READBACK, value=Quantity(1, Unit.CELSIUS)),
    ],
)
def test_readback_rejects_mismatched_correlation(reading):
    assert (
        assess_mock_readback(
            SELECTED,
            BACKEND,
            TARGET,
            "action",
            ISSUED,
            9,
            reading,
            now=NOW,
            max_age_s=20,
        )
        is ReadbackVerdict.UNKNOWN
    )


@pytest.mark.parametrize(
    ("action_id", "issued", "baseline"),
    [
        ("", ISSUED, 9),
        ("x" * 129, ISSUED, 9),
        (True, ISSUED, 9),
        ("action", MonotonicStamp("old", 90), 9),
        ("action", ISSUED, True),
    ],
)
def test_readback_rejects_malformed_action_evidence(action_id, issued, baseline):
    assert (
        assess_mock_readback(
            SELECTED,
            BACKEND,
            TARGET,
            action_id,
            issued,
            baseline,
            READBACK,
            now=NOW,
            max_age_s=20,
        )
        is ReadbackVerdict.UNKNOWN
    )


def test_independent_wrong_scalar_stays_mismatch():
    assert (
        assess_mock_readback(
            SELECTED,
            BACKEND,
            TARGET,
            "action",
            ISSUED,
            9,
            replace(READBACK, value=INITIAL),
            now=NOW,
            max_age_s=20,
        )
        is ReadbackVerdict.MISMATCH
    )


def test_restore_candidate_requires_held_readback():
    assert (
        assess_mock_restore(SELECTED, BACKEND, HOLD, READBACK, now=NOW, max_age_s=20)
        is RestoreVerdict.MOCK_RESTORE_CANDIDATE
    )


def test_same_value_manual_takeover_vetoes_restore():
    assert (
        assess_mock_restore(
            SELECTED,
            replace(BACKEND, writers=Writers.EXTERNAL_OWNER),
            HOLD,
            READBACK,
            now=NOW,
            max_age_s=20,
        )
        is RestoreVerdict.PRESERVE_EXTERNAL
    )


@pytest.mark.parametrize(
    ("backend", "hold", "reading"),
    [
        (None, HOLD, READBACK),
        (replace(BACKEND, binding=OTHER), HOLD, READBACK),
        (
            replace(
                BACKEND, writers=Writers.EXTERNAL_OWNER, observed=MonotonicStamp("fixture", 79)
            ),
            HOLD,
            READBACK,
        ),
        (replace(BACKEND, writers=Writers.LEGACY_UNRESOLVED), HOLD, READBACK),
        (BACKEND, None, READBACK),
        (
            BACKEND,
            replace(
                HOLD, binding=replace(SELECTED, fence=replace(SELECTED.fence, owner_revision=2))
            ),
            READBACK,
        ),
        (BACKEND, replace(HOLD, original=TARGET), READBACK),
        (BACKEND, replace(HOLD, original=Quantity(0, Unit.CELSIUS)), READBACK),
        (BACKEND, HOLD, replace(READBACK, value=INITIAL)),
        (BACKEND, HOLD, replace(READBACK, origin=ReadbackOrigin.OPTIMISTIC)),
    ],
)
def test_unresolved_restore_does_not_authorize_an_action(backend, hold, reading):
    assert (
        assess_mock_restore(SELECTED, backend, hold, reading, now=NOW, max_age_s=20)
        is RestoreVerdict.UNRESOLVED
    )
