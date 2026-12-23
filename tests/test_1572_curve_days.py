"""#1572: curve advice that follows the measured days, the unit's own curve
beside any data source, and the graph laid out like the controller."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import aiosqlite
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import unit_curve as uc
from custom_components.daikin_cycle_ml.const import DOMAIN
from custom_components.daikin_cycle_ml.engine import curve_2pt as c2
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from custom_components.daikin_cycle_ml.storage.safe_connection import SafeConnection
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from tests.test_660_curve_card_notify import CURVE_BROWSER, FIELDS, _Db, _refresh, _setup
from tests.test_efficiency_native_card import _case, _run, _set, _text

FX = json.loads((Path(__file__).parent / "fixtures" / "curve_days_1572.json").read_text())
LANGS = ("en", "nl", "fr", "it", "de")


def _advise(**kw: Any) -> dict[str, Any]:
    gap = c2.delivered_gap(FX["days"], FX["unit"])
    return c2.advise(FX["days"], **{"house": FX["house"], "target_c": FX["target_c"], "heating_system": "fan_coils",
                                    "lwt_range": tuple(FX["limits"]), "tracking_gap_k": gap, "current": FX["unit"], **kw})


def test_advice_follows_the_water_that_held_the_room() -> None:
    """Was 39 / 25: 2.2 K (RMS) away from the water of these days."""
    r = _advise()
    assert r["basis"] == "days" and r["fit"]["error_k"] == 2.2 and r["fit"]["days_error_k"] == 0.9
    assert (r["low_lwt_c"], r["high_lwt_c"]) == (34, 28) and r["delta_at"] == {"low": -2.0, "high": -1.0}
    # on the days with the room on target the advised curve asks what was delivered, give or take 1.5 K
    ok = [p for p in FX["days"] if abs(p["t_in"] - 21.5) <= 0.5]
    assert len(ok) > 20
    assert abs(sum(c2.curve_at(r, p["t_out"]) - p["lwt"] for p in ok) / len(ok)) < 1.0


def test_colder_than_measured_adds_the_extra_heat_only() -> None:
    r = _advise(tracking_gap_k=0.0)
    t = r["table"]
    assert t["-10"] - t["-3"] > 2 * (t["-2"] - t["5"])          # steeper below the coldest day (-2.2 °C)
    assert t["-10"] < 35                                        # far below the law's 39
    # without a house fit the days' own heat gives the same picture
    assert abs(_advise(house=None)["low_lwt_c"] - r["low_lwt_c"]) <= 1


def test_cold_days_are_predicted_from_the_mild_ones() -> None:
    """Hide every day below 2 °C and predict it: right on average, 1.5 K off at worst."""
    ua, cold = FX["house"]["ua_w_k"] / 1000, [p for p in FX["days"] if p["t_out"] < 2]
    r = c2.advise([p for p in FX["days"] if p["t_out"] >= 2], house=FX["house"],
                  target_c=FX["target_c"], heating_system="fan_coils", lwt_range=tuple(FX["limits"]))
    pairs = [(c2._q(p, FX["house"]), p["lwt"] - p["dt"] / 2 - p["t_in"], p) for p in cold]
    err = [r["table"][str(round(t))] - need for t, need in c2._held(pairs, ua, FX["target_c"])]
    assert len(err) == 7 and abs(sum(err) / 7) < 0.2 and max(map(abs, err)) < 1.5


def test_the_units_water_limits() -> None:
    r = _advise(lwt_range=(30.0, 33.0))
    assert (r["low_lwt_c"], r["high_lwt_c"]) == (33, 30) and r["limited"] == {"low": "max", "high": "min"}
    assert "limited" not in _advise()


def test_house_as_warm_as_outside_has_no_measured_loss() -> None:
    """No day with a usable room-outdoor difference: no correction, no division by zero."""
    days = [{**p, "t_in": p["t_out"] + 0.5, "lwt": p["t_out"] + 9.0} for p in FX["days"]]
    assert c2.advise(days, house=None, target_c=10.0)["reason_unknown"] is None


def test_delivered_gap() -> None:
    days, unit = FX["days"], FX["unit"]
    assert c2.delivered_gap(days, unit) == 0.5
    assert c2.delivered_gap(days[-6:], unit) is None and c2.delivered_gap(days, None) is None
    assert c2.delivered_gap(days, {**unit, "low_ambient_c": 15.0}) is None
    moved = [{**p, "lwt": p["lwt"] - (4.0 if i % 2 else 0.0)} for i, p in enumerate(days)]
    assert c2.delivered_gap(moved, unit) is None                # the curve changed half way: no gap
    assert c2.delivered_gap([{**p, "lwt": 20.0} for p in days], {**unit, "low_lwt_c": 30.0, "high_lwt_c": 30.0}) == 3.0
    assert c2.curve_at(unit, 8.2) == pytest.approx(30.904) and c2.curve_at(unit, -20) == 36 and c2.curve_at(unit, 30) == 29


def _bridge(hass: HomeAssistant, prefix: str = "bridge0_", **values: Any) -> None:
    names = {"1_00": "a3113_lwt_heating_main_wd_curve_low_amb", "1_01": "a3113_lwt_heating_main_wd_curve_high_amb",
             "1_02": "a3113_lwt_heating_main_wd_curve_low_amb_lwt", "1_03": "a3113_lwt_heating_main_wd_curve_high_amb_lwt",
             "9_00": "a31122_temp_heating_main_max", "9_01": "a31121_temp_heating_main_min"}
    for (code, name), v in zip(names.items(), ("-10", "15", "36", "29", "42", "27"), strict=True):
        hass.states.async_set(f"sensor.{prefix}fieldsettings_{code}_{name}", values.get("c" + code, v))


async def test_unit_curve_from_a_bridge_beside_another_source(hass: HomeAssistant) -> None:
    c = SimpleNamespace(db=_Db())
    assert await uc.async_unit_curve(hass, c, "2026-12-22") == (None, uc.LIMITS, "", None)      # no bridge
    _bridge(hass)
    assert await uc.async_unit_curve(hass, c, "2026-12-22") == (FX["unit"], (27.0, 42.0), "", "p1p2")
    _bridge(hass, c1_02="unknown", c1_03="unavailable")                                   # the bridge restarts
    assert await uc.async_unit_curve(hass, c, "2026-12-23") == (FX["unit"], (27.0, 42.0), "", "p1p2")
    _bridge(hass, c1_02="34", c9_00="unknown")                                            # a new curve
    got = await uc.async_unit_curve(hass, c, "2026-12-24")
    assert got.curve == {**FX["unit"], "low_lwt_c": 34.0} and got.since == "2026-12-24" and got.limits == (27.0, 42.0)
    assert (await uc.async_unit_curve(hass, c, "2026-12-30")).since == "2026-12-24"       # unchanged since


async def test_unit_curve_is_never_guessed(hass: HomeAssistant) -> None:
    _bridge(hass)
    _bridge(hass, prefix="other_")
    assert (await uc.async_unit_curve(hass, SimpleNamespace(db=_Db()), "2026-12-22")).curve is None   # two bridges
    own = SimpleNamespace(db=_Db(), _p1p2_fields=FIELDS)                                  # the source's own fields win
    assert (await uc.async_unit_curve(hass, own, "2026-12-22")).curve["low_lwt_c"] == 35.0


async def test_two_heat_pumps_share_no_bridge(hass: HomeAssistant) -> None:
    _bridge(hass)
    for n in ("a", "b"):
        MockConfigEntry(domain=DOMAIN, entry_id=n, unique_id=n).add_to_hass(hass)
    assert (await uc.async_unit_curve(hass, SimpleNamespace(db=_Db()), "2026-12-22")).curve is None


async def test_refresh_with_the_bridge(hass: HomeAssistant) -> None:
    _bridge(hass)
    res = await _refresh(hass, None)
    assert res["current_curve"] == FX["unit"] and res["current_source"] == "p1p2" and res["basis"] == "days" and "delivered_gap_k" in res


async def _coord(hass: HomeAssistant) -> Any:
    entry = await _setup(hass, {"compressor_rps_threshold": 3, "heating_system": "fan_coils"})
    entry.runtime_data.async_request_refresh = AsyncMock()
    return entry.runtime_data


CURVE = {"low_ambient_c": -10.0, "low_lwt_c": 38.0, "high_ambient_c": 15.0, "high_lwt_c": 28.0}


async def test_curve_typed_in_without_a_bridge(hass: HomeAssistant) -> None:
    """ESPAltherma does not read [1-00]..[1-03]: the user fills them in, a bridge that reads them wins."""
    c = await _coord(hass)
    got = await uc.async_handle_set(hass, c, CURVE)
    assert got == {"curve": CURVE, "source": "manual"}
    c.async_request_refresh.assert_awaited_once()
    for bad in ({}, {**CURVE, "low_ambient_c": 20}, {**CURVE, "low_lwt_c": 20}, {**CURVE, "low_lwt_c": 95}, {**CURVE, "high_lwt_c": None}):
        with pytest.raises(ServiceValidationError) as err:
            await uc.async_handle_set(hass, c, bad)
        assert err.value.translation_key == "unit_curve_invalid"
    unit = await uc.async_unit_curve(hass, c, "2026-12-22")
    assert unit == (CURVE, uc.LIMITS, "", "manual")                                       # the bad ones changed nothing
    _bridge(hass)
    assert (await uc.async_unit_curve(hass, c, "2026-12-23"))[::3] == (FX["unit"], "p1p2")
    assert await uc.async_handle_set(hass, c, {"remove": True}) == {"curve": FX["unit"], "source": "p1p2"}


async def test_curve_removed(hass: HomeAssistant) -> None:
    c = await _coord(hass)
    await uc.async_handle_set(hass, c, CURVE)
    assert await uc.async_handle_set(hass, c, {"remove": True}) == {"curve": None, "source": None}


async def test_service_reaches_the_heat_pump(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    from custom_components.daikin_cycle_ml import services as S
    c = await _coord(hass)
    monkeypatch.setattr(S, "_resolve_optional_coordinator", lambda _h, entry_id: c if entry_id == "e" else None)
    data = S.SCHEMA_SET_UNIT_CURVE({"entry_id": "e", **{k: str(v) for k, v in CURVE.items()}})
    assert (await S._handle_set_unit_curve(hass, SimpleNamespace(data=data)))["curve"] == CURVE


async def test_refused_prune_does_not_block_later_saves(tmp_path: Path) -> None:
    """CI: another writer made a DELETE on the shared connection fail (hourly prune, nightly
    maintenance); its transaction stayed open and every save after it failed."""
    path = tmp_path / "x.db"
    async with aiosqlite.connect(path, timeout=0.05, factory=SafeConnection) as conn, aiosqlite.connect(path, timeout=0.05) as other:
        await conn.execute("PRAGMA journal_mode = WAL")
        await conn.execute(ds.DDL)
        await conn.execute("INSERT INTO dhw_tank_samples VALUES (1, 50, 0), (100, 50, 0)")
        await conn.commit()
        await other.execute("INSERT INTO dhw_tank_samples VALUES (200, 50, 0)")           # holds the writer
        assert await ds.prune(conn, 50) == 0 and not conn.in_transaction
        for write in (conn.execute("DELETE FROM dhw_tank_samples"),
                      conn.executemany("INSERT INTO dhw_tank_samples VALUES (?, 50, 0)", [(300,), (301,)])):
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                await write
            assert not conn.in_transaction
        await conn.execute("CREATE TEMP TABLE own (x)")
        await conn.execute("INSERT INTO own VALUES (1)")                                    # a caller's own transaction
        assert await ds.prune(conn, 50) == 0 and conn.in_transaction
        await conn.rollback()
        await other.commit()
        assert await ds.prune(conn, 50) == 1 and await ds.prune(conn, 50) == 0
        await conn.execute("DROP TABLE dhw_tank_samples")
        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            await ds.prune(conn, 50)


async def test_sample_retry_ends_on_a_frozen_clock(tmp_path: Path, freezer: Any) -> None:
    """CI: a frozen test hung for 120 s when a tank sample met a busy database."""
    freezer.move_to("2026-12-10 09:01:15+00:00")
    path, done = str(tmp_path / "x.db"), []
    async with aiosqlite.connect(path) as conn:
        await conn.execute("PRAGMA journal_mode = WAL")
        await conn.execute(ds.DDL)
        await conn.commit()
        await conn.execute("INSERT INTO dhw_tank_samples VALUES (1, 50, 0)")
        task = asyncio.ensure_future(ds.insert_live(path, (5, 50.0, 0), done.append, []))
        await asyncio.to_thread(time.sleep, 0.3)
        assert not task.done()
        await conn.commit()
        await task
    assert done == [[]]


async def test_the_database_uses_that_connection(tmp_path: Path) -> None:
    db = CycleDB(str(tmp_path / "d.db"))
    await db.async_open()
    try:
        assert isinstance(db._require()._conn, SafeConnection)
    finally:
        await db.async_close()


@pytest.fixture(scope="module")
def two() -> dict[str, Any]:
    r = _advise()
    r["current_source"] = "p1p2"
    r["target_c"], r["delivered_gap_k"] = 21.5, c2.delivered_gap(FX["days"], FX["unit"])
    r["points"] = [{"day": p["day"], "t_out": p["t_out"], "lwt": p["lwt"], "t_in": p["t_in"],
                    "room": "cool" if p["t_in"] < 21.0 else "warm" if p["t_in"] > 22.0 else "ok"} for p in FX["days"]]
    return json.loads(json.dumps(r))


def _cases(two: dict[str, Any]) -> dict[str, Any]:
    no_unit = {k: v for k, v in two.items() if k not in ("current_curve", "current_source", "delta_at", "delivered_gap_k")}
    waiting = {"days": 6, "reason_unknown": "few_days", "current_curve": two["current_curve"], "current_source": "p1p2"}
    same = {**two, "low_lwt_c": 36, "high_lwt_c": 29.5, "limited": {"high": "min", "low": "max"}, "basis": "heat_model"}
    few = {**two, "points": [], "confidence": {}}
    typed = {**two, "current_source": "manual"}
    return {**{lang: _set(_case(lang), "heating_curve_advice", curve_2pt=two) for lang in LANGS},
            **{k: _set(_case(), "heating_curve_advice", curve_2pt=v)
               for k, v in (("no_unit", no_unit), ("waiting", waiting), ("same", same), ("few", few), ("typed", typed), ("nothing", {"days": 3, "reason_unknown": "few_days"}))}}


def test_controller_graph(two: dict[str, Any]) -> None:
    out = {k: v["html"]["curve"] for k, v in _run(_cases(two))["cases"].items()}
    for lang, title in (("en", "Your curve on the Daikin"), ("nl", "Je stooklijn op de Daikin"), ("fr", "Votre loi d'eau sur le Daikin"),
                        ("it", "La tua curva sul Daikin"), ("de", "Deine Heizkurve am Daikin")):
        html, text = out[lang], _text(out[lang]).replace("&#39;", "'")
        assert title in text and 'data-mmi="unit"' in html and 'data-mmi="adv"' in html and 'data-mmi="now"' in html
        for v in ("36°", "34°", "29°", "28°", "[1-02]", "[1-03]"):
            assert v in text, (lang, v)
        assert "{" not in text and "undefined" not in text and "NaN" not in html
    en = _text(out["en"])
    assert "2° cooler" in en and "1° cooler" in en and "The advice follows those days" in en
    assert "Outside the graph: Max 60° · Backup heater 55°" in en            # named, no longer squeezing the graph
    assert "0.5° below the curve in the unit" in en
    assert "Checked against your 52 days: usually within 0.9°." in en
    bare = _text(out["no_unit"])
    assert "is not read" in bare and 'data-mmi="unit"' not in out["no_unit"] and "In the unit now" not in bare
    wait = out["waiting"]
    assert 'data-mmi="unit"' in wait and 'data-mmi="adv"' not in wait and "after 14 heating days" in _text(wait)
    same = _text(out["same"])
    assert "keep" in same and "0.5° warmer" in same and "lowest water temperature" in same and "highest water temperature" in same
    assert "Worked out from the heat your home used" in _text(out["few"])


def test_fill_in_form(two: dict[str, Any]) -> None:
    out = {k: v["html"]["curve"] for k, v in _run(_cases(two))["cases"].items()}
    assert 'data-act="uc-save"' not in out["en"] and 'data-act="uc-save"' not in out["waiting"]      # read by the bridge
    for k in ("no_unit", "nothing"):
        assert '<details class="uc" data-sec="unit-curve" open>' in out[k] and "uc-remove" not in out[k]
    typed = out["typed"]
    assert '<details class="uc" data-sec="unit-curve">' in typed and "uc-remove" in typed and 'value="36"' in typed
    assert "nothing is sent to the heat pump" in _text(typed)


FORM = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(), p = await b.newPage({ viewport: { width: 360, height: 900 }, deviceScaleFactor: 2 });
  const errors = []; p.on('pageerror', (e) => errors.push(e.message));
  await p.setContent('<html><body style="--primary-text-color:#212121;--card-background-color:#fff;--divider-color:#ccc"><div id="c"></div></body></html>');
  await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});" });
  for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
  await p.evaluate((c) => {
    const N = Date.parse(c.now); Date.now = () => N; window.calls = []; window.fail = false;
    const el = window.el = document.createElement('daikin-efficiency-card');
    el.setConfig({ default_tab: 'curve' }); document.getElementById('c').appendChild(el);
    el.hass = { states: c.states, entities: c.entities, language: 'en', locale: { language: 'en' }, callWS: async () => ({}),
      callService: async (...a) => { window.calls.push(a); if (window.fail) throw new Error('no <b>'); } };
  }, D.case);
  const box = (k) => p.locator('#uc-' + k), msg = () => p.locator('.uc-m').innerText(), save = p.locator('[data-act="uc-save"]');
  const out = {};
  await save.click(); out.empty = await msg();
  await box('low_ambient_c').fill('-10'); await box('low_lwt_c').fill('38.5');
  await p.evaluate(() => { el._sig = null; el._draw(); });                    // a refresh while typing keeps the numbers
  out.kept = await box('low_lwt_c').inputValue();
  await box('high_ambient_c').fill('15'); await box('high_lwt_c').fill('45');
  await save.click(); out.wrong = await msg(); out.none = (await p.evaluate(() => calls)).length;
  await box('high_lwt_c').fill('28');
  await p.screenshot({ path: D.shots + '/curve1572_form.png', fullPage: true });
  await save.click(); await p.waitForFunction(() => el._ui.uc.k === 'ok'); out.ok = await msg();
  await p.evaluate(() => { window.fail = true; });
  out.folded = !(await save.isVisible()); await p.locator('.uc summary').click();
  await save.click(); await p.waitForFunction(() => el._ui.uc.k === 'err'); out.err = await msg();
  out.calls = await p.evaluate(() => calls); out.fits = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  out.errors = errors; process.stdout.write(JSON.stringify(out)); await b.close();
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
"""


