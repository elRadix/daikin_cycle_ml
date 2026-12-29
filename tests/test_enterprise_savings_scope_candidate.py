"""Regression for the savings baseline reset split discrepancy."""
from datetime import UTC, datetime
from types import SimpleNamespace

from custom_components.daikin_cycle_ml import control_ledger as cl
from custom_components.daikin_cycle_ml import savings_tracker
from custom_components.daikin_cycle_ml import services_reports as sr
from custom_components.daikin_cycle_ml.storage import control_savings_store as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_1887_same_savings import _proof, _report, _row


async def test_reports_function_split_does_not_compare_pre_reset_attribution_with_new_baseline(hass,tmp_path):
    db=CycleDB(str(tmp_path/"scope.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        # Owner reset the frozen baseline mid-month. Historic function
        # attribution remains stored by design. Only the later day contributes
        # to the new whole-house baseline comparison.
        freeze="2026-12-20"
        await db.async_set_model_state(savings_tracker.BASELINE_KEY,{"freeze_day":freeze})
        await store.migrate_v37(db._conn)
        await store.upsert(db._conn,[_row("2026-12-05","room",10.),_row("2026-12-25","room",2.)])
        coord=SimpleNamespace(db=db,savings={"baseline":{"freeze_day":freeze}},options={})
        await _proof(db, ["2026-12-25"], freeze=freeze)
        report=_report(saving={"days":1,"saved_kwh":4.})
        await sr._add_functions(db._conn,report,coord,"EUR")
        funcs=report["data"]["savings"]["functions"]
        assert funcs["kwh"]==2., f'Whole 4 kWh post-reset vs function {funcs["kwh"]} kWh across both baselines.'
    finally:
        await db.async_close()


async def test_planner_comparison_does_not_compare_pre_reset_attribution_with_new_baseline(hass,tmp_path):
    db=CycleDB(str(tmp_path/"scope.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        freeze="2026-12-20"
        await db.async_set_model_state(savings_tracker.BASELINE_KEY,{"freeze_day":freeze})
        await store.migrate_v37(db._conn)
        await store.upsert(db._conn,[_row("2026-12-05","room",10.),_row("2026-12-25","room",2.)])
        coord=SimpleNamespace(db=db,savings={"baseline":{"freeze_day":freeze}},options={})
        now=datetime(2026,12,29,tzinfo=UTC).timestamp()
        ledger=await cl.async_update(hass,coord,db._conn,final=["2026-12-05","2026-12-25"],
              by_day={"2026-12-05":{},"2026-12-25":{}},
              blocks={"2026-12-25":{"saved_kwh":4.,"freeze_day":freeze}},
              controllers={},today="2026-12-29",now=now,tz=UTC,ssm=10)
        assert ledger["controllers"]["room"]["month"]["kwh_delta"] == 12.
        assert ledger["controllers"]["room"]["total"]["kwh_delta"] == 12.
        value=ledger["comparison"]["month"]["kwh"]
        # The Planner's energySaving uses this controller-month total as a
        # part of the one post-reset whole baseline saving (4 kWh).
        assert value==2., f'Whole 4 kWh post-reset vs function {value} kWh across both baselines.'
    finally:
        await db.async_close()


async def test_reports_require_matching_finalised_days(hass, tmp_path):
    from custom_components.daikin_cycle_ml.storage import reports

    db = CycleDB(str(tmp_path / "scope.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        freeze = "2026-12-20"
        await _proof(db, ["2026-12-25"], freeze=freeze)
        # Exact judged day proof but no controller row: there is no split.
        await sr._add_functions(db._conn, empty := _report(saving={"days": 1, "saved_kwh": 4.}), SimpleNamespace(db=db), "EUR")
        assert "functions" not in empty["data"]["savings"]
        await reports.upsert_days(db._conn, [
            ("2026-12-05", "all", {"savings": {"freeze_day": "2026-12-01", "saved_kwh": 30}}, [], True),
            ("2026-12-24", "all", {"savings": {"freeze_day": freeze, "reason": "checks"}}, [], True),
            ("2026-12-26", "all", {"savings": {"freeze_day": freeze, "saved_kwh": 20}}, [], False)])
        await store.migrate_v37(db._conn)
        await store.upsert(db._conn, [_row("2026-12-05", "room", 10.),
                                      _row("2026-12-24", "room", 11.),
                                      _row("2026-12-25", "room", 2.),
                                      _row("2026-12-26", "room", 12.)])
        coord = SimpleNamespace(db=db)
        report = _report(saving={"days": 1, "saved_kwh": 4.})
        await sr._add_functions(db._conn, report, coord, "EUR")
        assert report["data"]["savings"]["functions"]["kwh"] == 2.
        missing = _report(saving={"days": 2, "saved_kwh": 4.})
        await sr._add_functions(db._conn, missing, coord, "EUR")
        assert "functions" not in missing["data"]["savings"]
        await db.async_set_model_state(savings_tracker.BASELINE_KEY, {})
        await sr._add_functions(db._conn, missing, coord, "EUR")
        assert "functions" not in missing["data"]["savings"]
    finally:
        await db.async_close()


async def test_recent_pre_reset_ledger_retained_after_recompute(hass, tmp_path):
    db = CycleDB(str(tmp_path / "scope.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        before, after = "2026-12-19", "2026-12-25"
        await store.migrate_v37(db._conn)
        await store.upsert(db._conn, [_row(before, "room", 10.), _row(after, "room", 2.)])
        coord = SimpleNamespace(db=db, options={})
        now = datetime(2026, 12, 29, tzinfo=UTC).timestamp()
        start = datetime(2026, 12, 19, tzinfo=UTC).timestamp()
        result = await cl.async_update(
            hass, coord, db._conn, final=[before, after], by_day={before: {}, after: {}},
            blocks={after: {"saved_kwh": 2., "freeze_day": "2026-12-20"}},
            controllers={"room": {"role": "start_stop", "blueprint": "room", "spans": [(start, now)]}},
            today="2026-12-29", now=now, tz=UTC, ssm=10,
        )
        assert result["comparison"]["month"]["kwh"] == 2.
        assert result["controllers"]["room"]["month"]["kwh_delta"] == 12.
        assert result["controllers"]["room"]["total"]["kwh_delta"] == 12.
        assert (await store.fetch(db._conn, before, before))[0]["kwh_delta"] == 10.
    finally:
        await db.async_close()


def test_cards_use_scoped_comparison_not_calendar_history():
    import json
    import subprocess
    from tests import test_652_planner_card as card

    script = r"""
const fs = require("fs"), vm = require("vm"), assert = require("assert"); global.window = global;
for (const f of JSON.parse(fs.readFileSync(0, "utf8"))) vm.runInThisContext(fs.readFileSync(f, "utf8"));
const P = window.DaikinPlannerCardParts, R = window.DaikinReportsCardParts, M = P.model, T = R.i18n.en;
const hass = { config: { currency: "EUR" }, states: { "sensor.s": { attributes: { baseline: {freeze_day:"2026-12-20"}, periods: {} } } } };
const periods = hass.states["sensor.s"].attributes.periods;
const ctl = {controllers: { room: {blueprint:"room", month:{kwh_delta:12}, total:{kwh_delta:12}}}};
const f = (v, d) => new Intl.NumberFormat("en", {minimumFractionDigits:d, maximumFractionDigits:d}).format(v);
const cash = (v) => new Intl.NumberFormat("en", {style:"currency",currency:"EUR"}).format(v);
const m = {lang:"en",T:{s2:{}},cash,planned:[],today:{},ids:{savings:"sensor.s"},hass,savings:M.savingsRows(ctl,hass)};
for (const fn of [
 {kwh:2,price_paid:.25,currency:"EUR",cost_delta:.8},
 {kwh:2,price_paid:.25,currency:"EUR"},
 {kwh:2,price_paid:.25,currency:"EUR",cost_delta:null},
 {kwh:2,price_paid:.25,currency:"USD",cost_delta:.8},
 {kwh:2,price_paid:null,currency:"EUR"},
 null,
]) {
 const per = {key:"2026-12",days:1,saved_kwh:4,functions:fn,confidence:"low"};
 periods.month = per; periods.since_freeze = per;
 const report = R.render.savings({T,lang:"en",currency:"EUR",days:[],ptype:"month",sv:{days:[],base:null,since:null,period:per}},f);
 const table = /<table data-sv="split">(.*?)<\/table>/s.exec(report);
 const result = P.views.savingsModel(m,{}, {sp:"month"}).energy;
 const year = P.views.savingsModel(m,{}, {sp:"year"}).energy;
 assert.equal(m.savings[0].month.kwh,12);
 if (!fn) { assert.match(result.title,/12\.0 kWh/); assert.equal(result.split.length,0); assert.equal(year.split.length,0); assert.equal(table,null); continue; }
 const html = table[1].replace(/<\/td><td[^>]*>/g,"|").replace(/<\/tr>/g,"\n").replace(/<[^>]+>/g,"").trim();
 const flat = result.split.map(r=>r.join("|")).join("\n");
 assert.equal(flat,html);
 assert.deepEqual(year.split,result.split);
 assert.match(flat,/2\.0 kWh\n.*2\.0 kWh\n.*4\.0 kWh/);
 // The headline is the sum of the list below it; the text says which part the split covers.
 assert.match(result.title,/12\.0 kWh/); assert.match(result.sub,/2\.0 kWh/); assert.doesNotMatch(result.sub,/\{/);
}
"""
    names = [n for n in card.FILES if n.startswith("dcm-planner-")] + [f"dcm-reports-{n}.js" for n in ("i18n", "model", "charts", "render")]
    done = subprocess.run(["node", "-e", script], input=json.dumps([str(card.FRONT / n) for n in names]), text=True,
                          capture_output=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
