"""#1555: what a check of every Planner tab with live values of 2026-12-23
showed: hot-water "off" times listed as hot water, a reheat "after" the draw it
comes before, "no price" next to a known price, "-0.0 kWh", and measured cost
that never counted for a price sensor without quote intervals."""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
from types import SimpleNamespace as NS
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import control_ledger as cl
from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import price_cost_tracker as pct
from homeassistant.core import State
from tests.test_1489_avoided_cost_retry import _audited_history, _registered_price
from tests.test_652_planner_card import FILES, FRONT, LANGS

H = 3600.0
DAY = "2026-12-20"
LO = dt.datetime.fromisoformat(DAY).replace(tzinfo=dt.UTC).timestamp()
RATE = 0.254688
NODE = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")

# The provider writes at midnight (0-5 s late) and a few times a day, never with an interval.
DAY_ROWS = [(LO + 4, RATE), (LO + 8.7 * H, RATE), (LO + 20.7 * H, RATE), (LO + 23.7 * H, RATE)]


def _rows(rows: list[tuple[float, Any]], unit: str = "EUR/kWh") -> list[tuple[float, str, str, dict[str, Any]]]:
    return [(ts, str(v), unit, {}) for ts, v in rows]


def _priced(value: float = RATE) -> dict[float, float | None]:
    return {LO + i * H: value for i in range(24)}


async def test_recorded_states_in_the_declared_unit_prove_the_day(hass, monkeypatch) -> None:
    hass.config.currency = "EUR"
    src = {"kind": "entity", "entity": _registered_price(hass).entity_id}
    events = _rows(DAY_ROWS)
    _audited_history(hass, monkeypatch, events)

    async def proven(priced: dict[float, float | None]) -> dict[str, str]:
        return await pct._verified_day_currencies(hass, src, [DAY], dt.UTC, priced)

    assert await proven(_priced()) == {DAY: "EUR"}
    assert await proven(_priced(0.30)) == {}                        # not the price that was recorded
    assert await proven({}) == {}
    events[:] = _rows(DAY_ROWS[1:])                                  # nothing is known from midnight
    assert await proven(_priced()) == {}
    events[:] = _rows(DAY_ROWS[:2]) + _rows(DAY_ROWS[2:], "GBP/kWh")
    assert await proven(_priced()) == {}
    # An outage ends the price: its hours have no price, the others still count.
    events[:] = _rows(DAY_ROWS[:2]) + [(LO + 10 * H, "unavailable", None, {})] + _rows([(LO + 12 * H, RATE)])
    gap = {h: (None if LO + 10 * H <= h < LO + 12 * H else p) for h, p in _priced().items()}
    assert await proven(gap) == {DAY: "EUR"}
    assert await proven(_priced()) == {}


async def test_a_belgian_contract_counts_from_its_last_change(hass, monkeypatch) -> None:
    """#1863: no day had a proven cost once the contract was selected in the Planner."""
    from homeassistant.helpers import entity_registry as er
    from tests.test_1555_plan_inputs import _contract
    registry = er.async_get(hass)
    old = _contract(hass, [RATE] * 24, [RATE] * 24)
    price = registry.async_update_entity(old, new_entity_id="sensor.price")
    hass.states.async_set("sensor.price", str(RATE), hass.states.get(old).attributes)
    contract = hass.config_entries.async_get_entry(price.config_entry_id)
    src = {"kind": "entity", "entity": "sensor.price", "all_in": True}
    _audited_history(hass, monkeypatch, _rows(DAY_ROWS))

    async def proven(changed: float) -> dict[str, str]:
        for item, ts in ((price, LO - H), (contract, changed)):
            object.__setattr__(item, "modified_at", dt.datetime.fromtimestamp(ts, dt.UTC))
        return await pct._verified_day_currencies(hass, src, [DAY], dt.UTC, _priced())

    assert await proven(LO - H) == {DAY: "EUR"}
    assert await proven(LO + H) == {}                                # maybe another contract that day
    src["entity"] = "sensor.gone"
    assert await proven(LO - H) == {}


async def test_quote_intervals_with_an_outage_stay_strict(hass, monkeypatch) -> None:
    hass.config.currency = "EUR"
    src = {"kind": "entity", "entity": _registered_price(hass).entity_id}
    from tests.test_1489_avoided_cost_retry import _event
    _audited_history(hass, monkeypatch, [_event(LO + i * H, RATE) for i in range(24)]
                     + [(LO + 9.5 * H, "unavailable", None, {})])
    assert await pct._verified_day_currencies(hass, src, [DAY], dt.UTC, _priced()) == {}


