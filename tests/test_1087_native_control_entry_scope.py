"""Offline restrictions and coarse release inspection, without registration."""

from dataclasses import replace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import ConfiguredMode
from custom_components.daikin_cycle_ml.engine.native_control_entry_scope import (
    EntryScope,
    EntryScopeObservation,
    EntryScopeStatus,
    GlobalPause,
    GlobalPauseObservation,
    HoldInspection,
    entry_scope_status,
    inspect_release,
)
from custom_components.daikin_cycle_ml.engine.native_control_observation import BindingSnapshot
from custom_components.daikin_cycle_ml.engine.native_control_shapes import (
    EndpointRef,
    Fence,
    MonotonicStamp,
    ResourceKey,
    Role,
)

_BINDING = BindingSnapshot(
    ResourceKey("fixture-a", "heater", "lwt"),
    EndpointRef("fake", "registry-a", "entry-a", "device-a", "lwt", Role.LWT_ABSOLUTE),
    Fence("process", 1, 2), "a" * 64, 3,
)
_A = EntryScope(_BINDING, 4, ConfiguredMode.ACT)
_B = replace(_A, binding=replace(
    _BINDING, endpoint=replace(_BINDING.endpoint, config_entry_id="entry-b"),
))
_AT = MonotonicStamp("process", 10)
_NOW = MonotonicStamp("process", 12)
_ENTRY = EntryScopeObservation(_A, _AT)
_RUNNING = GlobalPauseObservation(GlobalPause.RUNNING, 5, _AT)


def _check(
    entry: Any = _ENTRY, pause: Any = _RUNNING, selected: Any = _A,
    **overrides: Any,
) -> EntryScopeStatus:
    options: dict[str, Any] = {
        "selected_pause_revision": 5, "now": _NOW,
        "entry_max_age_s": 2, "pause_max_age_s": 2,
    }
    options.update(overrides)
    return entry_scope_status(selected, entry, pause, **options)


@pytest.mark.parametrize("mode", list(ConfiguredMode))
def test_exact_scope_only_defers_to_existing_policy(mode: ConfiguredMode) -> None:
    scope = replace(_A, configured_mode=mode)
    expected = (
        EntryScopeStatus.OFF if mode is ConfiguredMode.OFF
        else EntryScopeStatus.CHECK_EXISTING_POLICY
    )
    assert _check(replace(_ENTRY, scope=scope), selected=scope) is expected


def test_default_off_is_entry_local_and_global_pause_vetoes_both() -> None:
    entry_b = replace(_ENTRY, scope=_B)
    assert _check(None) is EntryScopeStatus.OFF
    assert _check(entry_b, selected=_B) is EntryScopeStatus.CHECK_EXISTING_POLICY
    assert _check(entry_b) is EntryScopeStatus.UNKNOWN

    paused = replace(_RUNNING, state=GlobalPause.PAUSED)
    assert _check(None, paused) is EntryScopeStatus.PAUSED
    assert _check(entry_b, paused, _B) is EntryScopeStatus.PAUSED
    assert _check(entry_b, paused, _B, pause_max_age_s=1) is EntryScopeStatus.UNKNOWN


@pytest.mark.parametrize("selected", [
    None,
    replace(_A, binding=replace(_BINDING, source_revision=True)),
    replace(_A, policy_revision=True),
    replace(_A, configured_mode="act"),  # type: ignore[arg-type]
])
def test_bad_selected_scope(selected: Any) -> None:
    assert _check(selected=selected) is EntryScopeStatus.UNKNOWN


@pytest.mark.parametrize("pause,options", [
    (None, {}),
    (replace(_RUNNING, revision=True), {}),
    (_RUNNING, {"selected_pause_revision": True}),
    (_RUNNING, {"selected_pause_revision": 6}),
    (_RUNNING, {"pause_max_age_s": float("inf")}),
    (_RUNNING, {"now": MonotonicStamp("restarted", 12)}),
    (_RUNNING, {"now": MonotonicStamp("process", 9)}),
    (replace(_RUNNING, state=GlobalPause.UNKNOWN), {}),
    (replace(_RUNNING, state="running"), {}),  # type: ignore[arg-type]
])
def test_unknown_pause_never_allows(pause: Any, options: dict[str, Any]) -> None:
    assert _check(pause=pause, **options) is EntryScopeStatus.UNKNOWN


@pytest.mark.parametrize("entry,options", [
    (False, {}),
    (replace(_ENTRY, scope=replace(_A, policy_revision=True)), {}),
    (replace(_ENTRY, scope=replace(_A, policy_revision=3)), {}),
    (replace(_ENTRY, scope=replace(_A, configured_mode=ConfiguredMode.ASK)), {}),
    (replace(_ENTRY, scope=replace(_A, binding=replace(_BINDING, source_revision=2))), {}),
    (replace(_ENTRY, scope=replace(_A, binding=replace(
        _BINDING, resource=replace(_BINDING.resource, installation_id="fixture-b"),
    ))), {}),
    (replace(_ENTRY, scope=replace(_A, binding=replace(
        _BINDING, fence=replace(_BINDING.fence, owner_revision=1),
    ))), {}),
    (replace(_ENTRY, observed_at=MonotonicStamp("restarted", 10)), {}),
    (_ENTRY, {"entry_max_age_s": 1}),
])
def test_wrong_entry_observation_never_allows(entry: Any, options: dict[str, Any]) -> None:
    assert _check(entry=entry, **options) is EntryScopeStatus.UNKNOWN


def test_same_pause_revision_is_invalid_after_epoch_change() -> None:
    new_scope = replace(_A, binding=replace(
        _BINDING, fence=replace(_BINDING.fence, epoch="restarted"),
    ))
    new_entry = EntryScopeObservation(new_scope, MonotonicStamp("restarted", 10))
    assert _check(
        new_entry, _RUNNING, new_scope, now=MonotonicStamp("restarted", 12)
    ) is EntryScopeStatus.UNKNOWN


@pytest.mark.parametrize("observation,expected", [
    (HoldInspection.PENDING, HoldInspection.PENDING),
    (HoldInspection.NONE_OBSERVED, HoldInspection.NONE_OBSERVED),
    (HoldInspection.UNKNOWN, HoldInspection.UNKNOWN),
    ({"entity_id": "private", "token": "private"}, HoldInspection.UNKNOWN),
    ("pending", HoldInspection.UNKNOWN),
    (None, HoldInspection.UNKNOWN),
])
def test_release_inspection_has_only_coarse_status(
    observation: object, expected: HoldInspection,
) -> None:
    assert inspect_release(observation) is expected
