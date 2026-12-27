"""#1557: found on a production install: waits for the database, late costs,
today's report judged against a full day, and card texts."""
from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import subprocess
import time
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiosqlite
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.daikin_cycle_ml import coordinator as co
from custom_components.daikin_cycle_ml import native_journal as nj
from custom_components.daikin_cycle_ml import native_observation as no
from custom_components.daikin_cycle_ml import native_profiles as np
from custom_components.daikin_cycle_ml import savings_tracker as st
from custom_components.daikin_cycle_ml import services_reports as sr
from custom_components.daikin_cycle_ml.engine import report_compare as rc
from custom_components.daikin_cycle_ml.storage import dhw_samples as ds
from custom_components.daikin_cycle_ml.storage import report_builder as rb
from custom_components.daikin_cycle_ml.storage.db import CycleDB
from homeassistant.util import dt as dt_util
from tests.test_native_cards_responsive import _playwright
from tests.test_508_report_services import _call, _coord, _day, _db_with_history, _hass

FRONT = Path(__file__).parents[1] / "custom_components/daikin_cycle_ml/frontend"
PRICE = "sensor.price"


@pytest.fixture
async def history(tmp_path):
    db = await _db_with_history(tmp_path, 12)
    async with db._require().execute("PRAGMA journal_mode = WAL") as cur:
        await cur.fetchall()
    yield db
    await db.async_close()


