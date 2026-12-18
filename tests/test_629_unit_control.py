"""#629: the unit's control method and setpoint mode decide whether the
comfort trim can work.

Two Onecta diagnostics (tools/ingest_onecta_diagnostics.py) are replayed:
a unit on room thermostat control with a fixed water temperature (no
offset exists, the trim used to stay silent) and a unit on LWT control
with a curve (offset as a number, the zone climate on/off only since
Onecta 6.x)."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import blueprint_support as bs
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from tests.test_574_blueprint_support import SRC, _setup as _setup_entry
from tests.test_574_blueprints import HASS, TRIM, _automation_attrs, _ctl, _run, _setup, _stop
from tools import ingest_onecta_diagnostics as ing

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests/fixtures/onecta"
P1P2 = ROOT / "tests/fixtures/p1p2/evlq08cv3_hybrid_hc.json"


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    bs._cache.clear()


def _load(hass: HomeAssistant, name: str, drop: tuple[str, ...] = (), states: dict[str, str] | None = None) -> dict[str, str]:
    """Register the fixture's entities as Onecta made them; key -> entity id."""
    reg = er.async_get(hass)
    entry = MockConfigEntry(domain="daikin_onecta")
    entry.add_to_hass(hass)
    device_id = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("daikin_onecta", name)}).id
    out: dict[str, str] = {}
    for i, e in enumerate(json.loads((FIX / f"{name}.json").read_text())["entities"]):
        key = e["translation_key"]
        if key in drop:
            continue
        ent = reg.async_get_or_create(e["domain"], "daikin_onecta", f"{name}_{i}",
                                      suggested_object_id=f"altherma_{key or 'tank'}", translation_key=key,
                                      config_entry=entry, device_id=device_id)
        state = (states or {}).get(key, e["state"])
        hass.states.async_set(ent.entity_id, "unknown" if state is None else str(state), e["attributes"])
        out.setdefault(f"{e['domain']}.{key}", ent.entity_id)
    return out


def _unit(hass: HomeAssistant) -> dict[str, Any]:
    ctl = bs.detect_controls(hass)
    return {**bs.unit_control(hass, ctl), "roles": ctl["onecta"]}


# ---------- the two Onecta installs ----------

async def test_room_thermostat_with_a_fixed_setpoint(hass: HomeAssistant) -> None:
    ids = _load(hass, "room_thermostat_fixed")
    res = _unit(hass)
    assert res["roles"] == {"room_climate": ids["climate.room_temperature"], "lwt_absolute": ids["number.leaving_water_temperature"],
                            "control_mode": ids["sensor.controlmode"], "setpoint_mode": ids["sensor.setpointmode"],
                            "dhw": ids["water_heater.None"]}
    assert "lwt_offset" not in res["roles"]          # 29 °C is absolute: the trim never writes it
    assert {k: res[k] for k in ("source", "control_method", "setpoint_mode", "trim")} == {
        "source": "onecta", "control_method": "room_thermostat", "setpoint_mode": "fixed", "trim": "room_thermostat"}


async def test_lwt_control_with_a_curve_and_the_new_onecta_entities(hass: HomeAssistant) -> None:
    ids = _load(hass, "lwt_weather_dependent")
    res = _unit(hass)
    # Onecta 6.x: the offset is a number; the zone climate keeps on/off only
    assert res["roles"]["lwt_offset"] == ids["number.leaving_water_offset"]
    assert res["roles"]["lwt_offset_climate"] == ids["climate.leaving_water_offset"]
    assert "room_climate" not in res["roles"]
    assert (res["control_method"], res["setpoint_mode"], res["trim"]) == ("lwt", "weather_dependent", "ok")


async def test_the_setpoints_win_over_a_controlmode_that_disagrees(hass: HomeAssistant) -> None:
    _load(hass, "lwt_weather_dependent", states={"controlmode": "room_temperature"})
    assert _unit(hass)["control_method"] == "lwt"
    bs._cache.clear()


async def test_room_climate_and_an_offset_follow_the_reported_mode(hass: HomeAssistant) -> None:
    ids = _load(hass, "lwt_weather_dependent")
    reg = er.async_get(hass)
    offset = reg.async_get(ids["number.leaving_water_offset"])
    assert offset is not None
    reg.async_get_or_create("climate", "daikin_onecta", "room", suggested_object_id="altherma_room",
                            translation_key="room_temperature", device_id=offset.device_id)
    assert _unit(hass)["trim"] == "ok"                       # controlmode: leaving water
    hass.states.async_set("sensor.altherma_controlmode", "room_temperature")
    assert _unit(hass)["trim"] == "room_thermostat"
    hass.states.async_set("sensor.altherma_controlmode", "external_room_temperature")
    res = _unit(hass)                                        # an external thermostat only switches: the curve stays
    assert (res["control_method"], res["trim"]) == ("external_thermostat", "ok")
    hass.states.async_set("sensor.altherma_controlmode", "unavailable")
    assert _unit(hass)["control_method"] is None


