"""#1887: the Planner and Reports split the same saving into the same three lines."""
from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

from custom_components.daikin_cycle_ml import services_reports as sr
from custom_components.daikin_cycle_ml.price_cost_tracker import STATE_KEY
from custom_components.daikin_cycle_ml.storage import control_savings_store as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests import test_652_planner_card as card


def _row(day: str, controller: str, kwh: float | None) -> dict:
    return {"day": day, "controller": controller, "blueprint": controller, "role": "start_stop", "share": 1.0,
            "actions": 0, "followed": 0, "kwh_delta": kwh, "cost_delta": None, "method": "measured", "confidence": "low"}


def _report(mode: str = "all", saving: dict | None = None, found: bool = True) -> dict:
    return {"found": found, "mode": mode, "first_day": "2026-12-01", "last_day": "2026-12-31",
            "data": {"savings": {"days": 3, "saved_kwh": 10.1} if saving is None else saving}}

async def _proof(db, days, freeze="2026-12-01"):
    from custom_components.daikin_cycle_ml.savings_tracker import BASELINE_KEY
    from custom_components.daikin_cycle_ml.storage import reports
    await db.async_set_model_state(BASELINE_KEY, {"freeze_day": freeze})
    await reports.upsert_days(db._conn, [(day, "all", {"savings": {"freeze_day": freeze, "saved_kwh": 1.0}}, [], True)
                                        for day in days])


async def test_the_report_has_the_part_of_the_functions(tmp_path) -> None:
    db = CycleDB(str(tmp_path / "s.db"))
    await db.async_open()
    await db.async_initialize()
    conn, coord = db._conn, SimpleNamespace(db=db)
    try:
        await sr._add_functions(conn, empty := _report(), coord, "EUR")
        assert "functions" not in empty["data"]["savings"]                 # no function ran
        await store.migrate_v37(conn)
        await _proof(db, ["2026-12-05", "2026-12-06", "2026-12-07"])
        await store.upsert(conn, [_row("2026-11-30", "room", 50.0), _row("2026-12-05", "room", 18.0),
                                  _row("2026-12-06", "water", -0.5), _row("2026-12-07", "water", None)])
        await sr._add_functions(conn, bare := _report(), coord, "EUR")
        assert bare["data"]["savings"]["functions"] == {"kwh": 17.5, "price_paid": None, "currency": "EUR"}
        day = {"cost": 2.0, "kwh": 8.0, "currency": "EUR"}
        await db.async_set_model_state(STATE_KEY, {"days": {"2026-11-30": {**day, "cost": 9.0}, "2026-12-05": day,
                                                            "2026-12-06": {**day, "currency": "USD", "cost": 9.0}}})
        await sr._add_functions(conn, paid := _report(), coord, "EUR")
        assert paid["data"]["savings"]["functions"]["price_paid"] == 0.25  # this period, this currency
        for other in (_report(mode="dhw"), _report(saving={}), _report(found=False)):
            await sr._add_functions(conn, other, coord, "EUR")
            assert "functions" not in other["data"]["savings"]
    finally:
        await db.async_close()


SCRIPT = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert"); global.window = global;
for (const f of JSON.parse(fs.readFileSync(0, "utf8"))) vm.runInThisContext(fs.readFileSync(f, "utf8"));
const P = window.DaikinPlannerCardParts, R = window.DaikinReportsCardParts, M = P.model;
const text = (h) => h.replace(/<\/td><td[^>]*>/g, "|").replace(/<\/tr>/g, "\n").replace(/<[^>]+>/g, "").replace(/\u00a0/g, " ");
for (const lang of ["en", "nl", "fr", "it", "de", "pl"]) {
  const cash = (v) => new Intl.NumberFormat(lang, { style: "currency", currency: "EUR" }).format(v);
  const planner = (price, sp = "month", total = undefined) => {
    const hass = { config: { currency: "EUR" }, states: {
      "sensor.s": { attributes: { baseline: { freeze_day: "2026-12-05" }, periods: { month: { key: "2026-12", days: 22, saved_kwh: 10.1 }, since_freeze: { days: 22, saved_kwh: 10.1 } } } },
      "sensor.c": { state: "1", attributes: { tariff: { currency: "EUR", currency_status: "confirmed", periods: price ? { month: { price_paid: price }, year: { price_paid: price } } : {} } } } } };
    const ctl = { controllers: { a: { blueprint: "room", month: { kwh_delta: 18.47 }, total }, b: { blueprint: "water", month: { kwh_delta: -0.97 } } } };
    return P.views.savingsModel({ lang, T: { s2: {} }, cash, planned: [], today: {}, ids: { savings: "sensor.s", heat_cost_total: "sensor.c" }, hass,
      savings: M.savingsRows(ctl, hass, price ? { month: { price_paid: price } } : {}) }, {}, { sp }).energy;
  };
  const reports = (price) => {
    const T = R.i18n[lang], f = (v, d) => new Intl.NumberFormat(lang, { minimumFractionDigits: d, maximumFractionDigits: d }).format(v);
    const html = R.render.savings({ T, lang, currency: "EUR", days: [], ptype: "month", sv: { days: [], base: null, since: null,
      period: { days: 22, saved_kwh: 10.1, saved_pct: 2.8, confidence: "low", functions: { kwh: 17.5, price_paid: price, currency: "EUR" } } } }, f);
    return text(/<table data-sv="split">(.*?)<\/table>/s.exec(html)[1]).trim();
  };
  const flat = (e) => e.split.map((r) => r.join("|")).join("\n").replace(/\u00a0/g, " ");
  assert.equal(flat(planner(0.2547)), reports(0.2547), lang);      // same names, kWh and money
  assert.equal(flat(planner(null)), reports(null), lang);
  if (lang === "en") {
    assert.equal(reports(0.2547), "By the DCM functions|€4.46 · 17.5 kWh\nOutside the DCM functions|-€1.89 · -7.4 kWh\nWhole heat pump|€2.57 · 10.1 kWh");
    assert.ok(!/€/.test(reports(null)));
    assert.equal(planner(0.25, "year").split.length, 0);             // nothing per function over the whole time
    assert.match(flat(planner(0.25, "year", { kwh_delta: 12 })), /12.0 kWh\n.*-1.9 kWh\n.*10.1 kWh/);
  }
}
"""


def test_both_cards_show_the_same_three_lines() -> None:
    names = [n for n in card.FILES if n.startswith("dcm-planner-")] + [f"dcm-reports-{n}.js" for n in ("i18n", "model", "charts", "render")]
    done = subprocess.run(["node", "-e", SCRIPT], input=json.dumps([str(card.FRONT / n) for n in names]), text=True,
                          capture_output=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr[-1800:]
