"""#646 §1: held values and Release all in the Efficiency card's Control tab.

The state comes from a real integration setup (R397): the comfort trim
holds the offset (maximum hold 6 h), the start / stop holds the room
thermostat off; ``release_control`` puts the offset back and fails on the
thermostat (no climate service), which stays held. The card renders that
in EN / NL / FR / IT; Release all calls the service with its response and
reports what was and was not put back.
"""
from __future__ import annotations

import json
import re
from html import unescape
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import control_budget as cb
from homeassistant.core import HomeAssistant
from tests.test_574_blueprint_support import _setup
from tests.test_574_control import _eid, _fake_component, _refresh
from tests.test_574_control_card import BROWSER, CLICKS, LANGS, NAMES, SHOTS, _node, _with_control
from tests.test_efficiency_native_card import FRONT, ORDER, _run, _text
from tests.test_native_cards_responsive import _playwright


async def _held_state(hass: HomeAssistant) -> dict[str, Any]:
    entry = await _setup(hass, {"compressor_rps_threshold": 3})
    _fake_component(hass, "automation", {"automation.comfort_trim": "elRadix/damped_lwt_comfort_trim.yaml",
                                         "automation.room_start_stop": "elRadix/room_temp_climate_start_stop.yaml"})
    for eid in ("automation.comfort_trim", "automation.room_start_stop"):
        hass.states.async_set(eid, "on", {"friendly_name": NAMES[eid]})
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.comfort_trim", "blueprint": "damped_lwt_comfort_trim", "kind": "step",
        "entity": "number.hp_offset", "old": 0, "new": 2, "max_hold_h": 6}, blocking=True)
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.room_start_stop", "blueprint": "room_temp_climate_start_stop", "kind": "stop",
        "entity": "climate.hp_room", "old": "heat", "new": "off", "restore": "heat/21"}, blocking=True)
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.comfort_trim", "blueprint": "damped_lwt_comfort_trim", "kind": "step",
        "entity": "number.hp_offset2", "old": 0, "new": 1}, blocking=True)
    async_mock_service(hass, "number", "set_value")
    res = await hass.services.async_call(DOMAIN, "release_control", {"entity": "number.hp_offset2"},
                                         blocking=True, return_response=True)
    assert res["released"] == ["number.hp_offset2"]
    res = await hass.services.async_call(DOMAIN, "release_control", {"entity": "climate.hp_room"},
                                         blocking=True, return_response=True)
    assert [x["entity"] for x in res["failed"]] == ["climate.hp_room"]          # no climate service: stays held
    await _refresh(hass, entry)
    return json.loads(json.dumps(hass.states.get(_eid(hass, entry, "control")).as_dict(), default=str))


def _case(lang: str, ctl: dict[str, Any], **extra: Any) -> dict[str, Any]:
    case = _with_control(lang, ctl, **extra)
    case["states"]["climate.hp_room"] = {"entity_id": "climate.hp_room", "state": "off", "attributes": {"friendly_name": "Living room"}}
    case["ui"] = {"tab": "control"}
    return case


