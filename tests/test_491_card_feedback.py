"""#491: Tweakers feedback on the Efficiency and Performance cards.

Replays the situations from the report on the cards' own code with the
states of the real integration: advice to raise the curve while the room
is comfortable (22.5 ° for 22 °), liquid − LWT below −3 K, the curve
legend, the compressor at 8 rps under a learned 10.4–62 rps range and the
profile inputs. The advice itself is also fixed at the source
(engine/cop_analyzer.py): the raise is never advised for a warm room.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from html import unescape

import pytest

from custom_components.daikin_cycle_ml.engine.cop_analyzer import CopSample, analyze_stooklijn
from tests.test_467_performance_card import FILES as PERF_FILES
from tests.test_467_performance_card import _run as perf_run
from tests.test_467_performance_card import _with_profile
from tests.test_efficiency_native_card import FRONT, ORDER, _case, _set, _settled, _text
from tests.test_efficiency_native_card import _run as eff_run
from tests.test_native_cards_responsive import _playwright

node = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

UNIT = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8')); const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, parseFloat, isFinite,
  RegExp, Error, console: { info() {}, debug() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {},
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } }, setInterval: () => 0, clearInterval: () => 0 });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const R = win.DaikinEfficiencyCardParts.render;
process.stdout.write(JSON.stringify([R.liquidRange([]), R.liquidRange([-5.2, 3, null]), R.liquidRange([-1, 12.4])]));
"""


def _raise(case: dict, room: float) -> dict:
    case = _set(case, "heating_curve_advice", "raise_lwt", step_c=2, doel_setpoint=28.0, besparing_cop_pct=0.0, reason="")
    # #623: the card judges the room on its last hour: the hour holds it
    return _settled(case, room_c=room, room_setpoint_c=22.0)


@pytest.fixture(scope="module")
def eff() -> dict:
    return eff_run({
        "warm": _raise(_case("nl"), 22.5),                 # the report: comfortable room, raise advised
        "cold": _raise(_case("en"), 20.8),
        "lower_cold": _settled(_set(_case("en"), "heating_curve_advice", "lower_lwt", step_c=2, doel_setpoint=24.0,
                                besparing_cop_pct=4.0, reason=""), room_c=20.8, room_setpoint_c=22.0),
        "warm_engine": _set(_case("en"), "heating_curve_advice", "keep", step_c=0, reason="room_warm_enough"),
    })


@node
def test_advice_never_contradicts_the_comfort_reading(eff):
    w = eff["cases"]["warm"]
    assert w["v"]["comfort"] == ["good", "r_ok"] and w["v"]["advice"] == ["good", "ad_room_ok"]
    adv = _text(w["html"]["advice"])
    assert "Verhoog de stooklijn" not in adv and "de kamer is warm genoeg" in adv
    assert "28,0" not in adv                               # the proposed setpoint is not shown either
    assert eff["cases"]["cold"]["v"]["advice"] == ["watch", "ad_raise_room"]
    assert "the room (20.8 °) stays below its setpoint (22 °)" in _text(eff["cases"]["cold"]["html"]["advice"])
    assert eff["cases"]["lower_cold"]["v"]["advice"] == ["good", "ad_floor"]
    assert eff["cases"]["warm_engine"]["v"]["advice"] == ["good", "ad_room_ok"]


@node
def test_curve_legend_shows_every_point_colour_as_a_dot(eff):
    html = eff["cases"]["warm"]["html"]["curve"]
    legend = next(g for g in re.findall(r'<div class="legend">(.*?)</div>', html) if "COP ≥ 5" in g)
    for colour in ("#2E7D32", "#9CCC65", "#FFB300", "var(--secondary-text-color, #8a8a8a)"):
        assert re.search(rf'<i class="dot[^"]*" style="background:{re.escape(colour)}', legend), colour
    assert all(x in unescape(_text(legend)) for x in ("COP ≥ 5", "COP 3,5–5", "COP < 3,5", "Geen COP", "Trendlijn", "Nu"))


@node
def test_liquid_axis_follows_what_was_measured():
    proc = subprocess.run(["node", "-e", UNIT], capture_output=True, text=True, timeout=60, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in ORDER]}))
    assert proc.returncode == 0, proc.stderr
    plain, low, high = json.loads(proc.stdout)
    assert plain == {"lo": -4, "hi": 12}                      # ticks -4 0 4 8 12 (was -2…10 fixed)
    assert low == {"lo": -10, "hi": 10}                       # -5.2 K measured: ticks -10 -5 0 5 10
    assert high == {"lo": -5, "hi": 15}


