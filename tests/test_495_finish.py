"""#495 finish: steady nights, outdoor sensor, room source, turnover point,
services, the no-flow repair, last season and the P1/P2 room temperature."""
from __future__ import annotations

import datetime as dt
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import voluptuous as vol
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import coordinator as coord_mod
from custom_components.daikin_cycle_ml import services_building as sb
from custom_components.daikin_cycle_ml.const import (
    ATTR_DEFROST_OPERATION,
    ATTR_INDOOR_AMBIENT_R1T,
    ATTR_OUTDOOR_AIR_R1T,
    BUILDING_REBUILD_MARKER,
    DOMAIN,
)
from custom_components.daikin_cycle_ml.engine import building_day as bd
from custom_components.daikin_cycle_ml.engine import heat_loss as hl
from custom_components.daikin_cycle_ml.engine import p1p2
from custom_components.daikin_cycle_ml.storage import building_query as bq
from custom_components.daikin_cycle_ml.storage import reports as rs
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from tests.test_495_building_day import HEAT
from tests.test_495_heat_loss import _house
from tests.test_508_period_reports_coordinator import _coord, _mk_db

TODAY = "2026-11-28"


# --- steady nights ------------------------------------------------------------

def _night(heat_kwh=3.5 * 7, t_in=21.0, t_out=1.0, drift=0.1, defrost=0, ns=7 * 3600, hs=None):
    return {"night_s": ns, "night_heat_kwh": heat_kwh, "night_heat_s": ns if hs is None else hs,
            "night_indoor_mean": t_in, "night_outdoor_mean": t_out, "night_indoor_drift": drift,
            "night_defrost_s": defrost}


def test_night_point_and_median():
    # 3.5 kW over 20 K; the fit's gains are no longer added (#1566)
    assert hl.night_point(_night()) == pytest.approx(175.0)
    for bad in (_night(ns=3600), _night(heat_kwh=None), _night(hs=3600), _night(t_in=None), _night(drift=0.3),
                _night(drift=None), _night(defrost=7 * 360 + 1), _night(t_out=15.0)):
        assert hl.night_point(bad) is None
    assert hl.night_ua([_night()] * 4) == {"ua_night_w_k": None, "nights": 4}
    days = [_night(heat_kwh=h * 7) for h in (3.4, 3.5, 3.6, 3.5, 3.3)]
    assert hl.night_ua(days)["ua_night_w_k"] == pytest.approx(175.0) and hl.night_ua(days)["nights"] == 5
    assert hl.night_ua(days[:4] + [_night(heat_kwh=3.8 * 7), _night(heat_kwh=3.9 * 7)])["ua_night_w_k"] == \
        pytest.approx((3.5 + 3.6) / 2 * 1000 / 20)


def test_building_day_night_and_outdoor_fields():
    acc = bd.new_acc()
    bd.tick(acc, HEAT, dt_s=3600, indoor=21.0, indoor_src="sensor", sun_elevation=None, outdoor=2.0, hour=3)
    bd.tick(acc, {**HEAT, ATTR_DEFROST_OPERATION: "ON"}, dt_s=600, indoor=21.1, indoor_src="sensor",
            sun_elevation=None, outdoor=2.0, hour=4)
    bd.tick(acc, HEAT, dt_s=3600, indoor=22.0, indoor_src="combined", sun_elevation=10.0, outdoor=6.0, hour=14)
    bd.tick(acc, HEAT, dt_s=60, indoor=99.0, indoor_src="sensor", sun_elevation=None, outdoor=99.0, hour=15)
    # a night tick with nothing measured (boiler on, no room, no outdoor) only counts the time
    bare = bd.new_acc()
    bd.tick(bare, HEAT, dt_s=600, indoor=None, indoor_src=None, sun_elevation=None, boiler=True, hour=2)
    assert bd.day_fields({"building": bare})["night_s"] == 600 and bd.day_fields({"building": bare})["night_heat_s"] == 0
    f = bd.day_fields({"building": acc})
    assert f["night_s"] == 4200 and f["night_heat_s"] == 4200 and f["night_defrost_s"] == 600
    assert f["night_indoor_mean"] == pytest.approx(21.01, abs=0.01) and f["night_indoor_drift"] == pytest.approx(0.1)
    assert f["night_outdoor_mean"] == 2.0 and f["night_heat_kwh"] is not None
    # 4200 s at 2 °C and 3600 s at 6 °C; the 99 °C reading is left out
    assert f["outdoor_building_mean"] == pytest.approx((2 * 4200 + 6 * 3600) / 7800, abs=0.01)
    assert f["indoor_source"] == "combined"          # the best source seen names the day
    restored = bd.restore({"building": {**acc, "indoor_src": "bogus"}})
    assert restored["indoor_src"] is None and restored["night_in_first"] == 21.0
    empty = bd.day_fields({})
    assert empty["night_heat_kwh"] is None and empty["night_indoor_mean"] is None
    assert empty["outdoor_building_mean"] is None and empty["night_outdoor_mean"] is None


