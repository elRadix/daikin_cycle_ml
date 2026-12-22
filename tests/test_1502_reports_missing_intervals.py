"""Native Reports must not join measurements across absent SQLite intervals."""
import json
import subprocess
from datetime import UTC, datetime

import pytest

from custom_components.daikin_cycle_ml.storage import report_builder, report_query
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_508_reports_card import FILES, FRONT, _card_case, _playwright


@pytest.mark.skipif(not _playwright(), reason="Playwright unavailable")
async def test_reports_does_not_join_cop_across_missing_db_date(tmp_path):
    db = CycleDB(tmp_path / "period.db")
    await db.async_open()
    await db.async_initialize()
    try:
        for day, cop in [("2026-02-01", 3.0), ("2026-02-03", 5.0), ("2026-02-04", 4.0)]:
            await db.async_set_model_state("energy_acc."+day, {
                "day":day, "heating_el_kwh":10.0, "heating_th_kwh":10.0 * cop,
            })
            await db.async_set_model_state("runtime_acc."+day, {
                "day":day, "outdoor_sum":172800., "outdoor_s":86400., "source_fresh_s":86400.,
            })
        await report_builder.build_reports(db, today="2026-03-01", full=True, tz=UTC)
        t0 = int(datetime(2026, 2, 1, 0, tzinfo=UTC).timestamp()) // 3600
        async with db._require().executemany(
            "INSERT INTO cop_hourly (ts_hour,mode,n_samples,cop_mean,updated_ts) VALUES (?,?,?,?,?)",
            [(t0,"heating",2,3.0,t0*3600), (t0+2,"heating",2,5.0,(t0+2)*3600), (t0+3,"heating",2,4.0,(t0+3)*3600)],
        ):
            pass
        await db._require().commit()
        args = dict(mode="heating", include_days=True, tz=UTC)
        daily = await report_query.get_report(db._require(), period_type="day", key="2026-02-01", **args)
        assert [(row["local_time"],row["cop_mean"]) for row in daily["hours"]] == [
            ("00:00",3.0), ("02:00",5.0), ("03:00",4.0),
        ]
        month = await report_query.get_report(db._require(), period_type="month", key="2026-02", **args)
        span = await report_query.get_range_report(db._require(), start="2026-02-01",end="2026-02-04", **args)
        for rep in [month,span]:
            assert rep["found"] and [(row["day"],row["cop"]) for row in rep["days"]] == [
                ("2026-02-01",3.0), ("2026-02-03",5.0), ("2026-02-04",4.0),
            ]
            assert rep["data"]["n_days_recorded"] == 3
    finally:
        await db.async_close()
    script = r"""
const assert = require("node:assert/strict"), fs = require("node:fs"), { chromium }=require("playwright");
const D=JSON.parse(fs.readFileSync(0,"utf8"));
(async () => {
  const b=await chromium.launch();
  try {
    const p=await b.newPage();
    await p.setContent("<main></main>");
    for (const f of D.files) await p.addScriptTag({path:f});
    const result = await p.evaluate(async ({base, reports}) => {
      const out=[];
      for (const report of reports) {
        const card=document.createElement("daikin-reports-card");
        card.setConfig({period_type:report.period_type, mode:"heating", default_tab:"energy"});
        document.querySelector("main").replaceChildren(card);
        card.hass={...base, callWS:async () => ({response:report})};
        await new Promise(resolve => setTimeout(resolve,0));
        const first=card.shadowRoot.querySelector(".panel svg.chart");
        out.push({before:!!first, line:first?.querySelector('path[stroke="#43A047"]')?.getAttribute("d"),
                  dots:[...first.querySelectorAll('circle[fill="#43A047"]')].map(e=>Number(e.getAttribute("cx")))});
      }
      return out;
    }, D);
    for(const entry of result) {
      assert.ok(entry.before);
      assert.equal(entry.dots.length,3);
      const [a,b,c] = entry.dots;
      assert.ok(Math.abs((b-a) - 2*(c-b)) < 0.25, JSON.stringify(result));
      assert.ok(entry.line.startsWith("M" + b.toFixed(1) + " "), entry.line);
      assert.equal((entry.line.match(/ L/g) || []).length, 1, entry.line);
    }
  } finally {await b.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
"""
    p = subprocess.run(["node","-e",script],input=json.dumps({
        "base":_card_case("en", {"cop":4}), "reports":[month,span,daily],"files":[str(FRONT / f) for f in FILES],
    }), text=True,capture_output=True,timeout=30,check=False)
    assert p.returncode == 0,p.stderr
