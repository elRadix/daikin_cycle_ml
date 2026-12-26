"""Synthetic reversal evidence; no household traces or hardware commands."""
from dataclasses import replace

from custom_components.daikin_cycle_ml.engine.defrost_evidence import DefrostEvidence, Observation
from custom_components.daikin_cycle_ml.engine.reversal_learning import project


def s(t: float, **kw: object) -> Observation:
    return replace(Observation(t, "pump", True, "heating", False, False, False,
                               -3, 1, 95, 800, 3, 0), **kw)


def test_modes_phase_and_recovery() -> None:
    e = DefrostEvidence()
    for t in range(0, 1800, 60):
        e.observe(s(t))
    e.observe(s(1800, compressor=False, defrost=True, thermal_kw=-2, mode_ts=1800))
    e.observe(s(1860, defrost=True, thermal_kw=-3, phase=True, phase_ts=1857))
    e.observe(s(1920, defrost=True, thermal_kw=-3, phase=True))
    e.observe(s(1980, compressor=False, thermal_kw=-1, phase=True, mode_ts=1980))
    e.observe(s(2040, compressor=False, thermal_kw=-1, phase=False, phase_ts=2001))
    e.observe(s(2100, thermal_kw=3))
    e.observe(s(2160))
    row = e.events[0]
    assert row["mode_start"] == 1800 and row["phase_start"] == 1857
    assert row["mode_end"] == 1980 and row["phase_end"] == 2001
    assert row["operation"] == "defrost" and row["heat_removed_kwh"] > 0
    assert row["recovery_s"] == 180 and row["recovery_electric_kwh"] > 0
    assert e.windows[0]["event"] is True
    assert e.windows[0]["exposure_s"] == 1800


def test_exposure_gap_restart_and_phase_pulse() -> None:
    e = DefrostEvidence()
    e.observe(s(0))
    e.observe(s(60, phase=True))
    e.observe(s(120))
    assert not e.events
    e.observe(s(180, defrost=True))
    e.observe(s(240))
    e.observe(s(300))
    e.observe(s(360))
    e.observe(s(420))
    assert e.exposure_s == 180
    e.observe(s(480, compressor=False))
    e.observe(s(540, compressor=False))
    e.observe(s(600))
    e.observe(s(660))
    assert e.exposure_s == 240
    e.hold(900, lost=True)
    assert e.exposure_s is None
    restored = DefrostEvidence()
    restored.restore("pump", e.snapshot())
    assert len(restored.events) == 1 and restored.exposure_s is None
    # #1738: a temporary route change keeps the learned rows, also over a restart.
    restored.observe(s(1000, source="different"))
    assert len(restored.events) == 1 and restored.exposure_s is None and not restored.dirty
    again = DefrostEvidence()
    again.restore("different", restored.snapshot())
    assert again.events == restored.events
    assert project(again.snapshot(), [], 1000)[0]["events"] == []
    again.observe(s(1060))
    assert len(project(again.snapshot(), [], 1060)[0]["events"]) == 1


def test_oil_disappearance_is_not_completion() -> None:
    e = DefrostEvidence()
    e.observe(s(0))
    e.observe(s(60, oil=True))
    e.observe(s(120, oil=None))
    e.observe(s(180))
    e.observe(s(240))
    assert not e.events


def test_early_positive_window_and_completed_event_durable() -> None:
    e = DefrostEvidence()
    for t in range(0, 900, 30):
        e.observe(s(t))
    e.observe(s(900, defrost=True, compressor=False))
    e.observe(s(990, defrost=True, phase=True, phase_ts=967, mode_ts=900))
    e.observe(s(1020, defrost=True, phase=True))
    e.observe(s(1080, compressor=False, phase=True))
    row = e.events[0]
    assert row["end"] == 1080 and row["coil_min_c"] == -3
    assert e.windows[0]["exposure_s"] == 900 and e.windows[0]["event"] is True
    restored = DefrostEvidence()
    restored.restore("pump", e.snapshot())
    assert len(restored.events) == 1 and restored.events[0]["recovery_s"] is None
    e.observe(s(1110, phase=False, phase_ts=1101))
    e.observe(s(1170))
    e.observe(s(1230))
    assert len(e.events) == 1 and e.events[0]["phase_end"] == 1101


