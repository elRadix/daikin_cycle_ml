"""#1482: the I/U operation mode reads "DHW" while a heating run ramps down.

Replay of a live install (ESPAltherma v1, ETVX12S23EJ6V), fixture
fixtures/espaltherma_1482_dhw_idle_label.json:

- ``blip``: 2026-12-15 02:05-02:19. The room thermostat turns off; the
  indoor unit reads "DHW" with the 3-way valve on the space circuit and no
  flow while the compressor ramps down 23 -> 15 -> 0 rps.
  binary_sensor.dhw_active was on 02:07:12-02:09:14 in production.
- ``tank_run``: 2026-12-21 10:59-11:05. A real tank run: "Heating + DHW",
  valve ON, 26 l/min.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

from custom_components.daikin_cycle_ml.binary_sensor import _is_dhw_active
from custom_components.daikin_cycle_ml.engine.cycle_detector import CycleDetector, idle_dhw_label

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "espaltherma_1482_dhw_idle_label.json").read_text())
TZ = ZoneInfo("Europe/Brussels")


def _ts(sample: dict[str, Any]) -> float:
    return datetime.fromisoformat(sample["local"]).replace(tzinfo=TZ).timestamp()


def _ramp_down() -> list[dict[str, Any]]:
    return [s for s in FIXTURE["blip"]
            if "DHW" in s["attrs"]["I/U operation mode"] and s["attrs"]["INV frequency (rps)"] > 0]


def test_fixture_shows_the_idle_label_and_a_real_tank_run() -> None:
    ramp = _ramp_down()
    assert [s["local"][11:] for s in ramp] == ["02:06:43", "02:07:42"]
    for s in ramp:
        a = s["attrs"]
        assert a["3way valve(On:DHW_Off:Space)"] == "OFF" and a["Flow sensor (l/min)"] == 0
    tank = [s for s in FIXTURE["tank_run"] if s["attrs"]["3way valve(On:DHW_Off:Space)"] == "ON"]
    assert tank and all(s["attrs"]["I/U operation mode"] == "Heating + DHW" for s in tank)
    assert all(s["attrs"]["Flow sensor (l/min)"] > 20 for s in tank)


def test_dhw_active_stays_off_while_a_heating_run_ramps_down() -> None:
    # Before #1482 both samples read True: production showed hot water
    # 02:07:12-02:09:14 with no water going to the tank.
    for s in _ramp_down():
        snap = SimpleNamespace(attrs=s["attrs"], state="running", mode="heating")
        assert idle_dhw_label(s["attrs"])
        assert _is_dhw_active(snap, None) is False, s["local"]


def test_dhw_active_still_on_for_the_real_tank_run() -> None:
    tank = [s for s in FIXTURE["tank_run"] if s["attrs"]["3way valve(On:DHW_Off:Space)"] == "ON"]
    for s in tank:
        snap = SimpleNamespace(attrs=s["attrs"], state="running", mode="dhw")
        assert not idle_dhw_label(s["attrs"])
        assert _is_dhw_active(snap, None) is True, s["local"]


def _feed(det: CycleDetector, samples: list[tuple[float, dict[str, Any]]]) -> list[dict[str, Any]]:
    return [r for t, a in samples if (r := det.update(a, t)) is not None]


def test_a_ramp_down_with_the_pump_running_is_not_split_off_as_hot_water() -> None:
    """The coordinator polls every 30 s; ESPAltherma reports about once a
    minute, so one report can be read for longer. Holding the 02:06:43 report
    (pump still ON) for 90 s used to split the heating run and open a hot-water
    run for the ramp-down."""
    blip = FIXTURE["blip"]
    first = blip[1]                       # 02:05:42, heating at 23 rps
    held = blip[2]                        # 02:06:43, "DHW", pump ON, no flow
    t0 = _ts(first)
    feed = [(t0 - 300 + i * 30, first["attrs"]) for i in range(10)]
    feed += [(_ts(held) + i * 30, held["attrs"]) for i in range(4)]
    feed += [(_ts(s) + 60, s["attrs"]) for s in blip[3:]]
    det = CycleDetector({}, dhw_present=True)
    records = _feed(det, feed)
    assert [(r["mode"], r["ended_by"]) for r in records] == [("heating", "stop")]


def test_the_real_tank_run_still_splits_from_heating() -> None:
    run = FIXTURE["tank_run"]
    feed = [(_ts(run[0]) - 300 + i * 30, run[0]["attrs"]) for i in range(10)]
    for s in run:
        feed += [(_ts(s), s["attrs"]), (_ts(s) + 30, s["attrs"])]
    det = CycleDetector({}, dhw_present=True)
    records = _feed(det, feed)
    assert [(r["mode"], r["ended_by"]) for r in records] == [("heating", "split")]
    assert det.state == "running"


def test_without_a_valve_or_flow_reading_nothing_changes() -> None:
    a = dict(_ramp_down()[0]["attrs"])
    assert not idle_dhw_label({k: v for k, v in a.items() if k != "3way valve(On:DHW_Off:Space)"})
    assert not idle_dhw_label({k: v for k, v in a.items() if k != "Flow sensor (l/min)"})
    assert not idle_dhw_label({**a, "Flow sensor (l/min)": 12.0})
    assert not idle_dhw_label({**a, "I/U operation mode": "Heating"})
