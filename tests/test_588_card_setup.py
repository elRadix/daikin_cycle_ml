"""#588: the Setup tab's services, get_card_setup and set_card_settings.

The card shows Configure's own label and help text for each setting, the
data status of every input it needs and the rules it judges by; it writes
only its own settings, within Configure's ranges, for an administrator, and
a change reloads the integration (#571).
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized

from custom_components.daikin_cycle_ml import card_setup as cs
from custom_components.daikin_cycle_ml.const import DOMAIN, VERSION

ROOT = Path(__file__).parents[1] / "custom_components/daikin_cycle_ml"
FIX = Path(__file__).parent / "fixtures/diagnostics/erga08evh7_1_36_1_00d1db6c66_202612011834.json"
SRC = "sensor.althermasensors"


def _tr(lang: str) -> dict:
    return json.loads((ROOT / ("strings.json" if lang == "en" else f"translations/{lang}.json")).read_text(encoding="utf-8"))


def _label(lang: str, key: str) -> str:
    d = _tr(lang)["options"]["step"]
    for part in cs.FIELDS[key]["t"].split("."):
        d = d[part]
    return d["data"][key]


@pytest.fixture
def real_reload(hass, monkeypatch):
    cls = type(hass.config_entries)
    for name in ("async_reload", "async_schedule_reload"):
        monkeypatch.setattr(hass.config_entries, name, getattr(cls, name).__get__(hass.config_entries))


async def _setup(hass, options=None):
    attrs = json.loads(FIX.read_text())["source"]["attributes"]
    hass.states.async_set(SRC, "Online", attrs)
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": SRC, "model": "erga08evh7"},
                            options=options or {"compressor_rps_threshold": 3})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await entry.runtime_data.async_refresh()
    return entry


async def _get(hass, card, lang="en", **kw):
    return await hass.services.async_call(DOMAIN, "get_card_setup", {"card": card, "language": lang, **kw},
                                          blocking=True, return_response=True)


def test_every_card_field_is_a_configure_option_with_labels_everywhere():
    for card, spec in cs.CARDS.items():
        assert spec["fields"] and spec["checks"], card
        for key in spec["fields"]:
            for lang in ("en", "nl", "fr", "it"):
                assert _label(lang, key), (card, key, lang)
    for lang in ("en", "nl", "fr", "it"):
        t = _tr(lang)
        assert set(t["selector"]["card_setup_card"]["options"]) == set(cs.CARDS)
        assert {"setting_not_allowed", "setting_invalid"} <= set(t["exceptions"])
        assert {"get_card_setup", "set_card_settings"} <= set(t["services"])


async def test_get_card_setup_for_every_card(hass):
    entry = await _setup(hass)
    for card in cs.CARDS:
        out = await _get(hass, card)
        assert out["card"] == card and out["version"] == VERSION and out["model"] == "erga08evh7"
        assert out["entry_id"] == entry.entry_id
        assert [f["key"] for f in out["fields"]] == cs.CARDS[card]["fields"]
        assert [c["key"] for c in out["checks"]] == cs.CARDS[card]["checks"]
        assert all(c["status"] in ("ok", "optional", "warn", "missing") for c in out["checks"])
        for f in out["fields"]:
            assert f["label"] == _label("en", f["key"])
            assert f["kind"] in ("number", "select", "entity", "switch", "many")
    daily = {f["key"]: f for f in (await _get(hass, "daily_summary", "nl"))["fields"]}
    short = daily["short_run_threshold_min"]
    assert short["label"] == _label("nl", "short_run_threshold_min") and short["help"]
    assert (short["value"], short["default"], short["min"], short["max"], short["unit"], short["set"]) == (20, 20, 1, 240, "min", False)
    dd = next(f for f in (await _get(hass, "reports", "fr"))["fields"] if f["key"] == "degree_day_scheme")
    assert dd["kind"] == "select" and dd["choices"]["auto"] != "auto" and dd["value"] == "auto"
    # the reporter had no weather entity and no floor area: both missing
    status = {c["key"]: c["status"] for c in (await _get(hass, "building"))["checks"]}
    assert status["weather"] == "missing" and status["floor_area"] == "missing"
    assert status["flow"] == "ok" and status["water"] == "ok" and status["outdoor"] == "ok"
    assert status["room"] == "missing" and status["heat_loss_days"] == "warn"
    rules = (await _get(hass, "daily_summary"))["rules"]
    assert rules["short_run_min"] == 20 and rules["good_run_min"] == 45 and rules["cycles_stored"] == 0
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_rescan_searches_the_energy_inputs_again(hass, monkeypatch):
    """#658: Re-scan in the Setup tab runs the energy auto-detect first."""
    from custom_components.daikin_cycle_ml import energy_setup
    entry = await _setup(hass)
    seen = []

    async def _refresh(h, coord):
        seen.append(coord)
        coord.energy_setup = {"lines": {"import_price": {"status": "found", "entity": "sensor.new_price", "from": "energy_dashboard"}}}
        return coord.energy_setup

    monkeypatch.setattr(energy_setup, "async_refresh", _refresh)
    await _get(hass, "planner")
    assert not seen
    out = await hass.services.async_call(DOMAIN, "get_card_setup", {"card": "planner", "rescan": True},
                                         blocking=True, return_response=True)
    assert seen == [entry.runtime_data]
    price = next(c for c in out["checks"] if c["key"] == "import_price")
    assert price == {"key": "import_price", "status": "ok", "value": "sensor.new_price", "from": "energy_dashboard"}
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_set_card_settings_writes_reloads_and_shows(hass, real_reload, hass_admin_user):
    hass.states.async_set("sensor.living_room", "21.4", {"unit_of_measurement": "°C"})
    entry = await _setup(hass)
    ctx = Context(user_id=hass_admin_user.id)
    out = await hass.services.async_call(DOMAIN, "set_card_settings", {
        "card": "efficiency", "settings": {"indoor_temp_sensor": "sensor.living_room", "good_dt_threshold_k": "4.5",
                                           "comfort_max_c": 23}}, blocking=True, return_response=True, context=ctx)
    assert out == {"card": "efficiency", "changed": ["comfort_max_c", "good_dt_threshold_k", "indoor_temp_sensor"],
                   "reload": True}
    await hass.async_block_till_done()
    assert entry.options["good_dt_threshold_k"] == 4.5 and entry.options["comfort_max_c"] == 23
    assert entry.runtime_data.options["indoor_temp_sensor"] == "sensor.living_room"     # reloaded
    eff = await _get(hass, "efficiency")
    room = next(c for c in eff["checks"] if c["key"] == "room")
    assert room == {"key": "room", "status": "ok", "value": "sensor.living_room"}
    assert next(f for f in eff["fields"] if f["key"] == "good_dt_threshold_k")["set"] is True
    # an empty value restores the default; the same values again: no reload
    coord = entry.runtime_data
    out = await hass.services.async_call(DOMAIN, "set_card_settings", {
        "card": "efficiency", "settings": {"good_dt_threshold_k": None, "comfort_max_c": 23}},
        blocking=True, return_response=True, context=ctx)
    assert out["changed"] == ["good_dt_threshold_k"]
    await hass.async_block_till_done()
    assert "good_dt_threshold_k" not in entry.options
    coord = entry.runtime_data
    out = await hass.services.async_call(DOMAIN, "set_card_settings", {"card": "efficiency", "settings": {"comfort_max_c": 23}},
                                         blocking=True, return_response=True, context=ctx)
    assert out == {"card": "efficiency", "changed": [], "reload": False} and entry.runtime_data is coord
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_set_card_settings_guards(hass, hass_read_only_user, hass_admin_user):
    entry = await _setup(hass)
    call = {"card": "daily_summary", "settings": {"short_run_threshold_min": 25}}
    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, "set_card_settings", call, blocking=True,
                                       context=Context(user_id=hass_read_only_user.id))
    ctx = Context(user_id=hass_admin_user.id)
    bad = [
        ({"card": "daily_summary", "settings": {"comfort_min_c": 20}}, "setting_not_allowed"),     # not this card's
        ({"card": "daily_summary", "settings": {"short_run_threshold_min": 500}}, "setting_invalid"),
        ({"card": "daily_summary", "settings": {"short_run_threshold_min": "abc"}}, "setting_invalid"),
        ({"card": "reports", "settings": {"degree_day_scheme": "xx"}}, "setting_invalid"),
        ({"card": "reports", "settings": {"weather_entity": "sensor.not_weather"}}, "setting_invalid"),
        ({"card": "reports", "settings": {"weather_entity": "weather.nowhere"}}, "setting_invalid"),   # not in HA
    ]
    for data, key in bad:
        with pytest.raises(ServiceValidationError) as err:
            await hass.services.async_call(DOMAIN, "set_card_settings", data, blocking=True, context=ctx)
        assert err.value.translation_key == key, data
    assert "short_run_threshold_min" not in entry.options
    # an automation (no user) may write; a select and a step-0.5 value keep their type
    out = await hass.services.async_call(DOMAIN, "set_card_settings", {
        "card": "performance", "settings": {"supply_phases": 3, "buh_step1_kw": "4.5", "compressor_rps_threshold": 5.0}},
        blocking=True, return_response=True)
    assert out["reload"] and entry.options["supply_phases"] == "3" and entry.options["buh_step1_kw"] == 4.5
    assert entry.options["compressor_rps_threshold"] == 5 and isinstance(entry.options["compressor_rps_threshold"], int)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_unknown_user_is_refused(hass):
    call = SimpleNamespace(context=Context(user_id="nobody"), data={"card": "reports", "settings": {}})
    with pytest.raises(Unauthorized):
        await cs.set_settings(hass, call, SimpleNamespace(entry=SimpleNamespace(options={})))


