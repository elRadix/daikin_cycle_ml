"""#1468 / #1469: replays of a live 2.0.0-beta.11 install.

#1468: the Efficient Heating Timing blueprint reports every 10-60 min and
revised or withdrew every Coast advice before its window (a "no advice"
report withdraws it, #962). The score counted 58 advice in 7 days and
showed 0 scored with no reason. The fixture is the install's real advice
log; the replay feeds the same reports to ``record`` (an advice closed
without a newer advice at that moment was closed by a "no advice" report).

#1469: one day with a heating run carried over from yesterday, a 53 min
hot-water run and an open run. avg_cycle_s divided the whole day by the
one closed run, and the split exceeded the firmware total.
"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import custom_components.daikin_cycle_ml.sensor as sensor_mod
from custom_components.daikin_cycle_ml.coordinator import DataSnapshot
from custom_components.daikin_cycle_ml.engine import advice as adv

FIXTURE = Path(__file__).parent / "fixtures" / "advice_1468_rolling_coast.json"


def _replay() -> tuple[dict, list[dict], float]:
    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    log = fx["advice_log"]
    starts = {round(r["ts"]) for r in log}
    events = [(r["ts"], r) for r in log]
    events += [(r["closed_ts"], None) for r in log if round(r["closed_ts"]) not in starts]
    state: dict = {}
    for ts, row in sorted(events, key=lambda e: e[0]):
        data = ({"action": row["action"], "expires_h": (row["expires_ts"] - row["ts"]) / 3600,
                 "slot_ts": row["slot_ts"], "check_ts": row["check_ts"], "comfort_k": row["comfort_k"],
                 "expected_cost": row["expected"]["cost"], "confidence": row["confidence"]}
                if row else {"action": "", "no_advice_reason": "no_action"})
        rec = adv.record(state, now=ts, automation=fx["automation"], blueprint=fx["blueprint"],
                         role=fx["role"], data=data, room_err_k=row.get("room_err_k") if row else None)
        if row:
            rec["price_kind"] = row["price_kind"]
        adv.settle(state, ts)
    end = max(r["check_ts"] for r in log) + 60
    adv.settle(state, end)
    return state, log, end


def test_withdrawn_windows_are_counted_once_and_explained():
    state, log, end = _replay()
    given = [r for r in state["advice"] if r["status"] != "none"]
    assert len(given) == len(log) and all(r["status"] == "superseded" for r in given)
    score = adv.score(state, end, 7)
    windows = {(r["slot_ts"], r["check_ts"]) for r in log}
    # Before #1468 these 30 withdrawn windows read as 30 "advice" with no score
    # and no reason; now they are reported as withdrawn by the planner.
    assert score["advice"] == 0 and score["withdrawn"] == len(windows) == 30
    assert score["scored"] == 0 and score["right_pct"] is None


def test_an_ended_advice_is_never_withdrawn_and_fixed_tariff_is_named():
    state: dict = {}
    t0 = 1_800_000_000.0
    first = adv.record(state, now=t0, automation="automation.p", blueprint="cheap_hours_preheat", role="price_shift",
                       data={"action": "Coast 1-2", "slot_ts": t0 + 600, "check_ts": t0 + 4200, "expires_h": 4200 / 3600})
    first["price_kind"] = "entity"
    # The next report comes after the window ended, before settle() ran.
    adv.record(state, now=t0 + 4300, automation="automation.p", blueprint="cheap_hours_preheat", role="price_shift",
               data={"action": ""})
    assert first["status"] == "open"          # before #1468: superseded, never scored
    adv.settle(state, t0 + 4300)
    assert first["status"] == "expired" and "outcome" in first
    score = adv.score(state, t0 + 4300, 7)
    assert score["advice"] == 1 and score["withdrawn"] == 0
    assert score["unscorable"] == 1 and score["unscorable_reasons"] == {"fixed_tariff": 1}


def test_no_advice_still_withdraws_open_advice():
    state: dict = {}
    t0 = 1_800_000_000.0
    ask = adv.record(state, now=t0, automation="automation.p", blueprint="cheap_hours_preheat", role="price_shift",
                     data={"action": "Coast", "ask": True, "slot_ts": t0 + 600, "check_ts": t0 + 4200})
    adv.record(state, now=t0 + 60, automation="automation.p", blueprint="cheap_hours_preheat", role="price_shift",
               data={"action": ""})
    assert ask["status"] == "superseded"   # nobody may approve a step the planner dropped
    trim = adv.record(state, now=t0, automation="automation.t", blueprint="damped_lwt_comfort_trim",
                      role="lwt_offset", data={"action": "Raise"})
    adv.record(state, now=t0 + 60, automation="automation.t", blueprint="damped_lwt_comfort_trim",
               role="lwt_offset", data={"action": ""})
    assert trim["status"] == "superseded"  # no window: unchanged behaviour
    windowed = adv.record(state, now=t0, automation="automation.w", blueprint="solar_boost", role="solar_boost",
                          data={"action": "Boost", "slot_ts": t0 + 600, "check_ts": t0 + 4200})
    adv.record(state, now=t0 + 60, automation="automation.w", blueprint="solar_boost", role="solar_boost",
               data={"action": ""})
    assert windowed["status"] == "superseded"   # #962: the planner withdrew it


# ---------- #1469 ----------

MIDNIGHT = 1797807600.0            # 21 Dec 00:00 Europe/Brussels
NOW = MIDNIGHT + 18 * 3600 + 13 * 60 + 14          # 18:13:14


def _day(monkeypatch, native_min):
    monkeypatch.setattr(sensor_mod, "_now", lambda: NOW)
    monkeypatch.setattr(sensor_mod, "_local_midnight", lambda *_: MIDNIGHT)
    rows = [
        # heating run carried over from yesterday, split at the hot-water start
        {"start_ts": MIDNIGHT - 2 * 3600, "end_ts": MIDNIGHT + 11 * 3600 + 85, "mode": "heating"},
        # hot water 11:01:25-11:54:24 (the 30 s transient tail is excluded by the store)
        {"start_ts": MIDNIGHT + 11 * 3600 + 85, "end_ts": MIDNIGHT + 11 * 3600 + 54 * 60 + 24, "mode": "dhw"},
    ]
    s = DataSnapshot()
    s.state, s.mode, s.cycle_start_ts = "running", "heating", MIDNIGHT + 12 * 3600 + 12 * 60 + 56
    c = MagicMock()
    c.last_attrs = {"Stats: Compressor run today (min)": native_min} if native_min is not None else {}
    c.store.cycles_intersecting.return_value = rows
    return s, c


def test_average_cycle_is_the_closed_runs_of_today(monkeypatch):
    s, c = _day(monkeypatch, None)
    attrs = sensor_mod._attrs_runtime_compressor_today_s(s, c)
    assert attrs["cycle_count"] == 1
    assert attrs["avg_cycle_s"] == 53 * 60 - 1   # 3179 s, was 64,572 s (the whole day)
    assert attrs["heating_s"] + attrs["dhw_s"] == attrs["detected_s"]


def test_split_adds_up_to_the_firmware_total(monkeypatch):
    s, c = _day(monkeypatch, 1070.95)          # the install's native counter, 64,257 s
    total = sensor_mod._value_runtime_compressor_today_s(s, c)
    attrs = sensor_mod._attrs_runtime_compressor_today_s(s, c)
    assert total == 64257 and attrs["detected_s"] > total
    assert abs(attrs["heating_s"] + attrs["dhw_s"] - total) <= 1
    assert attrs["dhw_s"] < 53 * 60 - 1     # scaled with the rest


# ---------- #1468: the Efficiency card says why advice is not scored ----------

SCORE_NODE = r"""
const vm = require('vm'); const fs = require('fs');
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const win = {};
const ctx = vm.createContext({ window: win, Intl, Date, Math, JSON, Object, Array, String, Number, Promise, Set,
  parseFloat, isFinite, RegExp, Error, console: { info() {}, log() {}, warn() {}, debug() {} },
  HTMLElement: class {}, CustomEvent: class {}, Event: class {}, document: {},
  customElements: { _d: {}, get(n) { return this._d[n]; }, define(n, c) { this._d[n] = c; } },
  setInterval: () => 0, clearInterval: () => 0 });
