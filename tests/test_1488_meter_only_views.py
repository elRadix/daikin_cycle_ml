"""Committed meter-only observations remain outside paired COP and legacy report fields."""
from types import SimpleNamespace

import pytest

from custom_components.daikin_cycle_ml import sensor
from custom_components.daikin_cycle_ml.engine import period_reports as pr


def test_sensor_observed_correction_keeps_paired_attributes():
    c = SimpleNamespace(energy_snapshot={"heating": {"el": 1.0, "th": 4.0}},
                        unpaired_energy_snapshot={"heating": {"el": 0.5, "duration_s": 1800.0}})
    assert sensor._value_energy_kwh("heating", "el")(None, c) == 1.0
    assert sensor._value_energy_kwh("heating", "th")(None, c) == 4.0
    assert sensor._value_energy_total_kwh("el")(None, c) == 1.0
    assert sensor._value_energy_total_kwh("th")(None, c) == 4.0
    a = sensor._attrs_energy_snapshot(None, c)
    assert a["heating_el_kwh"] == a["total_el_kwh"] == 1
    assert a["heating_observed_el_kwh"] == a["total_observed_el_kwh"] == 1.5
    assert a["total_unpaired_el_kwh"] == 0.5
    assert a["total_unpaired_duration_s"] == 1800


@pytest.mark.parametrize("extra", [0.0, 0.5])
def test_report_preserves_paired_cop_and_distinguishes_observed_zero(extra):
    mode = pr.build_mode_row({"el_kwh": 1, "th_kwh": 4, "unpaired_el_kwh": extra,
                              "unpaired_duration_s": 1800}, sample_interval_s=30)
    assert mode["el_kwh"] == 1 and mode["cop"] == 4
    assert mode["observed_el_kwh"] == 1 + extra
    mode["checks"] = []
    day = pr.build_all_row("2026-12-22", {"heating": mode}, {"modes": {"heating": {}}}, {}, 86400)
    assert day["cop"] == 4
    assert day["observed_el_kwh"] == 1 + extra
    period = pr.aggregate([{"data": day, "checks": []}], n_days_in_period=1)
    assert period["cop"] == 4
    assert period["observed_el_kwh"] == 1 + extra
    assert period["unpaired_duration_s"] == 1800


def test_report_unknown_observation_not_fabricated():
    mode = pr.build_mode_row({"el_kwh": 1, "th_kwh": 4}, sample_interval_s=30)
    assert "observed_el_kwh" not in mode
    day = pr.build_all_row("2026-12-22", {"heating": mode}, {}, {}, 86400)
    assert "observed_el_kwh" not in day
    period = pr.aggregate([{"data": day, "checks": []}], n_days_in_period=1)
    assert "observed_el_kwh" not in period


async def test_real_report_sources_accept_only_matching_observed_day(tmp_path):
    import datetime as dt
    from zoneinfo import ZoneInfo
    from custom_components.daikin_cycle_ml.storage import reports as store
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    tz = ZoneInfo("Europe/Brussels")
    day = "2026-12-22"
    start = dt.datetime(2026, 12, 22, tzinfo=tz).timestamp()
    db = CycleDB(str(tmp_path / "observed.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        await db.async_set_model_state("energy_acc."+day, {
            "day": day, "heating_el_kwh": 1.0, "heating_th_kwh": 4.0,
        })
        await db.async_set_model_state("unpaired_energy_acc."+day, {
            "version": 1, "day": day, "zone": tz.key, "start": start, "end": start+86400,
            "through": start+3600, "modes": {"heating": {"el": 0.5, "duration_s": 1800.0}},
        })
        conn = db._require()
        sources = await store.fetch_sources(conn, day, day, sample_interval_s=30, tz=tz)
        heat = sources[day]["modes"]["heating"]
        assert heat["el_kwh"] == 1
        assert heat["unpaired_el_kwh"] == .5
        assert heat["unpaired_duration_s"] == 1800
        # Another civil timezone cannot claim this interval under the same date.
        other = await store.fetch_sources(conn, day, day, sample_interval_s=30, tz=ZoneInfo("UTC"))
        assert "unpaired_el_kwh" not in other[day]["modes"]["heating"]
        no_zone = await store.fetch_sources(conn, day, day, sample_interval_s=30)
        assert "unpaired_el_kwh" not in no_zone[day]["modes"]["heating"]
    finally:
        await db.async_close()