def _coord(attrs=None, options=None, **kw):
    entry = SimpleNamespace(options=options or {}, data={"model": kw.pop("model", "erga08evh7")}, entry_id="e1", title="t")
    snap = SimpleNamespace(attrs=attrs or {}, missing_attrs=kw.pop("missing", []), last_success_ts=kw.pop("ts", 1.0),
                           cop_source="flow_dt", datasheet_model="erga08evh7")
    return SimpleNamespace(entry=entry, data=snap, options=kw.pop("effective", {}), source_entity="sensor.src",
                           power_meter_status=kw.pop("pm", {"used": False, "reason": "not_configured"}),
                           _weather=kw.pop("weather", {}), heat_loss=kw.pop("hl", {}), store=None, db=None, **kw)


@pytest.mark.parametrize("name, coord, states, expect", [
    ("source", _coord(missing=["Flow sensor (l/min)"]), {}, ("warn", ["Flow sensor (l/min)"])),
    ("source", _coord(ts=0.0), {}, ("warn", "sensor.src")),
    ("water", _coord({"Inlet water temp.(R4T)": 22}), {}, ("missing", 1)),
    ("flow", _coord({"Flow sensor (l/min)": "x"}), {}, ("missing", None)),
    ("outdoor", _coord(options={"outdoor_sensor_entity": "sensor.shade"}), {"sensor.shade": "5"}, ("ok", "sensor.shade")),
    ("outdoor", _coord(options={"outdoor_sensor_entity": "sensor.shade"}), {"sensor.shade": "unavailable"}, ("warn", "sensor.shade")),
    ("outdoor", _coord(), {}, ("missing", None)),
    ("power", _coord(pm={"used": True, "reason": None}), {}, ("ok", None)),
    ("power", _coord(options={"power_sensor_entity": "sensor.kwh"}, pm={"used": False, "reason": "energy_sensor"}), {}, ("warn", "energy_sensor")),
    ("power", _coord(), {}, ("optional", "not_configured")),
    ("buh_power", _coord(), {}, ("optional", None)),
    ("buh_power", _coord(options={"buh_power_sensor_entity": "sensor.buh"}), {}, ("warn", "sensor.buh")),
    ("weather", _coord(options={"weather_entity": "weather.home"}, weather={"error": "empty_forecast"}), {"weather.home": "sunny"}, ("warn", "weather.home")),
    ("weather", _coord(options={"weather_entity": "weather.home"}), {"weather.home": "sunny"}, ("ok", "weather.home")),
    ("model", _coord(model="basisprofiel"), {}, ("missing", "basisprofiel")),
    ("floor_area", _coord(options={"floor_area_m2": 142}), {}, ("ok", 142.0)),
    ("heat_loss_days", _coord(hl={"valid_days": 20}), {}, ("ok", [20, 14])),
])
async def test_checks(hass, name, coord, states, expect):
    for eid, val in states.items():
        hass.states.async_set(eid, val)
    (out,) = cs.checks(hass, coord, [name], {"days": 0})
    assert (out["status"], out["value"]) == expect