async def test_fixed_setpoint_on_lwt_control(hass: HomeAssistant) -> None:
    _load(hass, "room_thermostat_fixed", drop=("room_temperature",), states={"controlmode": "leaving_water_temperature"})
    res = _unit(hass)
    assert (res["control_method"], res["setpoint_mode"], res["trim"]) == ("lwt", "fixed", "fixed_setpoint")


async def test_an_absolute_climate_without_a_setpointmode_sensor_is_fixed(hass: HomeAssistant) -> None:
    er.async_get(hass).async_get_or_create("climate", "daikin_onecta", "lw", suggested_object_id="altherma_lw",
                                           translation_key="leaving_water_temperature")
    res = _unit(hass)
    assert (res["control_method"], res["setpoint_mode"], res["trim"]) == ("lwt", "fixed", "fixed_setpoint")


async def test_weather_dependent_for_cooling_only_is_fixed_for_heating(hass: HomeAssistant) -> None:
    _load(hass, "room_thermostat_fixed", drop=("room_temperature", "leaving_water_temperature"),
          states={"controlmode": "leaving_water_temperature", "setpointmode": "weather_dependent_cooling_fixed_heating"})
    assert _unit(hass)["trim"] == "fixed_setpoint"


def test_no_backend_is_unknown() -> None:
    assert bs.unit_control(None, {"onecta": {}, "p1p2": {}}) == {  # type: ignore[arg-type]
        "source": None, "control_method": None, "setpoint_mode": None, "trim": "unknown"}


# ---------- P1/P2 ----------

def _p1p2(hass: HomeAssistant, over: dict[str, str] | None = None) -> None:
    reg = er.async_get(hass)
    for eid, st in json.loads(P1P2.read_text())["states"].items():
        dom, obj = eid.split(".", 1)
        reg.async_get_or_create(dom, "mqtt", obj, suggested_object_id=obj)
        hass.states.async_set(eid, (over or {}).get(eid, st["state"]))


async def test_p1p2_reads_the_rt_lwt_and_wd_abs_selects(hass: HomeAssistant) -> None:
    _p1p2(hass)
    ctl = bs.detect_controls(hass)
    assert ctl["p1p2"]["setpoint_mode"] == "select.hc_mode_program_wd_abs"
    res = bs.unit_control(hass, ctl)
    assert (res["source"], res["control_method"], res["setpoint_mode"]) == ("p1p2", "lwt", "weather_dependent")
    hass.states.async_set("select.hc_fieldsettings_rt_lwt", "RT")
    assert bs.unit_control(hass, ctl)["trim"] == "room_thermostat"
    hass.states.async_set("select.hc_fieldsettings_rt_lwt", "Ext RT")
    assert bs.unit_control(hass, ctl)["control_method"] == "external_thermostat"
    hass.states.async_set("select.hc_fieldsettings_rt_lwt", "LWT")
    hass.states.async_set("select.hc_mode_program_wd_abs", "ABS")
    has_offset = "lwt_offset" in ctl["p1p2"]
    assert bs.unit_control(hass, ctl)["setpoint_mode"] == ("weather_dependent" if has_offset else "fixed")


def test_method_and_setpoint_words() -> None:
    assert [bs._method_of(v) for v in ("", "LWT", "leaving_water_temperature", "Ext RT", "external_room_temperature",
                                        "RT", "room_temperature", "odd")] == [
        None, "lwt", "lwt", "external_thermostat", "external_thermostat", "room_thermostat", "room_thermostat", None]
    assert [bs._setpoint_of(v) for v in ("WD", "ABS", "weather_dependent_heating_fixed_cooling", "x")] == [
        "weather_dependent", "fixed", "weather_dependent", None]


# ---------- through the integration ----------

async def test_controls_and_the_control_sensor_carry_it(hass: HomeAssistant) -> None:
    ids = _load(hass, "room_thermostat_fixed")
    registry = er.async_get(hass)
    control_mode = registry.async_get(ids["sensor.controlmode"])
    owner = hass.config_entries.async_get_entry(control_mode.config_entry_id)
    registry.async_get_or_create("sensor", "daikin_onecta", "fixture_cycle_source",
                                 suggested_object_id=SRC.split(".")[1], config_entry=owner,
                                 device_id=control_mode.device_id)
    entry = await _setup_entry(hass, {"source_type": "monolithic"})
    ctl = bs.controls_cached(hass, entry)
    assert ctl["unit_control"]["trim"] == "room_thermostat"
    from custom_components.daikin_cycle_ml.control import tracker_of
    tracker = tracker_of(entry.runtime_data)
    assert tracker is not None and tracker.summary()["unit_control"]["trim"] == "room_thermostat"