def _slow(case: dict) -> dict:
    case = _with_profile(case)
    eid = next(k for k, v in case["entities"].items() if v["translation_key"] == "hp_specs")
    specs = case["states"][eid]["attributes"]
    specs.update(rps_min=10.4, rps_max=62, value_sources={**specs.get("value_sources", {}), "rps_min": "learned", "rps_max": "learned"})
    return _set(case, "thermal_power_live", input_rps=8)


@node
def test_compressor_dial_from_zero_and_profile_inputs():
    out = perf_run({"slow": _slow(_case("nl"))}, PERF_FILES)
    r = out["cases"]["slow"]
    assert r["loads"]["compressor"] == pytest.approx(8 / 62 * 100)     # 13 %, was 0 % below the minimum
    html = r["html"] if isinstance(r["html"], str) else json.dumps(r["html"])
    assert html.count('step="any"') >= 6 and 'step="1"' not in html     # 10.4 no longer fails validation
    for ph in ('placeholder="-7"', 'placeholder="35"', 'placeholder="kW"', 'placeholder="COP"'):
        assert ph in html
    assert "Laatste regel: voeg een punt toe uit je datasheet" in _text(html)


def _samples(lwt: float, n: int = 20) -> list[CopSample]:
    return [CopSample(ts=1000.0 + i, outdoor=5.0, lwt=lwt, cop=4.0, mode="heating", data_quality="Good") for i in range(n)]


@pytest.mark.parametrize(("indoor", "rt_sp", "state", "reason"), [
    (22.5, 22.0, "keep", "room_warm_enough"),       # the report: warm room, no raise
    (21.6, 22.0, "keep", "room_warm_enough"),       # within 0.5 K: on setpoint
    (20.8, 22.0, "raise_lwt", ""),                  # cold room: raise
    (21.0, None, "keep", "room_warm_enough"),       # no room setpoint: above the comfort minimum
    (19.5, None, "raise_lwt", ""),                  # below the comfort minimum (20)
])
def test_engine_raises_the_curve_only_for_a_cold_room(indoor, rt_sp, state, reason):
    adv = analyze_stooklijn(_samples(30.0), indoor_avg=indoor, rt_setpoint=rt_sp, setpoint_lwt=26.0, now=1100.0,
                            tracking_lwt=26.0)
    assert (adv.state, adv.reason) == (state, reason)


def test_engine_lowers_the_curve_only_when_the_room_is_not_cold():
    kw = dict(setpoint_lwt=34.0, now=1100.0, tracking_lwt=34.0)
    assert analyze_stooklijn(_samples(30.0), indoor_avg=22.3, rt_setpoint=22.0, **kw).state == "lower_lwt"
    cold = analyze_stooklijn(_samples(30.0), indoor_avg=21.2, rt_setpoint=22.0, **kw)
    assert (cold.state, cold.reason) == ("keep", "comfort_floor_reached")


# ---------- card options: climate_entity (change the curve) + room_entity ----------

CLIMATE = {"entity_id": "climate.altherma_leaving_water_offset", "state": "heat",
           "attributes": {"friendly_name": "Altherma LWT offset", "temperature": 0, "min_temp": -10, "max_temp": 10,
                          "target_temp_step": 1, "current_temperature": 34}}
THERMOSTAT = {"entity_id": "climate.living", "state": "heat",
              "attributes": {"friendly_name": "Living", "current_temperature": 20.6, "temperature": 22}}


def _with_entities(case: dict, *ents: dict, **config) -> dict:
    case["states"] = {**case["states"], **{e["entity_id"]: e for e in ents}}
    return {**case, "config": config}


@pytest.fixture(scope="module")
def opts() -> dict:
    return eff_run({
        # the report's warm room, measured by the card's own room thermostat as cold: raise, apply +2
        "both": _with_entities(_raise(_case("en"), 22.5), CLIMATE, THERMOSTAT,
                               climate_entity=CLIMATE["entity_id"], room_entity=THERMOSTAT["entity_id"]),
        "sensor_room": _with_entities(_raise(_case("en"), 20.8), {"entity_id": "sensor.living_t", "state": "22.4", "attributes": {}},
                                      room_entity="sensor.living_t"),
        "none": _set(_raise(_case("nl"), 22.5), "thermal_power_live", room_c=None),
        "off": _with_entities(_case("en"), {**CLIMATE, "state": "off"}, climate_entity=CLIMATE["entity_id"]),
    })