def test_history_and_rules_without_a_database():
    c = _coord(effective={"short_run_threshold_min": 30}, hl={"valid_days": 3, "published": False, "method": "flow_dt"},
               _rps_learned={"rps_min": 19.8, "rps_max": 73.3}, degree_day_scheme="nl18")
    assert cs.checks(SimpleNamespace(states=SimpleNamespace(get=lambda e: None)), c, ["history"], {"days": 9}) == [
        {"key": "history", "status": "ok", "value": 9}]
    assert cs.rules(c, "daily_summary")["short_run_min"] == 30                    # the model's default
    assert cs.rules(c, "efficiency")["cop_source"] == "flow_dt"
    assert cs.rules(c, "performance")["rps_learned"] == [19.8, 73.3]
    rep = cs.rules(c, "reports", {"days": 9, "first_day": "2026-11-23", "last_final_day": "2026-11-29"})
    assert rep == {"scheme": "nl18", "days": 9, "first_day": "2026-11-23", "last_final_day": "2026-11-29"}
    assert cs.rules(c, "building") == {"heat_loss_days": [3, 14], "published": False, "method": "flow_dt", "room_source": "auto"}
    assert cs.field_value(_coord(options={"good_dt_threshold_k": 4}), "good_dt_threshold_k") == 4
    assert cs.field_value(_coord(), "weather_entity") is None
    assert cs._num(True) is None