def _probe(db: CycleDB, monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Can another connection write at the moment reports are being read?"""
    free: list[bool] = []
    fetch = rb.store.fetch_days

    async def watched(*args, **kwargs):
        with sqlite3.connect(db.path, timeout=0) as other:
            try:
                other.execute("BEGIN IMMEDIATE")
                other.rollback()
                free.append(True)
            except sqlite3.OperationalError:
                free.append(False)
        other.close()
        return await fetch(*args, **kwargs)

    monkeypatch.setattr(rb.store, "fetch_days", watched)
    return free


async def test_building_reports_does_not_block_other_saves(history, monkeypatch):
    free = _probe(history, monkeypatch)
    await rb.build_reports(history, today=_day(0))
    assert len(free) > 5 and all(free)


async def test_savings_periods_do_not_block_other_saves(history, monkeypatch):
    free = _probe(history, monkeypatch)
    await st._periods(history._require(), {_day(n) for n in range(3, 10)}, _day(0), 10)
    assert len(free) > 5 and all(free)


async def test_separate_savers_use_the_light_sync_of_the_main_connection(tmp_path, monkeypatch):
    db = CycleDB(str(tmp_path / "sync.db"), journal_mode="wal")
    await db.async_open()
    await db.async_initialize()
    levels: list[int] = []
    await ds.migrate_v36(db._require())
    commit = aiosqlite.Connection.commit

    async def watched(self):
        async with self.execute("PRAGMA synchronous") as cur:
            levels.append((await cur.fetchone())[0])
        await commit(self)

    monkeypatch.setattr(aiosqlite.Connection, "commit", watched)
    try:
        await db.async_set_model_state("runtime_acc." + _day(0), {"x": 1})
        await ds.insert_live(db.path, (60.0, 49.5, 0), lambda _rows: None, [])
        assert levels == [1, 1]        # NORMAL: no disk flush per save
    finally:
        await db.async_close()


async def test_learned_scores_do_not_flush_the_disk_under_the_lock(tmp_path, monkeypatch):
    """Prod 1: seven scores saved in a row held the database for 24 seconds."""
    db = CycleDB(str(tmp_path / "scores.db"), journal_mode="wal")
    await db.async_open()
    await db.async_initialize()
    levels: list[int] = []

    class Watched(sqlite3.Connection):
        def __exit__(self, *args):
            if self.in_transaction:
                levels.append(self.execute("PRAGMA synchronous").fetchone()[0])
            return super().__exit__(*args)

    connect = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: connect(*a, **{"factory": Watched, **k}))
    journal = SimpleNamespace(path=Path(db.path), entry="e")
    now = 1_800_000_000.0
    try:
        no.observe(journal, "scope", now, now - 5, 0.4, 0.2, True)
        np.score(journal, "scope", now, now - 5, 21.0, {"through": now + 3600, "low_c": 20, "high_c": 22}, True)
        assert levels == [1, 1]                # NORMAL
        levels.clear()
        nj._commit(journal.path, nj.Record("e", ""), nj.Record("e", "o", revision=1), ())
        assert levels == [2]                   # FULL: a step towards a command survives a power cut
    finally:
        await db.async_close()


async def test_a_state_save_does_not_fail_on_an_older_open_read(history):
    """An open read keeps its snapshot. A save on that connection is refused at
    once when another writer was faster, however often it is tried."""
    conn = history._require()
    history._journal_mode = "wal"
    cur = await conn.execute("SELECT name FROM sqlite_master")
    assert await cur.fetchone()
    with sqlite3.connect(history.path) as other:
        other.execute("INSERT INTO model_state(key,value_json,updated_ts) VALUES('native','1',1)")
    other.close()
    await history.async_set_model_state("kmeans_state", {"ok": 1})
    await cur.close()
    assert await history.async_get_model_state("kmeans_state") == {"ok": 1}

    await conn.execute("INSERT INTO model_state(key,value_json,updated_ts) VALUES('open','1',1)")
    await history.async_set_model_state("own", 2)      # the caller's transaction: no wait for itself
    assert not conn.in_transaction and await history.async_get_model_state("open") == 1


async def test_live_rollup_is_tried_again_after_a_lock(monkeypatch, caplog):
    c = co.DaikinCycleMLCoordinator.__new__(co.DaikinCycleMLCoordinator)
    c.options, c.hass = {}, None
    c.detector = SimpleNamespace(state="running")
    rollup = AsyncMock(side_effect=[sqlite3.OperationalError("database is locked"), 1])
    c.db = SimpleNamespace(async_rollup_day=rollup)
    c._refresh_daily_summary_recent = AsyncMock()
    monkeypatch.setattr(co, "_open_cycle_from_detector", lambda _d: None)
    monkeypatch.setattr(co, "_days_covered", lambda *_a: ["2026-12-23"])
    now = 1_800_000_000.0
    await c._maybe_rollup_today_live(now)
    assert "postponed" in caplog.text and "Traceback" not in caplog.text
    await c._maybe_rollup_today_live(now + 30)
    assert rollup.await_count == 1
    await c._maybe_rollup_today_live(now + 61)
    assert rollup.await_count == 2


@pytest.mark.parametrize("line", [{"entity": PRICE}, {}])
async def test_costs_follow_a_price_sensor_that_starts_later(hass, monkeypatch, line):
    refresh = AsyncMock()
    monkeypatch.setattr(st, "async_refresh", refresh)
    async with aiosqlite.connect(":memory:") as conn:
        coord = SimpleNamespace(db=SimpleNamespace(_conn=conn), energy_setup={"lines": {"import_price": line}}, options={})
        hass.states.async_set(PRICE, "unavailable")
        stop = await st.async_setup_savings(hass, coord)
        assert refresh.await_count == 1

        async def later(minutes: int) -> None:
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=minutes))
            await hass.async_block_till_done()

        await later(3)
        assert refresh.await_count == 1
        coord.energy_setup["lines"]["import_price"] = {"entity": PRICE}
        hass.states.async_set(PRICE, "0.2547")
        await later(6)
        assert refresh.await_count == 2
        await later(9)
        assert refresh.await_count == 2      # once, not every two minutes
        stop()


async def test_a_failed_refresh_is_tried_again_without_steady_polling(hass, monkeypatch, caplog):
    locked = sqlite3.OperationalError("database is locked")
    refresh = AsyncMock(side_effect=[None, locked, None, None, None])
    monkeypatch.setattr(st, "async_refresh", refresh)
    async with aiosqlite.connect(":memory:") as conn:
        coord = SimpleNamespace(db=SimpleNamespace(_conn=conn),
                                energy_setup={"lines": {"import_price": {"entity": PRICE}}}, options={})
        stop = await st.async_setup_savings(hass, coord)
        hass.states.async_set(PRICE, "0.2547")
        counts = []
        for minutes in (3, 6, 9, 12):
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=minutes))
            await hass.async_block_till_done()
            counts.append(refresh.await_count)
        assert counts == [2, 3, 3, 3]        # price there but locked, then done, then quiet
        assert "next try in 2 minutes" in caplog.text
        stop()


async def test_a_locked_database_at_startup_keeps_the_retry_and_refreshes_never_overlap(hass, monkeypatch):
    gate, calls = asyncio.Event(), []

    async def refresh(*_args):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        await gate.wait()

    monkeypatch.setattr(st, "async_refresh", refresh)
    async with aiosqlite.connect(":memory:") as conn:
        coord = SimpleNamespace(db=SimpleNamespace(_conn=conn), energy_setup=None, options={})
        stop = await st.async_setup_savings(hass, coord)
        assert stop is not None
        for minutes in (3, 6):
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=minutes))
            await asyncio.sleep(0.01)
        assert len(calls) == 2
        gate.set()
        await hass.async_block_till_done()
        stop()


@pytest.mark.parametrize(("value", "ready"), [
    ("0", True), ("-0.05", True), ("0.25", True), ("nan", False), ("inf", False), ("unknown", False),
    ("unavailable", False), ("", False), ("soon", False)])
def test_only_a_finite_number_is_a_price(hass, value, ready):
    hass.states.async_set(PRICE, value)
    coord = SimpleNamespace(energy_setup={"lines": {"import_price": {"entity": PRICE}}}, options={})
    assert st._price_ready(hass, coord) is ready


def test_a_fixed_tariff_needs_no_price_sensor(hass):
    assert st._price_ready(hass, SimpleNamespace(energy_setup={"lines": {"import_price": {"number": 0.25}}}, options={}))


@pytest.mark.usefixtures("at_noon")
async def test_todays_report_is_refreshed_and_not_judged(history):
    coord = _coord(history)
    coord.async_refresh_report_summary = AsyncMock()
    today = _day(0)
    ask = _call({"period_type": "day", "period": today})
    await history.async_set_model_state(f"energy_acc.{today}", {"day": today, "heating_el_kwh": 1.0, "heating_th_kwh": 4.0})
    first = await sr._handle_get_report(_hass(coord), ask)
    assert first["data"]["el_kwh"] == 1.0
    assert first["compare"]["running"] and first["compare"]["verdicts"]["overall"] == rc.INCOMPLETE
    await history.async_set_model_state(f"energy_acc.{today}", {"day": today, "heating_el_kwh": 5.0, "heating_th_kwh": 20.0})
    assert (await sr._handle_get_report(_hass(coord), ask))["data"]["el_kwh"] == 1.0
    coord._reports_built_at = time.monotonic() - co.REPORTS_TODAY_S
    assert (await sr._handle_get_report(_hass(coord), ask))["data"]["el_kwh"] == 5.0
    past = await sr._handle_get_report(_hass(coord), _call({"period_type": "day", "period": _day(4)}))
    assert not past["compare"]["running"] and past["compare"]["verdicts"]["overall"] != rc.INCOMPLETE


NODE = """
const fs = require('fs'), vm = require('vm'), F = process.argv[1];
class E {}; const w = { HTMLElement: E, customElements: { get() {}, define() {} }, customCards: [], console, navigator: {},
  document: { createElement: () => ({ style: {} }), currentScript: null }, Intl, setTimeout, clearTimeout };
w.window = w; w.globalThis = w; vm.createContext(w);
for (const f of ['dcm-setup.js', 'dcm-reports-i18n.js', 'dcm-reports-model.js', 'daikin-daily-summary-card.js'])
  vm.runInContext(fs.readFileSync(F + '/' + f, 'utf8'), w);
const ent = 'sensor.dcm_control', of = (state, attributes) => w.DcmSetup.ctlOf({ states: { [ent]: { state, attributes } },
  entities: { [ent]: { platform: 'daikin_cycle_ml', translation_key: 'control', device_id: 'd' } } }, { a: ent });
const nc = { native_control: { mode: 'off', function_modes: { room: 'act', water: 'advise' } } };
const langs = Object.keys(w.DcmSetup.I18N);
const S = w.DaikinDailySummaryCard, M = w.DaikinReportsCardParts.model;
const metrics = { outdoor_mean: { cur: 7.5, ref: 5, delta: 2.5, delta_pct: 50 }, buh_share_pct: { cur: 0.2, ref: 2.9, delta: -2.7, delta_pct: -93.1 },
  el_kwh: { cur: 90, ref: 100, delta: -10, delta_pct: -10 } };
const rep = M.buildModel({ states: {}, language: 'nl' }, {}, {}, { found: true, period_type: 'day', key: '2026-12-23',
  data: { outdoor_mean: 7.5, el_kwh: 90 }, derived: { buh_share_pct: 0.2 }, reference: { found: true, key: '2026-12-22' },
  compare: { running: true, partial: true, metrics, verdicts: { overall: 'incomplete' } } });
console.log(JSON.stringify({
  alerts: langs.map((l) => S.alertTitle({ type: 'cop_vs_datasheet_low', message: 'x — COP below datasheet' }, l)),
  other: S.alertTitle({ type: 'new_type', message: 'x — Something new' }, 'nl'),
  pct: Object.fromEntries(rep.rows.map((r) => [r.k, [r.delta, r.pct]])), note: rep.comparisonNote, open: rep.T.open,
  act: of('manual', nc), advise: of('manual', { native_control: { function_modes: { room: 'advise' } }, blueprints: { a: {} } }),
  kept: ['blueprint', 'external', 'mixed'].map((s) => of(s, { ...nc, functions: {} }).state),
  status: Object.fromEntries(['idle', 'learning_paused', 'recovery', 'sending', 'waiting_readback', 'returning', 'holding', 'confirmed'].map((s) =>
    [s, of('manual', { native_control: { functions: { room: s }, function_modes: { room: 'act' } } }).state])),
  texts: langs.map((l) => ['native', 'native_ready', 'native_wait'].map((k) => w.DcmSetup.I18N[l].ctl[k]).join('|')) }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_card_texts():
    proc = subprocess.run(["node", "-e", NODE, str(FRONT)], capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr[-1500:]
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["act"]["state"] == "native_ready" and out["advise"]["state"] == "manual"
    assert out["kept"] == ["blueprint", "external", "mixed"]
    assert out["status"] == {
        "idle": "native_ready", "learning_paused": "native_ready", "recovery": "native_ready",
        "sending": "native_wait", "waiting_readback": "native_wait", "returning": "native_wait",
        "holding": "native", "confirmed": "native"}
    assert len(set(out["texts"])) == 6
    assert len(set(out["alerts"])) == 6 and out["other"] == "Something new"
    assert out["pct"]["outdoor_mean"] == [2.5, None] and out["pct"]["buh_share_pct"] == [-2.7, None]
    assert out["pct"]["el_kwh"] == [-10, -10]
    assert out["note"] == out["open"]


@pytest.mark.timeout(300)
@pytest.mark.skipif(not _playwright(), reason="node / playwright not installed")
def test_mounted_cards_tell_enabled_held_waiting_and_external_apart(tmp_path):
    from tests.test_574_control_card import BROWSER, ORDER, _node
    from tests.test_efficiency_native_card import _case

    def case(state: str, status: str) -> dict:
        c = _case("en", tab="control")
        eid = next(k for k, v in c["entities"].items() if v["translation_key"] == "control")
        attrs = {**c["states"][eid]["attributes"], "controlled_entities": {},
                 "blueprints": {}, "native_control": {"mode": "off", "functions": {"room_temp_climate_start_stop": status},
                                                      "function_modes": {"room_temp_climate_start_stop": "act"}}}
        c["states"][eid] = {**c["states"][eid], "state": state, "attributes": attrs}
        return {**c, "tab": "control"}

    want = {"en_control": ("manual", "idle", "DCM automatic mode on", "DCM, automatic mode on"),
            "held": ("manual", "holding", "Controlled by DCM", "DCM itself"),
            "native": ("native", "holding", "Controlled by DCM", "DCM itself"),
            "ready": ("native_ready", "idle", "DCM automatic mode on", "DCM, automatic mode on"),
            "pending": ("native_wait", "waiting_readback", "DCM waits for confirmation", "DCM, waiting for confirmation"),
            "waiting": ("manual", "waiting_readback", "DCM waits for confirmation", "DCM, waiting for confirmation"),
            "external": ("external", "holding", "Changed from outside", "Another app or automation")}
    script = BROWSER.replace("r.rows =", "r.text = el.shadowRoot.textContent; r.rows =")
    out = _node(script, {"files": [str(FRONT / f) for f in ["dcm-setup.js", *ORDER]], "setup": str(FRONT / "dcm-setup.js"),
                         "cases": {k: case(v[0], v[1]) for k, v in want.items()}, "shots": str(tmp_path)})
    for name, (_state, _status, badge, who) in want.items():
        assert out[name]["errors"] == [] and badge in out[name]["badge"], (name, out[name]["badge"])
        assert "Who controls the heat pump: " + who in out[name]["text"], name
    assert "DCM automatic" in out["other"]["text"] or "DCM automatisch aan" in out["other"]["text"]


@pytest.mark.usefixtures("at_noon")
async def test_custom_today_range_uses_same_live_refresh_and_incomplete_verdict(history):
    coord = _coord(history)
    coord.async_refresh_report_summary = AsyncMock()
    today = _day(0)
    hass = _hass(coord)
    ask = _call({"period_type": "range", "start": today, "end": today})
    await history.async_set_model_state(f"energy_acc.{today}", {
        "day": today, "heating_el_kwh": 1.0, "heating_th_kwh": 4.0,
    })
    first = await sr._handle_get_report(hass, ask)
    assert first["found"] and first["data"]["el_kwh"] == 1.0
    assert first["compare"]["running"]
    assert first["compare"]["verdicts"]["overall"] == rc.INCOMPLETE
    await history.async_set_model_state(f"energy_acc.{today}", {
        "day": today, "heating_el_kwh": 2.0, "heating_th_kwh": 8.0,
    })
    assert (await sr._handle_get_report(hass, ask))["data"]["el_kwh"] == 1.0
    coord._reports_built_at = time.monotonic() - co.REPORTS_TODAY_S
    assert (await sr._handle_get_report(hass, ask))["data"]["el_kwh"] == 2.0
    combined = await sr._handle_get_report(hass, _call({
        "period_type": "range", "start": _day(2), "end": today,
    }))
    assert combined["compare"]["running"] and combined["compare"]["partial"]
    past = await sr._handle_get_report(hass, _call({
        "period_type": "range", "start": _day(4), "end": _day(4),
    }))
    assert not past["compare"]["running"]