for (const f of D.files) vm.runInContext(fs.readFileSync(f, 'utf8'), ctx, { filename: f });
const P = win.DaikinEfficiencyCardParts, out = {};
for (const lang of D.langs) {
  const a = { advice: [], advice_score: { '7d': D.score } };
  out[lang] = P.control.advice({ a, names: {}, edit: {}, lang, cur: 'EUR' }, P.ctltext.T[lang], P.render.makeFmt(lang), {}, true);
}
process.stdout.write(JSON.stringify(out));
"""


def test_card_says_why_advice_is_not_scored():
    import subprocess

    from tests.test_efficiency_native_card import FRONT, ORDER, _text

    state, _log, end = _replay()
    score = adv.score(state, end, 7)           # the install: every window withdrawn
    score.update(advice=1, unscorable=1, unscorable_reasons={"fixed_tariff": 1})   # plus one that ran its course
    payload = {"files": [str(FRONT / f) for f in ORDER], "langs": ["en", "nl", "fr", "it", "de", "pl"], "score": score}
    proc = subprocess.run(["node", "-e", SCORE_NODE], input=json.dumps(payload), capture_output=True, text=True,
                          timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr
    html = json.loads(proc.stdout)
    words = {"en": ("not scorable on a fixed tariff", "withdrawn by the planner"),
             "nl": ("vast tarief", "ingetrokken"), "fr": ("tarif fixe", "retirés"),
             "it": ("tariffa fissa", "ritirati"), "de": ("festem Tarif", "zurückgezogen")}
    for lang, (fixed, withdrawn) in words.items():
        text = _text(html[lang])
        assert fixed in text and withdrawn in text and f"{score['withdrawn']} " in text, (lang, text)
        assert not any(bad in text for bad in ("undefined", "NaN", "{u}", "{w}")), lang
