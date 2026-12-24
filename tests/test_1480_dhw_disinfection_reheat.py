"""#1480: the hot-water setpoint advice counts the weekly disinfection as a
reheat and stays silent while every learned weekday has low confidence.

Replay of a live 2.0.0-beta.11 install (fixtures/dhw_1480_disinfection.json):
the Onecta schedule reheats Monday to Saturday at 11:00, the disinfection
heated the tank on Sunday 11:01-13:28. The published advice said 91 °C was
needed (Monday 08:00 counted from Saturday 11:00, 45 h earlier) from one
learned day per weekday.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import dhw_usage
from custom_components.daikin_cycle_ml.engine import dhw_advice as dadv
from custom_components.daikin_cycle_ml.engine import dhw_schedule as dsch
from homeassistant.core import HomeAssistant

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "dhw_1480_disinfection.json").read_text())
NOW = 1797892640.0          # 2026-12-21 23:37 Europe/Brussels, as published


def _reheats() -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for it in FIXTURE["schedule_reheats"]:
        out.setdefault(it["weekday"], []).append(int(it["time_s"]))
    return out


def _advise(prof: dict[str, Any], reheats: dict[str, list[int]]) -> dict[str, Any]:
    return dadv.advise(prof, litres=FIXTURE["litres"], setpoint_c=FIXTURE["setpoint_c"], loss=FIXTURE["loss"],
                       reheats=reheats, last_reheat_s=None, cop=3.77, cop_per_k=0.025, price=None)


def _confident() -> dict[str, Any]:
    """What-if: the same pattern once each weekday has enough days."""
    prof = copy.deepcopy(FIXTURE["profile"])
    for day in prof["weekdays"].values():
        day["confidence"] = "medium"
    return prof


def _local(ts: float) -> tuple[int, int]:
    return dhw_usage._local_weekday_s(ts)


async def _usage(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> dhw_usage.DhwUsage:
    await hass.config.async_set_time_zone("Europe/Brussels")
    monkeypatch.setattr(dhw_usage.ds, "dhw_cycles", AsyncMock(return_value=[
        {**FIXTURE["disinfection_run"], "cop": 3.2, "kwh": 8.0}]))
    monkeypatch.setattr(dhw_usage, "litres_of", lambda _c: FIXTURE["litres"])
    coordinator = SimpleNamespace(
        db=SimpleNamespace(_require=lambda: None),
        data=SimpleNamespace(attrs={dhw_usage.ATTR_DHW_SETPOINT: FIXTURE["setpoint_c"]}),
        dhw_usage=dict(FIXTURE["loss"]),
        dhw_schedule={"source": "schedule", "reheats": FIXTURE["schedule_reheats"],
                      "legionella": FIXTURE["legionella"]},
    )
    usage = dhw_usage.DhwUsage(hass, coordinator)
    usage.profile = FIXTURE["profile"]
    return usage


async def test_replay_stays_silent_at_low_confidence(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    usage = await _usage(hass, monkeypatch)
    res = await usage.async_advise(NOW, [(NOW - 600, 48.3, 0)])
    # Published before #1480: 91 °C needed, above the learned maximum, with a
    # "move the reheat" hint, from one learned day per weekday.
    assert FIXTURE["published"]["needed_c"] == 91
    assert res["reason"] == "low_confidence"
    assert res["needed_c"] is None and res["advice"] is None and res["text"] is None
    assert res["late_reheats"] == []
    assert {d["weekday"] for d in res["days"]} == set(FIXTURE["profile"]["weekdays"])   # per-day view kept
    # The disinfection run (Sunday 11:01 local) joins the reheats the advice uses;
    # the published Onecta reheats themselves are unchanged.
    assert res["disinfection"] == [{"weekday": "sunday", "time_s": 11 * 3600 + 83, "source": "observed"}]
    assert res["reheats"] == FIXTURE["schedule_reheats"]


async def test_replay_counts_monday_from_sunday_disinfection(hass: HomeAssistant,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    usage = await _usage(hass, monkeypatch)
    usage.profile = _confident()
    res = await usage.async_advise(NOW, [(NOW - 600, 48.3, 0)])
    monday = {e["time"]: e for d in res["days"] if d["weekday"] == "monday" for e in d["events"]}
    assert monday["08:00"]["reheat_day"] == "sunday" and monday["08:00"]["hours"] == 21.0
    # Without the disinfection the same pattern needs 91 °C on Monday 08:00.
    old = _advise(_confident(), _reheats())
    assert old["worst"] == {"weekday": "monday", "time": "08:00", "needed_c": 91.3}
    assert res["needed_c"] < old["needed_c"]
    assert res["worst"] != old["worst"]
    # The manufacturer disinfection still replenishes tank capacity; only
    # the ordinary 11:00 reheat may appear in "move it closer" advice.
    assert res["late_reheats"] == [{"weekday": "thursday", "time": "10:00", "reheat": "11:00", "hours": 23.0}]
    assert "The 11:01 reheat" not in dadv.text(res, "en")
    assert "The 11:00 reheat" in dadv.text(res, "en")


def test_field_settings_name_the_disinfection_day_and_hour() -> None:
    def leg(**sched: Any) -> dict[str, Any]:
        fields = {code: {"value": sched[name]} for code, name in dsch.LEGIONELLA_FIELDS.items() if name in sched}
        return dsch.legionella(NOW - 86400, NOW - 30 * 86400, NOW, fields)

    # Bridge values are floats: 2-00 = 7 (Sunday), 2-02 = 11 h.
    sunday = leg(interval=7.0, enabled=1.0, start_hour=11.0)
    assert dadv.disinfection_reheats(sunday, [], _local) == [
        {"weekday": "sunday", "time_s": 39600, "source": "field_settings"}]
    daily = dadv.disinfection_reheats(leg(interval=0.0, enabled=1.0, start_hour=23.0), [], _local)
    assert [d["weekday"] for d in daily] == list(dadv.WEEKDAYS) and {d["time_s"] for d in daily} == {82800}
    # Disabled: the status is "off" and nothing is added.
    assert dadv.disinfection_reheats(leg(interval=7.0, enabled=0.0, start_hour=11.0), [], _local) == []
    # An unreadable setting falls back to the observed run.
    run = FIXTURE["disinfection_run"]
    odd = {**FIXTURE["legionella"], "scheduled": {"interval": 9.0, "start_hour": 11.0}}
    assert dadv.disinfection_reheats(odd, [run], _local)[0]["source"] == "observed"


def test_observed_run_needs_a_matching_hot_run() -> None:
    run = FIXTURE["disinfection_run"]
    leg = FIXTURE["legionella"]
    assert dadv.disinfection_reheats(None, [run], _local) == []
    assert dadv.disinfection_reheats({**leg, "status": "overdue"}, [run], _local) == []
    assert dadv.disinfection_reheats({**leg, "last_hot_ts": None}, [run], _local) == []
    # The 60 °C peak long after any run: not a disinfection run we can place.
    late = {**leg, "last_hot_ts": run["end_ts"] + dadv.DISINFECTION_MATCH_S + 60}
    assert dadv.disinfection_reheats(late, [run], _local) == []
    assert dadv.disinfection_reheats(leg, [{"start_ts": None, "end_ts": None}], _local) == []


def test_a_scheduled_reheat_at_the_same_time_is_not_added_twice() -> None:
    reheats = _reheats()
    same = [{"weekday": "saturday", "time_s": 39600 + 1800, "source": "field_settings"}]
    assert dadv.with_disinfection(reheats, same) == [] and reheats == _reheats()
    sunday = [{"weekday": "sunday", "time_s": 39600, "source": "field_settings"}]
    assert dadv.with_disinfection(reheats, sunday) == sunday and reheats["sunday"] == [39600]


@pytest.mark.parametrize("offset_s", [0, 1800])
def test_shared_reheat_and_disinfection_never_suggest_moving(offset_s: int) -> None:
    reheats = {"daily": [39600], "sunday": [39600]}
    fixed = [{"weekday": "sunday", "time_s": 39600 + offset_s, "source": "field_settings"}]
    assert dadv.with_disinfection(reheats, fixed) == []
    prof = _confident()
    kwargs = dict(litres=FIXTURE["litres"], setpoint_c=FIXTURE["setpoint_c"],
                  loss=FIXTURE["loss"], reheats=reheats, last_reheat_s=None,
                  cop=3.77, cop_per_k=0.025, price=None)
    baseline = dadv.advise(prof, **kwargs)
    result = dadv.advise(prof, **kwargs, disinfection=fixed)
    assert result["needed_c"] == baseline["needed_c"] and result["days"] == baseline["days"]
    # Sunday is reserved for disinfection; a normal Wednesday reheat at
    # the exact same clock time still has a Thursday move hint.
    assert "monday" in {r["weekday"] for r in baseline["late_reheats"]}
    assert "monday" not in {r["weekday"] for r in result["late_reheats"]}
    assert "thursday" in {r["weekday"] for r in result["late_reheats"]}


def test_confidence_gate_needs_every_weekday_low() -> None:
    prof = copy.deepcopy(FIXTURE["profile"])
    prof["weekdays"]["monday"]["confidence"] = "medium"
    assert _advise(prof, _reheats())["reason"] == "insufficient_capacity"
    # A profile without confidence labels keeps the previous behaviour.
    bare = copy.deepcopy(FIXTURE["profile"])
    for day in bare["weekdays"].values():
        day.pop("confidence")
    assert _advise(bare, _reheats())["reason"] == "insufficient_capacity"


TILE = r"""
() => {
  const P = window.DaikinPlannerCardParts, out = {};
  for (const lang of ["en", "nl", "fr", "it", "de", "pl"]) {
    const usage = "sensor.test_hotwater";
    const hass = {
      language: lang, config: {time_zone: "Europe/Brussels", unit_system: {temperature: "°C"}},
      states: {"sensor.plan": {state: "ok", attributes: {start: 1797890000, end: 1797970000}},
        [usage]: {state: "1.1", attributes: {tank_c: 48.3, hp_max_tank_c: 59.9, profile: {ready: true},
        setpoint_advice: ADVICE}}},
      entities: {"sensor.plan": {platform: "daikin_cycle_ml", translation_key: "plan", device_id: "right"},
        [usage]: {platform: "daikin_cycle_ml", translation_key: "dhw_usage", device_id: "right"}},
    };
    const card = P.model.buildModel(hass, {device_id: "right"}, {});
    out[lang] = card.water.tiles[3];
  }
  return out;
}
"""

LABELS = {"en": "still learning", "nl": "nog aan het leren", "fr": "encore en apprentissage",
          "it": "ancora in apprendimento", "de": "lernt noch", "pl": "trwa uczenie"}


NO_REGULAR_LABELS = {"en": "no regular reheat", "nl": "geen regelmatige opwarming",
                     "fr": "pas de chauffe régulière", "it": "nessun riscaldamento regolare",
                     "de": "keine regelmäßige Aufheizung", "pl": "brak zwykłego dogrzewania"}


@pytest.mark.parametrize(("reason", "labels"), [("low_confidence", LABELS), ("no_regular_reheat", NO_REGULAR_LABELS)])
def test_planner_tile_explains_why_advice_is_unavailable(reason: str, labels: dict[str, str]) -> None:
    """No needed-temperature value at low confidence or without regular reheats."""

    import shutil
    import subprocess

    from tests.test_hotwater_advice_ui import FILES, NODE_LOADER

    if not shutil.which("node"):
        pytest.skip("node not installed")
    if reason == "low_confidence":
        advice = _advise(copy.deepcopy(FIXTURE["profile"]), _reheats())
    else:
        advice = _advise(_confident(), {})
    assert advice["reason"] == reason
    advice["text"] = dadv.text(advice, "en")
    check = TILE.replace("ADVICE", json.dumps(advice))
    proc = subprocess.run(["node", "-e", NODE_LOADER], input=json.dumps({"files": FILES, "check": check}),
                          capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr
    tiles = json.loads(proc.stdout)
    assert set(tiles) == set(labels)
    for lang, tile in tiles.items():
        assert tile["sub"] == labels[lang] and tile["v"] == "—", (lang, tile)


@pytest.mark.parametrize("provenance", ["observed", "field_settings", None])
@pytest.mark.parametrize("has_sample", [False, True])
async def test_without_regular_reheats_only_shows_approximate_timing(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, provenance: str | None, has_sample: bool,
) -> None:
    usage = await _usage(hass, monkeypatch)
    usage.profile = _confident()
    schedule = usage.coordinator.dhw_schedule
    schedule["reheats"] = []
    schedule["legionella"] = {
        **FIXTURE["legionella"],
        **({"scheduled": {"interval": 7, "start_hour": 11, "enabled": 1}}
           if provenance == "field_settings" else {}),
        **({"status": "off"} if provenance is None else {}),
    }
    # Monday 11:00 Brussels time, after the Sunday disinfection. This
    # observation is a daily time reference, not a repeatable schedule.
    sample_ts = NOW - 12 * 3600 - 37 * 60 - 20
    samples = [(sample_ts, 48.3, dhw_usage.dt_.HEATING)] if has_sample else []
    result = await usage.async_advise(NOW, samples)
    assert result["reason"] == "no_regular_reheat"
    assert result["needed_c"] is None and result["advice"] is None and result["text"] is None
    assert "worst" not in result and result["late_reheats"] == []
    assert [row["source"] for row in result["disinfection"]] == ([provenance] if provenance else [])
    assert result["reheats"] == []
    assert result["days"]
    events = [event for day in result["days"] for event in day["events"]]
    assert all(event["reheat_day"] is None and event["needed_c"] is None for event in events)
    if has_sample:
        assert {event["reheat"] for event in events} == {"11:00"}
        assert 0 < max(event["hours"] for event in events) < 24
    else:
        assert {event["reheat"] for event in events} == {None}
        assert {event["hours"] for event in events} == {0.0}


def test_missing_schedule_and_missing_draws_retains_no_pattern_reason() -> None:
    result = _advise({"ready": True, "weekdays": {}}, {})
    assert result["reason"] == "no_pattern" and result["days"] == []
