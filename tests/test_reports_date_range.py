"""Reports card 1.3.0: choose a date or a date range.

- ``get_report`` with ``period_type: range``, ``start`` and ``end``: any
  dates, aggregated on the spot from the stored day rows, compared with the
  same number of days just before or the same dates last year.
- The card: the Day period has a date picker, the Date range two (From /
  To, by default the last 7 days up to yesterday); a change asks
  get_report for those dates.
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.daikin_cycle_ml import services_reports as sr
from custom_components.daikin_cycle_ml.storage import report_query as rq
from custom_components.daikin_cycle_ml.storage import reports as store
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from tests.test_508_report_services import _call, _close, _coord, _day, _db_with_history, _hass

pytestmark = pytest.mark.usefixtures("at_noon")


def test_range_reference():
    assert rq.range_reference("2026-11-01", "2026-11-07", "previous") == ("2026-10-25", "2026-10-31")
    assert rq.range_reference("2028-02-29", "2028-03-01", "last_year") == ("2027-02-28", "2027-03-01")
    assert rq.range_reference("2026-11-01", "2026-11-07", "none") is None


async def test_range_report_equals_the_stored_period(tmp_path):
    # The month containing today - 45 days plus its preceding reference window
    # can reach 106 days back when the selected month has 31 days.
    db = await _db_with_history(tmp_path, days=110)
    try:
        conn = db._require()
        month = await rq.get_report(conn, period_type="month", key=_day(45)[:7])
        rng = await rq.get_range_report(conn, start=month["first_day"], end=month["last_day"], include_days=True)
        assert rng["found"] and rng["period_type"] == "range" and rng["key"] == f"{month['first_day']}..{month['last_day']}"
        # the same days give the same figures as the stored month
        for k in ("el_kwh", "th_kwh", "cop", "runtime_h"):
            assert rng["data"][k] == month["data"][k], k
        assert len(rng["days"]) == len([d for d in rq.pr.day_range(month["first_day"], month["last_day"]) if d < _day(0)])
        # compared with the days just before (the same number of days)
        ref = rng["reference"]
        n = len(rq.pr.day_range(rng["first_day"], rng["last_day"]))
        assert len(rq.pr.day_range(ref["first_day"], ref["last_day"])) == n and ref["last_day"] < rng["first_day"]
        assert rng["compare"]["metrics"]["cop"]["ref"] is not None
        assert set(rng["by_mode"]) == {"heating"}
        # end before start: swapped; one day: its hours; nothing stored: not found
        swapped = await rq.get_range_report(conn, start=_day(3), end=_day(9))
        back = await rq.get_range_report(conn, start=_day(9), end=_day(3))
        assert swapped["key"] == back["key"] and swapped["data"] == back["data"]
        one = await rq.get_range_report(conn, start=_day(2), end=_day(2), include_days=True, against="none")
        assert one["found"] and "hours" in one and one["reference"]["found"] is False
        assert not (await rq.get_range_report(conn, start="2001-01-01", end="2001-01-31"))["found"]
        # a very long range is cut to three years
        long = await rq.get_range_report(conn, start="2000-01-01", end=_day(1))
        assert long["first_day"] > "2020-01-01"
        hdr = await rq.get_range_report(conn, start=_day(5), end=_day(1), mode="heating")
        assert "by_mode" not in hdr and hdr["found"]
    finally:
        await _close(db)


async def test_service_range(tmp_path):
    db = await _db_with_history(tmp_path, days=20)
    try:
        hass = _hass(_coord(db))
        out = await sr._handle_get_report(hass, _call({"period_type": "range", "start": _day(10), "end": _day(4)}))
        assert out["found"] and out["first_day"] == _day(10) and out["last_day"] == _day(4)
        with pytest.raises(HomeAssistantError):
            await sr._handle_get_report(hass, _call({"period_type": "range", "start": _day(10)}))
    finally:
        await _close(db)
    sr.SCHEMA_GET_REPORT({"period_type": "range", "start": "2026-11-01", "end": "2026-11-07"})


async def test_single_day_range_uses_ha_timezone_for_hour_buckets(tmp_path, monkeypatch):
    # Emulate a UTC host regardless of the developer's machine timezone.
    real_hours = rq.day_hours

    async def utc_host_hours(conn, day, mode, *, tz=None):
        return await real_hours(conn, day, mode, tz=tz or dt.UTC)

    monkeypatch.setattr(rq, "day_hours", utc_host_hours)
    db = CycleDB(str(tmp_path / "range-dst.db"))
    await db.async_open()
    try:
        await db.async_initialize()
        conn = db._require()
        day = "2026-10-25"
        data = {"runtime_s": 300, "el_kwh": 1.0, "th_kwh": 3.0}
        await store.upsert_days(conn, [(day, "all", data, [], True)])
        await store.upsert_period(conn, "day", day, "all", day, day, data, True)
        timestamps = (
            dt.datetime(2026, 10, 24, 22, tzinfo=dt.UTC),
            dt.datetime(2026, 10, 25, 0, tzinfo=dt.UTC),
            dt.datetime(2026, 10, 25, 1, tzinfo=dt.UTC),
            dt.datetime(2026, 10, 25, 23, tzinfo=dt.UTC),
        )
        await conn.executemany(
            "INSERT INTO cop_hourly (ts_hour,mode,n_samples,cop_mean,updated_ts) VALUES (?,?,?,?,?)",
            [(int(ts.timestamp() // 3600), "heating", 1, 3.0, 0) for ts in timestamps],
        )
        await conn.commit()  # the read-only service sees the committed snapshot
        hass = _hass(_coord(db))
        hass.config.time_zone = "Europe/Brussels"
        common = {"include_days": True, "compare": "none"}
        native = await sr._handle_get_report(hass, _call({**common, "period_type": "day", "period": day}))
        custom = await sr._handle_get_report(hass, _call({**common, "period_type": "range", "start": day, "end": day}))
        assert [(h["local_time"], h["utc_offset"]) for h in native["hours"]] == [
            ("00:00", "+02:00"), ("02:00", "+02:00"), ("02:00", "+01:00"),
        ]
        assert custom["hours"] == native["hours"]
    finally:
        await _close(db)


# --- the card ---------------------------------------------------------------------

def _node_ok() -> bool:
    return bool(shutil.which("node"))


RUNNER = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Set, isFinite, parseFloat,
  RegExp, Error, console: { info() {} }, HTMLElement: class {}, CustomEvent: class {}, document: {},
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } } });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const P = win.DaikinReportsCardParts, M = P.model;
const now = Date.UTC(2026, 10, 29, 12);
const out = {
  types: M.TYPES,
  def: M.rangeOf({}, now), keep: M.rangeOf({ start: '2026-11-20', end: '2026-11-02' }, now),
  req: M.request('e1', {}, { type: 'range', start: '2026-11-01', end: '2026-11-07' }),
  reqDay: M.request('e1', {}, { type: 'day', key: '2026-11-28' }),
  labels: [M.periodLabel('range', '2026-11-01..2026-11-28', 'nl', P.i18n.nl), M.periodLabel('range', '2025-12-20..2026-01-05', 'en', P.i18n.en),
    M.periodLabel('range', '2026-11-28..2026-11-28', 'fr', P.i18n.fr)],
  i18n: Object.fromEntries(Object.entries(P.i18n).map(([l, t]) => [l, [t.types.range, t.lbl_from, t.lbl_to]])),
  cases: {},
};
for (const [name, c] of Object.entries(D.cases)) {
  const hass = { states: c.states, entities: c.entities, devices: c.devices, language: c.lang, locale: { language: c.lang } };
  const m = M.buildModel(hass, {}, c.ui, c.resp);
  out.cases[name] = { html: P.render.render(m, {}), label: m.label };
}
process.stdout.write(JSON.stringify(out));
"""