# ---------- the comfort trim blueprint ----------

def _attrs(trim: str) -> dict[str, Any]:
    uc = {"source": "onecta", "control_method": "room_thermostat" if trim == "room_thermostat" else "lwt",
          "setpoint_mode": "fixed" if trim == "fixed_setpoint" else "weather_dependent", "trim": trim}
    return _automation_attrs(controls=_ctl(backends=["onecta"], onecta={"lwt_offset": "number.hp_leaving_water_offset"},
                                           unit_control=uc))


@HASS
@pytest.mark.parametrize(("trim", "words", "writes"), [("room_thermostat", "[C-07]=0", [1]), ("fixed_setpoint", "weather", [])])
async def test_trim_on_room_thermostat_or_fixed_setpoint(hass: HomeAssistant, tmp_path: Path, freezer: Any,
                                                         trim: str, words: str, writes: list[int]) -> None:
    """#629: a fixed setpoint has no offset: nothing written. #666: room
    thermostat control ([C-07]=2) accepts the offset: warned once, then written."""
    # Keep both runs away from the intentional daily reminder at local noon.
    freezer.move_to("2026-03-15 08:00:00")
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5}, _attrs(trim))
    freezer.tick(3600)
    await _run(hass)                       # first run: the message (and on room thermostat control the step)
    assert [c.data["value"] for c in calls["number.set_value"]] == writes
    note = calls["persistent_notification.create"][0].data
    assert note["notification_id"] == "dcm_blueprint_trim_unit_automation_bp"
    assert words in note["message"] and "Room start/stop" in note["message"]
    assert ("Nothing was written" in note["message"]) is (not writes)
    freezer.tick(3600)
    await _run(hass)                       # later runs: quiet (cooldown), nothing more written
    assert [c.data["value"] for c in calls["number.set_value"]] == writes
    assert len(calls["persistent_notification.create"]) == 1
    await _stop(hass)


@HASS
async def test_trim_still_steps_on_a_suitable_unit_or_a_chosen_entity(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5}, _attrs("ok"))
    freezer.tick(3600)
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [1]
    assert not calls["persistent_notification.create"]
    await _stop(hass)


@HASS
async def test_a_chosen_offset_entity_overrides_the_detection(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5, "offset_entity": "number.hp_leaving_water_offset"},
                         _attrs("room_thermostat"))
    freezer.tick(3600)
    await _run(hass)
    assert [c.data["value"] for c in calls["number.set_value"]] == [1]
    await _stop(hass)


# ---------- the fixture tool ----------

def test_ingest_tool_keeps_only_what_controls_need(tmp_path: Path) -> None:
    diag = {"integration_manifest": {"version": "6.2.1"}, "data": {
        "entities": {
            "a": {"translation_key": "leaving_water_offset", "state": "-2.0", "disabled": False,
                  "attributes": {"min": -10, "max": 10, "step": 1, "mode": "box", "unique_id": "x"}},
            "b": {"translation_key": "ipaddress", "state": "**REDACTED**", "disabled": False},
            "c": {"translation_key": "holiday_end_date", "disabled": True},
            "d": {"translation_key": "schedule", "state": "User defined", "disabled": False, "attributes": {"options": ["User defined"]}},
            "e": {"translation_key": "isinerrorstate", "state": "off", "disabled": False},
            "f": {"translation_key": "refresh", "state": "2026", "disabled": False},
            "g": {"translation_key": "firmwareupdate", "state": "off", "disabled": False, "attributes": {"installed_version": "1"}},
            "h": {"translation_key": None, "state": "heat_pump", "disabled": False, "attributes": {"operation_list": []}},
            "i": {"translation_key": "outdoortemperature", "state": "5", "disabled": False},
            "j": {"translation_key": "leaving_water_offset", "state": "heat", "disabled": False, "attributes": {"hvac_modes": ["off"]}},
        },
        "devices": [{"management_points": [
            {"management_point_type": "climateControl", "characteristics": {"controlMode": {"value": "leavingWaterTemperature"}}},
            {"management_point_type": "gateway", "model_info": {"value": "BRP069A78"}},
            {"management_point_type": "outdoorUnit"}]}]}}
    src = tmp_path / "in.json"
    src.write_text(json.dumps(diag))
    assert ing.main([str(src), "t", "--note", "test", "--out", str(tmp_path / "o")]) == 0
    out = json.loads((tmp_path / "o/t.json").read_text())
    assert out["unit"] == {"controlMode": "leavingWaterTemperature", "gateway_model": "BRP069A78"}
    assert [(e["domain"], e["translation_key"]) for e in out["entities"]] == [
        ("number", "leaving_water_offset"), ("select", "schedule"), ("binary_sensor", "isinerrorstate"),
        ("button", "refresh"), ("update", "firmwareupdate"), ("water_heater", None), ("sensor", "outdoortemperature"),
        ("climate", "leaving_water_offset")]
    assert out["entities"][0]["attributes"] == {"min": -10, "max": 10, "step": 1}


