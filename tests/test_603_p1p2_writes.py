"""#603: field settings and quiet mode through the P1/P2 bridge only on
unit types that accept them.

The bridge developer: changing field settings (also the heating curve
1-00..1-03) and quiet mode works on split hybrids, possibly on the EJHA04*
monobloc hybrids, and not on most or all full-electric units (EBLA08
ignores them). The bridge reports a value only when it changes on the
Daikin side, so after an ignored write Home Assistant still shows the
requested value: the unit type has to decide before writing.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml.engine import p1p2_writes as pw
from homeassistant.core import HomeAssistant
from tests.test_574_blueprints import CURVE, HASS, SYNC, _automation_attrs, _ctl, _run, _script, _setup, _stop, _vals

GUARD = "mild_weather_turnover_guard.yaml"
QUIET = "select.hc_quiet_quiet_mode"


@pytest.mark.parametrize(("model", "unit", "family", "kind", "basis"), [
    ("evlq08cv3", None, "evlq", pw.KIND_SPLIT_HYBRID, "model"),
    ("custom", "EHYHBH08AV32", None, pw.KIND_SPLIT_HYBRID, "unit_model"),
    ("custom", "EHYKOMB33AA", None, pw.KIND_SPLIT_HYBRID, "unit_model"),
    ("EJHA04AAV3", None, None, pw.KIND_MONOBLOC_HYBRID, "model"),
    ("custom", "ejha04aav3", None, pw.KIND_MONOBLOC_HYBRID, "unit_model"),
    # prod-1: EPRA12EAV3 outdoor, ETVX12S23EJ6V indoor
    ("epra12eav3", "ETVX12S23EJ6V", "epra", pw.KIND_FULL_ELECTRIC, "unit_model"),
    ("ebla08dv3", None, "ebla", pw.KIND_FULL_ELECTRIC, "model"),
    ("EDLA04E2V3", None, None, pw.KIND_FULL_ELECTRIC, "model"),
    ("basisprofiel", None, "evlq", pw.KIND_SPLIT_HYBRID, "family"),
    ("basisprofiel", None, "erga", pw.KIND_FULL_ELECTRIC, "family"),
    ("custom", None, "basisprofiel", pw.KIND_UNKNOWN, "none"),
    (None, "", None, pw.KIND_UNKNOWN, "none"),
])
def test_classify(model: Any, unit: Any, family: Any, kind: str, basis: str) -> None:
    assert pw.classify(model, unit, family) == (kind, basis)


def test_support_levels() -> None:
    assert pw.support("evlq05cv3")["field_settings"] == "yes"
    assert pw.support("ejha04aav3")["quiet_mode"] == "maybe"
    full = pw.support("epra12eav3", "ETVX12S23EJ6V")
    assert (full["field_settings"], full["quiet_mode"], full["lwt_offset"]) == ("no", "no", "yes")
    assert pw.support()["kind"] == pw.KIND_UNKNOWN and pw.support()["quiet_mode"] == "no"
    assert pw.support("evlq05cv3")["confirmed_by_unit"] is False


async def test_controls_carry_the_write_support(hass: HomeAssistant) -> None:
    bs._cache.clear()
    hass.states.async_set("sensor.hc_unit_model", "EJHA04AAV3")
    entry = SimpleNamespace(entry_id="W1", data={"model": "custom"}, options={})
    res = bs.controls_cached(hass, entry)["p1p2_writes"]
    assert res["kind"] == pw.KIND_UNKNOWN and res["basis"] == "none"
    bs._cache.clear()
    hass.states.async_set("sensor.hc_unit_model", "unknown")
    entry = SimpleNamespace(entry_id="W2", data={"model": "epra12eav3"}, options={})
    assert bs.controls_cached(hass, entry)["p1p2_writes"]["quiet_mode"] == "no"
    bs._cache.clear()


def _guard_attrs(writes: dict[str, Any] | None, room_climate: str = "") -> dict[str, Any]:
    p1p2 = {"quiet_mode": QUIET, **({"room_climate": room_climate} if room_climate else {})}
    ctl = _ctl(p1p2=p1p2, **({"p1p2_writes": writes} if writes is not None else {}))
    return _automation_attrs(controls=ctl, automation={"room_c": 22.0, "outdoor_c": 12.0, "turnover_c": 8.0})


@HASS
async def test_guard_auto_skips_quiet_mode_on_full_electric(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    # Keep the explicit trigger between the blueprint's five-minute ticks,
    # including after the two-hour dwell below.
    freezer.move_to("2026-01-15 10:02:30+00:00")
    hass.states.async_set(QUIET, "Always off")
    hass.states.async_set("climate.hc_room_room_heating", "heat")
    freezer.tick(7200)
    attrs = _guard_attrs(pw.support("epra12eav3"), room_climate="climate.hc_room_room_heating")
    calls = await _setup(hass, tmp_path, GUARD, {}, attrs)
    await _run(hass)
    assert not calls["select.select_option"]                       # 1.2.0 selected "Always on" here
    assert _vals(calls["climate.set_hvac_mode"], "hvac_mode") == ["off"]
    await _stop(hass)


@HASS
async def test_guard_auto_uses_quiet_mode_on_hybrids(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    # Keep the explicit trigger between the blueprint's five-minute ticks,
    # including after the two-hour dwell below.
    freezer.move_to("2026-01-15 10:02:30+00:00")
    hass.states.async_set(QUIET, "Always off")
    freezer.tick(7200)
    calls = await _setup(hass, tmp_path, GUARD, {}, _guard_attrs(pw.support("ejha04aav3")))
    await _run(hass)
    assert _vals(calls["select.select_option"], "option") == ["Always on"]
    assert "ignores" not in calls["daikin_cycle_ml.notify"][0].data["message"]
    await _stop(hass)


@HASS
async def test_guard_chosen_quiet_mode_on_full_electric_warns(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    # Keep the explicit trigger between the blueprint's five-minute ticks,
    # including after the two-hour dwell below.
    freezer.move_to("2026-01-15 10:02:30+00:00")
    hass.states.async_set(QUIET, "Always off")
    freezer.tick(7200)
    calls = await _setup(hass, tmp_path, GUARD, {"method": "quiet_mode"}, _guard_attrs(pw.support("ebla08dv3")))
    await _run(hass)
    assert _vals(calls["select.select_option"], "option") == ["Always on"]
    assert "usually ignores quiet mode" in calls["daikin_cycle_ml.notify"][0].data["message"]
    await _stop(hass)


def _sync_attrs(writes: dict[str, Any]) -> dict[str, Any]:
    return _automation_attrs(controls=_ctl(p1p2={**CURVE, "write_budget": "number.hc_bridge_write_budget"},
                                           p1p2_writes=writes))


def _bridge(hass: HomeAssistant) -> None:
    for i, v in enumerate((-10, 15, 35, 25)):
        hass.states.async_set(f"number.hc_fs_1_0{i}", str(v))
    hass.states.async_set("number.hc_bridge_write_budget", "80")


async def test_sync_refuses_on_full_electric(hass: HomeAssistant, tmp_path: Path) -> None:
    _bridge(hass)
    calls = await _setup(hass, tmp_path, SYNC, {"low_amb_lwt": 33}, _sync_attrs(pw.support("epra12eav3")),
                         domain="script")
    await _script(hass)
    assert not calls["number.set_value"]                           # 1.1.0 wrote 33 here
    msg = calls["daikin_cycle_ml.notify"][0].data["message"]
    assert "full-electric" in msg and "only split hybrids" in msg


async def test_sync_override_writes_and_says_not_confirmed(hass: HomeAssistant, tmp_path: Path) -> None:
    _bridge(hass)
    calls = await _setup(hass, tmp_path, SYNC, {"low_amb_lwt": 33, "force_unit_type": True},
                         _sync_attrs(pw.support("epra12eav3")), domain="script")
    await _script(hass)
    assert _vals(calls["number.set_value"], "value") == [33]
    note = calls["daikin_cycle_ml.notify"][0].data
    msg = " ".join(note["message"].split())
    assert note["category"] == "heating_curve_sent"
    assert "Sent to the bridge" in msg and "does not confirm field settings" in msg and "restarts" in msg
    assert "-10 °C outdoors → 33 °C water" in msg


async def test_sync_monobloc_hybrid_writes_with_a_note(hass: HomeAssistant, tmp_path: Path) -> None:
    _bridge(hass)
    calls = await _setup(hass, tmp_path, SYNC, {"low_amb_lwt": 33}, _sync_attrs(pw.support("ejha04aav3")),
                         domain="script")
    await _script(hass)
    assert _vals(calls["number.set_value"], "value") == [33]
    assert "Monobloc hybrid" in calls["daikin_cycle_ml.notify"][0].data["message"]


async def test_unit_model_from_the_catalog_match_first(hass: HomeAssistant) -> None:
    # a code the catalog knows wins (ESPAltherma unit model of a split hybrid)
    hass.states.async_set("sensor.espaltherma_unit_model", "EHYHBH08AV32")
    assert bs._unit_model(hass) == "EHYHBH08AV32"
    assert bs.p1p2_write_support(hass, "custom")["kind"] == pw.KIND_SPLIT_HYBRID
