"""Historical dynamic quotes are display proof, never prospective cost authority."""
from __future__ import annotations

from typing import Any

from custom_components.daikin_cycle_ml import plan_tariff_evidence as pe
from custom_components.daikin_cycle_ml import plan_builder as pb
from custom_components.daikin_cycle_ml.engine import day_plan as dp
from homeassistant.helpers import entity_registry as er
from tests.test_1555_plan_inputs import H, MIDNIGHT, _coordinator
from tests.test_1683_zonneplan_prices import RAW, _rows
from tests import test_652_planner_card as card_tests
from tests.test_652_planner_card import LANGS, _node, _text


async def test_historical_zonneplan_slots_do_not_extend_cost_proof(hass, monkeypatch):
    now = MIDNIGHT + 13 * H + 120
    monkeypatch.setattr(pb.time, "time", lambda: now)
    eid = er.async_get(hass).async_get_or_create("sensor", "zonneplan_one", "current_tariff").entity_id
    hass.states.async_set(eid, str(RAW[13] * 1e-7), {"unit_of_measurement": "EUR/kWh", "forecast": _rows()})
    quote = pe.snapshot(hass, eid)
    assert quote is not None
    pr, kind = await pb.prices(hass, _coordinator(eid), MIDNIGHT)
    assert kind == "dynamic"
    hours = [MIDNIGHT + i * H for i in range(24)]
    view = {"price": dp.price_row(hours, pr, complete=True)}
    proof = pe.evidence(quote, {}, "EUR", pr, view, now)
    assert proof["verified_price_ts"] == hours[13:] and proof["cost_status"] == "confirmed"
    assert proof["verified_history_ts"] == hours[:13]
    # A historical display gap must not penalize the current and upcoming cost estimate.
    view["price"][0]["v"] = .99
    proof = pe.evidence(quote, {}, "EUR", pr, view, now)
    assert proof["verified_history_ts"] == hours[1:13]
    assert proof["verified_price_ts"] == hours[13:] and proof["cost_status"] == "confirmed"
    proof = pe.evidence(quote, {}, "GBP", pr, view, now)
    assert not proof["verified_history_ts"] and not proof["verified_price_ts"]


def _case(lang: str, *, missing=False, currency="EUR", kind="dynamic", house=None, saved=0.) -> dict[str, Any]:
    now = MIDNIGHT + 13 * H + 120
    hours = [MIDNIGHT + i * H for i in range(24)]
    plan = "sensor.daikin_cycle_ml_plan"
    savings = "sensor.daikin_cycle_ml_savings"
    a = {"start": MIDNIGHT, "end": MIDNIGHT + 24 * H, "now": now, "ts": now, "hours": 24,
         "price": [{"ts": t, "v": .01 if i < 13 else .30, "level": "cheap" if i < 13 else "expensive"} for i, t in enumerate(hours)],
         "price_kind": kind, "actions": [], "saving_cost": saved, "saving_kwh": 0., "house": house,
         "price_evidence": {"status": "confirmed", "currency": currency, "cost_status": "confirmed",
                            "verified_price_ts": hours[13:], "verified_history_ts": [] if missing else hours[:13]},
         "house_waiting": "cooldown_learning"}
    return {"states": {plan: {"state": "ok", "attributes": a}, savings: {"state": "ok", "attributes": {"controllers": {"test": {"month": {"kwh_delta": 0.}}}}}},
            "entities": {plan: {"platform": "daikin_cycle_ml", "translation_key": "plan", "device_id": "test"},
                         savings: {"platform": "daikin_cycle_ml", "translation_key": "savings", "device_id": "test"}},
            "config": {"currency": "EUR", "time_zone": "Europe/Brussels"}, "lang": lang, "clock": now}


def test_planner_charts_and_savings_use_distinct_history_proof(monkeypatch) -> None:
    # The card prepares the Plan view before rendering, unlike the legacy runner.
    monkeypatch.setattr(card_tests, "RUNNER", card_tests.RUNNER.replace(
        "for (const tab of D.tabs) res.html[tab] = P.render.render(M.buildModel(hass, c.cfg || {}, { tab, clock }));",
        "for (const tab of D.tabs) { const ui = {tab,clock}; const m = M.buildModel(hass,c.cfg||{},ui); "
        "if (m.status === 'ok') P.plan.prepare(m,m.planAttributes,ui); res.html[tab] = P.render.render(m); }"))
    out = _node({**{lang: _case(lang) for lang in LANGS}, "missing": _case("en", missing=True),
                 "mismatch": _case("en", currency="GBP"), "fixed": _case("en", kind="fixed"),
                 "known": _case("en", house={"ok": True, "saving_cost": 0.}), "null": _case("en", saved=None)})
    for lang in LANGS:
        h = out["cases"][lang]["html"]
        i = out["i18n"][lang]
        assert h["today"].count('opacity="0.35"') == 13
        assert h["plan"].count('class="plan-rate earlier"') == 13
        assert i["td"]["historical_prices"] in _text(h["today"])
        assert i["td"]["historical_prices"] in _text(h["plan"])
        assert i["td"]["saving_unknown"] in _text(h["today"])
        assert i["td"]["saving_unknown"] in _text(h["savings"])
        assert i["s2"]["modelled_none"] not in _text(h["savings"])
    for key in ("missing", "mismatch", "fixed"):
        h = out["cases"][key]["html"]
        assert 'class="plan-rate earlier"' not in h["plan"]
        assert 'opacity="0.35"' not in h["today"]
    assert out["i18n"]["en"]["td"]["historical_prices_missing"] in _text(out["cases"]["missing"]["html"]["today"])
    assert "Nothing to gain in today's plan." in _text(out["cases"]["known"]["html"]["savings"])
    assert "Estimate unavailable" in _text(out["cases"]["null"]["html"]["savings"])