def test_fill_in_form_in_chromium(two: dict[str, Any]) -> None:
    from tests.test_574_control_card import SHOTS, _node
    from tests.test_efficiency_native_card import FRONT, ORDER, _playwright
    if not _playwright():
        return
    SHOTS.mkdir(exist_ok=True)
    r = _node(FORM, {"files": [str(FRONT / f) for f in ORDER], "case": _cases(two)["no_unit"], "shots": str(SHOTS)})
    assert r["empty"] == r["wrong"] and "all four numbers" in r["empty"] and r["none"] == 0
    assert r["folded"] and r["kept"] == "38.5" and "Saved" in r["ok"] and r["err"] == "Not saved: no <b>"
    dom, service, data = r["calls"][0]
    assert (dom, service) == ("daikin_cycle_ml", "set_unit_curve")
    assert {k: v for k, v in data.items() if k != "entry_id"} == {**CURVE, "low_lwt_c": 38.5}
    assert r["fits"] and r["errors"] == []


def test_controller_graph_in_chromium(two: dict[str, Any]) -> None:
    from tests.test_574_control_card import SHOTS, _node
    from tests.test_efficiency_native_card import FRONT, ORDER, _playwright
    if not _playwright():
        return
    SHOTS.mkdir(exist_ok=True)
    cases = {f"curve1572_{k}": v for k, v in _cases(two).items() if k in ("nl", "de", "no_unit", "waiting", "nothing")}
    cases["curve1572_dark"] = {**_cases(two)["en"], "dark": True}
    r = _node(CURVE_BROWSER, {"files": [str(FRONT / f) for f in ORDER], "cases": cases, "shots": str(SHOTS)})
    for name, res in r.items():
        assert res["width"] and (res["big"] or name == "curve1572_nothing") and not res["errors"], (name, res)
