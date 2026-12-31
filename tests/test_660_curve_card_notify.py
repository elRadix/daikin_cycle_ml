"""#660 two-point curve: the unit's curve from P1/P2, one notification per
change, and the Efficiency card's Curve tab (advised vs current, daily points
coloured by the room). Card data comes from the engine on prod-1's days."""
from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml import curve_advice as ca
from custom_components.daikin_cycle_ml import unit_curve as uc
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from tests.test_574_blueprint_support import _setup
from tests.test_660_curve_2pt import HOUSE, _rows, load_now
from tests.test_efficiency_native_card import _case, _run, _set, _text

FIELDS = {"1-00": {"value": -7}, "1-02": {"value": 35}, "1-01": {"value": 18}, "1-03": {"value": 25}}


def test_current_curve_needs_all_four_numbers() -> None:
    assert uc.read_curve(FIELDS) == {
        "low_ambient_c": -7.0, "low_lwt_c": 35.0, "high_ambient_c": 18.0, "high_lwt_c": 25.0}
    assert uc.read_curve({}) is None
    assert uc.read_curve({**FIELDS, "1-03": {"value": True}}) is None
    assert uc.read_curve({**FIELDS, "1-01": {"value": "18"}}) is None
    assert uc.read_curve({**FIELDS, "1-02": None}) is None


RES = {"low_ambient_c": -10.0, "low_lwt_c": 38, "high_ambient_c": 15.0, "high_lwt_c": 26, "days": 40,
       "confidence": {"low": "interpolated", "high": "measured"}, "qualification": "consistent"}


def test_message_in_every_language() -> None:
    t, b = ca.message(RES, "en")
    assert t == "Heating curve advice" and "38 °C at -10 °C outside and 26 °C at 15 °C" in b and "now" not in b
    _t, b = ca.message({**RES, "current_curve": {"low_lwt_c": 35.0, "high_lwt_c": 25.0}}, "nl")
    assert "nu 35 / 25 °C" in b and "40 dagen" in b
    assert ca.message(RES, "fr")[0] == "Conseil loi d'eau" and ca.message(RES, "it")[0] == "Consiglio curva climatica"
    # #1416: German has its own text now; a language without one falls back to English.
    assert ca.message(RES, "de")[0] == "Empfehlung zur Heizkurve" and "38 °C bei -10 °C außen" in ca.message(RES, "de")[1]
    assert ca.message(RES, "es") == ca.message(RES, "en")


class _Db:
    def __init__(self) -> None:
        self.state: dict[str, Any] = {}

    async def async_get_model_state(self, key: str) -> Any:
        return self.state.get(key)

    async def async_set_model_state(self, key: str, value: Any) -> None:
        self.state[key] = value


async def test_one_notification_per_confident_change(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict[str, Any]] = []

    async def notify(hass: HomeAssistant, coord: Any, data: dict[str, Any]) -> dict[str, Any]:
        sent.append(data)
        return {}

    monkeypatch.setattr(bs, "async_notify", notify)
    c = SimpleNamespace(db=_Db(), _notify_language=lambda: "en")
    day = 86400.0
    assert not await ca.async_notify_change(hass, c, {"reason_unknown": "few_days"}, 0.0)
    assert not await ca.async_notify_change(hass, c, {k: v for k, v in RES.items() if k != "qualification"}, day)
    assert not await ca.async_notify_change(hass, c, {**RES, "confidence": {"low": "extrapolated", "high": "interpolated"}}, 0.0)
    assert await ca.async_notify_change(hass, c, RES, day)                       # first confident advice
    assert sent[-1]["title"] == "Heating curve advice" and "[1-00]..[1-03]" in sent[-1]["message"]
    assert not await ca.async_notify_change(hass, c, RES, 5 * day)               # same points
    assert not await ca.async_notify_change(hass, c, {**RES, "low_lwt_c": 38.5}, 5 * day)   # < 1 °C
    assert not await ca.async_notify_change(hass, c, {**RES, "high_lwt_c": 27}, 1.5 * day)  # within a day
    assert await ca.async_notify_change(hass, c, {**RES, "high_lwt_c": 27}, 5 * day)        # moved 1 °C
    assert await ca.async_notify_change(hass, c, {**RES, "high_lwt_c": 27, "low_ambient_c": -7.0}, 7 * day)  # anchor moved
    assert len(sent) == 3

    async def broken(hass: HomeAssistant, coord: Any, data: dict[str, Any]) -> dict[str, Any]:
        raise HomeAssistantError("persistent_notification not loaded")

    monkeypatch.setattr(bs, "async_notify", broken)
    assert not await ca.async_notify_change(hass, c, {**RES, "low_lwt_c": 45}, 30 * day)
    assert c.db.state[ca.NOTIFIED_KEY]["points"][1] == 38               # retried at the next refresh


