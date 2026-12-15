"""#625: the blueprints take the house settings, wider when they hunt.

The control sensor's ``suggestions`` fit the house (home profile, learned
turnover). Every automation of an official blueprint gets its own copy
(``tuned``): one step wider per hunting episode, one step back after two
quiet weeks. A blueprint with "Use the house settings" on (the default
from 1.3.0 / 1.2.0 / 1.4.0) reads its copy at every run; one with its own
values shows what differs and the Efficiency card syncs it. The card also
compares the installed blueprint files with the versions this release
ships and updates them (blueprint/import + blueprint/save)."""
from __future__ import annotations

import re
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from custom_components.daikin_cycle_ml import control
from custom_components.daikin_cycle_ml.const import DOMAIN, VERSION
from custom_components.daikin_cycle_ml.engine import alert_texts as at
from custom_components.daikin_cycle_ml.engine import blueprint_tuning as bt
from custom_components.daikin_cycle_ml.engine import control_tracker as ct
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup as _setup_entry
from tests.test_574_blueprints import HASS, TRIM, _automation_attrs, _run, _setup, _stop, _vals
from tests.test_574_control import _eid, _refresh
from tests.test_574_control_card import _node
from tests.test_efficiency_native_card import FRONT, ORDER
from tests.test_native_cards_responsive import _playwright

ROOT = Path(__file__).resolve().parent.parent
BP = ROOT / "blueprints"
DAY = 86400.0


class _Loader(yaml.SafeLoader):
    pass


_Loader.add_constructor("!input", lambda loader, node: {"!input": loader.construct_scalar(node)})


def _bp(name: str) -> tuple[str, dict[str, Any]]:
    path = BP / bt.BLUEPRINT_DOMAIN[name] / "daikin_cycle_ml" / f"{name}.yaml"
    text = path.read_text(encoding="utf-8")
    return text, yaml.load(text, Loader=_Loader)   # noqa: S506 - SafeLoader subclass