@node
def test_room_entity_feeds_the_comfort_check(opts):
    both = opts["cases"]["both"]
    assert both["live"]["room"] == 20.6 and both["live"]["roomSp"] == 22       # thermostat: temperature + setpoint
    assert both["v"]["comfort"][1] == "r_cold" and both["v"]["advice"] == ["watch", "ad_raise_room"]
    sr = opts["cases"]["sensor_room"]
    assert sr["live"]["room"] == 22.4 and sr["v"]["advice"] == ["good", "ad_room_ok"]   # sensor: temperature only


@node
def test_climate_entity_changes_the_curve_from_the_advice_tab(opts):
    html = opts["cases"]["both"]["html"]["advice"]
    steps = re.findall(r'data-act="set-lwt" data-v="([-\d.]+)"', html)
    assert steps == ["-1", "1", "2"]                                  # − 1, + 1, apply the advice (+2)
    assert "Apply the advice (+2 °C)" in _text(html) and "Altherma LWT offset" in _text(html)
    assert "card settings" not in _text(html)                         # nothing to ask for
    off = opts["cases"]["off"]["html"]["advice"]
    assert off.count("disabled") == 2 and "The climate entity is off." in _text(off)
    none = _text(opts["cases"]["none"]["html"]["advice"])
    assert "climate_entity" in none and "room_entity" in none         # asked for both, in Dutch
    assert "Voeg je Daikin climate-entiteit" in none and "Voeg een kamersensor of kamerthermostaat" in none