RELEASE = CLICKS.split("(async () => {")[0] + r"""
(async () => {
  const out = { calls: [], msgs: [], busy: [] };
  let mode = 'mixed';
  const hass = { states: c.states, entities: c.entities, language: 'en',
    callService: async (d, s, data, target, notify, ret) => {
      out.calls.push([d, s, data, ret === true]);
      if (mode === 'throw') throw new Error('boom');
      if (mode === 'empty') return {};
      return { response: mode === 'ok' ? { released: ['number.hp_offset'], failed: [], held: [] }
        : { released: ['number.hp_offset'], failed: [{ entity: 'climate.hp_room', error: 'x' }], held: ['climate.hp_room'] } };
    } };
  const m = P.data.buildModel(hass, {}, { samples: [], spans: {} }, Date.parse(c.now) / 1000, '3h');
  m.ctl.lang = 'en';
  const card = { _ui: {}, _hass: hass, _sig: 1, _draw() { out.busy.push(!!this._ui.sfBusy); }, _lastModel: m, _ctlEntry: () => 'entry1' };
  for (const k of ['mixed', 'ok', 'empty', 'throw']) {
    mode = k; if (k === 'ok') card._ctlEntry = null;
    await P.safety.click(card, {}, 'sf-rel'); out.msgs.push(card._ui.sfMsg);
  }
  out.other = P.safety.click(card, {}, 'sf-x');
  card._lastModel = null; out.noModel = P.safety.click(card, {}, 'sf-rel');
  process.stdout.write(JSON.stringify(out));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


@pytest.mark.timeout(600)
async def test_held_values_and_release_all(hass: HomeAssistant) -> None:
    ctl = await _held_state(hass)
    a = ctl["attributes"]
    assert {h["entity"] for h in a["held"]} == {"number.hp_offset", "climate.hp_room"}
    assert [(r["entity"], r["ok"]) for r in a["released"]] == [("climate.hp_room", False), ("number.hp_offset2", True)]
    cases = {lang: _case(lang, ctl) for lang in LANGS}
    cases["user"] = {**_case("en", ctl), "user": {"is_admin": False}}
    nothing = json.loads(json.dumps(ctl))
    nothing["attributes"].update(held=[], released=[])
    cases["nothing"] = _case("en", nothing)
    mixed = json.loads(json.dumps(ctl))          # #659: an averaged room against one room's setpoint
    mixed["attributes"]["room_target_mismatch"] = True
    cases.update({f"mm_{lang}": _case(lang, mixed) for lang in LANGS})
    out = _run(cases)
    html = {k: v["html"]["control"] for k, v in out["cases"].items()}
    assert a["room_target_mismatch"] is False and "data-room-mismatch" not in html["en"]
    mm = {lang: _text(html[f"mm_{lang}"]) for lang in LANGS}
    assert 'data-room-mismatch="1"' in html["mm_en"]
    assert "The room temperature is an average of several rooms, but the target is one room" in mm["en"]
    assert "De kamertemperatuur is een gemiddelde" in mm["nl"] and "(Configureren → Sensoren)" in mm["nl"]
    assert "La température de la pièce est une moyenne" in mm["fr"] and "La temperatura ambiente è una media" in mm["it"]
    for lang in LANGS:
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html[lang])), lang
        assert 'data-held-n="2"' in html[lang] and 'data-sec="ctl-rel"' in html[lang], lang
    en = _text(html["en"])
    assert "2 value(s) held away from their normal setting" in en
    assert "Living room : off (normal heat/21)" in en, en
    assert f"{NAMES['number.hp_offset']} : 2 (normal 0)" in en
    assert f"by {NAMES['automation.comfort_trim']} · since " in en and "put back at " in en
    assert 'data-act="sf-rel"' in html["en"] and "Release all" in en
    assert "Last releases" in en and "released by hand Living room: failed: Action climate.set_temperature not found" in en
    assert "released by hand number.hp_offset2: back to 0" in en
    assert "Alles vrijgeven" in _text(html["nl"]) and "2 waarde(n) vastgehouden" in _text(html["nl"])
    assert "Tout libérer" in _text(html["fr"]) and "Dernières libérations" in _text(html["fr"])
    assert "Rilascia tutto" in _text(html["it"]) and "Ultimi rilasci" in _text(html["it"])
    assert 'data-act="sf-rel"' not in html["user"] and "Only an administrator can release values." in _text(html["user"])
    assert "data-held-n" not in html["nothing"] and "ctl-rel" not in html["nothing"]

    files = [str(FRONT / f) for f in ORDER]
    r = _node(RELEASE, {"files": files, "case": _case("en", ctl)})
    assert r["calls"][0] == ["daikin_cycle_ml", "release_control", {"entry_id": "entry1"}, True]
    assert r["calls"][1][2] == {}
    assert r["msgs"][0] == {"ok": False, "text": f"Not put back: Living room. Put back: {NAMES['number.hp_offset']}."}
    assert r["msgs"][1] == {"ok": True, "text": f"Put back: {NAMES['number.hp_offset']}."}
    assert r["msgs"][2] == {"ok": True, "text": "Put back: —."}
    assert r["msgs"][3] == {"ok": False, "text": "Not released: boom"}
    assert r["busy"][:2] == [True, False] and r["other"] is None and r["noModel"] is None

    if not _playwright():
        return
    SHOTS.mkdir(exist_ok=True)
    br = _node(BROWSER, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "setup": str(FRONT / "dcm-setup.js"),
                         "cases": {"en_control": {**cases["en"], "tab": "control"}, "held_nl_dark": {**cases["mm_nl"], "tab": "control", "dark": True}},
                         "shots": str(SHOTS)})
    for name in ("en_control", "held_nl_dark"):
        assert br[name]["errors"] == [] and br[name]["tab"] == "control" and br[name]["width"], (name, br[name])


async def _budget_state(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch,
                        account: str | None = None) -> dict[str, Any]:
    """#646 §2 + §3: the learning guard holds the offset the trim writes
    (priority); room start / stop spends the Onecta writes down to the reserve."""
    bs._cache.clear()
    monkeypatch.setattr(bs, "controls_cached", lambda hass, entry: {
        "p1p2": {"lwt_offset": "number.hp_offset"}, "onecta": {"room_climate": "climate.hp_room"},
        "backends": ["p1p2", "onecta"], "onecta_ratelimit": "sensor.altherma_ratelimit_remaining_day"})
    if account is not None:      # Onecta's diagnostic sensor (translation key ratelimitremainingday)
        hass.states.async_set("sensor.altherma_ratelimit_remaining_day", account)
    entry = await _setup(hass, {"compressor_rps_threshold": 3})
    autos = {"automation.comfort_trim": "damped_lwt_comfort_trim", "automation.learning_guard": "learning_phase_guard",
             "automation.room_start_stop": "room_temp_climate_start_stop"}
    _fake_component(hass, "automation", {a: f"elRadix/{b}.yaml" for a, b in autos.items()})
    for a in autos:
        hass.states.async_set(a, "on", {"friendly_name": NAMES[a]})
    for auto, kind in (("automation.comfort_trim", "step"), ("automation.learning_guard", "hold")):
        await hass.services.async_call(DOMAIN, "report_action", {
            "automation": auto, "blueprint": autos[auto], "kind": kind, "entity": "number.hp_offset",
            "old": 0, "new": 1, "max_hold_h": 2}, blocking=True)
    for i in range(cb.LIMITS["onecta"] - 2):          # ends on a start: the trim is not deferred
        stop = i % 2 == 0
        await hass.services.async_call(DOMAIN, "report_action", {
            "automation": "automation.room_start_stop", "blueprint": autos["automation.room_start_stop"],
            "kind": "stop" if stop else "start", "entity": "climate.hp_room",
            "old": "heat" if stop else "off", "new": "off" if stop else "heat"}, blocking=True)
    await _refresh(hass, entry)
    return json.loads(json.dumps(hass.states.get(_eid(hass, entry, "control")).as_dict(), default=str))


@pytest.mark.timeout(600)
async def test_write_budget_and_held_back_by(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    ctl = await _budget_state(hass, monkeypatch)
    a = ctl["attributes"]
    assert a["held_back"]["automation.comfort_trim"]["reason"] == "priority"
    assert a["held_back"]["automation.room_start_stop"]["reason"] == "reserve"
    assert a["budget"]["onecta"]["left"] <= a["budget"]["onecta"]["reserve"] and a["budget"]["p1p2"]["used"] == 2
    cases = {lang: _case(lang, ctl) for lang in LANGS}
    out = _run(cases)
    html = {k: v["html"]["control"] for k, v in out["cases"].items()}
    for lang in LANGS:
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html[lang])), lang
        assert 'data-budget="onecta"' in html[lang] and 'data-budget="p1p2"' in html[lang], lang
    en = _text(html["en"])
    lim = cb.LIMITS["onecta"]
    assert f"Daikin Onecta {lim - 2}/{lim} · P1/P2 2/{cb.LIMITS['p1p2']}" in en, en
    assert f"Daikin Onecta: {lim - 2} of {lim} writes in 24 h · 2 left, 2 kept for the fail-safe release" in en
    assert f"Held back: {NAMES['automation.learning_guard']} comes first (higher priority). Again from " in en
    # free again in 24 h: not today, so the time carries its weekday
    assert re.search(r"kept for the fail-safe release\. Again from (Sun|Mon|Tue|Wed|Thu|Fri|Sat) \d", en), en
    assert "ESPAltherma has no budget" in en and "The oldest write leaves the 24 h window at " in en
    assert "Tegengehouden: " in _text(html["nl"]) and "Schrijfbudget" in _text(html["nl"])
    assert "Retenu : " in _text(html["fr"]) and "Budget d&#39;écriture" in _text(html["fr"])
    assert "Trattenuto: " in _text(html["it"]) and "Budget di scrittura" in _text(html["it"])
    if not _playwright():
        return
    SHOTS.mkdir(exist_ok=True)
    br = _node(BROWSER, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "setup": str(FRONT / "dcm-setup.js"),
                         "cases": {"en_control": {**cases["en"], "tab": "control", "ui": {"tab": "control", "open": {"ctl-budget": True}}},
                                   "budget_fr_dark": {**cases["fr"], "tab": "control", "dark": True}},
                         "shots": str(SHOTS)})
    for name in ("en_control", "budget_fr_dark"):
        assert br[name]["errors"] == [] and br[name]["tab"] == "control" and br[name]["width"], (name, br[name])


@pytest.mark.timeout(600)
async def test_the_onecta_account_count_in_the_card(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """The account's own counter (Onecta's "Rate limit remaining day")
    holds start / stop back once only the calls kept for Onecta are left."""
    ctl = await _budget_state(hass, monkeypatch, account=str(cb.ACCOUNT_KEEP + 1))
    a = ctl["attributes"]
    assert a["budget"]["onecta"]["account_left"] == cb.ACCOUNT_KEEP + 1
    assert a["held_back"]["automation.room_start_stop"] == {"reason": "account", "by": ["onecta"], "until": None}
    out = _run({lang: _case(lang, ctl) for lang in LANGS})
    html = {k: v["html"]["control"] for k, v in out["cases"].items()}
    en = _text(html["en"])
    assert f"Held back: the Daikin Onecta account has too few calls left today; the last {cb.ACCOUNT_KEEP} stay for its own polling and the app." in en
    assert f"Account: {cb.ACCOUNT_KEEP + 1} calls left today (Daikin allows 200 a day)." in en
    assert "Onecta-account heeft vandaag te weinig" in _text(html["nl"]) and "nog 21 oproepen" in _text(html["nl"])
    assert "appels restants" in _text(html["fr"]) and "chiamate rimaste" in _text(html["it"])
    for lang in LANGS:
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html[lang])), lang
    js = (FRONT / "dcm-efficiency-safety.js").read_text(encoding="utf-8")
    assert f"const ACCOUNT_KEEP = {cb.ACCOUNT_KEEP};" in js           # the card and the engine agree


@pytest.mark.timeout(900)
async def test_readiness_and_backtest_per_blueprint(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    """#646 §4 §5 on prod-1's replayed history (R397): the backtest of the
    last 30 days and the readiness checklist under each blueprint row."""
    from custom_components.daikin_cycle_ml import backtest_runner as br
    from custom_components.daikin_cycle_ml import savings_tracker as svt
    from tests.test_639_savings import _now, _with_history
    c = await _with_history(hass)
    entry = c.config_entry
    autos = {"automation.comfort_trim": "damped_lwt_comfort_trim", "automation.learning_guard": "learning_phase_guard",
             "automation.mild_guard": "mild_weather_turnover_guard"}
    _fake_component(hass, "automation", {a: f"elRadix/{b}.yaml" for a, b in autos.items()})
    for a in autos:
        hass.states.async_set(a, "on", {"friendly_name": NAMES[a]})
    c.options = {**c.options, "room_setpoint_c": 20.5}
    monkeypatch.setattr(br, "target_of", lambda hass, coord: 20.5)
    c._heat_loss = {"published": True, "ua_w_k": 180.0, "turnover_c": 12.0}
    from tests.test_574_control_card import _report
    # M7.5: the trim started in Advise (a new automation): it is gated; one that acted first is grandfathered
    await hass.services.async_call(DOMAIN, "report_action", {
        "automation": "automation.comfort_trim", "blueprint": "damped_lwt_comfort_trim", "version": "1.9.0",
        "kind": "advice", "action": "Water offset 0 → -1 K"}, blocking=True, return_response=True)
    await _report(hass, "automation.comfort_trim", "damped_lwt_comfort_trim", "step", "number.hp_offset", 0, -1)
    await _report(hass, "automation.mild_guard", "mild_weather_turnover_guard", "hold", "select.hp_quiet", "Off", "On")
    await svt.async_refresh(hass, c, now=_now())
    await _refresh(hass, entry)
    ctl = json.loads(json.dumps(hass.states.get(_eid(hass, entry, "control")).as_dict(), default=str))
    a = ctl["attributes"]
    trim, chk = a["backtest"]["blueprints"]["damped_lwt_comfort_trim"], a["readiness"]["damped_lwt_comfort_trim"]
    assert trim["reason"] is None and not chk["complete"] and "room_sensor" in chk["missing"]
    out = _run({lang: _case(lang, ctl) for lang in LANGS})
    html = {k: v["html"]["control"] for k, v in out["cases"].items()}
    for lang in LANGS:
        assert not re.search(r"undefined|NaN|\{\w+\}|\[object", _text(html[lang])), lang
        assert f'data-ready="{chk["ready"]}/{chk["of"]}"' in html[lang] and 'data-backtest="no_saving_role"' in html[lang], lang
    en = _text(html["en"])
    assert f"Ready {chk['ready']} of {chk['of']}. Missing: " in en and "a room temperature sensor (Configure → Sensors)" in en
    pct = f" ({trim['pct']} %)" if trim["pct"] is not None else ""
    assert f"Backtest, last {trim['days']} days: would have saved {trim['kwh_saved']} kWh{pct}, {trim['writes_per_day']} writes a day" in en, en
    assert "Backtest: this blueprint protects, it does not save energy." in en
    assert "Terugtest, laatste" in _text(html["nl"]) and "Klaar " in _text(html["nl"])
    assert "Test rétrospectif" in _text(html["fr"]) and "Test sullo storico" in _text(html["it"])
    # #653: Act / Ask run as Advise until the gate opens; the learning guard is not gated
    gate = a["act_gate"]["automation.comfort_trim"]
    assert gate["reasons"] == ["readiness", "advise_days", "shadow_score"] and not gate["allowed"]
    assert a["act_gate"]["automation.learning_guard"]["gated"] is False
    assert a["blueprints"]["automation.comfort_trim"]["act"] == gate
    for lang in LANGS:
        assert 'data-gate="readiness,advise_days,shadow_score"' in html[lang], lang
        assert html[lang].count("data-gate=") == 2, lang          # trim + mild guard, not the learning guard
    assert ("Act and Ask run as Advise until everything above is set, it has advised for 14 days (0 so far), "
            "one of its advices is scored.") in en
    assert "Handelen en Vragen werken als Adviseren tot" in _text(html["nl"])
    assert "jusqu&#39;à ce que" in html["fr"] and "finché" in _text(html["it"])
    if not _playwright():
        return
    SHOTS.mkdir(exist_ok=True)
    br_ = _node(BROWSER, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "setup": str(FRONT / "dcm-setup.js"),
                          "cases": {"en_control": {**_case("en", ctl), "tab": "control"},
                                    "ready_it_dark": {**_case("it", ctl), "tab": "control", "dark": True}},
                          "shots": str(SHOTS)})
    for name in ("en_control", "ready_it_dark"):
        assert br_[name]["errors"] == [] and br_[name]["tab"] == "control" and br_[name]["width"], (name, br_[name])


async def test_mild_guard_backtest_evidence_and_theoretical_potential_in_six_languages(
    hass: HomeAssistant,
) -> None:
    ctl = await _held_state(hass)
    role = "mild_weather_turnover_guard"
    ctl["attributes"]["blueprints"]["automation.room_start_stop"]["blueprint"] = role
    messages = {
        "en": ("heating electricity", "COP", "Not measured savings", "deferred heat"),
        "nl": ("elektriciteitsverbruik voor verwarming", "COP", "Geen gemeten besparing", "uitgestelde warmte"),
        "fr": ("électricité du chauffage", "COP", "Pas d'économie mesurée", "chaleur reportée"),
        "it": ("elettricità per il riscaldamento", "COP", "Non è un risparmio misurato", "calore rinviato"),
        "de": ("Heizstromverbrauch", "COP", "Keine gemessene Einsparung", "verschobene Wärme"),
        "pl": ("zużyciu prądu na ogrzewanie", "COP", "Nie jest to zmierzona oszczędność", "odłożone ciepło"),
    }
    cases = {}
    for lang in LANGS:
        for reason in ("no_energy", "no_cop", "ok"):
            state = json.loads(json.dumps(ctl))
            bt = {"reason": reason} if reason != "ok" else {
                "reason": None, "days": 30, "kwh_saved": 0.12, "pct": 4.0, "writes_per_day": 1.0,
                "cold_hours": 1, "savings_basis": "estimated_overshoot_heat_loss",
            }
            state["attributes"]["backtest"] = {"blueprints": {role: bt}}
            cases[f"{lang}_{reason}"] = _case(lang, state)
    out = _run(cases)["cases"]
    for lang, (electricity, cop, theoretical, deferred) in messages.items():
        for reason, expected in (("no_energy", electricity), ("no_cop", cop)):
            html = out[f"{lang}_{reason}"]["html"]["control"]
            assert f'data-backtest="{reason}"' in html
            txt = unescape(_text(html))
            assert expected in txt and reason not in txt
        ok = unescape(_text(out[f"{lang}_ok"]["html"]["control"]))
        assert theoretical in ok and deferred in ok
        assert ("0.12" in ok or "0,12" in ok) and "estimated_overshoot_heat_loss" not in ok