async def _refresh(hass: HomeAssistant, curve: dict[str, float] | None = None) -> dict[str, Any]:
    entry = await _setup(hass, {"compressor_rps_threshold": 3, "heating_system": "fan_coils", "comfort_min_c": 21.5})
    c = entry.runtime_data
    conn = c.db._require()
    for r in _rows():
        await conn.execute("INSERT OR REPLACE INTO daily_stats (day, mode, data_json, checks, finalised, updated_ts) "
                           "VALUES (?, ?, ?, '', ?, 0)", (r["day"], r["mode"], json.dumps(r["data"]), int(r["finalised"])))
    await conn.commit()
    c._heat_loss = HOUSE
    if curve is not None:
        await uc.async_handle_set(hass, c, curve)
    return await ca.async_refresh(hass, c, now=load_now())


async def test_refresh_uses_the_units_anchors_and_colours_the_days(hass: HomeAssistant) -> None:
    res = await _refresh(hass, uc.read_curve(FIELDS))
    assert (res["low_ambient_c"], res["high_ambient_c"]) == (-7.0, 18.0)          # [1-00] / [1-01]
    assert res["current_curve"]["low_lwt_c"] == 35.0 and set(res["delta_at"]) == {"low", "high"}
    assert res["target_c"] == 21.0 and res["target_source"] == "controller"  # #1980: controller before comfort floor
    rooms = {p["room"] for p in res["points"]}
    assert rooms <= {"cool", "ok", "warm"} and len(rooms) >= 2                      # prod-1: cool cold days, warm mild days
    raw = {p["day"]: p["t_in"] for p in ca.points(_rows())}
    for p in res["points"]:
        # Classification uses the unrounded measurement, not the display value.
        t_in = raw[p["day"]]
        assert p["room"] == ("cool" if t_in < 20.5 else "warm" if t_in > 21.5 else "ok")


async def test_refresh_keeps_the_default_anchors_without_a_usable_curve(hass: HomeAssistant) -> None:
    assert uc.read_curve({**FIELDS, "1-01": {"value": -7}}) is None                 # high ambient not above low
    res = await _refresh(hass)
    assert (res["low_ambient_c"], res["high_ambient_c"]) == (-10.0, 15.0)


@pytest.fixture(scope="module")
def two() -> dict[str, Any]:
    """Engine output on prod-1's days, with and without the unit's curve."""
    from custom_components.daikin_cycle_ml.engine import curve_2pt as c2
    pts = ca.points(_rows())
    cur = uc.read_curve(FIELDS)
    res = c2.advise(pts, house=HOUSE, target_c=21.5, heating_system="fan_coils", current=cur)
    res["points"] = [{"day": p["day"], "t_out": round(p["t_out"], 1), "lwt": round(p["lwt"], 1),
                      "room": "cool" if p["t_in"] < 21.0 else "warm" if p["t_in"] > 22.0 else "ok"} for p in pts]
    return json.loads(json.dumps(res))


@pytest.fixture(scope="module")
def cards(two: dict[str, Any]) -> dict[str, Any]:
    cases = {f"adv_{lang}": _set(_case(lang), "heating_curve_advice", curve_2pt=two) for lang in ("en", "nl", "fr", "it")}
    cases["wait"] = _set(_case(), "heating_curve_advice", curve_2pt={"days": 6, "reason_unknown": "few_days"})
    cases["none"] = _case()
    return _run(cases)["cases"]


def test_curve_tab_shows_advised_and_current(cards: dict[str, Any], two: dict[str, Any]) -> None:
    html = cards["adv_en"]["html"]["curve"]
    assert 'data-mmi="adv"' in html and 'data-mmi="unit"' in html and 'data-c2-big="1"' in html
    assert html.count("<rect") >= len(two["points"]) and 'data-room="cool"' in html and 'data-room="warm"' in html
    t = _text(html).replace("&#39;", "'")
    assert f"Advised curve: {two['low_lwt_c']}° at -10° outside, {two['high_lwt_c']}° at 15° outside" in t
    assert "the unit has 35° / 25°" in t and "[1-00]" in t and "outside your measured weather" in t
    assert "Day: room too cool" in t and "In the unit now" in t