@pytest.mark.skipif(not _node_ok(), reason="node not installed")
def test_card_date_and_range(tmp_path):
    import asyncio

    from tests.test_508_reports_card import FILES, FRONT, _card_case

    async def resp():
        db = await _db_with_history(tmp_path, days=12)
        try:
            conn = db._require()
            day = await rq.get_report(conn, period_type="day", include_days=True)
            rng = await rq.get_range_report(conn, start=_day(8), end=_day(2), include_days=True)
            return json.loads(json.dumps(day)), json.loads(json.dumps(rng))
        finally:
            await _close(db)
    loop = asyncio.new_event_loop()
    try:
        day, rng = loop.run_until_complete(resp())
    finally:
        loop.close()
    base = _card_case("nl", {"cop": 3.5, "period": "2026-10"})
    cases = {"day": {**base, "ui": {"type": "day", "tab": "overview"}, "resp": day},
             "range": {**base, "ui": {"type": "range", "tab": "energy", "start": _day(8), "end": _day(2)}, "resp": rng}}
    proc = subprocess.run(["node", "-e", RUNNER], capture_output=True, text=True, timeout=60, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES], "cases": cases}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert out["types"][-1] == "range"
    assert out["def"] == ["2026-11-22", "2026-11-28"] and out["keep"] == ["2026-11-02", "2026-11-20"]
    assert out["req"]["start"] == "2026-11-01" and out["req"]["end"] == "2026-11-07" and "period" not in out["req"]
    assert out["reqDay"]["period"] == "2026-11-28"
    assert out["labels"][0].startswith("1 nov") and "28 nov 2026" in out["labels"][0]
    assert "2025" in out["labels"][1] and "2026" in out["labels"][1]
    assert "2026" in out["labels"][2] and "–" not in out["labels"][2]
    assert all(all(v for v in vals) for vals in out["i18n"].values()), out["i18n"]
    d = out["cases"]["day"]["html"]
    assert '<input type="date" data-ctl="key"' in d and f'value="{day["key"]}"' in d and f'max="{day["available"][0]}"' in d
    r = out["cases"]["range"]["html"]
    assert f'data-ctl="start" value="{_day(8)}"' in r and f'data-ctl="end" value="{_day(2)}"' in r
    assert 'data-act="prev"' not in r and "Datumbereik" in r and "<rect" in r     # the days as bars