async def test_priced_days_get_their_currency_later_and_nothing_else(hass, monkeypatch) -> None:
    """Days stored before this fix have a cost but no currency."""
    hass.config.currency = "EUR"
    entity = _registered_price(hass).entity_id
    events = _rows(DAY_ROWS)
    _audited_history(hass, monkeypatch, events)
    monkeypatch.setattr(cl, "_points", AsyncMock(return_value=[(LO - H, RATE)]))
    monkeypatch.setattr(es, "meters", lambda *_: {"heat_pump": "sensor.hp"})
    monkeypatch.setattr(es, "_hourly", AsyncMock(return_value={"sensor.hp": {LO + i * H: 0.67 for i in range(-1, 24)}}))
    cost = round(24 * 0.67 * RATE, 4)
    old = {"v": 1, "day": DAY, "reason": "flat_price", "kwh": 16.08, "heat_kwh": 87.906, "cost": cost,
           "price_mean": RATE, "priced_hours": 24, "expected_hours": 24}
    store: dict[str, Any] = {"v": 1, "days": {DAY: old}}

    async def write(_key: str, value: dict[str, Any]) -> None:
        store.update(value)
    db = NS(async_get_model_state=AsyncMock(side_effect=lambda _k: json.loads(json.dumps(store))), async_set_model_state=write)
    c = NS(db=db, energy_setup={"lines": {"import_price": {"entity": entity}}}, options={})

    events[:] = []                                                   # the recorder has nothing: keep the day
    await pct.async_update(hass, c, final=[DAY], by_day={}, tz=dt.UTC)
    assert store["days"][DAY] == old
    events[:] = _rows(DAY_ROWS)
    out = await pct.async_update(hass, c, final=[DAY], by_day={}, tz=dt.UTC)
    assert store["days"][DAY] == {**old, "currency": "EUR"}           # the measured heat is kept
    month = out["periods"]["month"]
    assert month["cost"] == pytest.approx(cost, abs=0.01) and month["days_unpriced_currency"] == 0
    # A stored cost that the recorder does not confirm stays unproven.
    store["days"][DAY] = {**old, "cost": cost * 2}
    await pct.async_update(hass, c, final=[DAY], by_day={}, tz=dt.UTC)
    assert "currency" not in store["days"][DAY]


def test_a_state_without_a_number_is_no_price() -> None:
    assert [pct.state_price(State("sensor.p", v)) for v in ("0.25", "unknown", "inf")] == [0.25, None, None]


SCRIPT = r"""
const vm = require('vm'), fs = require('fs'); const D = JSON.parse(fs.readFileSync(0, 'utf8')); const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set, Map, isFinite, parseFloat, parseInt,
  RegExp, Error, console: { info() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {},
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } } });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const P = win.DaikinPlannerCardParts, M = P.model;
console.log(JSON.stringify({ zero: [M.fmt(-0.04, 1, "nl"), M.fmt(-0.06, 1, "nl"), M.fmt(null, 1, "nl"), M.fmt(0, 1, "nl")],
  key: [M.noPriceKey({ rolling: { price_now: 0.2547 } }), M.noPriceKey({ rolling: { price_now: null } }), M.noPriceKey(null)],
  text: Object.fromEntries(D.langs.map((l) => { const s = JSON.stringify(P.i18n[l]); return [l, [(/"late":"([^"]*)"/.exec(s) || [])[1],
    P.i18n[l].no_hours, P.i18n[l].no_price]]; })) }));
"""


@NODE
def test_card_texts_and_numbers() -> None:
    run = subprocess.run(["node", "-e", SCRIPT], input=json.dumps({"files": [str(FRONT / f) for f in FILES], "langs": LANGS}),
                         capture_output=True, text=True, check=True, timeout=60)
    out = json.loads(run.stdout)
    assert out["zero"] == ["0,0", "-0,1", "—", "0,0"]
    assert out["key"] == ["no_hours", "no_price", "no_price"]
    before = {"en": " before ", "nl": " vóór ", "fr": " avant ", "it": " prima ", "de": " vor ", "pl": " przed "}
    for lang, (late, no_hours, no_price) in out["text"].items():
        assert before[lang] in late and "{h}" in late, lang
        assert no_hours and no_hours != no_price, lang


@NODE
def test_the_end_of_a_hot_water_period_is_not_hot_water() -> None:
    """The Onecta program of the install: off 00:00, comfort 11:00, off 15:00."""
    source = (FRONT / "dcm-planner-plan.js").read_text(encoding="utf-8")
    start = source.index("  function scheduleRows(")
    body = source[start:source.index("\n  }\n", start) + 5]
    script = body + r"""
const day = [{time:"00:00",action:"turn_off"},{time:"11:00",action:"comfort"},{time:"15:00",action:"turn_off"},{time:"16:00",action:"off"},{time:"17:00",action:48}];
const start = Date.UTC(2026, 11, 22, 23) / 1000, rows = new Map();
scheduleRows({hass:{config:{time_zone:"Europe/Brussels"}}, planTimeline:{start, end:start+86400}}, rows, {days:{wednesday:day}});
console.log(JSON.stringify([...rows.keys()].map((t) => (t - start) / 3600)));
"""
    run = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True, timeout=30)
    assert json.loads(run.stdout) == [11, 17]