def test_fixtures_hold_nothing_personal() -> None:
    for f in FIX.glob("*.json"):
        text = f.read_text()
        assert "REDACTED" not in text and "unique_id" not in text and "name" not in json.loads(text)["unit"]


# ---------- the card ----------

NODE = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx);
const P = win.DaikinEfficiencyCardParts;
const f = { fill: (s, o) => String(s).replace(/\{(\w+)\}/g, (_, k) => (o && o[k] !== undefined ? o[k] : "")), time: () => "12:00", n1: (x) => String(x) };
const out = {};
for (const lang of ["en", "nl", "fr", "it"]) for (const trim of ["room_thermostat", "fixed_setpoint", "ok"]) {
  const m = { lang, ctl: { state: "manual", names: {}, edit: {}, a: { blueprints: {}, unit_control: { trim } } } };
  out[lang + "_" + trim] = P.control.render(m, null, f, { open: {} });
}
process.stdout.write(JSON.stringify(out));
"""

FRONT = ROOT / "custom_components/daikin_cycle_ml/frontend"


TEXT = {"en": {"limited": "Less effect here", "unsuitable": "Not for this unit"},
        "nl": {"limited": "Minder effect hier", "unsuitable": "Niet voor deze unit"},
        "fr": {"limited": "Moins d&#39;effet ici", "unsuitable": "Pas pour cette unité"},
        "it": {"limited": "Meno effetto qui", "unsuitable": "Non per questa unità"}}


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_control_tab_warns_and_recommends_room_start_stop() -> None:
    files = [str(FRONT / n) for n in (
        "dcm-efficiency-data.js", "dcm-efficiency-ui.js", "dcm-efficiency-ctltext.js", "dcm-efficiency-control.js",
    )]
    res = subprocess.run(["node", "-e", NODE], input=json.dumps({"files": files}), capture_output=True, text=True, check=True)
    html = json.loads(res.stdout)
    for lang in ("en", "nl", "fr", "it"):
        rt, fx, ok = html[f"{lang}_room_thermostat"], html[f"{lang}_fixed_setpoint"], html[f"{lang}_ok"]
        assert 'data-unit="room_thermostat"' in rt and "[C-07]=0" in rt
        assert 'data-unit="fixed_setpoint"' in fx and "data-unit" not in ok
        # Room start/stop first and recommended; the trim last and marked
        assert rt.index('data-add="room_temp_climate_start_stop"') < rt.index('data-add="damped_lwt_comfort_trim"')
        assert 'bpv watch' in rt and 'bpv watch' not in ok
        # #666: room thermostat control: less effect (the offset is written); fixed: not for this unit
        assert TEXT[lang]["limited"] in rt and TEXT[lang]["unsuitable"] in fx
        assert ok.index('data-add="damped_lwt_comfort_trim"') < ok.index('data-add="room_temp_climate_start_stop"')


# ---------- the card in Chromium ----------

SHOTS = Path("/tmp/dcm-629-shots")


def _chromium_ok() -> bool:
    from tests.test_625_blueprint_settings import _playwright
    return bool(_playwright())


@pytest.mark.skipif(not _chromium_ok(), reason="node / playwright not installed")
def test_control_tab_in_chromium() -> None:
    from tests.test_625_blueprint_settings import BROWSER, ORDER, _browser_case, _card_payload, _node
    cases: dict[str, Any] = {}
    for name, lang, trim, dark in (("en_rt", "en", "room_thermostat", False), ("nl_fixed_dark", "nl", "fixed_setpoint", True),
                                   ("fr_rt", "fr", "room_thermostat", False), ("it_fixed", "it", "fixed_setpoint", False)):
        case = {**_browser_case(lang), "dark": dark, "open": True}
        ctl = next(s for s in case["states"].values() if "blueprint_catalog" in (s.get("attributes") or {}))
        ctl["attributes"]["unit_control"] = {"source": "onecta", "trim": trim}
        cases[name] = case
    SHOTS.mkdir(exist_ok=True)
    p = _card_payload()
    r = _node(BROWSER, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "cases": cases, "lists": p["lists"],
                        "imported": {}, "shots": str(SHOTS)})
    for name, res in r.items():
        assert res["errors"] == [] and res["width"], name
        assert (SHOTS / f"{name}.png").stat().st_size > 10_000


async def test_summary_without_an_entry_has_no_unit_control(hass: HomeAssistant) -> None:
    from types import SimpleNamespace

    from custom_components.daikin_cycle_ml.control import ControlTracker
    tracker = ControlTracker(hass, SimpleNamespace(), "E1")
    assert "unit_control" not in tracker.summary()
