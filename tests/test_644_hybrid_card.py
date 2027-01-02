"""#644 PR 2: "Heat pump or boiler" in the Savings tab of
custom:daikin-reports-card (hybrids).

The sensor state comes from production code (R397): the boiler meter's
runs and the heat pump meter's hours are judged by hybrid_cost_tracker on
a hybrid set up through Home Assistant, live costs by ``live``, and the
sensor's attr_fn makes the attributes. No real hybrid with a gas meter in
the corpus yet (blocked-data). Node renders EN / NL / FR / IT, Chromium
mounts the element in light and dark (R402).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from custom_components.daikin_cycle_ml import control_ledger as cl
from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import hybrid_cost_tracker as ht
from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml.engine import period_reports as pr
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er, recorder
from homeassistant.components.recorder import history
from homeassistant.util import dt as dt_util
from tests.test_508_reports_card import FILES, FRONT, _text
from tests.test_574_blueprint_support import _setup
from tests.test_641_solar_card import BROWSER as SOLAR_BROWSER
from tests.test_641_solar_card import _case, _node
from tests.test_native_cards_responsive import _playwright

H = 3600.0
SHOTS = Path(tempfile.gettempdir()) / "dcm-hybrid-shots"
HS_ID = {"en": "heat_source_cost", "nl": "kosten_warmtebron", "fr": "cout_de_la_source_de_chaleur",
         "it": "costo_della_fonte_di_calore"}
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
BASE = {"found": True, "period_type": "month", "key": "2026-11", "available": ["2026-11"], "data": {}, "days": []}


async def _state(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A hybrid day: a boiler run at 02:00 while the heat pump was cheaper
    (wrong), a heat pump hour at 02:00 (right) and one at 14:00 at a dear
    price (wrong); now the heat pump is cheaper at 10 °C."""
    entry = await _setup(hass)
    c = entry.runtime_data
    c.data = SimpleNamespace(is_hybrid=True, boiler_active=False, attrs={}, last_record={})
    hass.config.currency = "EUR"
    registry = er.async_get(hass)
    for name in ("spot", "gas_price"):
        entity = registry.async_get_or_create("sensor", "test", name, suggested_object_id=name)
        object.__setattr__(entity, "modified_at", dt.datetime(2020, 1, 1, tzinfo=dt.UTC))
        hass.states.async_set(entity.entity_id, "0.10", {"unit_of_measurement": "EUR/kWh"})
    hass.states.async_set("sensor.gas_meter", "0", {"unit_of_measurement": "kWh"})
    c.energy_setup = {"lines": {"import_price": {"entity": "sensor.spot"},
                                "gas": {"meter": "sensor.gas_meter", "price": {"entity": "sensor.gas_price"}}}}
    c.options = {**c.options, "gas_price_kwh": None}
    tz = dt_util.get_default_time_zone()
    today = dt_util.now().date()
    final = [(today - dt.timedelta(days=k)).isoformat() for k in (2, 1)]
    await c.db.async_set_model_state(ht.STATE_KEY, {"v": 1, "since": final[0], "days": {}})
    starts = [dt.datetime.combine(dt.date.fromisoformat(d), dt.time(), tzinfo=tz).timestamp() for d in final]
    c.boiler_meter.state["runs"] = [{"start_ts": d0 + 2 * H, "end_ts": d0 + 3 * H, "heat_kwh": 5.0, "gas": 0.5,
                                     "unit": "m³", "t_out": 2.0} for d0 in starts]

    async def hourly(hass: HomeAssistant, ids: list[str], start: dt.datetime,
                     end: dt.datetime) -> dict[str, dict[float, float]]:
        return {ids[0]: {d0 + h * H: 1.0 for d0 in starts for h in (2, 14)}}
    monkeypatch.setattr(es, "_hourly", hourly)

    async def points(hass: HomeAssistant, entity: str, start: float) -> list[tuple[float, float]]:
        if entity == "sensor.gas_price":
            return [(start - H, .10), (starts[-1] + 24 * H, .10)]
        return [(start - H, 0.10)] + [p for d0 in starts for p in ((d0 + 12 * H, 0.40), (d0 + 20 * H, 0.10))]
    monkeypatch.setattr(cl, "_points", points)

    class Recorder:
        async def async_add_executor_job(self, fn):
            return fn()

    def recorded(_hass, start, end, *, entity_ids, include_start_time_state, significant_changes_only):
        assert not include_start_time_state and not significant_changes_only
        eid = entity_ids[0]
        events = []
        for d0 in starts:
            for h in range(24):
                value = .4 if eid == "sensor.spot" and 12 <= h < 20 else .1
                lo = dt.datetime.fromtimestamp(d0 + h * H, dt.UTC)
                events.append(State(eid, str(value), {
                    "unit_of_measurement": "EUR/kWh", "start": lo.isoformat(),
                    "end": (lo + dt.timedelta(hours=1)).isoformat()}, last_updated=lo))
        return {eid: events}

    hass.config.components.add("recorder")
    monkeypatch.setattr(recorder, "get_instance", lambda _h: Recorder())
    monkeypatch.setattr(history, "get_significant_states", recorded)
    by_day = {d: {pr.ALL: {"data": {"th_kwh": 30.0, "el_kwh": 10.0}}} for d in final}
    await ht.async_update(hass, c, final=final, by_day=by_day, tz=tz)
    hass.states.async_set("sensor.spot", "0.25", {"unit_of_measurement":"EUR/kWh"})
    c._expect_models = {"cop": {"0": {"cop": 3.0}, "10": {"cop": 4.0}}}
    monkeypatch.setattr(type(c), "_outdoor_now", lambda self: 10.0)
    c.price_cost = {"periods": {"month": {"price_paid": 0.32, "currency": "EUR"}}}        # #643 PR 2: what the heat pump paid
    c._p1p2_fields = {"C-03": {"name": "bivalent_activation_temp", "value": 7.0}}   # read through a P1/P2 bridge
    c._expect_models = {"cop": {str(t): {"cop": 3 + .125 * (t + 1)} for t in range(-6, 12, 2)}}
    c.hybrid_cost_now = ht.live(hass, c)
    spec = {d["key"]: d for d in sensor.SENSOR_DEFS}["heat_source_cost"]
    return json.loads(json.dumps({"state": spec["value_fn"](None, c), "attributes": spec["attr_fn"](None, c)},
                                 default=str))