def test_repeated_coil_report_does_not_prove_warm_or_cold() -> None:
    e = DefrostEvidence()
    for t in (0, 30, 60):
        e.observe(s(t, coil_ts=0))
    e.observe(s(90, defrost=True))
    e.observe(s(120))
    assert e.events[0]["coil_min_c"] is None


def test_gap_discards_open_event_and_unknown_energy() -> None:
    e = DefrostEvidence()
    e.observe(s(0))
    e.observe(s(60, defrost=True))
    e.observe(s(300))
    assert not e.events
    e.observe(s(360, oil=True, electric_w=None))
    e.observe(s(420))
    assert e.events[0]["operation"] == "oil" and e.events[0]["electric_kwh"] is None


def test_negative_window_duplicate_and_unknown_mode() -> None:
    e = DefrostEvidence()
    for t in range(0, 1801, 60):
        e.observe(s(t))
    assert e.windows[0]["event"] is False and e.windows[0]["exposure_s"] == 1800
    e.observe(s(1800, defrost=True))
    assert e.active is None
    e.hold(1830, lost=False)
    assert e.ts == 1800
    e.observe(s(1860, defrost=True, oil=True, phase=True))
    e.observe(s(1920, defrost=True, phase=False))
    e.observe(s(1980))
    assert e.events[0]["operation"] == "overlap" and e.events[0]["phase_end"] == 1920
    e.observe(s(2040, mode="unknown"))
    assert e.heating_exposure_s is None
    e.observe(s(2100, mode="dhw"))
    assert e.pending is None
    e.hold(2400, lost=False)
    assert e.ts is None
    e.restore("pump", {"source": "pump", "events": "invalid", "windows": []})
    assert e.events == []
    e._event_tick(s(0), s(60), 60)


def test_sequential_flags_unknown_and_start_mid_event() -> None:
    e = DefrostEvidence()
    e.observe(s(0, defrost=True))
    e.observe(s(60))
    assert not e.events
    e.observe(s(120, oil=True))
    e.observe(s(180, defrost=True, oil=False))
    e.observe(s(240))
    assert e.events[0]["operation"] == "unknown"
    e.observe(s(300, mode="cooling"))
    assert e.pending is None


def test_phase_only_censors_negative_windows_but_known_tail_preserves_anchor() -> None:
    e = DefrostEvidence()
    e.observe(s(0))
    e.observe(s(60, defrost=True, phase=True))
    e.observe(s(120, defrost=True, phase=True))
    e.observe(s(180, phase=True))
    assert e.exposure_s == 0
    e.observe(s(210, phase=True))
    assert e.exposure_s == 30
    e.observe(s(240, phase=False))
    assert e.exposure_s == 60 and not e.partial_receipts
    for t in range(300, 1800, 60):
        e.observe(s(t))
    e.observe(s(1800, phase=True, phase_ts=1790))
    e.observe(s(1830, phase=True))
    assert e.exposure_s is None and len(e.events) == 1
    assert not any(w["event"] is False for w in e.windows)
    e.observe(s(1860, phase=False, phase_ts=1850))
    assert e.partial_receipts == [{"source": "pump", "start": 1790, "end": 1850, "status": "phase_without_wide"}]
    restored = DefrostEvidence()
    restored.restore("pump", e.snapshot())
    assert restored.partial_receipts == e.partial_receipts
    restored.observe(s(1900, phase=True))
    restored.observe(s(1960, phase=None))
    assert restored.partial_receipts[-1]["end"] is None
    assert restored.exposure_s is None


def test_known_phase_tail_after_recovery_not_an_orphan() -> None:
    e = DefrostEvidence()
    for t in (0, 60, 120):
        e.observe(s(t))
    e.observe(s(180, defrost=True, phase=True))
    e.observe(s(240, phase=True))
    for t in (300, 360, 420):
        e.observe(s(t, phase=True))
    assert e.pending is not None and e.exposure_s == 180
    assert e.pending["recovery_s"] == 120 and not e.partial_receipts
    e.observe(s(450, phase=False))
    assert e.pending is None and e.events[0]["phase_end"] == 450
    assert e.exposure_s == 210 and not e.partial_receipts