def _inputs(doc: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in doc["blueprint"]["input"].items():
        if isinstance(val, dict) and "input" in val:
            out.update(val["input"])
        else:
            out[key] = val
    return out


# ---------- the blueprint files ----------

@pytest.mark.parametrize("name", list(bt.BLUEPRINT_VERSIONS))
def test_versions_are_the_files(name: str) -> None:
    text, doc = _bp(name)
    want = bt.BLUEPRINT_VERSIONS[name]
    assert re.search(r"Version\s+(\d+(?:\.\d+)+)", doc["blueprint"]["description"]).group(1) == want
    assert f'bp_version: "{want}"' in text or f"bp_version: '{want}'" in text or f"bp_version: {want}" in text


@pytest.mark.parametrize("name", list(bt.INPUTS))
def test_inputs_defaults_and_house_reads(name: str) -> None:
    text, doc = _bp(name)
    inputs = _inputs(doc)
    house = inputs[bt.HOUSE_INPUT]
    assert house["default"] is True and "boolean" in house["selector"]
    for inp, (key, default) in bt.INPUTS[name].items():
        assert inputs[inp]["default"] == default, (name, inp)
        assert f"!input {inp}" in text and f"house.get('{key}'" in text, (name, inp)
    for key, *_ in bt.WIDEN[name]:
        assert key in {k for k, _d in bt.INPUTS[name].values()}, (name, key)
    # every key the blueprint reads is one the control sensor has
    sugg = ct.suggestions({}, None)
    assert {k for k, _d in bt.INPUTS[name].values()} <= set(sugg)


def test_catalog_points_at_the_release_tag() -> None:
    cat = bt.catalog(f"v{VERSION}")
    assert set(cat) == set(bt.BLUEPRINT_VERSIONS)
    assert cat["p1p2_curve_sync"]["domain"] == "script"
    for name, row in cat.items():
        assert row["url"] == (f"https://raw.githubusercontent.com/elRadix/daikin_cycle_ml/v{VERSION}/blueprints/"
                              f"{row['domain']}/daikin_cycle_ml/{name}.yaml")
        assert (BP / row["domain"] / "daikin_cycle_ml" / f"{name}.yaml").is_file()


# ---------- tuning ----------

def test_tune_widens_once_per_episode_and_relaxes() -> None:
    st: dict[str, Any] = {}
    hunt = {"automation.trim": "damped_lwt_comfort_trim", "automation.x": "learning_phase_guard"}
    assert bt.tune(st, 1000.0, hunt) is True
    assert st["tuning"] == {"automation.trim": {"level": 1, "ts": 1000.0, "blueprint": "damped_lwt_comfort_trim"}}
    assert bt.tune(st, 1000.0 + DAY, hunt) is False                 # same episode
    for i in range(2, 7):
        bt.tune(st, 1000.0 + i * 2 * DAY, hunt)
    assert st["tuning"]["automation.trim"]["level"] == bt.MAX_LEVEL
    last = st["tuning"]["automation.trim"]["ts"]
    assert bt.tune(st, last + 13 * DAY, {}) is False                 # quiet, not two weeks yet
    assert bt.tune(st, last + 14 * DAY, {}) is True
    assert st["tuning"]["automation.trim"]["level"] == bt.MAX_LEVEL - 1
    t = last + 14 * DAY
    for _ in range(bt.MAX_LEVEL - 1):
        t += 14 * DAY
        bt.tune(st, t, {})
    assert st["tuning"] == {}


def test_normalize_repairs_a_stored_map() -> None:
    assert bt.normalize(None) == {} and bt.normalize([1]) == {}
    raw = {"a": {"level": 9, "ts": "5", "blueprint": "x"}, "b": {"level": 0}, "c": "junk", "d": {"level": "2"}}
    assert bt.normalize(raw) == {"a": {"level": 4, "ts": 5.0, "blueprint": "x"},
                                 "d": {"level": 2, "ts": 0.0, "blueprint": ""}}
    # the tracker keeps it through a restart
    st = ct.normalize({**ct.new_state(), "tuning": raw})
    assert st["tuning"]["a"]["level"] == 4 and ct.new_state()["tuning"] == {}


def test_tuned_values_round_and_stop_at_their_limit() -> None:
    base = ct.suggestions({"heating_system": "fan_coils"}, None)
    assert (base["cooldown_h"], base["deadband_k"]) == (1.0, 0.3)
    assert bt.tuned(base, "damped_lwt_comfort_trim", 0) == base
    one = bt.tuned(base, "damped_lwt_comfort_trim", 1)
    assert (one["cooldown_h"], one["deadband_k"]) == (1.5, 0.4)
    four = bt.tuned(base, "damped_lwt_comfort_trim", 4)
    assert (four["cooldown_h"], four["deadband_k"]) == (5.0, 0.7)
    room = bt.tuned(base, "room_temp_climate_start_stop", 2)
    assert (room["hysteresis_k"], room["min_on_min"], room["min_off_min"]) == (
        round(base["hysteresis_k"] + 0.2, 1), base["min_on_min"] + 30, base["min_off_min"] + 30)
    assert isinstance(room["min_on_min"], int)
    capped = bt.tuned({"cooldown_h": 10, "guard_hysteresis_k": 1.9, "deadband_k": None}, "damped_lwt_comfort_trim", 4)
    assert capped["cooldown_h"] == 12.0 and capped["deadband_k"] is None
    assert bt.tuned({"guard_hysteresis_k": 1.9}, "mild_weather_turnover_guard", 3)["guard_hysteresis_k"] == 2.0
    assert bt.tuned(base, "learning_phase_guard", 3) == base
    assert bt.describe("damped_lwt_comfort_trim", one) == {"cooldown_h": 1.5, "deadband_k": 0.4}


def test_house_or_own_settings_and_the_diff() -> None:
    trim = "damped_lwt_comfort_trim"
    assert bt.uses_house(trim, {}, "1.3.0") and bt.uses_house(trim, {}, "1.10.0")
    assert not bt.uses_house(trim, {}, "1.2.1") and not bt.uses_house(trim, {}, None) and not bt.uses_house(trim, {}, "x.y")
    assert bt.uses_house(trim, {"house_settings": True}, None)
    assert not bt.uses_house(trim, {"house_settings": False}, "1.3.0")
    assert not bt.uses_house("learning_phase_guard", {}, "9.9.9")
    vals = {"cooldown_h": 1.5, "deadband_k": 0.4, "min_offset_k": -3, "max_offset_k": 3, "min_lwt_c": 25, "max_lwt_c": 50}
    diff = bt.sync_diff(trim, {"cooldown_hours": "1.5", "deadband": "x"}, vals)
    assert diff == [{"input": "deadband", "key": "deadband_k", "current": None, "suggested": 0.4}]
    assert [d["input"] for d in bt.sync_diff(trim, {}, vals)] == ["deadband", "cooldown_hours"]   # the defaults 0.3 / 3
    assert bt.sync_diff(trim, {}, {}) == []
    assert bt.inputs_for(trim, vals) == {"deadband": 0.4, "min_offset": -3, "max_offset": 3, "cooldown_hours": 1.5,
                                          "min_lwt": 25, "max_lwt": 50}
    inst = {"automation.a": {"blueprint": trim, "inputs": {}}, "automation.b": {"blueprint": trim, "inputs": {"house_settings": False}},
            "automation.c": {"blueprint": "learning_phase_guard", "inputs": {}}, "automation.d": {}}
    per = bt.per_automation(vals, {"automation.b": {"level": 1, "blueprint": trim}}, inst, {"automation.a": "1.3.0"})
    assert set(per) == {"automation.a", "automation.b"}
    assert per["automation.a"] == {"values": vals, "level": 0, "house": True, "sync": []}
    assert per["automation.b"]["level"] == 1 and per["automation.b"]["values"]["cooldown_h"] == 2.5
    assert [d["input"] for d in per["automation.b"]["sync"]] == ["deadband", "cooldown_hours"]


# ---------- the integration ----------

def _ent(eid: str, path: str, inputs: dict[str, Any] | None) -> SimpleNamespace:
    raw = {"use_blueprint": {"path": path, "input": inputs}} if inputs is not None else None
    return SimpleNamespace(entity_id=eid, referenced_blueprint=path, raw_config=raw)


async def test_fan_coil_trim_hunts_and_gets_wider_settings(hass: HomeAssistant) -> None:
    """The reported case: fan coils (1.0 h cooldown, 0.3 K deadband) and a
    trim that reversed itself 3 times. Before #625 the alert pointed at the
    same static suggestions; now the trim's copy is one step wider and the
    alert names the new values."""
    entry = await _setup_entry(hass, {"compressor_rps_threshold": 3, "heating_system": "fan_coils"})
    hass.data["automation"] = SimpleNamespace(entities=[
        _ent("automation.trim", "elRadix/damped_lwt_comfort_trim.yaml", {"cooldown_hours": 1}),
        _ent("automation.own", "elRadix/damped_lwt_comfort_trim.yaml", {"house_settings": False, "cooldown_hours": 1}),
        _ent("automation.yaml_only", "elRadix/room_temp_climate_start_stop.yaml", None)])
    for eid in ("automation.trim", "automation.own", "automation.yaml_only"):
        hass.states.async_set(eid, "on")
    for old, new in ((0, 1), (1, 0), (0, 1), (1, 0)):
        await hass.services.async_call(DOMAIN, "report_action", {
            "automation": "automation.trim", "blueprint": "damped_lwt_comfort_trim", "version": "1.3.0", "kind": "step",
            "entity": "number.hp_offset", "old": old, "new": new, "cooldown_h": 1, "target": 21, "at_limit": False},
            blocking=True, return_response=True)
    tracker = control.tracker_of(entry.runtime_data)
    states, ctx = tracker.alerts()
    assert states["blueprint_hunting"] and "tuned_values" not in ctx["blueprint_hunting"]   # not widened yet
    await tracker._on_interval()
    assert tracker.state["tuning"]["automation.trim"]["level"] == 1
    tracker.tune()                                                      # same episode: no second step
    assert tracker.state["tuning"]["automation.trim"]["level"] == 1
    _states, ctx = tracker.alerts()
    hunt = ctx["blueprint_hunting"]
    assert hunt["tuned_values"] == {"cooldown_h": 1.5, "deadband_k": 0.4}
    await _refresh(hass, entry)
    a = hass.states.get(_eid(hass, entry, "control")).attributes
    assert a["suggestions"]["cooldown_h"] == 1.0
    assert a["tuned"]["automation.trim"]["cooldown_h"] == 1.5 and a["tuned"]["automation.own"]["cooldown_h"] == 1.0
    trim, own = a["blueprints"]["automation.trim"], a["blueprints"]["automation.own"]
    assert (trim["house"], trim["level"], trim["sync"]) == (True, 1, [])
    assert own["house"] is False and own["level"] == 0
    assert {d["input"] for d in own["sync"]} == {"min_lwt"}           # fan coils: 30 °C, its default 25 °C
    assert a["blueprints"]["automation.yaml_only"]["house"] is False   # no version reported, no inputs
    assert a["blueprint_catalog"]["damped_lwt_comfort_trim"]["version"] == bt.BLUEPRINT_VERSIONS["damped_lwt_comfort_trim"]
    # M7.5: the Update button imports from the branch this build belongs to, not the version tag
    assert a["blueprint_catalog"] == bt.catalog(bt.BLUEPRINT_REF)
    # the alert text names the new values in every language
    words = {"en": "cooldown 1.5 h, deadband 0.4 K", "nl": "1,5 u", "fr": "1,5 h", "it": "1,5 h"}
    for lang, w in words.items():
        todo = at.message_parts("blueprint_hunting", {**hunt, "count": 3}, lang)["todo"]
        assert w in todo, (lang, todo)
    plain = at.message_parts("blueprint_hunting", {"automation": "a", "count": 3}, "en")["todo"]
    assert "suggested values are on the control sensor" in plain
    odd = at.message_parts("blueprint_hunting", {"tuned_values": {"x": 1, "cooldown_h": None}}, "en")["todo"]
    assert odd == plain
    # and the stored tuning survives a restart of the tracker state
    assert ct.normalize(tracker.state)["tuning"]["automation.trim"]["level"] == 1


def test_sensor_keeps_the_large_attributes_out_of_the_recorder() -> None:
    from custom_components.daikin_cycle_ml import sensor
    names = {cls.__name__: getattr(cls, "_unrecorded_attributes", frozenset()) for cls in vars(sensor).values()
             if isinstance(cls, type)}
    assert any({"tuned", "blueprint_catalog"} <= set(v) for v in names.values())


# ---------- the blueprint at a run ----------

CTL = "sensor.dcm_control"


def _with_ctl() -> dict[str, Any]:
    attrs = _automation_attrs()
    attrs["entity_map"]["sensor"]["control"] = CTL
    return attrs


def _ctl_state(hass: HomeAssistant, tuned: dict[str, Any] | None, sugg: dict[str, Any]) -> None:
    hass.states.async_set(CTL, "blueprint", {"suggestions": sugg, **({"tuned": tuned} if tuned is not None else {})})


SUGG = {"cooldown_h": 1.0, "deadband_k": 0.3, "min_offset_k": -3, "max_offset_k": 3, "min_lwt_c": 25, "max_lwt_c": 50}


@HASS
async def test_trim_takes_its_tuned_copy(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    _ctl_state(hass, {"automation.bp": {**SUGG, "cooldown_h": 1.5, "deadband_k": 0.4}}, SUGG)
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 6}, _with_ctl())
    freezer.tick(3600)
    await _run(hass)                       # 1 h: the tuned 1.5 h cooldown still holds (the input's 6 h is not used)
    assert not calls["number.set_value"]
    freezer.tick(3600)
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [1]
    assert _vals(calls["daikin_cycle_ml.report_action"], "cooldown_h")[-1] == 1.5
    await _stop(hass)