BROWSER = r"""
const { chromium } = require('playwright'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
(async () => {
  const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 420, height: 1200 } });
  const errors = []; p.on('pageerror', (e) => errors.push(e.message));
  await p.setContent('<html><body><div id="c"></div></body></html>');
  await p.addScriptTag({ content: "customElements.define('ha-card', class extends HTMLElement {});customElements.define('ha-form', class extends HTMLElement {});" });
  for (const f of D.files) await p.addScriptTag({ content: fs.readFileSync(f, 'utf8') });
  const res = await p.evaluate(async (D) => {
    const wait = (ms) => new Promise((r) => setTimeout(r, ms));
    const calls = [], c = D.case;
    const el = document.createElement('daikin-reports-card'); el.setConfig({ period_type: 'range' });
    document.getElementById('c').appendChild(el);
    el.hass = { states: c.states, entities: c.entities, devices: c.devices, language: 'en', locale: { language: 'en' },
      callWS: async (msg) => { calls.push(msg.service_data); return { response: D.resp }; }, callService: async () => {} };
    await wait(200);
    const R = el.shadowRoot, set = async (sel, v) => { const i = R.querySelector(sel); i.value = v; i.dispatchEvent(new Event('change', { bubbles: true })); await wait(150); };
    const out = { first: calls[0] };
    await set('input[data-ctl="start"]', '2026-11-03');
    out.afterStart = calls[calls.length - 1];
    await set('input[data-ctl="end"]', '2026-11-10');
    out.afterEnd = calls[calls.length - 1];
    await set('select[data-ctl="type"]', 'day');
    await set('input[data-ctl="key"]', '2026-11-05');
    out.afterDay = calls[calls.length - 1];
    return out;
  }, D);
  res.errors = errors; await b.close(); process.stdout.write(JSON.stringify(res));
})().catch((e) => { console.error(e); process.exit(1); });
"""


def _playwright() -> bool:
    return _node_ok() and subprocess.run(["node", "-e", "require('playwright')"], capture_output=True, check=False).returncode == 0


@pytest.mark.skipif(not _playwright(), reason="playwright (node) not installed")
def test_card_pickers_in_chromium():
    from tests.test_508_reports_card import FILES, FRONT, _card_case
    case = _card_case("en", {"cop": 3.5, "period": "2026-10"})
    resp = {"period_type": "range", "key": "2026-11-03..2026-11-10", "found": False, "available": []}
    proc = subprocess.run(["node", "-e", BROWSER], capture_output=True, text=True, timeout=120, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES], "case": case, "resp": resp}))
    assert proc.returncode == 0, proc.stderr
    r = json.loads(proc.stdout)
    assert r["errors"] == []
    assert r["first"]["period_type"] == "range" and r["first"]["start"] < r["first"]["end"]
    assert r["afterStart"]["start"] == "2026-11-03"
    assert r["afterEnd"]["start"] == "2026-11-03" and r["afterEnd"]["end"] == "2026-11-10"
    assert r["afterDay"]["period_type"] == "day" and r["afterDay"]["period"] == "2026-11-05"
