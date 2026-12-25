"""#1628: "DHW" at the end of a heating run, with the pump still running.

Replay of recorder history (fixtures/espaltherma_1628_dhw_label_flow.json):
four heating runs that end while the valve stays on the space circuit and
28 l/min still flows, and a real tank run.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from custom_components.daikin_cycle_ml.binary_sensor import _is_dhw_active
from custom_components.daikin_cycle_ml.engine.cycle_detector import RAMP_DOWN_S, CycleDetector

DATA = json.loads((Path(__file__).parent / "fixtures" / "espaltherma_1628_dhw_label_flow.json").read_text())
VALVE, MODE, FLOW, RPS = "3way valve(On:DHW_Off:Space)", "I/U operation mode", "Flow sensor (l/min)", "INV frequency (rps)"
LABEL = {MODE: "DHW", VALVE: "OFF", FLOW: 28.5, RPS: 20.0}
HEAT = {MODE: "Heating", VALVE: "OFF", FLOW: 15.0, RPS: 23.0}


def _play(det: CycleDetector, reports: list[tuple[float, dict[str, Any]]], until: float) -> tuple[list[float], list[Any]]:
    """The coordinator looks every 30 s at the last report. (times with DHW active, records)"""
    on, records, now, n = [], [], reports[0][0], 0
    while now <= until:
        while n + 1 < len(reports) and reports[n + 1][0] <= now:
            n += 1
        attrs = reports[n][1]
        if record := det.update(attrs, now):
            records.append(record)
        snap: Any = SimpleNamespace(attrs=attrs, state=det.state, mode=det.snapshot()["mode"],
                                    dhw_label_idle=getattr(det, "ramp_down", lambda _: False)(now))
        if _is_dhw_active(snap, None):      # type: ignore[arg-type]
            on.append(now)
        now += 30
    return on, records


def _reports(rows: list[dict[str, Any]]) -> list[tuple[float, dict[str, Any]]]:
    return [(datetime.fromisoformat(r["local"]).replace(tzinfo=ZoneInfo("Europe/Brussels")).timestamp(), r["attrs"]) for r in rows]


@pytest.mark.parametrize("rows", DATA["stops"], ids=lambda r: r[0]["local"][5:16])
def test_the_end_of_a_heating_run_is_no_hot_water(rows: list[dict[str, Any]]) -> None:
    assert any(r["attrs"][MODE] == "DHW" and r["attrs"][FLOW] > 10 and r["attrs"][VALVE] == "OFF" for r in rows)
    reports = _reports(rows)
    on, records = _play(CycleDetector({}), reports, reports[-1][0] + 120)
    assert on == []
    assert [(r["mode"], r["ended_by"]) for r in records] == [("heating", "stop")]


def test_a_real_tank_run_shows_at_once() -> None:
    reports = _reports(DATA["tank_run"])
    start = next(t for t, a in reports if a[VALVE] == "ON")
    on, records = _play(CycleDetector({}), reports, reports[-1][0] + 60)
    assert on and on[0] - start < 30
    assert [(r["mode"], r["ended_by"]) for r in records] == [("heating", "split")]


def test_a_valve_that_reads_wrong_only_delays_a_tank_run() -> None:
    on, records = _play(CycleDetector({}), [(0.0, HEAT), (600.0, LABEL)], 1200)
    assert on[0] == 600 + RAMP_DOWN_S and on[-1] == 1200
    assert [(r["mode"], r["ended_by"]) for r in records] == [("heating", "split")]


def test_a_new_label_gets_its_own_time() -> None:
    det = CycleDetector({})
    _play(det, [(0.0, HEAT), (300.0, LABEL), (420.0, HEAT), (600.0, LABEL)], 600)
    assert det.ramp_down(600) and det.ramp_down(779) and not det.ramp_down(780) and not det.ramp_down(599)


def test_without_a_valve_reading_or_a_heating_run_nothing_changes() -> None:
    no_valve = {k: v for k, v in LABEL.items() if k != VALVE}
    on, _ = _play(CycleDetector({}), [(0.0, HEAT), (300.0, no_valve)], 360)
    assert on[0] == 300
    on, _ = _play(CycleDetector({}), [(0.0, LABEL)], 60)
    assert on[0] == 0


def _ending() -> CycleDetector:
    det = CycleDetector({})
    _play(det, [(0.0, HEAT), (300.0, LABEL)], 300)
    return det


@pytest.mark.parametrize("told", [True, False])
def test_a_gap_in_the_readings_is_no_proof_of_hot_water(told: bool) -> None:
    det, back = _ending(), 540.0 if told else 660.0
    if told:
        det.interrupt_interval()
        assert det.ramp_down(300) and det.ramp_down(539)        # the last reading is still shown meanwhile
    on, records = _play(det, [(back, LABEL)], back + RAMP_DOWN_S + 90)
    assert on[0] == back + RAMP_DOWN_S
    assert [(r["mode"], r["ended_by"]) for r in records] == [("heating", "split")]


def test_a_clock_that_goes_back_starts_the_time_again() -> None:
    on, _ = _play(_ending(), [(240.0, LABEL)], 240 + RAMP_DOWN_S)
    assert on == [240 + RAMP_DOWN_S]


def test_the_valve_on_the_tank_counts_at_once_after_a_gap() -> None:
    det = _ending()
    det.interrupt_interval()
    on, _ = _play(det, [(540.0, {**LABEL, VALVE: "ON"})], 540)
    assert on == [540]


def test_a_gap_without_the_label_changes_nothing() -> None:
    det = CycleDetector({})
    _play(det, [(0.0, HEAT)], 60)
    det.interrupt_interval()
    assert not det.ramp_down(60)