def test_day_point_prefers_the_outdoor_sensor_and_points_carry_coverage():
    _, row = _house(260.0, 220.0, 0.0, n=1)[0]
    p, _ = hl.day_point({**row, "outdoor_building_mean": row["outdoor_mean"] - 2.0, "outdoor_building_s": 86400})
    q, _ = hl.day_point(row)
    assert p["dt_k"] == pytest.approx(q["dt_k"] + 2.0) and q["cov"] == pytest.approx(86000 / 86400)
    days = [(a, {**d, "day": f"2026-11-{a + 1:02d}", "building_reconstructed": a == 0})
            for a, d in _house(260.0, 220.0, 0.0)]
    pts = hl.fit(days)["points"]
    assert pts[-1]["rec"] is True and pts[0]["rec"] is False and pts[0]["cov"] == 1.0


# --- room source --------------------------------------------------------------

@pytest.mark.parametrize(("choice", "sensor", "unit", "out"), [
    ("auto", 21.0, 20.0, (21.0, "sensor")),
    ("auto", None, 20.0, (20.0, "controller")),
    ("auto", None, None, (None, None)),
    ("sensor", None, 20.0, (None, None)),
    ("sensor", 21.0, 20.0, (21.0, "sensor")),
    ("unit", 21.0, 20.0, (20.0, "controller")),
    ("unit", 21.0, None, (None, None)),
    ("combined", 21.0, 20.0, (20.5, "combined")),
    ("combined", 25.0, 20.0, (25.0, "sensor")),        # too far apart: the room sensor
    ("combined", None, 20.0, (20.0, "controller")),
])
def test_pick_room(choice, sensor, unit, out):
    assert coord_mod._pick_room(choice, sensor, unit) == out


def test_coordinator_uses_the_profile_choices():
    c = _coord()
    c.options = {"room_source": "combined", "outdoor_sensor_entity": "sensor.shade"}
    c.indoor_temp_entity = "sensor.room"
    st = {"sensor.room": SimpleNamespace(state="21.0"), "sensor.shade": SimpleNamespace(state="3.0")}
    c.hass = SimpleNamespace(states=SimpleNamespace(get=st.get))
    c.data = SimpleNamespace(boiler_heat_active=False)
    c._tick_building({**HEAT, ATTR_INDOOR_AMBIENT_R1T: 20.0, ATTR_OUTDOOR_AIR_R1T: 7.0}, 600)
    f = bd.day_fields({"building": c._building_acc})
    assert f["indoor_mean"] == 20.5 and f["indoor_source"] == "combined" and f["outdoor_building_mean"] == 3.0
    st["sensor.shade"] = SimpleNamespace(state="unavailable")
    assert c._building_outdoor({ATTR_OUTDOOR_AIR_R1T: 7.0}) == 7.0
    c.hass = None
    assert c._building_outdoor({ATTR_OUTDOOR_AIR_R1T: 7.0}) == 7.0
    c._tick_battery(HEAT, 60, 21.0)                   # no outdoor given: the unit's R1T


def test_p1p2_room_temperature_feeds_the_building():
    role = next(r for r in p1p2.ROLES if r.key == "room_temp")
    assert role.label == ATTR_INDOOR_AMBIENT_R1T and role.required is False


# --- turnover point -----------------------------------------------------------

