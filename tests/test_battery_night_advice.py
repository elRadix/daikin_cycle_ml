"""One read-only interval balance and conservative PV-aware charge comparison."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from astral import Observer

from custom_components.daikin_cycle_ml import battery_advice_inputs as ai
from custom_components.daikin_cycle_ml import solar_tracker as st
from custom_components.daikin_cycle_ml.engine import battery_advice as ba

H = ba.H
NOW = datetime(2026, 12, 26, 23, tzinfo=UTC).timestamp()


def _slots(sun=3.0, price=0.2):
    return [
        ba.Slot(NOW + i * H, NOW + (i + 1) * H, sun if i >= 4 else 0.0, 0.4, 0.4, 0.1, 0.1, price)
        for i in range(10)
    ]


def _compare(slots=None, **kw):
    return ba.compare(
        _slots() if slots is None else slots,
        **(
            {
                "capacity": 10.0,
                "soc": 20.0,
                "target_soc": 60.0,
                "reserve_soc": 10.0,
                "efficiency": 0.9,
                "max_kw": 2.0,
                "dawn": NOW + 4 * H,
                "export_rate": 0.05,
            }
            | kw
        ),
    )


def test_daylight_can_replace_overnight_grid_charge_at_equal_final_stock():
    out = _compare()
    assert out["status"] == "estimated"
    assert out["proposed_soc"] == 20
    assert out["baseline"]["end_kwh"] == out["proposed"]["end_kwh"] == 6.0
    assert out["baseline"]["grid_charge_kwh"] == pytest.approx(4 / 0.9, abs=0.001)
    assert out["proposed"]["grid_charge_kwh"] == 0
    assert out["energy_cost_difference"] == pytest.approx(4 / 0.9 * (0.2 - 0.05), abs=0.001)
    assert out["incremental_demand_cost"] is None
    for scenario in (out["baseline"], out["proposed"]):
        assert min(row["stored_kwh"] for row in scenario["rows"]) >= 1.0
        for row in scenario["rows"]:
            assert row["pv_kwh"] == pytest.approx(
                row["pv_direct_kwh"] + row["pv_charge_kwh"] + row["export_kwh"]
            )
            assert row["grid_import_kwh"] + row["pv_direct_kwh"] == pytest.approx(
                row["house_kwh"]
                + row["heat_kwh"]
                + row["water_kwh"]
                + row["ev_kwh"]
                + row["grid_charge_kwh"]
            )


def test_cloudy_zero_pv_negative_prices_and_split_windows():
    cloudy = _compare(_slots(sun=0.0))
    assert cloudy["status"] == "estimated" and cloudy["energy_cost_difference"] == 0
    negative = _compare(_slots(price=-0.1))
    assert negative["proposed_soc"] == 60 and negative["energy_cost_difference"] == 0
    slots = _slots(sun=0.0)
    slots[1] = replace(slots[1], price=-0.2)
    slots[3] = replace(slots[3], price=-0.1)
    out = _compare(slots, limit_kw=3.0)
    assert [r["start"] for r in out["proposed"]["window"]][:2] == [NOW, NOW + H]
    assert out["proposed"]["window"][-1]["start"] == NOW + 3 * H
    assert all(r["grid_import_kwh"] <= 3.0 + ba.EPS for r in out["proposed"]["rows"])
    small = _compare(_slots(sun=1.3))
    assert 20 < small["proposed_soc"] <= 60


@pytest.mark.parametrize(
    "kw,reason",
    [
        ({"capacity": float("nan")}, "inputs"),
        ({"reserve_soc": 30}, "reserve"),
        ({"capacity": 0}, "reserve"),
        ({"soc": 110}, "reserve"),
        ({"target_soc": 5}, "reserve"),
        ({"efficiency": 0}, "reserve"),
        ({"max_kw": 0}, "reserve"),
        ({"limit_kw": float("inf")}, "reserve"),
        ({"limit_kw": 0}, "reserve"),
        ({"export_rate": float("nan")}, "reserve"),
        ({"export_rate": None}, "export_price"),
        ({"dawn": NOW}, "night"),
        ({"dawn": NOW + 2.5 * H}, "night"),
        ({"dawn": NOW + 10 * H}, "night"),
        ({"max_kw": 0.3}, "unreachable"),
        ({"limit_kw": 0.5}, "unreachable"),
    ],
)
def test_withholds_incomplete_or_unreachable_comparison(kw, reason):
    assert _compare(**kw)["reason"] == reason


@pytest.mark.parametrize(
    "slots,reason",
    [
        ([], "inputs"),
        (_slots()[1:3] + _slots()[4:], "inputs"),
        ([replace(_slots()[0], pv=-1), *_slots()[1:]], "inputs"),
        ([replace(_slots()[0], price=float("nan")), *_slots()[1:]], "inputs"),
        ([replace(_slots()[0], end=NOW), *_slots()[1:]], "inputs"),
        ([replace(_slots()[0], end=NOW + 2 * H), *_slots()[1:]], "inputs"),
        ([replace(_slots()[0], pv=1), *_slots()[1:]], "night"),
    ],
)
def test_malformed_and_partial_forecasts(slots, reason):
    assert _compare(slots)["reason"] == reason


def test_time_bounds_and_non_numeric():
    assert ba.number(True) is None and ba.number("2") is None and ba.number(None) is None
    assert ai._night_end(NOW, UTC, Observer(50.85, 4.35), None) is not None
    assert ai._night_end(NOW, UTC, Observer(50.85, 4.35), 4.0) == (NOW + 5 * H, "2026-12-27")
    assert ai._night_end(NOW, UTC, Observer(50.85, 4.35), 0.0) == (NOW + H, "2026-12-27")
    assert ai._night_end(NOW - 11 * H, UTC, Observer(50.85, 4.35), None) is None
    assert ai._night_end(NOW, UTC, Observer(89, 0), None) is None
    spring = datetime(2026, 3, 28, 23, tzinfo=ZoneInfo("Europe/Brussels")).timestamp()
    assert ai._night_end(spring, ZoneInfo("Europe/Brussels"), Observer(50.85, 4.35), 2.0) is None
    fall = datetime(2026, 10, 25, 0, tzinfo=ZoneInfo("Europe/Brussels")).timestamp()
    end = ai._night_end(fall, ZoneInfo("Europe/Brussels"), Observer(50.85, 4.35), 2.0)
    assert end == (fall + 2 * H, "2026-10-25")
    assert ai._night_end(NOW, UTC, Observer(50.85, 4.35), 23.0) is not None


async def test_complete_meter_profile_never_fabricates_missing_device_hours(hass, monkeypatch):
    meter = {k: [k] for k in ("solar", "hp", "import", "export", "b_in", "b_out")}
    meter["import"].append("import2")
    raw = {k: {0: 1.0, H: 1.0, 2 * H: 1.0, 3 * H: 1.0} for k in [*meter, "import2"]}
    raw["import2"] = {0: 1.0, H: float("inf"), 3 * H: 1.0}

    async def stats(*_):
        return raw

    monkeypatch.setattr(st, "_stats", stats)
    # Only the hour where both import meters were present & valid and
    # completed by `end` contributes to the qualified load model.
    series = await st._series(hass, meter, 0, 3 * H, complete_load=True)
    assert series["complete_load"] == {0: 1.0}
    assert not st._complete_base_load({**meter, "hp": []}, raw, series, 3 * H)
    assert not st._complete_base_load({**meter, "hp": ["solar"]}, raw, series, 3 * H)
    assert not st._complete_base_load(meter, raw, {**series, "hp": {0: 5.0}}, 3 * H)


def _fixture(hass, monkeypatch):
    hass.config.currency = "EUR"
    hass.config.latitude = 50.85
    hass.config.longitude = 4.35
    lines = {
        "export_price": {"number": 0.05},
        "battery": {
            "status": "found",
            "soc": "sensor.bat",
            "capacity_kwh": 10.0,
            "ins": ["sensor.in"],
            "outs": ["sensor.out"],
        },
    }
    c = SimpleNamespace(
        energy_setup={"lines": lines},
        options={
            "battery_reserve_soc": 10.0,
            "battery_charge_efficiency_pct": 90.0,
            "battery_target_soc": 60.0,
        },
        dhw_present=False,
        solar_plan={
            "ts": NOW,
            "battery": {"max_charge_kw": 2.0},
            "charge_base_load": {"workday": [0.4] * 24, "weekend": [0.4] * 24},
        },
    )
    monkeypatch.setattr(st, "meters", lambda *_: {"hp": ["sensor.hp"]})
    c._charge_advice_sources = st.charge_source_receipt(
        hass, {"hp": ["sensor.hp"]}, deepcopy(lines["battery"])
    )
    monkeypatch.setattr(ai.sp, "_fleet_soc_sample", lambda *_: 20.0)
    monkeypatch.setattr(ai, "_night_end", lambda *_: (NOW + 4 * H, "2026-12-27"))
    monkeypatch.setattr(ai, "_soc_expiry", lambda *_: NOW + 900.0)
    hours = [NOW + i * H for i in range(24)]
    rolling = {
        "price_evidence": {
            "status": "confirmed",
            "currency": "EUR",
            "export_status": "confirmed",
            "verified_price_ts": hours,
        },
        "input_freshness": {"pv": {"status": "fresh"}},
        "price": [{"ts": h, "v": 0.2} for h in hours],
        "solar": [{"ts": h, "kw": 3.0 if i >= 4 else 0.0} for i, h in enumerate(hours)],
        "hp_plan": [{"ts": h, "kw": 0.4} for h in hours],
        "house": {"ok": True, "cop": "measured"},
        "t_out": [{"ts": h, "v": 6.0} for h in hours],
    }
    return c, rolling


def _advice(hass, c, rolling, **kw):
    return ai.advise(
        hass,
        c,
        rolling,
        now=NOW,
        tz=UTC,
        **(
            {
                "capacity_limit": {"limit_kw": 4.0, "source": "option"},
                "export_rate": 0.05,
                "native_reheats": [],
            }
            | kw
        ),
    )


def test_adapter_uses_bound_receipt_and_read_only_comparison(hass, monkeypatch):
    c, r = _fixture(hass, monkeypatch)
    before = deepcopy(r)
    out = _advice(hass, c, r)
    assert out["status"] == "estimated" and out["currency"] == "EUR"
    assert out["valid_until"] > NOW and out["household_basis"] == "historical_including_ev"
    assert r == before  # unchanged original planner and no dispatch
    assert (
        _advice(
            hass,
            c,
            {**r, "price_evidence": {**r["price_evidence"], "export_status": "unconfirmed"}},
        )["reason"]
        == "export_price"
    )


@pytest.mark.parametrize(
    "change,reason",
    [
        ("no_battery", None),
        ("not_used", None),
        ("no_soc_binding", None),
        ("config", "configuration"),
        ("eta", "configuration"),
        ("stamp", "profile"),
        ("stale", "profile"),
        ("profile", "profile"),
        ("sources", "profile"),
        ("capacity", "battery"),
        ("rate", "battery"),
        ("soc", "battery"),
        ("deadline", "configuration"),
        ("dawn", "night"),
        ("proof", "price"),
        ("currency", "price"),
        ("cached_price", "price"),
        ("cached_pv", "pv"),
        ("weather", "heat"),
        ("missing_price", "price"),
        ("missing_pv", "pv"),
        ("house", "heat"),
        ("cop", "heat"),
        ("missing_hp", "heat"),
        ("missing_base", "profile"),
        ("tank", "water"),
    ],
)
def test_adapter_withholds_and_explains(change, reason, hass, monkeypatch):
    c, r = _fixture(hass, monkeypatch)
    battery = c.energy_setup["lines"]["battery"]
    if change == "no_battery":
        c.energy_setup["lines"] = {}
    elif change == "not_used":
        battery["status"] = "not_used"
    elif change == "no_soc_binding":
        battery.clear()
        battery["status"] = "found"
    elif change == "config":
        c.options.pop("battery_reserve_soc")
    elif change == "eta":
        c.options.pop("battery_charge_efficiency_pct")
    elif change == "stamp":
        c.solar_plan.pop("ts")
    elif change == "stale":
        c.solar_plan["ts"] = NOW - 100 * H
    elif change == "profile":
        c.solar_plan.pop("charge_base_load")
    elif change == "sources":
        c._charge_advice_sources = None
    elif change == "capacity":
        battery.pop("capacity_kwh")
        c._charge_advice_sources[1].pop("capacity_kwh")
    elif change == "rate":
        c.solar_plan["battery"] = {}
    elif change == "soc":
        monkeypatch.setattr(ai.sp, "_fleet_soc_sample", lambda *_: None)
    elif change == "deadline":
        c.options["battery_target_hour"] = 25
    elif change == "dawn":
        monkeypatch.setattr(ai, "_night_end", lambda *_: None)
    elif change == "proof":
        r["price_evidence"]["status"] = "unconfirmed"
    elif change == "currency":
        r["price_evidence"]["currency"] = "USD"
    elif change == "cached_price":
        r["input_freshness"]["price"] = {"status": "cached"}
    elif change == "cached_pv":
        r["input_freshness"]["pv"] = {"status": "cached"}
    elif change == "weather":
        r["input_freshness"]["weather"] = {"status": "partial"}
    elif change == "missing_price":
        r["price"].pop()
    elif change == "missing_pv":
        r["solar"].pop()
    elif change == "house":
        r["house"]["ok"] = False
    elif change == "cop":
        r["house"]["cop"] = "carnot"
    elif change == "missing_hp":
        r["hp_plan"].pop()
    elif change == "missing_base":
        c.solar_plan["charge_base_load"]["weekend"][23] = None
    elif change == "tank":
        c.dhw_present = True
    out = _advice(hass, c, r)
    assert out is None if reason is None else out["reason"] == reason


def test_fleet_soc_and_night_water_reservations(hass, monkeypatch):
    monkeypatch.setattr(ai.sp, "_fleet_soc_sample", lambda _h, e, _t: {"a": 20.0, "b": 80.0}.get(e))
    line = {
        "soc_aggregation": "capacity_weighted",
        "capacity_kwh": 10.0,
        "units": [{"capacity_kwh": 4.0, "soc": "a"}, {"capacity_kwh": 6.0, "soc": "b"}],
    }
    assert ai._soc(hass, line, NOW) == 56
    assert ai._soc(hass, {**line, "capacity_kwh": 0}, NOW) is None
    assert ai._soc(hass, {**line, "units": []}, NOW) is None
    assert ai._soc(hass, {**line, "units": [{"capacity_kwh": 10.0, "soc": "bad"}]}, NOW) is None
    assert ai._soc(hass, {}, NOW) is None
    c = SimpleNamespace(
        dhw_present=True,
        dhw_schedule={
            "source": "schedule",
            "ts": NOW,
            "current": {"enabled": True},
            "legionella": {"status": "off"},
            "heat_kwh": 4.0,
            "learned_kw": 4.0,
            "learned_cop": {"a": 2.0, "b": 0.0, "t_min": 0.0, "t_max": 10.0},
        },
    )
    h = [NOW, NOW + H, NOW + 2 * H]
    t = dict.fromkeys(h, 6.0)
    assert ai._water(c, [NOW + H / 2], t, h, NOW) == {NOW: 1.0, NOW + H: 1.0, NOW + 2 * H: 0.0}
    assert ai._water(c, [NOW - H / 2], t, h, NOW) is None
    assert ai._water(c, [NOW + H / 2], {}, h, NOW) is None
    assert ai._water(c, [NOW + H / 2], dict.fromkeys(h, -10.0), h, NOW) is None
    c.dhw_schedule["learned_cop"]["a"] = 0.5
    assert ai._water(c, [NOW + H / 2], t, h, NOW) is None
    c.dhw_schedule["learned_cop"]["a"] = 2.0
    c.dhw_schedule["learned_kw"] = 0.1
    assert ai._water(c, [NOW + H / 2], t, h, NOW) is None
    c.dhw_schedule["learned_kw"] = 4.0
    c.data = SimpleNamespace(mode="dhw", state="running")
    assert ai._water(c, [], t, h, NOW) is None
    c.data.state = "idle"
    assert ai._water(c, [], t, h, NOW) == dict.fromkeys(h, 0.0)


@pytest.mark.parametrize(
    "key,value",
    [
        ("source", "external"),
        ("ts", None),
        ("ts", NOW - 20 * H),
        ("current", {"enabled": False}),
        ("legionella", {"status": "unknown"}),
        ("legionella", {"status": "ok", "scheduled": {"enabled": True}}),
        ("heat_kwh", None),
        ("learned_kw", None),
        ("heat_kwh", 50.0),
        ("learned_kw", 31.0),
        ("learned_cop", None),
        ("learned_cop", {}),
    ],
)
def test_water_unknown_evidence(key, value):
    s = {
        "source": "schedule",
        "ts": NOW,
        "current": {"enabled": True},
        "legionella": {"status": "off"},
        "heat_kwh": 4.0,
        "learned_kw": 4.0,
        "learned_cop": {"a": 2.0, "b": 0.0, "t_min": 0.0, "t_max": 10.0},
    }
    assert (
        ai._water(
            SimpleNamespace(dhw_present=True, dhw_schedule=s | {key: value}), [], {}, [NOW], NOW
        )
        is None
    )


def test_fractional_local_profile_slot_and_validation():
    p = {"workday": [0.4] * 24, "weekend": [0.4] * 24}
    p["weekend"][23] = 1.0
    assert ai._load(p, NOW + H / 2, UTC) == pytest.approx(0.7)
    p["weekend"][23] = -1.0
    assert ai._load(p, NOW + H / 2, UTC) is None
    p["weekend"][23] = float("nan")
    assert ai._load(p, NOW, UTC) is None
    assert ai._indexed([{"ts": None, "v": 2}, {"ts": NOW, "v": None}], "v") == {}


def test_journal_freezes_first_issue_and_scores_complete_inputs_only():
    from custom_components.daikin_cycle_ml.engine import battery_advice_journal as j

    status = _compare()
    args = {"night": "2026-12-27", "source": "source1", "status": status, "observations": {}}
    original = j.update([], now=NOW, **args)
    assert len(original) == 1 and j.public(original) == {"pending": 1, "last": None}
    assert j.update(original, now=NOW + H, **args) == original
    assert (
        j.update(original, now=NOW + H, **(args | {"source": "new"}))[0]["status"]
        == "source_changed"
    )
    end = status["end"] + j.MATURITY
    assert j.update(original, now=end - 1, **args) == original
    assert j.update(original, now=end, **args) == original
    assert j.update(original, now=status["end"] + j.WAIT, **args)[0]["status"] == "incomplete"
    obs = {r["ts"]: {"pv": r["pv"] + 0.1, "load": r["load"] + 0.2} for r in original[0]["forecast"]}
    done = j.update(original, now=end, **(args | {"observations": obs}))
    assert j.public(done) == {
        "pending": 0,
        "last": {
            "night": "2026-12-27",
            "status": "scored",
            "hours": 10,
            "pv_mae_kwh": 0.1,
            "load_mae_kwh": 0.2,
        },
    }
    assert j.update(done, now=end + H, **args) == done
    obs[original[0]["forecast"][0]["ts"]]["load"] = float("nan")
    assert j.update(original, now=end, **(args | {"observations": obs})) == original
    obs[original[0]["forecast"][0]["ts"]]["pv"] = float("nan")
    assert j.update(original, now=end, **(args | {"observations": obs})) == original
    assert j.update([], now=NOW, **(args | {"status": None})) == []
    assert j.update([], now=NOW, **(args | {"status": {"status": "withheld"}})) == []
    assert (
        j.update([], now=NOW, **(args | {"status": {"status": "estimated", "end": status["end"]}}))
        == []
    )
    assert j.update([], now=end, **args) == []


def test_forecast_regrids_only_complete_real_meter_hours():
    from custom_components.daikin_cycle_ml.engine import battery_advice_journal as j

    x = _compare()["proposed"]["rows"]
    moved = [{**r, "start": r["start"] + H / 2, "end": r["end"] + H / 2} for r in x]
    actual = j.expected(moved)
    assert len(actual) == 9 and actual[0]["ts"] == NOW + H
    assert all(v["load"] == pytest.approx(1) for v in actual)
    assert j.expected([]) == []
    assert j.expected([{**x[0], "start": None}, *x[1:]]) == []
    assert j.expected([*x[:-1], {**x[-1], "end": None}]) == []
    assert j.expected([*x[:-1], {**x[-1], "end": NOW + 30 * H}]) == []
    assert j.expected([x[0], {**x[1], "start": None}, *x[2:]]) == []
    assert j.expected([x[0], {**x[1], "end": None}, *x[2:]]) == []
    assert j.expected([x[0], {**x[1], "end": x[1]["start"]}, *x[2:]]) == []
    assert j.expected([x[0], {**x[1], "pv_kwh": None}, *x[2:]]) == []
    assert j.expected([x[0], {**x[1], "house_kwh": -1}, *x[2:]]) == []
    assert j.expected([x[0], *x[2:]]) == []


async def test_adapter_journal_persists_first_forecast_without_source_ids(hass, monkeypatch):
    from custom_components.daikin_cycle_ml.engine import battery_advice_journal as j

    c, rolling = _fixture(hass, monkeypatch)
    advice = _advice(hass, c, rolling)
    state = {}

    async def get(key):
        return deepcopy(state.get(key))

    async def save(key, val):
        state[key] = deepcopy(val)

    c.db = SimpleNamespace(async_get_model_state=get, async_set_model_state=save)
    await ai.async_journal(hass, c, advice, NOW, UTC)
    assert advice["forecast_receipt"]["pending"] == 1
    assert "sensor.hp" not in repr(state)
    saved = deepcopy(state)
    await ai.async_journal(hass, c, advice, NOW + 10, UTC)
    assert state == saved
    record = state[j.KEY]["records"][0]
    c._charge_advice_observed = {
        p["ts"]: {"pv": p["pv"], "load": p["load"]} for p in record["forecast"]
    }
    explanation = {"status": "withheld", "reason": "night"}
    await ai.async_journal(hass, c, explanation, record["end"] + j.MATURITY, UTC)
    assert explanation["forecast_receipt"]["last"]["pv_mae_kwh"] == 0
    assert explanation["forecast_receipt"]["last"]["load_mae_kwh"] == 0
    c.options.pop("battery_reserve_soc")
    no = {}
    await ai.async_journal(hass, c, no, NOW, UTC)
    assert no == {}


def test_battery_renderer_all_languages_and_stale_receipt():
    import json
    import subprocess
    from pathlib import Path

    root = Path(__file__).parents[1] / "custom_components/daikin_cycle_ml/frontend"
    js = """
      global.window={};require(process.argv[1]);require(process.argv[2]);
      const P=window.DaikinPlannerCardParts;const input=JSON.parse(require('fs').readFileSync(0,'utf8'));
      const model={planAttributes:{battery_advice:input},lang:'en',waterClock:input.issued_ts,
        hass:{config:{currency:'EUR',time_zone:'Europe/Brussels'}},cash:v=>`€${v}`};
      const results={};for(const lang of ['en','nl','de','fr','it','pl']){
        const m={...model,lang};results[lang]=P.batteryAdvice.render(m);
        results[lang+'stale']=P.batteryAdvice.render({...m,waterClock:input.valid_until});
        results[lang+'disconnected']=P.batteryAdvice.render({...m,hass:{...m.hass,connected:false}});
        results[lang+'missing']=P.batteryAdvice.render({...m,planAttributes:{battery_advice:{status:'withheld',reason:'configuration'}}});
      }
      console.log(JSON.stringify(results));
    """
    a = _compare()
    a.update(
        {
            "issued_ts": NOW,
            "valid_until": NOW + 900,
            "currency": "EUR",
            "forecast_receipt": {
                "pending": 1,
                "last": {
                    "status": "scored",
                    "night": "2026-12-24",
                    "hours": 23,
                    "pv_mae_kwh": 0.1,
                    "load_mae_kwh": 0.2,
                },
            },
        }
    )
    p = subprocess.run(
        [
            "node",
            "-e",
            js,
            str(root / "dcm-planner-model.js"),
            str(root / "dcm-planner-battery.js"),
        ],
        input=json.dumps(a),
        text=True,
        capture_output=True,
        check=True,
    )
    out = json.loads(p.stdout)
    assert "Battery tonight" in out["en"] and "Batterij vannacht" in out["nl"]
    for lang in ("en", "nl", "de", "fr", "it", "pl"):
        assert "undefined" not in out[lang] and "€" in out[lang]
        assert (
            "kWh/h" in out[lang]
            and "€" not in out[lang + "stale"]
            and "€" not in out[lang + "disconnected"]
            and "€" not in out[lang + "missing"]
        )


async def test_real_plan_sensor_and_strict_profile_on_opt_in(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import energy_statistics as es
    from custom_components.daikin_cycle_ml import plan_builder as pb
    from custom_components.daikin_cycle_ml import solar_planner as spl
    from custom_components.daikin_cycle_ml.sensor import DaikinCycleMLLargeSensor
    from tests.test_639_savings import _with_history
    from tests.test_641_solar_plan import _hourly_fake, _now, _setup_energy

    c = await _with_history(hass)
    _setup_energy(c)
    c.options = {**c.options, "battery_reserve_soc": 15.0, "battery_charge_efficiency_pct": 90.0}
    now = _now() - 4 * H
    monkeypatch.setattr(es, "_hourly", _hourly_fake(2.0))

    async def forecast(*_):
        return {now + i * H: 1000.0 for i in range(-8, 40)}

    monkeypatch.setattr(pb, "solar", forecast)
    plan = await spl.async_refresh(hass, c, now=now)
    assert "charge_base_load" in plan and c._charge_advice_sources is not None
    # The original forecast and native dispatch path are unchanged: no
    # complete battery input binds the scenario, so the real Plan sensor
    # gets the reason, not a fictional recommendation.
    result = await pb.async_refresh(hass, c, now=now)
    assert result["battery_advice"]["status"] == "withheld"
    assert result["battery_advice"]["forecast_receipt"]["pending"] == 0
    assert "battery_advice" in DaikinCycleMLLargeSensor._unrecorded_attributes
    c.async_update_listeners()
    await hass.async_block_till_done()
    state = hass.states.get("sensor.daikin_cycle_ml_plan")
    assert state.attributes["battery_advice"] == result["battery_advice"]


def test_invalid_multi_battery_member_override_does_not_certify_bank(hass, monkeypatch):
    monkeypatch.setattr(ai.sp, "_fleet_soc_sample", lambda *_: 50.0)
    assert (
        ai._soc(
            hass,
            {
                "units": [{"soc": "sensor.member", "capacity_kwh": 5.0}],
                "soc": "sensor.member",
                "soc_aggregation": "unverified",
                "capacity_kwh": 10.0,
            },
            NOW,
        )
        is None
    )
    assert (
        ai._soc(
            hass,
            {
                "units": [{"soc": "sensor.member", "capacity_kwh": 5.0}],
                "soc": "sensor.whole_bank",
                "soc_aggregation": "user",
                "capacity_kwh": 10.0,
            },
            NOW,
        )
        == 50.0
    )


def test_journal_restore_never_uses_corrupt_receipt():
    from custom_components.daikin_cycle_ml.engine import battery_advice_journal as j

    assert j.restore(None) == [] and j.restore({"records": "wrong"}) == []
    valid = {
        "night": "2026-12-27",
        "source": "abc",
        "status": "pending",
        "end": NOW + H,
        "forecast": [{"ts": NOW, "pv": 0.1, "load": 0.2}],
    }
    invalid = [
        None,
        {**valid, "night": None},
        {**valid, "source": None},
        {**valid, "end": None},
        {**valid, "status": "unknown"},
        {**valid, "forecast": None},
        {**valid, "forecast": []},
        {**valid, "forecast": [None]},
        {**valid, "forecast": [{"ts": NOW, "pv": None, "load": 0.2}]},
    ]
    assert j.restore({"records": [*invalid, valid]}) == [valid]


async def test_optional_journal_failure_does_not_change_advice(hass, monkeypatch):
    import sqlite3

    c, r = _fixture(hass, monkeypatch)
    advice = _advice(hass, c, r)

    async def get(_key):
        raise sqlite3.OperationalError("busy")

    c.db = SimpleNamespace(async_get_model_state=get)
    before = deepcopy(advice)
    await ai.async_journal(hass, c, advice, NOW, UTC)
    assert advice == {**before, "forecast_receipt": {"status": "unavailable"}}


def test_actual_same_night_deadline_not_tomorrow():
    evening = NOW - 3 * H
    assert ai._night_end(evening, UTC, Observer(50.85, 4.35), 22.0) == (
        evening + 2 * H,
        "2026-12-27",
    )


def test_future_export_cost_must_have_fixed_confirmed_basis(hass, monkeypatch):
    c, r = _fixture(hass, monkeypatch)
    c.energy_setup["lines"]["export_price"] = {"entity": "sensor.dynamic_feed_in"}
    assert _advice(hass, c, r)["reason"] == "export_price"
    c.energy_setup["lines"]["export_price"] = {"number": 0.10}
    assert _advice(hass, c, r)["reason"] == "export_price"


async def test_two_forecasts_same_night_keep_original_even_with_early_deadline(hass, monkeypatch):
    from custom_components.daikin_cycle_ml.engine import battery_advice_journal as j

    c, _ = _fixture(hass, monkeypatch)
    store = {}

    async def get(key):
        return deepcopy(store.get(key))

    async def save(key, val):
        store[key] = deepcopy(val)

    c.db = SimpleNamespace(async_get_model_state=get, async_set_model_state=save)
    # Charging deadline 22:00 on Dec 26; natural sunrise Dec 27. After
    # the configured deadline, a refresh clips against sunrise instead.
    a = _compare()
    a.update({"night": "2026-12-27", "dawn": NOW - H, "issued_ts": NOW - 3 * H, "currency": "EUR"})
    await ai.async_journal(hass, c, a, NOW - 3 * H, UTC)
    first = deepcopy(store)
    b = {**a, "dawn": NOW + 7 * H, "issued_ts": NOW}
    await ai.async_journal(hass, c, b, NOW, UTC)
    assert store == first and len(store[j.KEY]["records"]) == 1
    assert store[j.KEY]["records"][0]["night"] == "2026-12-27"


def test_advice_expiry_must_not_extend_oldest_soc_receipt(hass, monkeypatch):
    c, r = _fixture(hass, monkeypatch)
    # The sample is 899 s old, still qualified, but only 1 s from expiry.
    monkeypatch.setattr(ai, "_soc_expiry", lambda *_: NOW + 1, raising=False)
    a = _advice(hass, c, r)
    assert a["status"] == "estimated" and a["valid_until"] == NOW + 1


def test_overlapping_native_reheats_and_room_plan_withheld(hass, monkeypatch):
    c, r = _fixture(hass, monkeypatch)
    c.dhw_present = True
    c.dhw_schedule = {
        "source": "schedule",
        "ts": NOW,
        "current": {"enabled": True},
        "legionella": {"status": "off"},
        "heat_kwh": 4.0,
        "learned_kw": 4.0,
        "learned_cop": {"a": 2.0, "b": 0.0, "t_min": 0.0, "t_max": 10.0},
    }
    assert ai._water(c, [NOW, NOW + H / 2], {NOW: 6.0, NOW + H: 6.0}, [NOW, NOW + H], NOW) is None
    assert _advice(hass, c, r, native_reheats=[NOW + H])["reason"] == "water_overlap"


def test_bound_soc_entities_and_oldest_expiry(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import solar_planner as sp

    stamps = {
        "sensor.a": NOW - 100,
        "sensor.b": NOW - 899,
        "sensor.future": NOW + 1,
        "sensor.stale": NOW - 900,
    }

    def state(entity):
        return (
            SimpleNamespace(last_reported=datetime.fromtimestamp(stamps[entity], UTC))
            if entity in stamps
            else None
        )

    hass = SimpleNamespace(states=SimpleNamespace(get=state))
    weighted = {
        "soc_aggregation": "capacity_weighted",
        "units": [{"soc": "sensor.a"}, {"soc": "sensor.b"}],
    }
    assert ai.soc_entities(weighted) == ("sensor.a", "sensor.b")
    assert ai._soc_expiry(hass, weighted, NOW) == NOW + 1
    assert ai._soc_expiry(hass, {"soc": "sensor.a"}, NOW) == NOW + sp.BATTERY_SOC_FRESH_S - 100
    assert ai._soc_expiry(hass, {"soc": "sensor.missing"}, NOW) is None
    assert ai._soc_expiry(hass, {"soc": "sensor.future"}, NOW) is None
    assert ai._soc_expiry(hass, {"soc": "sensor.stale"}, NOW) is None
    assert (
        ai._soc_expiry(
            hass, {**weighted, "units": [{"soc": "sensor.a"}, {"soc": "sensor.missing"}]}, NOW
        )
        is None
    )
    assert ai.soc_entities({**weighted, "units": [{"soc": None}]}) == ()
    assert ai.soc_entities({**weighted, "units": [{"soc": "climate.invalid"}]}) == ()
    assert (
        ai.soc_entities({**weighted, "soc_aggregation": "unverified", "soc": "sensor.member"}) == ()
    )
    assert ai.soc_entities({**weighted, "soc_aggregation": "user", "soc": "sensor.a"}) == (
        "sensor.a",
    )
    assert ai.soc_entities({"soc": "switch.no"}) == ()
    assert ai._soc_expiry(hass, {}, NOW) is None


def test_expired_sample_and_monthly_peak_not_configured_limit(hass, monkeypatch):
    c, r = _fixture(hass, monkeypatch)
    a = _advice(hass, c, r, capacity_limit={"limit_kw": 2.5, "source": "month_peak"})
    assert (
        a["status"] == "estimated"
        and a["capacity_limit_kw"] is None
        and a["incremental_demand_cost"] is None
    )
    b = _advice(hass, c, r, capacity_limit={"limit_kw": 4.0, "source": "option"})
    assert b["capacity_limit_kw"] == 4.0 and b["incremental_demand_cost"] is None
    monkeypatch.setattr(ai, "_soc_expiry", lambda *_: None)
    assert _advice(hass, c, r)["reason"] == "battery"


def test_battery_source_watch_only_opt_in_admitted_sensors(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import plan_input_watch as watch
    from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
    from homeassistant.helpers import entity_registry as er

    reg = er.async_get(hass)
    # One verified external registry entity, one local DCM, one disabled.
    reg.async_get_or_create(SENSOR_DOMAIN, "test", "battery_ok", suggested_object_id="battery_ok")
    reg.async_get_or_create(
        SENSOR_DOMAIN, "daikin_cycle_ml", "battery_self", suggested_object_id="battery_self"
    )
    bad = reg.async_get_or_create(
        SENSOR_DOMAIN, "test", "battery_disabled", suggested_object_id="battery_disabled"
    )
    reg.async_update_entity(bad.entity_id, disabled_by=er.RegistryEntryDisabler.USER)
    monkeypatch.setattr(watch, "price_source", lambda *_: None)
    monkeypatch.setattr(watch.onecta_heating, "zone", lambda *_: None)
    battery = {
        "status": "found",
        "soc_aggregation": "capacity_weighted",
        "units": [
            {"soc": e}
            for e in (
                "sensor.battery_ok",
                "sensor.battery_self",
                "sensor.battery_disabled",
                "sensor.unregistered",
            )
        ],
    }
    c = SimpleNamespace(
        options={"battery_reserve_soc": 15.0, "battery_charge_efficiency_pct": 90.0},
        energy_setup={"lines": {"battery": battery}},
    )
    assert watch._tracked_entities(hass, c) == {"sensor.battery_ok", "sensor.unregistered"}
    battery["status"] = "not_used"
    assert not watch._tracked_entities(hass, c)
    battery["status"] = "found"
    battery["soc_aggregation"] = "unverified"
    assert not watch._tracked_entities(hass, c)
    battery["soc_aggregation"] = "capacity_weighted"
    c.options.pop("battery_charge_efficiency_pct")
    assert not watch._tracked_entities(hass, c)


async def test_same_entity_alias_rebound_to_new_registry_identity_invalidates_forecast(
    hass, monkeypatch
):
    from custom_components.daikin_cycle_ml.engine import battery_advice_journal as j
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    original = registry.async_get_or_create(
        "sensor", "meter_platform", "old_hp", suggested_object_id="hp"
    )
    c, r = _fixture(hass, monkeypatch)
    a = _advice(hass, c, r)
    assert a["status"] == "estimated"
    store = {}

    async def get(key):
        return deepcopy(store.get(key))

    async def save(key, val):
        store[key] = deepcopy(val)

    c.db = SimpleNamespace(async_get_model_state=get, async_set_model_state=save)
    await ai.async_journal(hass, c, a, NOW, UTC)
    registry.async_remove(original.entity_id)
    replacement = registry.async_get_or_create(
        "sensor", "meter_platform", "new_hp", suggested_object_id="hp"
    )
    assert replacement.entity_id == original.entity_id and replacement.id != original.id
    a2 = _advice(hass, c, r)
    assert a2["reason"] == "profile"
    await ai.async_journal(hass, c, a2, NOW + 5, UTC)
    assert store[j.KEY]["records"][0]["status"] == "source_changed"


def test_profile_expiration_also_limits_scenario(hass, monkeypatch):
    c, r = _fixture(hass, monkeypatch)
    c.solar_plan["ts"] = NOW - ai.MAX_PROFILE_AGE + 2
    assert _advice(hass, c, r)["valid_until"] == NOW + 2
    c.solar_plan["ts"] = NOW - ai.MAX_PROFILE_AGE
    assert _advice(hass, c, r)["reason"] == "profile"


def test_source_receipt_includes_fleet_soc_registry_binding(hass):
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    first = registry.async_get_or_create(
        "sensor", "meter_platform", "old_soc", suggested_object_id="fleet_soc"
    )
    line = {"units": [{"soc": first.entity_id}, {"soc": None}], "soc": "sensor.aggregate"}
    r = st.charge_source_receipt(hass, {"hp": ["sensor.other"]}, line)
    registry.async_remove(first.entity_id)
    replacement = registry.async_get_or_create(
        "sensor", "meter_platform", "new_soc", suggested_object_id="fleet_soc"
    )
    assert replacement.entity_id == first.entity_id
    assert st.charge_source_receipt(hass, {"hp": ["sensor.other"]}, line) != r


async def test_profile_source_rebound_during_recorder_read_is_not_published(hass, monkeypatch):
    from custom_components.daikin_cycle_ml import energy_statistics as es
    from custom_components.daikin_cycle_ml import plan_builder as pb
    from custom_components.daikin_cycle_ml import solar_planner as spl
    from homeassistant.helpers import entity_registry as er
    from tests.test_639_savings import _with_history
    from tests.test_641_solar_plan import _hourly_fake, _now, _setup_energy

    c = await _with_history(hass)
    _setup_energy(c)
    c.options = {**c.options, "battery_reserve_soc": 15.0, "battery_charge_efficiency_pct": 90.0}
    reg = er.async_get(hass)
    first = reg.async_get_or_create(
        "sensor", "meter_platform", "old_bat", suggested_object_id="bat_soc"
    )
    c.energy_setup["lines"]["battery"]["soc"] = first.entity_id
    now = _now() - 4 * H
    fake = _hourly_fake(2.0)

    async def switched(*args, **kwargs):
        rows = await fake(*args, **kwargs)
        reg.async_remove(first.entity_id)
        reg.async_get_or_create(
            "sensor", "meter_platform", "new_bat", suggested_object_id="bat_soc"
        )
        return rows

    monkeypatch.setattr(es, "_hourly", switched)

    async def forecast(*_):
        return {now + i * H: 1000.0 for i in range(-8, 40)}

    monkeypatch.setattr(pb, "solar", forecast)
    result = await spl.async_refresh(hass, c, now=now)
    assert "charge_base_load" not in result and c._charge_advice_sources is None