@pytest.mark.parametrize("extra, duration", [(-1.0, 30), (0.25, None), (0.25, 0), (0.25, -5)])
def test_invalid_observed_fields_remain_unknown(extra, duration):
    row = pr.build_mode_row({"el_kwh": 1, "th_kwh": 4,
                             "unpaired_el_kwh": extra, "unpaired_duration_s": duration},
                            sample_interval_s=30)
    assert "observed_el_kwh" not in row


async def test_sidecar_only_report_first_day_and_finalised_range_year(tmp_path):
    import datetime as dt
    from zoneinfo import ZoneInfo
    from custom_components.daikin_cycle_ml.storage import reports as store
    from custom_components.daikin_cycle_ml.storage import report_builder as rb
    from custom_components.daikin_cycle_ml.storage import report_query as rq
    from custom_components.daikin_cycle_ml.storage.db import CycleDB

    tz = ZoneInfo("Europe/Brussels")
    day, next_day, today = "2026-12-19", "2026-12-20", "2026-12-22"
    start = dt.datetime.fromisoformat(day).replace(tzinfo=tz).timestamp()
    db = CycleDB(str(tmp_path / "sidecar-only.db"))
    await db.async_open()
    await db.async_initialize()
    try:
        # Invalid dates/contents must not seed report periods.
        await db.async_set_model_state("unpaired_energy_acc.1900-01-01", {"garbage": 1})
        await db._require().execute(
            "INSERT INTO model_state(key,value_json,updated_ts) VALUES(?,?,0)",
            ("unpaired_energy_acc.1899-01-01", "{broken"),
        )
        await db._require().commit()
        await db.async_set_model_state("unpaired_energy_acc."+day, {
            "version": 1, "day": day, "zone": tz.key, "start": start, "end": start+86400,
            "through": start+3600, "modes": {"heating": {"el": .5, "duration_s": 1800.0}},
        })
        await db.async_set_model_state("energy_acc."+next_day, {
            "day": next_day, "heating_el_kwh": 1.0, "heating_th_kwh": 4.0,
        })
        conn = db._require()
        assert await store.first_source_day(conn, tz) == day
        assert await store.first_source_day(conn, ZoneInfo("UTC")) == next_day
        assert await store.first_source_day(conn) == next_day
        await rb.build_reports(db, today=today, full=True, tz=tz)
        daily = await rq.get_range_report(conn, start=day, end=day, mode="heating", tz=tz)
        assert daily["data"]["observed_el_kwh"] == .5
        assert daily["data"]["cop"] is None
        yearly = await rq.get_report(conn, period_type="year", key="2026", mode="heating", tz=tz)
        ranged = await rq.get_range_report(conn, start=day, end=next_day, mode="heating", tz=tz)
        for report in (yearly, ranged):
            d = report["data"]
            assert d["el_kwh"] == 1
            assert d["observed_el_kwh"] == 1.5
            assert d["unpaired_el_kwh"] == .5
            assert d["cop"] == 4
        # A normal refresh preserves finalised rows, even if an old source is no longer present.
        await conn.execute("DELETE FROM model_state WHERE key=?", ("unpaired_energy_acc."+day,))
        await conn.commit()
        await rb.build_reports(db, today="2026-12-23", tz=tz)
        frozen = await rq.get_range_report(conn, start=day, end=day, mode="heating", tz=tz)
        assert frozen["data"]["observed_el_kwh"] == .5
    finally:
        await db.async_close()