async def test_unknown_check_and_closed_database(hass):
    assert cs.checks(hass, _coord(), ["nothing"], {}) == []
    assert await cs._report_state(_coord()) == {}
    assert await cs._report_state(SimpleNamespace(db=SimpleNamespace(is_open=False))) == {}


# #652 / #658: the Planner's energy inputs come from the energy auto-detect
_LINES = {
    "import_price": {"status": "found", "from": "integration", "entity": "sensor.nordpool_kwh_be", "kind": "dynamic", "provider": "Nord Pool"},
    "export_price": {"status": "found", "from": "energy_dashboard", "number": 0.05, "kind": "fixed"},
    "solar": {"status": "found", "from": "energy_dashboard", "entities": ["sensor.pv_energy"], "forecast_entries": ["fc1"]},
    "tank": {"status": "found", "from": "model_code", "litres": 180, "estimated": True},
}


@pytest.mark.parametrize("name, lines, expect", [
    ("import_price", _LINES, ("ok", "sensor.nordpool_kwh_be (Nord Pool)", "integration")),
    ("import_price", {"import_price": {"status": "found", "from": "integration", "provider": "Tibber"}}, ("ok", "Tibber", "integration")),
    ("import_price", {"import_price": {"status": "override", "from": "user", "entity": "sensor.my_price"}}, ("ok", "sensor.my_price", "user")),
    ("import_price", {"import_price": {"status": "missing"}}, ("missing", None, None)),
    ("import_price", None, ("missing", None, None)),                                  # detection not run yet
    ("export_price", _LINES, ("ok", 0.05, "energy_dashboard")),
    ("export_price", {"export_price": {"status": "not_used"}}, ("optional", None, None)),
    ("export_price", {"export_price": {"status": "missing"}}, ("optional", None, None)),
    ("solar", _LINES, ("ok", "sensor.pv_energy", "energy_dashboard")),
    ("solar", {"solar": {"status": "found", "from": "energy_dashboard", "entities": ["sensor.pv"]}}, ("warn", "sensor.pv", "energy_dashboard")),
    ("solar", {"solar": {"status": "override", "from": "user", "entity": "sensor.pv"}}, ("ok", "sensor.pv", "user")),
    ("solar", {"solar": {"status": "not_used", "from": "user"}}, ("optional", None, "user")),
    ("tank", _LINES, ("ok", 180, "model_code")),
    ("tank", {"tank": {"status": "missing"}}, ("warn", 180, None)),                    # dhw_usage assumes 180 L
])
def test_energy_checks(name, lines, expect):
    c = _coord(energy_setup={"lines": lines} if lines is not None else None)
    (out,) = cs.checks(SimpleNamespace(states=SimpleNamespace(get=lambda e: None)), c, [name], {})
    assert (out["status"], out["value"], out["from"]) == expect
    assert out.get("why") == ({"solar": "no_forecast", "tank": "assumed"}[name] if out["status"] == "warn" else None)


