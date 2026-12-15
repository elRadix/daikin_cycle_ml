"""Defrost history and hard-cap continuation require observed continuity."""
import pytest

from custom_components.daikin_cycle_ml.const import (
    ATTR_BUH_STEP1,
    ATTR_COMPRESSOR_ON_P1P2,
    MAX_CYCLE_DURATION_S,
)
from custom_components.daikin_cycle_ml.engine.cycle_detector import MAX_TICK_GAP_S, CycleDetector
from custom_components.daikin_cycle_ml.engine.quality_scorer import score_breakdown
from tests.test_758_hybrid_detector import sample

T0 = 1_770_000_000.0
CAP = T0 + MAX_CYCLE_DURATION_S + 30


def _restart(detector, now):
    new = CycleDetector()
    new.restore_from_dict(detector.to_dict(), now)
    return new


@pytest.mark.parametrize("restart", [False, True])
def test_gas_assisted_defrost_timeout_survives_restart(restart):
    d = CycleDetector()
    d.update(sample(), T0)
    for elapsed in range(30, 1261, 30):
        if restart and elapsed == 930:
            d = _restart(d, T0 + elapsed)
        result = d.update(sample(0, cop=0, defrost=True), T0 + elapsed,
                          boiler_active=True, boiler_heat_active=True)
        if result is not None:
            break
    # The unobserved restart interval contributes no defrost seconds.
    assert elapsed == (1260 if restart else 1230)
    assert result is not None
    assert (result["ended_by"], result["defrost_s"]) == ("boiler", 1200)


@pytest.mark.parametrize("boiler", [False, True])
def test_backup_heat_in_recovery_is_not_penalized_after_restart(boiler):
    d = CycleDetector()
    d.update(sample(), T0)
    for elapsed in range(30, 301, 30):
        d.update(sample(0, cop=0, defrost=True), T0 + elapsed, boiler_active=boiler)
    d = _restart(d, T0 + 330)
    for elapsed in range(330, 421, 30):
        d.update({**sample(), ATTR_BUH_STEP1: "ON"}, T0 + elapsed)
    result = d.update(sample(0, cop=0), T0 + 450)
    assert result["defrost_s"] == 300
    assert not result["buh_used"] and score_breakdown(result)["buh"] == 0


@pytest.mark.parametrize(("updates", "restart", "continued"), [
    ([(30, {})], True, True),
    ([(30, sample(0, cop=0))], False, False),
    ([(30, {ATTR_COMPRESSOR_ON_P1P2: "OFF"})], True, False),
    ([(MAX_TICK_GAP_S + 1, {})], False, False),
])
def test_after_cap_continuation_expires_or_clears_on_observed_stop(updates, restart, continued):
    d = CycleDetector()
    d.update(sample(), T0)
    assert d.update(sample(), CAP)["ended_by"] == "cap"
    if restart:
        d = _restart(d, CAP + 10)
    for elapsed, attrs in updates:
        d.update(attrs, CAP + elapsed)
    t = CAP + updates[-1][0] + 30
    d.update(sample(), t)
    assert d.update(sample(0, cop=0), t + 300)["continued"] is continued


@pytest.mark.parametrize("at_cap", [sample(0, cop=0), {}])
def test_off_or_unknown_at_cap_cannot_prove_continuation(at_cap):
    d = CycleDetector()
    d.update(sample(), T0)
    assert d.update(at_cap, CAP) is not None
    d.update(sample(), CAP + 30)
    assert not d.update(sample(0, cop=0), CAP + 330)["continued"]


@pytest.mark.parametrize(("changes", "restore_delay", "running", "held", "seen"), [
    ({}, 30, True, 30, T0 + 30),
    ({"defrost_hold_s": None, "defrost_seen_ts": None}, 30, True, 0, None),
    ({"defrost_hold_s": True, "defrost_seen_ts": T0 + 31}, 30, True, 0, None),
    ({"defrost_hold_s": float("inf"), "defrost_seen_ts": float("nan")}, 30, True, 0, None),
    ({"defrost_hold_s": 1230, "defrost_seen_ts": T0 + 30}, 30, True, 1200, T0 + 30),
    ({}, 3600, True, 30, None),
    ({}, 29, False, 0, None),
])
def test_restored_defrost_rejects_bad_evidence(changes, restore_delay, running, held, seen):
    d = CycleDetector()
    d.update(sample(), T0)
    d.update(sample(0, cop=0, defrost=True), T0 + 30, boiler_active=True)
    payload = d.to_dict() | changes
    restored = CycleDetector()
    restored.restore_from_dict(payload, T0 + restore_delay)
    assert (restored.state == "running") is running
    if running:
        assert restored.to_dict()["defrost_hold_s"] == held
        assert restored.to_dict()["defrost_seen_ts"] == seen


@pytest.mark.parametrize("delay", [-1, MAX_TICK_GAP_S + 1])
def test_stale_or_future_cap_snapshot_does_not_restore_latch(delay):
    d = CycleDetector()
    d.update(sample(), T0)
    d.update(sample(), CAP)
    assert _restart(d, CAP + delay).to_dict() == {}


def test_malformed_snapshot_states_do_not_invent_continuation():
    d = CycleDetector()
    for payload in [
        {"state": "unknown"},
        {"state": "idle", "cap_continuation_ts": True},
    ]:
        d.restore_from_dict(payload, T0)
        assert not d.to_dict()


@pytest.mark.parametrize("boiler", [False, True])
def test_stop_at_cap_ends_run_without_suppressing_later_short_run(boiler):
    d = CycleDetector()
    d.update(sample(), T0)
    cap = d.update(sample(0, cop=0), CAP, boiler_active=boiler)
    assert cap["ended_by"] == ("boiler" if boiler else "stop")
    d.update(sample(0, cop=0), CAP + 30)
    d.update(sample(), CAP + 3600)
    short = d.update(sample(0, cop=0), CAP + 3900)
    assert not short["continued"]
    assert score_breakdown(short, segment=short["continued"])["short_run"] > 0
