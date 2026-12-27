"""#1814, #1815, #1816: card values that disagreed with their source on a running install.

- the solar saving never showed money: no producer recorded the currency the
  card asks for. The recorded export price below keeps the observed pattern: one
  row a day, written minutes after midnight;
- the room and its target read "stale" for most of every plan interval;
- hot water said "Advice only" while Smart hot water was on Automatic.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest

from custom_components.daikin_cycle_ml import energy_statistics as es
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml import planner_health as ph
from custom_components.daikin_cycle_ml import solar_tracker as so
from custom_components.daikin_cycle_ml.engine import solar_share as ss
from homeassistant.components.recorder import history
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import recorder
from tests.test_652_planner_card import FILES, FRONT, LANGS
from tests.test_planner_health import _case, _run

H = 3600.0
DAYS = ["2026-12-24", "2026-12-25", "2026-12-26"]
T0 = dt.datetime(2026, 12, 24, tzinfo=dt.UTC).timestamp()
IMPORT = [(T0 - 5 * H, "0.254688")]                                   # unchanged for days: only carried in
EXPORT = [(T0 - 24 * H + 100, "0.128117"), (T0 + 113, "0.125172"),
          (T0 + 24 * H + 262, "0.123144"), (T0 + 48 * H + 120, "0.120167")]


def _prices(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch, rows: dict[str, list[Any]]) -> dict[str, dict[str, Any]]:
    """Registered price sensors with a recorder history (the start state included, as Home Assistant returns it)."""
    lines: dict[str, dict[str, Any]] = {}
    for name in rows:
        ent = er.async_get(hass).async_get_or_create("sensor", "test", name, suggested_object_id=name)
        object.__setattr__(ent, "modified_at", dt.datetime(2026, 1, 1, tzinfo=dt.UTC))
        hass.states.async_set(ent.entity_id, "0.1", {"unit_of_measurement": "EUR/kWh"})
        lines[f"{name}_price"] = {"entity": ent.entity_id}

    def states(entity: str, start: float) -> list[State]:
        seen = [(ts, v, *u) for ts, v, *u in rows[entity.removeprefix("sensor.")]]
        first = [max((r for r in seen if r[0] <= start), default=None)]
        first = [(start, *first[0][1:])] if first[0] else []
        return [State(entity, v, {"unit_of_measurement": u[0] if u else "EUR/kWh"},
                      last_updated=dt.datetime.fromtimestamp(ts, dt.UTC))
                for ts, v, *u in first + [r for r in seen if r[0] > start]]

    class Recorder:
        async def async_add_executor_job(self, job: Any) -> Any:
            return job()
    hass.config.components.add("recorder")
    monkeypatch.setattr(recorder, "get_instance", lambda _: Recorder())
    monkeypatch.setattr(history, "get_significant_states",
                        lambda _h, start, _end, *, entity_ids, **_k: {e: states(e, start.timestamp()) for e in entity_ids})
    monkeypatch.setattr(history, "state_changes_during_period",
                        lambda _h, start, _end, entity, *_a: {entity: states(entity, start.timestamp())})
    return lines


def _blocks(lines: dict[str, Any]) -> Any:
    return SimpleNamespace(options={}, energy_setup={"lines": lines})


async def test_recorded_prices_prove_the_currency_of_each_day(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    hass.config.currency = "EUR"
    c = _blocks(_prices(hass, monkeypatch, {"import": IMPORT, "export": EXPORT}))
    assert await so._currencies(hass, c, DAYS, dt.UTC) == dict.fromkeys(DAYS, "EUR")
    # one reading in another unit takes its own day away, and the next one it is carried into
    c = _blocks(_prices(hass, monkeypatch, {"import": IMPORT, "export": [*EXPORT[:2], (*EXPORT[2], "GBP/kWh"), EXPORT[3]]}))
    assert await so._currencies(hass, c, DAYS, dt.UTC) == {DAYS[0]: "EUR"}
    # without an export price nothing is subtracted, so only the import price needs proof
    del c.energy_setup["lines"]["export_price"]
    assert set(await so._currencies(hass, c, DAYS, dt.UTC)) == set(DAYS)
    # a fixed rate counts from the day after its currency was confirmed
    proof = {"status": "confirmed", "currency": "EUR", "unit": "EUR/kWh", "confirmed_ts": T0 + 1}
    c.energy_setup["lines"]["export_price"] = {"number": 0.05, "price_evidence": proof}
    assert set(await so._currencies(hass, c, DAYS, dt.UTC)) == set(DAYS[1:])
    hass.config.currency = "GBP"
    assert await so._currencies(hass, c, DAYS, dt.UTC) == {}
    assert await so._currencies(hass, _blocks({}), DAYS, dt.UTC) == {}


async def test_new_and_stored_days_get_the_currency_but_keep_their_value(hass: HomeAssistant,
                                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    hass.config.currency = "EUR"
    c = _blocks(_prices(hass, monkeypatch, {"import": IMPORT, "export": EXPORT}))
    ids = {"hp": ["sensor.hp"], "solar": ["sensor.pv"], "import": ["sensor.imp"], "export": [], "b_in": [], "b_out": []}
    monkeypatch.setattr(so, "meters", lambda *_: ids)
    hours = [T0 + (i - 48) * H for i in range(5 * 24)]
    monkeypatch.setattr(es, "_hourly", AsyncMock(return_value={i: dict.fromkeys(hours, 0.5) for v in ids.values() for i in v}))
    fresh = await so.blocks_for(hass, c, DAYS, dt.UTC)
    assert all(b["currency"] == "EUR" and b["currency_status"] == "confirmed" and b["value"] > 0 for b in fresh.values())
    sources = so._sources(ids)

    def stored(value: dict[str, float]) -> dict[str, Any]:
        return {d: {"all": {"data": {"solar": {k: v for k, v in b.items() if not k.startswith("currency")}
                                     | {"mode": "proportional", "sources": sources, "value": value.get(d, b["value"])}}}}
                for d, b in fresh.items()}
    # a day whose stored value was made with another price is not relabelled
    done = await so.day_blocks(hass, c, final=DAYS, by_day=stored({DAYS[1]: 9.99}), tz=dt.UTC)
    assert set(done) == {DAYS[0], DAYS[2]}
    assert done[DAYS[0]] == {**fresh[DAYS[0]], "mode": "proportional", "sources": sources}
    # nothing the recorder can prove: nothing is written
    hass.config.currency = "GBP"
    assert await so.day_blocks(hass, c, final=DAYS, by_day=stored({}), tz=dt.UTC) == {}


def test_a_period_adds_only_proven_money_in_one_currency() -> None:
    base = {"v": ss.SOLAR_VERSION, "hp_kwh": 10.0, "green_kwh": 2.0, "direct_kwh": 1.0}
    eur = ss.priced_in("EUR")
    days = [{**base, "value": 1.27, **eur}, {**base, "value": 0.86, **eur}, {**base, "value": 0.97},
            {**base, "value": 0.0}, {**base, "value": None}]
    agg = ss.aggregate(days)
    assert agg is not None and agg["value"] == 2.13 and agg["currency"] == "EUR"
    assert agg["days_unpriced_currency"] == 1 and agg["green_kwh"] == 10.0 and agg["days"] == 5
    mixed = ss.aggregate([*days, {**base, "value": 1.0, **ss.priced_in("GBP")}])
    assert mixed is not None and "currency" not in mixed and mixed["value"] == 4.1


async def test_the_plans_room_reading_stays_current_until_the_next_plan(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.room", "20.9", {"unit_of_measurement": "°C"})
    at = hass.states.get("sensor.room").last_reported.timestamp()
    c = SimpleNamespace(options={}, indoor_temp_entity="sensor.room", energy_setup=None)
    room = ph.snapshot(hass, c, house={"room_c": 20.9, "target_c": None}, weather={}, source=None, now=at)["room"]
    every = pb.EVERY.total_seconds()
    assert room["expires_ts"] == at + every + ph.SOURCE_MAX_AGE_S
    cases = {}
    for key, age, live in (("seen", 455, "20.9"), ("late", every + 181, "20.9"), ("gone", 455, "unavailable")):
        case = _case("en")
        attrs = next(iter(case["states"].values()))["attributes"]
        attrs["planner_health"]["room"] = {**room, "reported_ts": attrs["ts"], "expires_ts": attrs["ts"] + room["expires_ts"] - at}
        case["states"]["sensor.room"] = {"state": live, "attributes": {"unit_of_measurement": "°C"}}
        cases[key] = {**case, "clock": case["clock"] + age}
    got = {k: v["healthModel"]["rows"][3]["status"] for k, v in _run(cases)["cases"].items()}
    assert got == {"seen": "available", "late": "unconfirmed", "gone": "missing"}


WATER = r"""
const cfg = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
globalThis.window = globalThis; const vm = require("node:vm"), fs = require("node:fs");
for (const f of cfg.files) vm.runInThisContext(fs.readFileSync(f, "utf8"), {filename: f});
const P = window.DaikinPlannerCardParts, now = 1798360000, out = {};
const allParts = (m) => Object.values(P.water.parts(m)).filter((x) => typeof x === "string").join("");   // #1828: the tab is built from parts
Date.now = () => now * 1000;
for (const lang of cfg.langs) for (const mode of ["act", "ask", "advise", "off"]) {
  const e = k => ({platform: "daikin_cycle_ml", translation_key: k, device_id: "hp", config_entry_id: "e"});
  const hass = {language: lang, config: {time_zone: "UTC"},
    states: {"sensor.c": {state: "idle", attributes: {configured_entry_id: "e"}},
      "sensor.ctl": {state: "manual", attributes: {native_control: {mode: "off", phase: "shadow", function_modes: {smart_hot_water: mode}}}},
      "sensor.w": {state: "0", attributes: {tank_c: 48, comfort_plan: {status: "enough", mode: "advice", estimated: true,
        as_of: now - 10, tank_sample_ts: now - 20, tank_c: 48}}}},
    entities: {"sensor.c": e("cycle_state"), "sensor.ctl": e("control"), "sensor.w": e("dhw_usage")},
    devices: {hp: {config_entry_id: "e"}}};
  const m = P.model.buildModel(hass, {device_id: "hp"}, {});
  m.hass = hass;
  out[lang + mode] = {html: allParts(m), T: m.T.waterComfort};
}
process.stdout.write(JSON.stringify(out));
"""


def test_hot_water_says_what_the_function_may_do() -> None:
    proc = subprocess.run(["node", "-e", WATER], capture_output=True, text=True, timeout=60, check=False,
                          input=json.dumps({"files": [str(FRONT / f) for f in FILES if f != "daikin-planner-card.js"], "langs": LANGS}))
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    for lang in LANGS:
        for mode in ("act", "ask", "advise", "off"):
            html, t = out[lang + mode]["html"], out[lang + mode]["T"]
            acting = mode in ("act", "ask")
            assert f'data-hw-mode="{mode if acting else "advice"}"' in html
            assert (t["explanation"] in html) is not acting and (t["enableHint"] in html) is not acting
            assert (f'>{t["advice"]}</span>' in html) is not acting
    assert ">Automatisch</span>" in out["nlact"]["html"]