def _hcase(lang: str, hs: dict[str, Any] | None) -> dict[str, Any]:
    r = {"summary": {"cop": 3.1, "period": "2026-11"}, "savings": {"state": None}, "solar": {}}
    c = {**_case(lang, r, BASE, solar=False), "ha_config": {"currency": "EUR"}}
    if hs is not None:
        oid = "sensor.daikin_cycle_ml_" + HS_ID[lang]
        c["entities"][oid] = {"platform": "daikin_cycle_ml", "translation_key": "heat_source_cost", "device_id": "dev1"}
        c["states"][oid] = {"entity_id": oid, "state": str(hs["state"]), "attributes": hs["attributes"]}
    return c


async def test_heat_source_section(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, freezer: Any) -> None:
    freezer.move_to("2026-11-18 12:00:00+00:00")        # the two days before today belong to this month
    hs = await _state(hass, monkeypatch)
    month = hs["attributes"]["periods"]["month"]
    assert month["days"] == 2 and month["lost"] > 0.5 and hs["attributes"]["now"]["cheaper"] == "heat_pump"
    week = {**hs, "attributes": {**hs["attributes"], "periods": {"week": month}}}
    cases = {lang: _hcase(lang, hs) for lang in HS_ID} | {"none": _hcase("en", None)}
    cases["no_gas"] = _hcase("en", {"state": "unknown", "attributes": {"reason": "no_gas_price"}})
    cases["bogus"] = _hcase("en", {"state": "unknown", "attributes": {"reason": "bogus"}})
    cases["wait"] = _hcase("en", {"state": "unknown", "attributes": {"periods": {"month": {"days": 0}}, "now": {}}})
    cases["week"] = {**_hcase("en", week), "config": {"language": "en", "period_type": "week"}}
    for key, currency in (("foreign", "GBP"), ("legacy", None)):
        carried = json.loads(json.dumps(hs))
        for period in carried["attributes"]["periods"].values():
            period["currency"] = currency
        carried["attributes"]["now"]["currency"] = currency
        cases[key] = _hcase("en", carried)
    out = await asyncio.to_thread(_node, cases)
    for key in ("foreign", "legacy"):
        text = _text(out["cases"][key]["savings"])
        assert "verified common currency" in text and "currency is unknown or different" in text
        assert "Break-even COP" not in text and "more than the other" not in text
    html = out["cases"]["en"]["savings"]
    en = _text(html)
    share = f"{month['right_share'] * 100:.0f} % of the heat came from the cheaper source"
    assert "Heat pump or boiler" in en and f"This month: {share}" in en
    assert 'data-hs="now"' in html and "the heat pump is cheaper" in en and "Break-even COP" in en
    assert 'data-hs="period" class' not in html and 'note warn" data-hs="period"' in html
    adv = hs["attributes"]["now"]["advice"]
    assert adv["action"] == "lower" and adv["t_switch"] is not None and 'note warn" data-hs="advice"' in html
    assert "(-5.0–11.0 °C)" in en
    assert f"the heat pump makes heat for less above {adv['t_switch']:.1f} °C outside" in en
    assert "Your unit switches to the boiler below 7.0 °C (field setting C-03): lowering it to about" in en
    assert "more than the other" in en and 'data-hs="eta"' in html and "assumed at 90 %" in en
    for lang, title, word in (("nl", "Warmtepomp of ketel", "goedkoopste bron"),
                              ("fr", "Pompe à chaleur ou chaudière", "la moins chère"),
                              ("it", "Pompa di calore o caldaia", "più economica")):
        t = _text(out["cases"][lang]["savings"])
        assert title in t and word in t and not re.search(r"undefined|NaN|\{\w+\}", t), lang
    for lang, word in (("nl", "veldinstelling C-03"), ("fr", "réglage C-03"), ("it", "impostazione C-03")):
        assert word in _text(out["cases"][lang]["savings"]), lang
    assert "Heat pump or boiler" not in _text(out["cases"]["none"]["savings"])
    assert "Set a gas price" in _text(out["cases"]["no_gas"]["savings"])
    assert "Set a gas price" in _text(out["cases"]["bogus"]["savings"])
    wait = out["cases"]["wait"]["savings"]
    assert 'data-hs="wait"' in wait and 'data-hs="now"' not in wait
    assert f"This week: {share}" in _text(out["cases"]["week"]["savings"])
    if _playwright():
        await asyncio.to_thread(_chromium, {lang: _hcase(lang, hs) for lang in ("en", "nl")})


BROWSER = (SOLAR_BROWSER.replace("'solar_en'", "'hybrid_en'").replace("'solar_nl_dark'", "'hybrid_nl_dark'")
           .replace("""R.querySelector('[data-ds="so"]')""", """R.querySelector('.tab[data-tab="savings"]')"""))


def _chromium(cases: dict[str, Any]) -> None:
    SHOTS.mkdir(exist_ok=True)
    data = {"files": [str(FRONT / f) for f in [*FILES, "dcm-setup.js"]], "shots": str(SHOTS), "cases": cases}
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps(data))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for name, res in out.items():
        assert res["errors"] == [] and res["on"] == "savings" and res["fits"], (name, res)
    assert "Heat pump or boiler" in out["hybrid_en"]["text"] and "€" in out["hybrid_en"]["text"]
    assert "Warmtepomp of ketel" in out["hybrid_nl_dark"]["text"]
    assert (SHOTS / "hybrid_en.png").exists() and (SHOTS / "hybrid_nl_dark.png").exists()