def test_pmin_fit_and_turnover():
    assert hl.pmin_fit([(1.0, 2.0)] * 5) is None
    flat = hl.pmin_fit([(t, 2.6) for t in (4.0, 5.0)] * 10)          # 1 K spread: flat
    assert flat["b_kw_per_k"] == 0.0 and flat["a_kw"] == pytest.approx(2.6) and flat["samples"] == 20
    slope = hl.pmin_fit([(t, 2.0 + 0.05 * t) for t in range(-4, 12)] * 2)
    assert slope["b_kw_per_k"] == pytest.approx(0.05) and slope["a_kw"] == pytest.approx(2.0)
    fit = {"published": True, "ua_w_k": 260.0, "t_in_mean": 21.0, "gains_w": 220.0}
    # 260 (21 - T) - 220 = 2600  ->  T = 10.15
    assert hl.turnover(fit, flat) == pytest.approx(10.2, abs=0.05)
    # with the slope: 260 (21 - T) - 220 = 2000 + 50 T  ->  T = 10.45
    assert hl.turnover(fit, slope) == pytest.approx(10.5, abs=0.05)
    assert hl.turnover({**fit, "published": False}, flat) is None and hl.turnover(fit, None) is None
    assert hl.turnover(fit, {"a_kw": 1.0, "b_kw_per_k": -1.0}) is None


async def _samples(conn, rows):
    for ts, outdoor, kw, rps, mode in rows:
        # #1222: production stores thermal_kw only with a measured flow
        await conn.execute("INSERT INTO cop_samples (ts, cop, mode, outdoor, flow_lmin, thermal_kw, rps) "
                           "VALUES (?,?,?,?,15.0,?,?)", (ts, 4.0, mode, outdoor, kw, rps))