CLICK = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const c = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const p = await b.newPage();
  await p.setContent('<html><body><div id="c"></div></body></html>');
  await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});customElements.define('ha-form', class extends HTMLElement {});" });
  for (const f of c.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
  const r = await p.evaluate(async (c) => {
    const N = Date.parse(c.now); Date.now = () => N; const calls = [];
    const el = document.createElement('daikin-efficiency-card'); el.setConfig(Object.assign({ default_tab: 'advice' }, c.config));
    document.getElementById('c').appendChild(el);
    el.hass = { states: c.states, entities: c.entities, language: 'en', locale: { language: 'en' }, config: c.hass_config, callWS: async () => c.history || ({}),
      callService: async (d, s, data) => {calls.push([d,s,data]); if(c.rejectWrite) throw Error('unavailable'); if(c.deferWrite) return new Promise(resolve=>window.finishWrite=resolve);} };
    await new Promise((r) => setTimeout(r, 100));
    const apply = el.shadowRoot.querySelector('.ctl.apply');
    if (apply) apply.click();
    if(c.deferWrite) {
      const disabled=el.shadowRoot.querySelector('.ctl.apply')?.disabled;
      el.shadowRoot.querySelector('.ctl.apply')?.click();
      const pending=el.shadowRoot.querySelector('[data-lwt-feedback]')?.textContent;
      if(c.changeUser) el.hass={...el.hass,user:{id:'other',is_admin:false}};
      window.finishWrite(); await new Promise(r=>setTimeout(r,60));
      return {calls,disabled,pending,status:el.shadowRoot.querySelector('[data-lwt-feedback]')?.textContent || null};
    }
    if(c.rejectWrite) {
      await new Promise(r=>setTimeout(r,60));
      const status=el.shadowRoot.querySelector('[data-lwt-feedback]');
      return {calls,status:status?.textContent || null};
    }
    return c.inspect ? { calls, label: apply && apply.textContent, disabled: apply && apply.disabled,
      note: el.shadowRoot.querySelector('#root').textContent } : calls;
  }, c);
  process.stdout.write(JSON.stringify(r)); await b.close();
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_apply_button_calls_climate_set_temperature():
    case = _with_entities(_raise(_case("en"), 22.5), CLIMATE, THERMOSTAT,
                          climate_entity=CLIMATE["entity_id"], room_entity=THERMOSTAT["entity_id"])
    proc = subprocess.run(["node", "-e", CLICK], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({**case, "files": [str(FRONT / f) for f in ORDER]}))
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == [["climate", "set_temperature", {"entity_id": CLIMATE["entity_id"], "temperature": 2}]]


# unit metadata, the device's grid/range, and the same Apply UI under a hold
ADVICE_TARGETS = [
    ("number_f", 3.6, "Apply the advice (+3.6 °F)"),
    ("number_f_lower", -3.6, "Apply the advice (-3.6 °F)"),
    ("climate_f", 71.5, "Apply the advice (+3.5 °F)"),
    ("climate_f_entity", 71.5, "Apply the advice (+3.5 °F)"),
    ("fractional", 1.5, "Apply the advice (+1.5 °C)"),
    ("upper", 3.5, "Apply the advice (+1.5 °C)"),
    ("lower", -2.5, "Apply the advice (-1.5 °C)"),
    ("helper", 2, "Apply the advice (+2 °C)"),
    ("helper_f", 3.6, "Apply the advice (+3.6 °F)"),
    ("unavailable", None, None),
    ("unavailable_climate", None, None),
    ("owned", None, None),
    ("historical_owner", 3.6, "Apply the advice (+3.6 °F)"),
    ("bad_unit", None, None),
    ("at_limit", None, None),
]


def _apply_case(scenario: str) -> dict:
    attrs = {"min": -9, "max": 9, "step": 0.1, "unit_of_measurement": "°F",
             "device_class": "temperature_delta"}
    entity = {"entity_id": "number.lwt_offset", "state": "0", "attributes": attrs}
    lower = scenario in ("lower", "number_f_lower")
    room = {**THERMOSTAT, "attributes": {**THERMOSTAT["attributes"], "current_temperature": 22.4}} if lower else THERMOSTAT
    case = _raise(_case("en"), 20.8)
    if lower:
        case = _settled(case, room_c=22.4, room_setpoint_c=22.0)
        case = _set(case, "heating_curve_advice", "lower_lwt", delta_c=-2, doel_setpoint=24.0, besparing_cop_pct=4.0)
    else:
        case = _set(case, "heating_curve_advice", delta_c=2)
    if scenario in ("climate_f", "climate_f_entity", "unavailable_climate"):
        entity = {**CLIMATE, "attributes": {**CLIMATE["attributes"], "temperature": 68, "min_temp": 59,
                                           "max_temp": 86, "target_temp_step": 0.5}}
        if scenario == "climate_f_entity":
            entity["attributes"]["temperature_unit"] = "°F"
        else:
            case["hass_config"] = {"unit_system": {"temperature": "°F"}}
        if scenario == "unavailable_climate":
            entity["state"] = "unavailable"  # stale climate entity still has a setpoint
    elif scenario in ("helper", "helper_f"):
        entity = {**entity, "entity_id": "input_number.lwt_offset",
                  "attributes": {"min": -9, "max": 9, "step": 1}}
        if scenario == "helper_f":
            entity["attributes"].update(step=0.1, unit_of_measurement="°F")
        case["hass_config"] = {"unit_system": {"temperature": "°F"}}
    elif scenario in ("fractional", "upper", "lower", "at_limit"):
        attrs.update(min=-2.5 if scenario != "fractional" else -9, max=4, step=1.5, unit_of_measurement="°C")
        entity["state"] = {"upper": "2", "lower": "-1", "at_limit": "3.5"}.get(scenario, "0")
    elif scenario == "bad_unit":
        attrs["unit_of_measurement"] = "%"
    elif scenario in ("owned", "historical_owner"):
        owner = "automation.trim"
        # Effective per-entity ownership, not the presence of a recent report,
        # suppresses Apply. Historical reports remain visible (#683).
        owners = {entity["entity_id"]: owner} if scenario == "owned" else {}
        case = _set(case, "control", "blueprint" if owners else "manual", active=[owner],
                    controllers={owner: {"role": "lwt_offset"}}, controlled_entities=owners)
    elif scenario == "unavailable":
        entity["state"] = "unavailable"
    return _with_entities(case, entity, room, climate_entity=entity["entity_id"], room_entity=room["entity_id"])


@node
def test_apply_button_renders_target_and_effective_delta():
    cases = eff_run({k: _apply_case(k) for k, _, _ in ADVICE_TARGETS})["cases"]
    for k, target, label in ADVICE_TARGETS:
        html = cases[k]["html"]["advice"]
        value = re.search(r'class="ctl apply" data-act="set-lwt" data-v="([^"]+)"', html)
        if target is None:
            assert value is None, k
        else:
            assert value and float(value.group(1)) == target, k
            assert label in _text(html).replace("\N{MINUS SIGN}", "-"), k


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
@pytest.mark.parametrize(("scenario", "expected", "label"), ADVICE_TARGETS)
def test_apply_advice_converts_delta_and_snaps_to_native_step(scenario, expected, label):
    case = _apply_case(scenario)
    entity_id = case["config"]["climate_entity"]
    proc = subprocess.run(["node", "-e", CLICK], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({**case, "inspect": True, "files": [str(FRONT / f) for f in ORDER]}))
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    if expected is None:
        assert result["calls"] == [] and (result["label"] is None or result["disabled"])
        if scenario == "bad_unit":
            assert "temperature unit" in result["note"]
        return
    domain = entity_id.split(".")[0]
    service, field = ("set_temperature", "temperature") if domain == "climate" else ("set_value", "value")
    assert result["calls"] == [[domain, service, {"entity_id": entity_id, field: expected}]]
    assert result["label"].replace("\N{MINUS SIGN}", "-") == label


@pytest.fixture(scope="module")
def pops() -> dict:
    c = _case("en")
    sensor = next(k for k, v in c["entities"].items() if v["translation_key"] == "cop_curve_recent")
    first = next(row for row in c["states"][sensor]["attributes"]["points"] if row["mode"] == "heating")
    return eff_run({k: {**c, "ui": {"bucket": "r"+str(first["ts"]) if k == "r0" else k}} for k in ("r0", "now", "2-4", "r999")})


@node
def test_every_curve_dot_has_a_pop_up_with_its_explanation(pops):
    r0 = pops["cases"]["r0"]["html"]["curve"]
    assert len(re.findall(r'data-act="bucket" data-key="r\d+"', r0)) >= 1     # grey dots are tappable
    assert 'data-key="now"' in r0 and "Tap a dot for its explanation." in _text(r0)
    assert "Rings = one hour of heating in the last 48 h" in _text(r0)

    def popup(key):
        chart = pops["cases"][key]["html"]["curve"]
        match = re.search(r'<div class="pop"[^>]*>.*?</button>', chart)
        assert match is not None, key
        detail = match.group()
        if key == "r0":
            assert re.search(r'data-key="r\d+" role="region"', detail)
        else:
            assert f'data-key="{key}" role="region"' in detail
        assert 'aria-label="Close point details"' in detail
        return _text(detail)

    recent = popup("r0")
    assert "Heating hour:" in recent and "Hourly summary, not a live sensor reading." in recent
    assert "Outdoor 5 °C" in recent and "Leaving water 33 °C" in recent
    assert "COP 5.3" in recent and "samples 11" in recent
    now = popup("now")
    assert "Now Outdoor 5.2 °C" in now and "COP 5.3" in now and "heat 5 kW" in now
    band = popup("2-4")
    assert "Outdoor band: 2-4 °C" in band and "samples 219" in band
    assert "Measured average during steady heating" in band
    assert 'class="pop"' not in pops["cases"]["r999"]["html"]["curve"]   # unknown dot: no pop-up


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_manual_apply_failed_service_reports_uncertain_result():
    case = _apply_case("number_f")
    proc = subprocess.run(["node", "-e", CLICK], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({**case, "rejectWrite": True, "files": [str(FRONT / f) for f in ORDER]}))
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert len(result["calls"]) == 1
    assert "not certain" in result["status"].lower()
    assert "check" in result["status"].lower()


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
@pytest.mark.parametrize("switch_user", [False, True])
def test_manual_apply_pending_waits_and_old_feedback_isolated(switch_user):
    case = _apply_case("number_f")
    proc = subprocess.run(["node", "-e", CLICK], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({**case, "deferWrite": True, "changeUser": switch_user, "files": [str(FRONT / f) for f in ORDER]}))
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert len(result["calls"]) == 1 and result["disabled"] is True
    assert "Sending" in result["pending"]
    if switch_user:
        assert result["status"] is None
    else:
        assert "Request sent" in result["status"] and "Check" in result["status"]


@node
def test_selected_recent_curve_hour_is_stable_when_older_hours_drop_or_arrive():
    case = _case("en")
    chart = eff_run({"initial": case})["cases"]["initial"]["html"]["curve"]
    key = re.search(r'data-act="bucket" data-key="(r[^" ]+)"', chart).group(1)
    sensor = next(k for k, v in case["entities"].items() if v["translation_key"] == "cop_curve_recent")
    rows = case["states"][sensor]["attributes"]["points"]
    original = next(row for row in rows if row["mode"] == "heating")
    selected = {**case, "ui": {"bucket": key}}
    altered = json.loads(json.dumps(selected))
    altered["states"][sensor]["attributes"]["points"].insert(0, {**original, "ts": original["ts"]-3600,
        "outdoor_mean": -9, "lwt_mean": 47})
    charts = eff_run({"before": selected, "after": altered})["cases"]
    def popup(name):
        return _text(re.search(r'<div class="pop"[^>]*>.*?</button>', charts[name]["html"]["curve"]).group())
    assert popup("before") == popup("after")
    altered["states"][sensor]["attributes"]["points"] = [row for row in altered["states"][sensor]["attributes"]["points"]
        if row["ts"] != original["ts"]]
    gone = eff_run({"gone": altered})["cases"]["gone"]["html"]["curve"]
    assert 'class="pop"' not in gone