@HASS
async def test_trim_takes_the_house_suggestions_without_a_copy(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    _ctl_state(hass, None, {**SUGG, "deadband_k": 1.5})
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5}, _with_ctl())
    freezer.tick(3 * 3600)
    await _run(hass)                       # room 1 K low, inside the house deadband of 1.5 K
    assert not calls["number.set_value"]
    await _stop(hass)


@HASS
async def test_trim_with_house_settings_off_keeps_its_inputs(hass: HomeAssistant, tmp_path: Path, freezer: Any) -> None:
    hass.states.async_set("number.hp_leaving_water_offset", "0")
    _ctl_state(hass, {"automation.bp": {**SUGG, "deadband_k": 1.5, "cooldown_h": 8}}, SUGG)
    calls = await _setup(hass, tmp_path, TRIM, {"cooldown_hours": 0.5, "house_settings": False}, _with_ctl())
    freezer.tick(3600)
    await _run(hass)
    assert _vals(calls["number.set_value"], "value") == [1]
    assert _vals(calls["daikin_cycle_ml.report_action"], "cooldown_h")[-1] == 0.5
    await _stop(hass)


# ---------- the card: Sync and Update ----------

CLICKS = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Promise, Set,
  parseFloat, isFinite, RegExp, Error, console: { info() {}, log() {}, warn() {}, debug() {} },
  HTMLElement: class {}, CustomEvent: class {}, Event: class {}, document: {},
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } },
  setInterval: () => 0, clearInterval: () => 0 });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const P = win.DaikinEfficiencyCardParts, B = P.bpsync;