def test_planner_rules_show_the_energy_inputs():
    plan = {"price_kind": "dynamic", "price": [{"v": 0.2}, {"v": None}], "solar": [{"kw": 1.2}, {"kw": None}, {"kw": 0.0}],
            "house": {"ok": True}}
    c = _coord(energy_setup={"lines": _LINES}, day_plan=plan)
    assert cs.rules(c, "planner") == {"price_kind": "dynamic", "price_hours": 1, "solar_hours": 2, "export_price": 0.05,
                                      "tank_litres": 180, "house_plan": True}
    c = _coord(energy_setup={"lines": {"export_price": {"status": "override", "entity": "sensor.feed_in"}}})
    r = cs.rules(c, "planner")
    assert r["export_price"] == "sensor.feed_in" and r["tank_litres"] == 180 and r["solar_hours"] == 0
    assert cs.rules(_coord(), "planner")["export_price"] is None


async def test_messages_of_the_functions_are_set_from_the_card(hass, real_reload, hass_admin_user):
    """#1584: on/off, destination, kinds, language and quiet hours, with what the alerts already use."""
    hass.services.async_register("notify", "phone_bot", lambda _call: None)
    entry = await _setup(hass, {"notify_service": "notify.phone_bot"})
    ctx = Context(user_id=hass_admin_user.id)

    async def fields():
        return {f["key"]: f for f in (await _get(hass, "planner"))["fields"]}

    async def save(**settings):
        out = await hass.services.async_call(DOMAIN, "set_card_settings", {"card": "planner", "settings": settings},
                                             blocking=True, return_response=True, context=ctx)
        await hass.async_block_till_done()
        return out["changed"]

    now = await fields()
    assert (now["native_notifications_enabled"]["kind"], now["native_notifications_enabled"]["value"]) == ("switch", "off")
    assert now["native_notify_target"]["value"] == "notify.phone_bot"
    assert now["native_notify_modes"]["kind"] == "many" and now["native_notify_modes"]["value"] == "advise,ask,act,off,plan"
    await save(native_notifications_enabled="on", native_notify_target="notify.phone_bot",
               native_notify_modes="act,ask", quiet_hours_enabled="off", notification_language="nl")
    assert entry.options["native_notifications_enabled"] is True and entry.options["quiet_hours_enabled"] is False
    assert entry.options["native_notify_modes"] == ["ask", "act"] and entry.options["notification_language"] == "nl"
    await save(native_notify_modes="none")
    assert entry.options["native_notify_modes"] == [] and (await fields())["native_notify_modes"]["value"] == ""
    for bad in ({"native_notify_modes": "act,shout"}, {"native_notify_target": "notify.unknown"},
                {"native_notify_target": "sensor.price"}, {"native_notifications_enabled": "maybe"}):
        with pytest.raises(ServiceValidationError):
            await save(**bad)