def test_meter_only_cards_mounted_chromium():
    import json
    import subprocess
    from tests.test_efficiency_native_card import FRONT, ORDER, _case, _set, _playwright
    from tests.test_508_reports_card import FILES, _card_case

    if not _playwright():
        pytest.skip("playwright (node) not installed")
    case = _set(_case(), "electrical_energy_total_today", "1.0",
                total_el_kwh=1.0, total_th_kwh=4.0, total_observed_el_kwh=1.5,
                total_unpaired_el_kwh=.5, total_unpaired_duration_s=1800,
                heating_el_kwh=1.0, heating_th_kwh=4.0,
                heating_observed_el_kwh=1.5, dhw_el_kwh=0, dhw_th_kwh=0,
                cooling_el_kwh=0, cooling_th_kwh=0)
    mode = pr.build_mode_row({"el_kwh": 1, "th_kwh": 4, "unpaired_el_kwh": .5,
                              "unpaired_duration_s": 1800}, sample_interval_s=30)
    mode["checks"] = []
    day = pr.build_all_row("2026-12-22", {"heating": mode}, {}, {}, 86400)
    response = {
        "found": True, "key": "2026", "period_type": "year", "mode": "all",
        "available": ["2026"], "data": pr.aggregate([{"data": day, "checks": []}], n_days_in_period=1),
        "days": [{"day": "2026-12-22", **day}], "by_mode": {"heating": mode},
    }
    script = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0,'utf8'));
(async () => {
    const b = await chromium.launch();
    const p = await b.newPage({viewport:{width:420,height:1000}});
    const errors = [];
    p.on('pageerror', e => errors.push(e.message));
    await p.setContent('<html><body></body></html>');
    await p.addScriptTag({content:"customElements.define('ha-card',class extends HTMLElement{});customElements.define('ha-form',class extends HTMLElement{});" });
    for (const f of [...D.reportsFiles,...D.efficiencyFiles]) await p.addScriptTag({content:fs.readFileSync(f,'utf8')});
    const result = await p.evaluate(async D => {
        const c = D.efficiencyCase;
        const el = document.createElement('daikin-efficiency-card'); el.setConfig({default_tab:'today'});
        document.body.appendChild(el);
        el.hass = {states:c.states, entities:c.entities, locale:{language:'en'}, language:'en',
            callWS:async () => c.history};
        const wait = () => new Promise(r=>setTimeout(r,150));
        await wait();
        const E = el.shadowRoot;
        const section = E.querySelector('[data-sec="today-mode"]'); section.open = true;
        await wait();
        const before = E.textContent;
        const row = E.querySelector('[data-sec="today-mode"] .mr').textContent;
        const eid = Object.keys(c.entities).find(k=>c.entities[k].translation_key==='electrical_energy_total_today');
        const attrs = {...el.hass.states[eid].attributes};
        for (const k of Object.keys(attrs)) if (k.includes('observed_')||k.includes('unpaired_')) delete attrs[k];
        el.hass = {...el.hass,states:{...el.hass.states,[eid]:{...el.hass.states[eid],state:"1",attributes:attrs}}};
        await wait();
        const after = E.textContent;
        const r = document.createElement('daikin-reports-card');
        r.setConfig({period_type:'year',default_tab:'energy'}); document.body.appendChild(r);
        const rc = D.reportCase;
        r.hass = {states:rc.states,entities:rc.entities,devices:rc.devices,language:'en',locale:{language:'en'},
            callWS:async ()=>({response:D.response}),callService:async()=>{}};
        await wait();
        const report = r.shadowRoot.querySelector('.panel').textContent;
        return {before,row,after,report};
    },D);
    await b.close(); console.log(JSON.stringify({...result,errors}));
})().catch(e=>{console.error(e);process.exit(1)});
"""
    proc = subprocess.run(["node","-e",script], capture_output=True, text=True, timeout=180, check=False,
                          input=json.dumps({"reportsFiles":[str(FRONT/f) for f in FILES],
                                            "efficiencyFiles":[str(FRONT/f) for f in ORDER],
                                            "efficiencyCase":case, "reportCase":_card_case("en", {"cop":4}),
                                            "response":response}))
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert not result["errors"], result["errors"]
    assert "Includes meter-only observations, excluded from COP" in result["before"]
    assert "1.5 kWh" in result["row"] and "COP 4.00" in result["row"]
    assert "Includes meter-only observations" not in result["after"]
    assert "Recorded electricity including meter-only intervals (not in COP)" in result["report"]
    assert "1.500" in result["report"] and "0.500" in result["report"]