async def test_pmin_from_the_samples_and_the_refresh(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        t0 = time.time() - 86400
        rows = [(t0 + i, float(i % 12 - 2), 2.5, 18.0, "heating") for i in range(30)]       # at minimum speed
        rows += [(t0 + 100 + i, float(i % 12 - 2), 6.0, 60.0, "heating") for i in range(40)]  # faster: left out
        rows += [(t0 + 200, 3.0, 9.0, 18.0, "dhw")]                                         # hot water: left out
        await _samples(conn, rows)
        today = time.strftime("%Y-%m-%d")
        learned = await bq.pmin(conn, today, 18.0)
        assert learned["source"] == "learned_rps" and learned["samples"] == 30 and learned["a_kw"] == pytest.approx(2.5)
        slowest = await bq.pmin(conn, today, None)
        assert slowest["source"] == "slowest_samples" and slowest["rps_floor"] == 18.0
        assert await bq.pmin(conn, "2099-01-01", None) is None          # nothing in the window
        assert await bq.pmin(conn, today, 5.0) is None                  # no sample that slow
        # the coordinator's refresh: fit, nights and turnover together
        c = _coord(db)
        c.options = {}
        c._rps_learned = {"rps_min": 18.0}
        await c.async_refresh_report_summary()
        assert c._heat_loss["pmin"]["samples"] == 30 and c._heat_loss["turnover_c"] is None   # no fit yet
        assert "ua_night_w_k" in c._heat_loss and c._heat_loss["nights"] == 0
    finally:
        await db.async_close()


async def test_last_season_window(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        rows = []
        for n in range(1, 30):
            d = (dt.date(2025, 11, 28) - dt.timedelta(days=n)).isoformat()
            rows.append((d, "all", {"degree_days": {"nl18": 12.0}}, [], True))
            rows.append((d, "heating", {"th_kwh": 90.0}, [], True))
        rows.append(("2025-10-15", "all", {"degree_days": {"nl18": 8.0}}, [], True))     # no heat row
        await rs.upsert_days(conn, rows)
        out = await bq.summary(conn, "nl18", TODAY, 10)
        last = out["last_season"]
        assert last["since"] == "2025-10-01" and last["until"] == "2025-11-27"
        assert last["days"] == 29 and last["kwh_per_dd"] == 7.5 and last["dd_all"] == 29 * 12 + 8
        assert bq._year_back("2028-02-29") == "2027-02-28"
        early = await bq._last_season(conn, "nl18", "2026-10-01", "2026-09-30")
        assert early["days"] == 0 and early["kwh_per_dd"] is None
    finally:
        await db.async_close()


# --- services -----------------------------------------------------------------

def _call(data):
    return SimpleNamespace(data=data)


def test_merge_profile_and_schema():
    old = {"floor_area_m2": 120, "home_type": "detached", "x": 1}
    new = sb.merge_profile(old, {"floor_area_m2": None, "heating_system": "underfloor", "entry_id": "e1"})
    assert new == {"home_type": "detached", "x": 1, "heating_system": "underfloor"}
    ok = sb.SCHEMA_SET_HOME_PROFILE({"floor_area_m2": "150", "room_source": "unit",
                                     "outdoor_sensor_entity": "sensor.garden_temp"})
    assert ok["floor_area_m2"] == 150.0
    for bad in ({"floor_area_m2": 5000}, {"home_type": "castle"}, {"room_source": "x"},
                {"outdoor_sensor_entity": "light.x"}):
        with pytest.raises(vol.Invalid):
            sb.SCHEMA_SET_HOME_PROFILE(bad)
    assert sb.SCHEMA_SET_HOME_PROFILE({"floor_area_m2": None}) == {"floor_area_m2": None}


async def test_set_home_profile_writes_the_options():
    entry = SimpleNamespace(entry_id="e1", options={"floor_area_m2": 120, "compressor_rps_threshold": 4})
    coord = SimpleNamespace(entry=entry)
    hass = MagicMock()
    hass.config_entries.async_entries.return_value = [SimpleNamespace(entry_id="e1")]
    from custom_components.daikin_cycle_ml import services as svc
    svc_resolve = svc._resolve_coordinator
    try:
        svc._resolve_coordinator = lambda h, e: coord
        out = await sb._handle_set_home_profile(hass, _call({"floor_area_m2": 135.0, "room_source": "combined"}))
        assert out["profile"]["floor_area_m2"] == 135.0 and out["profile"]["room_source"] == "combined"
        opts = hass.config_entries.async_update_entry.call_args.kwargs["options"]
        assert opts["compressor_rps_threshold"] == 4 and opts["floor_area_m2"] == 135.0
        hass.config_entries.async_schedule_reload.assert_called_once_with("e1")      # #571
        hass.config_entries.async_update_entry.reset_mock()
        hass.config_entries.async_schedule_reload.reset_mock()
        entry.options = opts
        await sb._handle_set_home_profile(hass, _call({"floor_area_m2": 135.0}))      # no change: no reload
        hass.config_entries.async_update_entry.assert_not_called()
        hass.config_entries.async_schedule_reload.assert_not_called()
    finally:
        svc._resolve_coordinator = svc_resolve


async def test_recompute_building(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        c = _coord(db)
        c.options = {}
        await rs.upsert_days(db._require(), [((dt.date.today() - dt.timedelta(days=age + 1)).isoformat(), "all", d, [], True)
                                             for age, d in _house(260.0, 220.0, 0.0)])
        hass = MagicMock()
        from custom_components.daikin_cycle_ml import services as svc
        orig = svc._resolve_optional_coordinator
        try:
            svc._resolve_optional_coordinator = lambda h, e: c
            out = await sb._handle_recompute_building(hass, _call({}))
            assert out["published"] is True and out["valid_days"] == 40 and out["ua_w_k"] == pytest.approx(260, rel=0.03)
            assert (await db.async_get_model_state(BUILDING_REBUILD_MARKER))["completed"] is True
            c.async_recompute_building = AsyncMock(return_value=None)
            with pytest.raises(HomeAssistantError):
                await sb._handle_recompute_building(hass, _call({}))
            c.db = None
            with pytest.raises(HomeAssistantError):
                await sb._handle_recompute_building(hass, _call({}))
        finally:
            svc._resolve_optional_coordinator = orig
    finally:
        await db.async_close()


async def test_recompute_without_db_or_failing(tmp_path):
    assert await _coord(None).async_recompute_building() is None
    db = await _mk_db(tmp_path)
    await db.async_close()                       # closed: the rebuild fails, never raises
    assert await _coord(db).async_recompute_building() is None


def test_register_building_services():
    hass = MagicMock()
    sb.async_register_building_services(hass)
    assert [c.args[1] for c in hass.services.async_register.call_args_list] == list(sb.BUILDING_SERVICES)


# --- repair -------------------------------------------------------------------

async def test_no_flow_repair(hass):
    from custom_components.daikin_cycle_ml.repairs import ISSUE_NO_FLOW_HEAT_LOSS, _check_no_flow_heat_loss
    MockConfigEntry(domain=DOMAIN, entry_id="e1").add_to_hass(hass)
    reg = ir.async_get(hass)
    coord = SimpleNamespace(_heat_loss={"reason": "no_flow_measurement"})
    _check_no_flow_heat_loss(hass, "e1", coord)
    assert reg.async_get_issue(DOMAIN, f"{ISSUE_NO_FLOW_HEAT_LOSS}_e1") is not None
    coord._heat_loss = {"reason": "too_few_days"}
    _check_no_flow_heat_loss(hass, "e1", coord)
    assert reg.async_get_issue(DOMAIN, f"{ISSUE_NO_FLOW_HEAT_LOSS}_e1") is None
    _check_no_flow_heat_loss(hass, "e1", SimpleNamespace())
    assert reg.async_get_issue(DOMAIN, f"{ISSUE_NO_FLOW_HEAT_LOSS}_e1") is None


def test_floor_area_is_not_in_the_diagnostics():
    from homeassistant.components.diagnostics import async_redact_data

    from custom_components.daikin_cycle_ml.diagnostics import TO_REDACT
    out = async_redact_data({"floor_area_m2": 185, "calc_heat_loss_w": 8500, "design_temp_c": -8}, TO_REDACT)
    assert out["floor_area_m2"] == out["calc_heat_loss_w"] == "**REDACTED**" and out["design_temp_c"] == -8


def test_guide_anchors_exist():
    """The card links to these sections of docs/BUILDING.md (GitHub anchors)."""
    import re
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "docs/BUILDING.md").read_text(encoding="utf-8")
    anchors = {re.sub(r"[^a-z0-9 -]", "", h.lower()).replace(" ", "-")
               for h in re.findall(r"^## (.+)$", text, re.M)}
    for a in ("1-what-you-get", "3-setup", "4-how-the-heat-loss-ua-is-measured", "8-degree-days",
              "7-the-thermal-battery-heat-balance-and-turnover-point"):
        assert a in anchors, (a, anchors)


def test_services_yaml_select_options_are_strings():
    """hassfest: an unquoted 1975_1995 in YAML is not a string option."""
    from pathlib import Path

    from homeassistant.helpers import selector
    from homeassistant.util.yaml import load_yaml
    d = load_yaml(str(Path(__file__).resolve().parents[1] / "custom_components/daikin_cycle_ml/services.yaml"))
    for body in d.values():
        for spec in (body.get("fields") or {}).values():
            sel = spec.get("selector") or {}
            selector.validate_selector(sel)
            for opt in (sel.get("select") or {}).get("options", []):
                assert isinstance(opt, (str, dict)), opt


async def test_pmin_never_learns_from_future_timestamped_samples(tmp_path):
    db = await _mk_db(tmp_path)
    try:
        conn = db._require()
        now = time.time()
        await _samples(conn, [
            (now - 3600 + i, float(i % 12), 2.5, 18.0, "heating")
            for i in range(30)
        ] + [
            (now + 3600 + i, float(i % 12), 8.0, 18.0, "heating")
            for i in range(30)
        ])
        result = await bq.pmin(conn, time.strftime("%Y-%m-%d"), 18.0)
        assert result["samples"] == 30
        assert result["a_kw"] == pytest.approx(2.5)
    finally:
        await db.async_close()


async def test_pmin_learning_cutoff_uses_ha_local_day(tmp_path, monkeypatch):
    from zoneinfo import ZoneInfo

    with monkeypatch.context() as mp:
        mp.setenv("TZ", "UTC")
        time.tzset()
        db = await _mk_db(tmp_path)
        try:
            zone = ZoneInfo("Europe/Brussels")
            c = _coord(db)
            c.hass = SimpleNamespace(config=SimpleNamespace(time_zone=str(zone)))
            c._rps_learned = {"rps_min": 18.0}
            today = dt.datetime.fromtimestamp(time.time(), zone).date()
            cutoff = dt.datetime.combine(today - dt.timedelta(days=bq.HEAT_LOSS_DAYS), dt.time(), zone).timestamp()
            # The first half-hour of the HA-local learning window falls on
            # the prior UTC day, and must not disappear from the house model.
            await _samples(db._require(), [
                (cutoff + 30 * i, float(i % 12), 2.5, 18.0, "heating") for i in range(30)
            ])
            await c.async_refresh_report_summary()
            assert c._heat_loss["pmin"]["samples"] == 30
            assert c._heat_loss["pmin"]["a_kw"] == pytest.approx(2.5)
        finally:
            await db.async_close()
    time.tzset()