const flush = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
(async () => {
  const out = { ws: [], api: [], html: {} };
  const cfg = { id: 'trim1', alias: 'Trim', use_blueprint: { path: 'elRadix/damped_lwt_comfort_trim.yaml', input: { cooldown_hours: 1 } } };
  const mk = (over) => Object.assign({ states: D.states, user: { is_admin: true }, language: 'en',
    callWS: async (m) => { out.ws.push(m);
      if (m.type === 'blueprint/list') return D.lists[m.domain];
      if (m.type === 'blueprint/import') return D.imported[m.url];
      if (m.type === 'blueprint/save') { if (D.saveFails) throw new Error('save refused'); return {}; } },
    callApi: async (method, path, body) => { out.api.push([method, path, body ? JSON.parse(JSON.stringify(body)) : null]);
      if (method === 'GET') return JSON.parse(JSON.stringify(path.endsWith('trim1') ? cfg : { id: 'x' })); return { result: 'ok' }; } }, over || {});
  const c = { a: D.attrs, names: { 'automation.own': 'Own trim', 'automation.trim': 'Comfort trim' }, lang: 'en',
    edit: { 'automation.own': '/config/automation/edit/trim1', 'script.curve': '/config/script/edit/curve' } };
  const card = (hass) => ({ _ui: {}, _hass: hass, _sig: 1, _draw() {}, _lastModel: { lang: D.lang || 'en', ctl: c } });
  const el = (a) => ({ getAttribute: () => a });
  for (const lang of ['en', 'nl', 'fr', 'it']) {
    c.lang = lang;
    out.html[lang] = { house: B.badge(c, 'automation.trim', {}), own: B.badge(c, 'automation.own', {}),
      ask: B.badge(c, 'automation.own', { bsAsk: 'automation.own' }), none: B.badge(c, 'automation.plain', {}) };
  }
  c.lang = 'en';
  out.html.busy = B.badge(c, 'automation.own', { bsBusy: 'automation.own' });
  out.html.script = B.badge(c, 'script.curve', {});
  out.html.equal = B.badge(c, 'automation.same', {});
  c.a.blueprints['automation.yaml'] = c.a.blueprints['automation.own']; out.html.yaml = B.badge(c, 'automation.yaml', {}); delete c.a.blueprints['automation.yaml'];
  /* the updates section: loading, no admin, loaded */
  out.upd = { loading: B.updates(c, {}), denied: B.updates(c, { bsList: { denied: true } }) };
  const k = card(mk());
  B.load(k); B.load(k); await flush();
  out.list = k._ui.bsList; out.listCalls = out.ws.length;
  out.upd.loaded = B.updates(c, k._ui);
  out.upd.none = B.updates(c, { bsList: {} });
  out.upd.busy = B.updates(c, { bsList: k._ui.bsList, bsBusy: 'upd:damped_lwt_comfort_trim' });
  /* sync: ask, cancel, write */
  await B.click(k, el('automation.own'), 'bs-sync'); out.ask = k._ui.bsAsk;
  await B.click(k, el(null), 'bs-no'); out.cancel = k._ui.bsAsk;
  D.states['automation.own'].attributes.id = 'trim1';
  await B.click(k, el('automation.own'), 'bs-yes'); out.synced = k._ui.bsMsg; out.syncBusy = k._ui.bsBusy;
  out.msgHtml = B.badge(c, 'automation.own', k._ui);
  D.states['automation.own'].attributes.id = 'x';
  await B.click(k, el('automation.own'), 'bs-yes'); out.notBp = k._ui.bsMsg;
  delete D.states['automation.own'].attributes.id;
  await B.click(k, el('automation.own'), 'bs-yes'); out.noId = k._ui.bsMsg;
  /* update: wrong version refused, then the right one saved and the list read again */
  out.ws = [];
  await B.click(k, el('mild_weather_turnover_guard'), 'bs-upd'); out.badVer = k._ui.bsMsg;
  await B.click(k, el('damped_lwt_comfort_trim'), 'bs-upd'); await flush();
  out.updated = k._ui.bsMsg; out.updWs = out.ws.slice(); out.afterList = k._ui.bsList;
  out.updHtml = B.updates(c, k._ui);
  D.saveFails = true;
  await B.click(k, el('damped_lwt_comfort_trim'), 'bs-upd'); out.saveFail = k._ui.bsMsg;
  await B.click(k, el('learning_phase_guard'), 'bs-upd'); out.missing = k._ui.bsMsg;
  /* not an administrator, no model, no callWS */
  const user = card(mk({ user: { is_admin: false } }));
  B.load(user); out.userList = user._ui.bsList;
  await B.click(user, el('automation.own'), 'bs-yes'); out.userSync = user._ui.bsMsg;
  const bare = card({ states: {} }); B.load(bare); out.bare = bare._ui.bsList === undefined;
  out.noModel = await B.click({ _ui: {}, _lastModel: null }, el('x'), 'bs-sync');
  out.ver = [B.verOf('Steps the water. Version 1.3.0. Read'), B.verOf(null), B.cmp('1.2.1', '1.3.0'), B.cmp('1.10.0', '1.9.0'), B.cmp('1.3', '1.3.0')];
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


def _card_payload() -> dict[str, Any]:
    cat = bt.catalog(f"v{VERSION}")
    trim_url = cat["damped_lwt_comfort_trim"]["url"]
    mild_url = cat["mild_weather_turnover_guard"]["url"]
    md = lambda v: {"name": "x", "description": f"Does things. Version {v}. Read the guide."}   # noqa: E731
    curve_url = cat["p1p2_curve_sync"]["url"]
    attrs = {"blueprints": {
        "automation.trim": {"blueprint": "damped_lwt_comfort_trim", "house": True, "level": 1, "sync": []},
        "automation.own": {"blueprint": "damped_lwt_comfort_trim", "house": False, "level": 0,
                           "sync": [{"input": "cooldown_hours", "key": "cooldown_h", "current": 1, "suggested": 1.5},
                                    {"input": "deadband", "key": "deadband_k", "current": None, "suggested": 0.4}]},
        "automation.same": {"blueprint": "damped_lwt_comfort_trim", "house": False, "level": 0, "sync": []},
        "script.curve": {"blueprint": "p1p2_curve_sync", "house": False, "level": 0, "sync": [{"input": "a", "key": "k", "current": 1, "suggested": 2}]},
        "automation.plain": {"blueprint": "learning_phase_guard"}},
        "blueprint_catalog": cat}
    lists = {"automation": {
        "elRadix/damped_lwt_comfort_trim.yaml": {"metadata": {**md("1.2.1"), "source_url": trim_url}},
        "elRadix/mild_weather_turnover_guard.yaml": {
            "metadata": {**md(bt.BLUEPRINT_VERSIONS["mild_weather_turnover_guard"]), "source_url": mild_url}},
        "homeassistant/motion_light.yaml": {"metadata": md("1.0.0")},
        "daikin_cycle_ml/learning_phase_guard.yaml": {"error": "bad yaml"}},
        "script": {"daikin_cycle_ml/p1p2_curve_sync.yaml": {"metadata": {"name": "Curve sync", "description": "No version here.", "source_url": curve_url}}}}
    imported = {trim_url: {"raw_data": "blueprint: new", "blueprint": {"metadata": md(bt.BLUEPRINT_VERSIONS["damped_lwt_comfort_trim"])}},
                mild_url: {"raw_data": "blueprint: old", "blueprint": {"metadata": md("1.0.0")}}}
    states = {"automation.own": {"entity_id": "automation.own", "state": "on", "attributes": {}}}
    return {"attrs": attrs, "lists": lists, "imported": imported, "states": states}


@pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
def test_card_sync_and_update() -> None:
    p = _card_payload()
    files = [str(FRONT / f) for f in ORDER]
    r = _node(CLICKS, {"files": files, **p})
    h = r["html"]
    assert "Uses the house settings, 1 step(s) wider after it hunted" in h["en"]["house"]
    assert "Own settings: 2 differ from the house settings" in h["en"]["own"] and 'data-act="bs-sync"' in h["en"]["own"]
    assert "Write these values into Own trim?" in h["en"]["ask"] and "Cooldown" in h["en"]["ask"] and "1 → 1.5" in h["en"]["ask"]
    assert "— → 0.4" in h["en"]["ask"] and 'data-act="bs-yes"' in h["en"]["ask"]
    assert "Gebruikt de huisinstellingen" in h["nl"]["house"] and "Huisinstellingen overnemen" in h["nl"]["own"]
    assert "réglages de la maison" in h["fr"]["house"] and "impostazioni della casa" in h["it"]["house"]
    for lang in ("nl", "fr", "it"):
        assert "Uses the house" not in h[lang]["house"] and "Write these" not in h[lang]["ask"], lang
    assert all(h[lang]["none"] == "" for lang in ("en", "nl", "fr", "it"))
    assert "Working…" in h["busy"] and "bs-sync" not in h["script"] and "equal to the house settings" in h["equal"]
    assert "2 differ" in h["yaml"] and "bs-sync" not in h["yaml"]               # YAML: nothing to write to
    # updates: loading / no admin / installed against the release
    assert r["upd"]["loading"]["sum"] == "checking…" and "administrator" in r["upd"]["denied"]["body"]
    assert r["listCalls"] == 2
    assert r["list"]["damped_lwt_comfort_trim"] == {"path": "elRadix/damped_lwt_comfort_trim.yaml", "domain": "automation",
                                                    "version": "1.2.1", "name": "x"}
    assert r["list"]["p1p2_curve_sync"]["version"] is None and "learning_phase_guard" not in r["list"]
    assert "motion_light" not in str(r["list"])
    up = r["upd"]["loaded"]
    want = bt.BLUEPRINT_VERSIONS
    assert up["sum"] == "2 to update" and up["worst"] == "watch"
    assert f"1.2.1 installed, {want['damped_lwt_comfort_trim']} available" in up["body"]
    assert f"Update to {want['damped_lwt_comfort_trim']}" in up["body"]
    assert f"{want['mild_weather_turnover_guard']}: up to date" in up["body"]
    assert f"version unknown, {want['p1p2_curve_sync']} available" in up["body"]
    assert r["upd"]["none"] is None and "Working…" in r["upd"]["busy"]["body"]
    # sync writes the house settings into the automation's inputs
    assert r["ask"] == "automation.own" and r["cancel"] is None
    assert r["api"][0] == ["GET", "config/automation/config/trim1", None]
    assert r["api"][1][0] == "POST" and r["api"][1][2]["use_blueprint"]["input"] == {"cooldown_hours": 1.5, "deadband": 0.4}
    assert r["api"][1][2]["alias"] == "Trim"
    assert r["synced"] == {"auto": "automation.own", "ok": True, "text": "Settings written to Own trim."} and r["syncBusy"] is None
    assert "Settings written to Own trim." in r["msgHtml"]
    assert r["notBp"]["ok"] is False and "not a blueprint automation" in r["notBp"]["text"]
    assert r["noId"] == {"auto": "automation.own", "ok": False, "text": "Not changed: no id"}
    # update: a file of another version is never saved
    assert r["badVer"]["ok"] is False and "version 1.0.0" in r["badVer"]["text"]
    saves = [m for m in r["updWs"] if m["type"] == "blueprint/save"]
    assert saves == [{"type": "blueprint/save", "domain": "automation", "path": "elRadix/damped_lwt_comfort_trim",
                      "yaml": "blueprint: new", "source_url": p["attrs"]["blueprint_catalog"]["damped_lwt_comfort_trim"]["url"],
                      "allow_override": True}]
    assert r["updated"]["ok"] is True and "updated to" in r["updated"]["text"] and "Comfort trim" in r["updated"]["text"]
    assert [m["type"] for m in r["updWs"]][-2:] == ["blueprint/list", "blueprint/list"]   # read again
    assert "updated to" in r["updHtml"]["body"]
    assert r["saveFail"] == {"auto": "upd", "ok": False, "text": "Not changed: save refused"}
    assert r["missing"]["ok"] is False
    assert r["userList"] == {"denied": True} and "administrator" in r["userSync"]["text"]
    assert r["bare"] is True and r["noModel"] is None
    assert r["ver"] == ["1.3.0", None, -1, 1, 0]


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, c] of Object.entries(D.cases)) {
    const p = await b.newPage({ viewport: { width: 440, height: 900 }, deviceScaleFactor: 2, colorScheme: c.dark ? 'dark' : 'light' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    const bg = c.dark ? '#111' : '#fafafa', fg = c.dark ? '#e1e1e1' : '#212121', card = c.dark ? '#1c1c1c' : '#fff';
    await p.setContent(`<html><body style="margin:0;padding:10px;background:${bg};font-family:Roboto,Arial,sans-serif;--primary-text-color:${fg};`
      + `--secondary-text-color:${c.dark ? '#9e9e9e' : '#727272'};--card-background-color:${card};--secondary-background-color:${c.dark ? '#282828' : '#f3f3f3'};`
      + `--divider-color:${c.dark ? '#333' : '#e0e0e0'}"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block';"
      + "this.style.background='var(--card-background-color)'; this.style.borderRadius='12px'; this.style.color='var(--primary-text-color)'; } });" });
    for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    const res = await p.evaluate(async ([c, lists, imported]) => {
      const N = Date.parse(c.now); Date.now = () => N;
      const r = { ws: [], api: [] }; window.__r = r;
      const el = document.createElement('daikin-efficiency-card');
      el.setConfig({ default_tab: 'control', language: c.lang });
      document.getElementById('c').appendChild(el);
      el.hass = { states: c.states, entities: c.entities, language: c.lang, locale: { language: c.lang }, user: { is_admin: true },
        callWS: async (m) => { r.ws.push(m.type); if (m.type === 'blueprint/list') return lists[m.domain]; if (m.type === 'blueprint/import') return imported; return {}; },
        callApi: async (method, path, body) => { r.api.push([method, path, body]); return method === 'GET' ? { id: 'own1', use_blueprint: { path: 'x', input: {} } } : {}; },
        callService: async () => {} };
      const wait = () => new Promise((res) => setTimeout(res, 80));
      await wait(); await wait();
      const q = (s) => el.shadowRoot.querySelector(s);
      const manage = q('[data-act="bp-planner"]');
      r.compact = !q('[data-sec="ctl-upd"]') && !!q('[data-sec="ctl-log"]') && !r.ws.includes("blueprint/list");
      // A Planner for the same heat pump handles this without opening the legacy rows.
      const route = (ev) => {
        if (ev.detail.entry !== el._lastModel.ids.cycle_state) return;
        r.routed = true;
        ev.preventDefault();
      };
      window.addEventListener("dcm-open-planner-control", route);
      manage.click(); await wait();
      r.noFallback = !el._ui.ctlLegacy && !q('[data-sec="ctl-upd"]');
      window.removeEventListener("dcm-open-planner-control", route);
      // Without a matching Planner, the user can still reach the former controls.
      manage.click(); await wait(); await wait();
      if (!c.open) {
        const d = q('[data-sec="ctl-upd"]'); if (d && !d.open) { d.open = true; d.dispatchEvent(new Event('toggle')); await wait(); }
        r.upd = q('[data-sec="ctl-upd"]') ? q('[data-sec="ctl-upd"]').textContent : null;
        q('[data-act="bs-sync"]').click(); await wait();
        r.ask = q('[data-bp-row="automation.own"]').textContent;
      }
      r.width = el.shadowRoot.querySelector('ha-card').scrollWidth <= el.getBoundingClientRect().width + 1;
      r.house = q('[data-bs="house"]') ? q('[data-bs="house"]').textContent : null;
      return r;
    }, [c, D.lists, D.imported]);
    await p.screenshot({ path: D.shots + '/' + name + '.png', fullPage: true });
    if (!c.open) {
      res.after = await p.evaluate(async () => {
        const el = document.querySelector('daikin-efficiency-card'), q = (s) => el.shadowRoot.querySelector(s);
        const wait = () => new Promise((res) => setTimeout(res, 80));
        q('[data-act="bs-yes"]').click(); await wait();
        const synced = q('[data-bp-row="automation.own"]').textContent;
        q('[data-act="bs-upd"]').click(); await wait(); await wait();
        return { synced, upd: q('[data-sec="ctl-upd"]').textContent, api: window.__r.api, ws: window.__r.ws };
      });
    }
    res.errors = errors; out[name] = res; await p.close();
  }
  process.stdout.write(JSON.stringify(out)); await b.close();
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


def _browser_case(lang: str, **extra: Any) -> dict[str, Any]:
    from tests.test_574_control_card import _with_control
    p = _card_payload()
    sugg = ct.suggestions({"heating_system": "fan_coils"}, None)
    bps = {"automation.comfort_trim": {"blueprint": "damped_lwt_comfort_trim", "enabled": True, "verdict": "good", "house": True,
                                       "level": 1, "sync": []},
           "automation.own": {**p["attrs"]["blueprints"]["automation.own"], "enabled": True, "verdict": "watch"}}
    attrs = {"verdict": "good", "active": list(bps), "blueprints": bps, "controllers": {}, "log": [], "changes": [],
             "suggestions": sugg, "blueprint_catalog": p["attrs"]["blueprint_catalog"]}
    ctl = {"state": "blueprint", "attributes": attrs, "last_updated": "2026-12-06T10:00:00+00:00", "last_changed": "2026-12-06T10:00:00+00:00"}
    case = _with_control(lang, ctl, **extra)
    case["states"]["automation.comfort_trim"] = {"entity_id": "automation.comfort_trim", "state": "on",
                                                 "attributes": {"friendly_name": "Comfort trim", "id": "trim1"}}
    case["states"]["automation.own"] = {"entity_id": "automation.own", "state": "on", "attributes": {"friendly_name": "Own trim", "id": "own1"}}
    return case


SHOTS = Path("/tmp/dcm-625-shots")


@pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
def test_card_sync_and_update_in_chromium() -> None:
    p = _card_payload()
    good = bt.BLUEPRINT_VERSIONS["damped_lwt_comfort_trim"]
    imported = {"raw_data": "blueprint: new", "blueprint": {"metadata": {"description": f"Version {good}."}}}
    SHOTS.mkdir(exist_ok=True)
    cases = {"en_sync": _browser_case("en"), "nl_dark": {**_browser_case("nl"), "dark": True, "open": True}}
    r = _node(BROWSER, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "cases": cases, "lists": p["lists"],
                        "imported": imported, "shots": str(SHOTS)})
    en, nl = r["en_sync"], r["nl_dark"]
    assert en["errors"] == [] and nl["errors"] == [] and en["width"] and nl["width"]
    assert all(c["compact"] and c["routed"] and c["noFallback"] for c in (en, nl)), r
    assert "Uses the house settings, 1 step(s) wider" in en["house"] and "Gebruikt de huisinstellingen" in nl["house"]
    assert "2 to update" in en["upd"] and f"Update to {good}" in en["upd"]
    assert "Write these values into Own trim?" in en["ask"]
    assert en["after"]["synced"].count("Settings written to Own trim.") == 1
    api = en["after"]["api"]
    assert [a[0] for a in api] == ["GET", "POST"] and api[1][2]["use_blueprint"]["input"] == {"cooldown_hours": 1.5, "deadband": 0.4}
    assert "blueprint/save" in en["after"]["ws"] and "updated to" in en["after"]["upd"]
