"""Regressions for compressor pauses, mode transitions and restart snapshots."""
from __future__ import annotations

import json
from typing import Any

import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_3WAY_VALVE,
    ATTR_DEFROST_OPERATION,
    ATTR_INV_FREQUENCY_RPS,
    ATTR_IU_OPERATION_MODE,
    ATTR_WATER_PUMP_OPERATION,
    MAX_CYCLE_DURATION_S,
    STATE_IDLE,
    STATE_RUNNING,
)
from custom_components.daikin_cycle_ml.engine.cycle_detector import (
    DEFROST_HOLD_MAX_S,
    MAX_RESUME_GAP_S,
    CycleDetector,
)
from custom_components.daikin_cycle_ml.engine.cycle_events import continues

T0 = 100_000.0


def _sample(
    mode: str = "Heating",
    *,
    rps: float = 30.0,
    pump: bool = True,
    defrost: bool = False,
) -> dict[str, Any]:
    return {
        ATTR_INV_FREQUENCY_RPS: rps,
        ATTR_IU_OPERATION_MODE: mode,
        ATTR_WATER_PUMP_OPERATION: pump,
        ATTR_DEFROST_OPERATION: defrost,
    }


@pytest.mark.parametrize("pump", [True, False])
def test_defrost_pause_with_either_pump_state(pump: bool) -> None:
    det = CycleDetector()
    assert det.update(_sample(), T0) is None
    assert det.update(_sample(rps=0, pump=pump, defrost=True), T0 + 60) is None
    assert det.state == STATE_RUNNING
    assert det.update(_sample(), T0 + 120) is None
    stopped = det.update(_sample(rps=0, pump=pump), T0 + 180)
    assert stopped is not None
    assert stopped["duration_s"] == 180
    assert stopped["defrost_s"] == 60
    assert stopped["ended_by"] == "stop"


@pytest.mark.parametrize("pump", [True, False])
def test_defrost_pause_with_either_pump_state_is_bounded(pump: bool) -> None:
    det = CycleDetector()
    det.update(_sample(), T0)
    paused = _sample(rps=0, pump=pump, defrost=True)
    for elapsed in range(60, int(DEFROST_HOLD_MAX_S) + 1, 60):
        assert det.update(paused, T0 + elapsed) is None
    assert det.update(paused, T0 + DEFROST_HOLD_MAX_S + 60) is not None
    assert det.state == STATE_IDLE


@pytest.mark.parametrize("mode", ["Heating", "Cooling"])
def test_no_tank_run_does_not_split_on_sustained_dhw_text(mode: str) -> None:
    det = CycleDetector(dhw_present=False)
    det.update(_sample(mode), T0)
    for elapsed in range(30, 240, 30):
        assert det.update(_sample("DHW"), T0 + elapsed) is None
    assert det.snapshot()["mode"] == mode.lower()


def test_tank_equipped_run_still_splits_on_dhw_and_back() -> None:
    det = CycleDetector()
    det.update(_sample(), T0)
    assert det.update(_sample("DHW"), T0 + 30) is None
    first = det.update(_sample("DHW"), T0 + 90)
    assert first is not None and first["mode"] == "heating"
    assert det.snapshot()["mode"] == "dhw"
    assert det.update(_sample(), T0 + 120) is None
    second = det.update(_sample(), T0 + 180)
    assert second is not None and second["mode"] == "dhw"
    assert det.snapshot()["mode"] == "heating"


@pytest.mark.parametrize(
    ("before", "after"),
    [("Heating", "Cooling"), ("Cooling", "Heating")],
)
@pytest.mark.parametrize("has_tank", [True, False])
def test_sustained_space_mode_switch_keeps_one_actual_start(
    before: str, after: str, has_tank: bool,
) -> None:
    det = CycleDetector(dhw_present=has_tank)
    det.update(_sample(before), T0)
    assert det.update(_sample(after), T0 + 30) is None
    assert det.update(_sample(before), T0 + 60) is None  # transient flicker
    assert det.update(_sample(after), T0 + 90) is None
    assert det.update(_sample(after), T0 + 120) is None
    first = det.update(_sample(after), T0 + 150)
    assert first is not None
    assert (first["mode"], first["ended_by"]) == (before.lower(), "split")
    assert not continues(first, None, cap_s=MAX_CYCLE_DURATION_S)
    second = det.update(_sample(after, rps=0), T0 + 240)
    assert second is not None
    assert second["mode"] == after.lower()
    assert first["end_ts"] == second["start_ts"]
    assert first["duration_s"] + second["duration_s"] == 240
    assert continues(second, first, cap_s=MAX_CYCLE_DURATION_S)
    det.update(_sample(after), T0 + 270)
    third = det.update(_sample(after, rps=0), T0 + 300)
    assert third is not None
    assert not continues(third, second, cap_s=MAX_CYCLE_DURATION_S)


@pytest.mark.parametrize("rps", [0.0, 30.0])
def test_defrost_interrupts_space_mode_switch_debounce(rps: float) -> None:
    det = CycleDetector()
    det.update(_sample(), T0)
    assert det.update(_sample("Cooling"), T0 + 30) is None
    assert det.update(_sample("Cooling", rps=rps, defrost=True), T0 + 90) is None
    assert det.update(_sample("Cooling"), T0 + 120) is None
    assert det.update(_sample("Cooling"), T0 + 150) is None
    first = det.update(_sample("Cooling"), T0 + 180)
    assert first is not None and first["mode"] == "heating"
    assert det.snapshot()["mode"] == "cooling"


def test_space_split_uses_debounced_indoor_mode_not_latched_valve() -> None:
    det = CycleDetector()
    det.update(_sample(), T0)
    cooling = {**_sample("Cooling"), ATTR_3WAY_VALVE: "ON"}
    assert det.update(cooling, T0 + 30) is None
    assert det.update(cooling, T0 + 90) is not None
    assert det.snapshot()["mode"] == "cooling"


def test_restore_resave_before_first_sample_preserves_recent_long_run() -> None:
    det = CycleDetector()
    for elapsed in range(0, 10 * 3600 + 1, 300):
        assert det.update(_sample(), T0 + elapsed) is None
    stored = json.loads(json.dumps(det.to_dict()))
    recently_seen = T0 + 10 * 3600

    first = CycleDetector()
    first.restore_from_dict(stored, recently_seen + 30)
    assert first.state == STATE_RUNNING
    resaved = json.loads(json.dumps(first.to_dict()))
    assert resaved["last_seen_ts"] == recently_seen
    second = CycleDetector()
    second.restore_from_dict(resaved, recently_seen + 60)
    assert second.state == STATE_RUNNING
    # Neither the time before restart nor the wait for the first fresh
    # sample belongs to that sample's defrost counters.
    assert second.update(_sample(defrost=True), recently_seen + 90) is None
    assert second.update(_sample(defrost=True), recently_seen + 120) is None
    assert second.to_dict()["defrost_s"] == 30
    assert second.to_dict()["last_seen_ts"] == recently_seen + 120

    stale = CycleDetector()
    stale.restore_from_dict(resaved, recently_seen + MAX_RESUME_GAP_S + 1)
    assert stale.state == STATE_IDLE

    legacy = {key: value for key, value in stored.items() if key != "last_seen_ts"}
    stale.restore_from_dict(legacy, T0 + 60)
    assert stale.state == STATE_RUNNING
    assert stale.to_dict()["last_seen_ts"] == T0