@pytest.mark.parametrize(("lang", "words"), [("nl", ["Geadviseerde stooklijn:", "de unit staat op 35° / 25°", "buiten je gemeten weer"]),
                                             ("fr", ["Loi d'eau conseillée", "35° / 25°", "hors de la météo mesurée"]),
                                             ("it", ["Curva consigliata:", "l'unità è a 35° / 25°", "fuori dal clima misurato"])])
def test_curve_tab_in_every_language(cards: dict[str, Any], lang: str, words: list[str]) -> None:
    t = _text(cards[f"adv_{lang}"]["html"]["curve"]).replace("&#39;", "'")
    for w in words:
        assert w in t, w


def test_curve_tab_waits_and_hides(cards: dict[str, Any]) -> None:
    wait = cards["wait"]["html"]["curve"]
    assert "after 14 heating days in 3 outdoor bands (6 so far)" in _text(wait)
    assert 'data-mmi="adv"' not in wait and 'data-c2-big' not in wait
    assert "data-c2" not in cards["none"]["html"]["curve"]


CURVE_BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const out = {};
  for (const [name, c] of Object.entries(D.cases)) {
    const p = await b.newPage({ viewport: { width: 440, height: 900 }, deviceScaleFactor: 2, colorScheme: c.dark ? 'dark' : 'light' });
    const errors = []; p.on('pageerror', (e) => errors.push(e.message));
    await p.setContent(`<html><body style="margin:0;padding:10px;background:${c.dark ? '#111' : '#fafafa'};font-family:Roboto,Arial,sans-serif;`
      + `--primary-text-color:${c.dark ? '#e1e1e1' : '#212121'};--secondary-text-color:#888;--card-background-color:${c.dark ? '#1c1c1c' : '#fff'};`
      + `--divider-color:#ccc"><div id="c"></div></body></html>`);
    await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement { connectedCallback(){ this.style.display='block';"
      + "this.style.background='var(--card-background-color)'; this.style.color='var(--primary-text-color)'; } });" });
    for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
    const r = await p.evaluate(async (c) => {
      const N = Date.parse(c.now); Date.now = () => N;
      const el = document.createElement('daikin-efficiency-card');
      el.setConfig({ default_tab: 'curve', language: c.lang });
      document.getElementById('c').appendChild(el);
      el.hass = { states: c.states, entities: c.entities, language: c.lang, locale: { language: c.lang }, callWS: async () => ({}), callService: async () => {} };
      await new Promise((res) => setTimeout(res, 80));
      const q = (s) => el.shadowRoot.querySelector(s);
      return { tab: q('.tab.on').dataset.tab, adv: !!q('[data-mmi="adv"]'), cur: !!q('[data-mmi="unit"]'), big: !!q('[data-c2-big]'),
               width: el.shadowRoot.querySelector('ha-card').scrollWidth <= el.getBoundingClientRect().width + 1 };
    }, c);
    await p.screenshot({ path: D.shots + '/' + name + '.png', fullPage: true });
    r.errors = errors; out[name] = r; await p.close();
  }
  process.stdout.write(JSON.stringify(out)); await b.close();
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


def test_curve_tab_in_chromium(two: dict[str, Any]) -> None:
    from tests.test_574_control_card import SHOTS, _node
    from tests.test_efficiency_native_card import FRONT, ORDER, _playwright
    if not _playwright():
        return
    SHOTS.mkdir(exist_ok=True)
    cases = {"curve2_en": _set(_case(), "heating_curve_advice", curve_2pt=two),
             "curve2_nl_dark": {**_set(_case("nl"), "heating_curve_advice", curve_2pt=two), "dark": True}}
    r = _node(CURVE_BROWSER, {"files": [str(FRONT / f) for f in ORDER], "cases": cases, "shots": str(SHOTS)})
    for name, res in r.items():
        assert res == {"tab": "curve", "adv": True, "cur": True, "big": True, "width": True, "errors": []}, (name, res)
