"""#574: what the blueprints read (entity_map, controls, automation) and
daikin_cycle_ml.notify, on a real integration setup."""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.daikin_cycle_ml import blueprint_support as bs
from custom_components.daikin_cycle_ml.const import DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

FIX = Path(__file__).parent / "fixtures/diagnostics/erga08evh7_1_36_1_00d1db6c66_202612011834.json"
SRC = "sensor.althermasensors"
P1P2 = Path(__file__).parent / "fixtures/p1p2/evlq08cv3_hybrid_hc.json"


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    bs._cache.clear()


async def _setup(hass: HomeAssistant, options: dict[str, Any] | None = None) -> MockConfigEntry:
    attrs = json.loads(FIX.read_text())["source"]["attributes"]
    hass.states.async_set(SRC, "Online", attrs)
    entry = MockConfigEntry(domain=DOMAIN, data={"source_sensor": SRC, "model": "erga08evh7"},
                            options=options or {"compressor_rps_threshold": 3})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    return entry


def _cycle_state(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    reg = er.async_get(hass)
    return next(e.entity_id for e in er.async_entries_for_config_entry(reg, entry.entry_id)
                if e.translation_key == "cycle_state")


async def test_cycle_state_carries_the_blueprint_attributes(hass: HomeAssistant) -> None:
    entry = await _setup(hass, {"compressor_rps_threshold": 3, "ref_indoor_c": 20.5})
    st = hass.states.get(_cycle_state(hass, entry))
    emap = st.attributes["entity_map"]
    assert emap["sensor"]["cycle_state"] == st.entity_id
    assert emap["sensor"]["heating_curve_advice"].startswith("sensor.")
    assert emap["binary_sensor"]["defrost_active"].startswith("binary_sensor.")
    auto = st.attributes["automation"]
    assert set(auto) >= {"outdoor_c", "room_c", "turnover_c", "above_turnover", "safe_to_adjust",
                         "curve_learning", "running", "mode", "defrost", "notify_configured"}
    assert isinstance(auto["outdoor_c"], float) and auto["notify_configured"] is False
    assert st.attributes["controls"]["backends"] == []
    assert st.attributes["configured_entry_id"] == entry.entry_id
    # the two big ones stay out of the recorder
    from custom_components.daikin_cycle_ml.sensor import (
        LARGE_ATTR_SENSORS,
        DaikinCycleMLLargeSensor,
    )
    assert "cycle_state" in LARGE_ATTR_SENSORS
    assert {"entity_map", "controls"} <= DaikinCycleMLLargeSensor._unrecorded_attributes
    assert "automation" not in DaikinCycleMLLargeSensor._unrecorded_attributes


def _reg(hass: HomeAssistant, domain: str, platform: str, obj: str, key: str | None = None,
         disabled: bool = False, *, device_id: str | None = None) -> str:
    ent = er.async_get(hass).async_get_or_create(
        domain, platform, f"{platform}_{obj}", suggested_object_id=obj, translation_key=key, device_id=device_id,
        disabled_by=er.RegistryEntryDisabler.USER if disabled else None)
    return ent.entity_id


async def test_detects_onecta_by_translation_key(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain="daikin_onecta")
    entry.add_to_hass(hass)
    device_id = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("daikin_onecta", "fixture")}).id
    room = _reg(hass, "climate", "daikin_onecta", "altherma_room", "room_temperature", device_id=device_id)
    off_c = _reg(hass, "climate", "daikin_onecta", "altherma_lw", "leaving_water_offset", device_id=device_id)
    off_n = _reg(hass, "number", "daikin_onecta", "altherma_lw_offset", "leaving_water_offset", device_id=device_id)
    dhw = _reg(hass, "water_heater", "daikin_onecta", "altherma_tank", device_id=device_id)
    _reg(hass, "climate", "daikin_onecta", "altherma_room_2", "room_temperature", device_id=device_id)   # second zone: first kept
    _reg(hass, "sensor", "daikin_onecta", "altherma_power", "power", device_id=device_id)
    assert bs.detect_controls(hass)["onecta_ratelimit"] is None
    # #646 §2: the account's calls left today (a diagnostic sensor the user enables)
    rate = _reg(hass, "sensor", "daikin_onecta", "altherma_ratelimit_remaining_day", "ratelimitremainingday", device_id=device_id)
    res = bs.detect_controls(hass)
    assert res["backends"] == ["onecta"] and res["onecta_ratelimit"] == rate
    assert res["onecta"] == {"room_climate": room, "lwt_offset_climate": off_c, "lwt_offset": off_n, "dhw": dhw}


async def test_detects_p1p2_bridge_from_the_real_dump(hass: HomeAssistant) -> None:
    ids = list(json.loads(P1P2.read_text())["states"])
    for eid in ids:
        dom, obj = eid.split(".", 1)
        if dom in ("climate", "number", "select", "switch"):
            _reg(hass, dom, "mqtt", obj)
    _reg(hass, "number", "mqtt", "hc_fieldsettings_1_02_a3113_lwt_heating_main_wd_curve_low_amb_lwt")
    _reg(hass, "climate", "mqtt", "bridge0_lwt_deviation_heating")
    _reg(hass, "climate", "mqtt", "zz_lwt_deviation_heating", disabled=True)
    res = bs.detect_controls(hass, "hc_")
    p = res["p1p2"]
    assert res["backends"] == ["p1p2"]
    assert p["lwt_absolute"] == "climate.hc_lwt_abs_heating"     # never offered as an offset
    assert "lwt_offset" not in p                                 # hc runs in fixed-LWT mode
    assert p["write_budget"] == "number.hc_bridge_write_budget"
    assert p["quiet_mode"] == "select.hc_quiet_quiet_mode"
    assert p["heat_pump_switch"] == "switch.hc_mode_altherma_on"
    assert p["control_mode"] == "select.hc_fieldsettings_rt_lwt"
    assert p["curve_1_02"].startswith("number.hc_fieldsettings_1_02")
    # without a preferred prefix the bridge with the most roles wins
    assert bs.detect_controls(hass)["p1p2"]["write_budget"] == "number.hc_bridge_write_budget"
    assert bs.detect_controls(hass, "bridge0_")["p1p2"] == {"lwt_offset": "climate.bridge0_lwt_deviation_heating"}


async def test_detects_espaltherma_v2_numbers(hass: HomeAssistant) -> None:
    t = _reg(hass, "number", "mqtt", "espaltherma_leaving_water_target")
    p = _reg(hass, "number", "mqtt", "espaltherma_power_limit")
    _reg(hass, "sensor", "mqtt", "espaltherma_power_limit_state")
    res = bs.detect_controls(hass)
    assert res["backends"] == ["espaltherma_v2"] and res["espaltherma_v2"] == {"lwt_target": t, "power_limit": p}


async def test_controls_cache_and_p1p2_source_first(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    _reg(hass, "climate", "daikin_onecta", "a_room", "room_temperature")
    _reg(hass, "climate", "mqtt", "hc_lwt_deviation_heating")
    entry = SimpleNamespace(entry_id="E", data={"source_type": "p1p2"}, options={})
    first = bs.controls_cached(hass, entry)
    assert first["backends"] == ["p1p2", "onecta"]
    _reg(hass, "number", "mqtt", "espaltherma_lwt_setpoint")
    assert bs.controls_cached(hass, entry) is first             # cached
    now = time.monotonic()
    monkeypatch.setattr(bs.time, "monotonic", lambda: now + bs.CONTROLS_TTL_S + 1)
    # #646: expiring the cache must not attach an unrelated ESP to a bridge.
    refreshed = bs.controls_cached(hass, entry)
    assert refreshed is not first and refreshed["espaltherma_v2"] == {}
    assert refreshed["backends"] == ["p1p2", "onecta"]


def _snap(**kw: Any) -> SimpleNamespace:
    base = {"attrs": {"Outdoor air temp.(R1T)": 9.0, "Defrost Operation": "OFF", "LW setpoint (main)": 30},
            "state": "running", "mode": "heating", "cycle_start_ts": time.time() - 1800,
            "stooklijn_advies": {"state": "keep"}}
    base.update(kw)
    return SimpleNamespace(**base)


def test_live_flags_turnover_safe_and_room_sources(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.avg_home", "20.4")
    c = SimpleNamespace(hass=hass, indoor_temp_entity="sensor.avg_home", options={"ref_indoor_c": 20.5},
                        _heat_loss={"turnover_c": 7.5})
    f = bs.live_flags(_snap(), c)
    assert f["room_c"] == 20.4 and f["room_setpoint_c"] == 20.5 and f["outdoor_c"] == 9.0
    assert f["above_turnover"] is True and f["safe_to_adjust"] is True and f["lw_setpoint_c"] == 30
    assert f["run_min"] >= 29.9 and f["curve_learning"] is False
    f = bs.live_flags(_snap(attrs={"Defrost Operation": "1"}, stooklijn_advies={"state": "no_data"}),
                      SimpleNamespace(hass=hass, indoor_temp_entity="sensor.gone", options={}, _heat_loss=None))
    assert f["defrost"] is True and f["safe_to_adjust"] is False and f["curve_learning"] is True
    assert f["room_c"] is None and f["turnover_c"] is None and f["above_turnover"] is None
    f = bs.live_flags(_snap(state="idle", cycle_start_ts=0), SimpleNamespace())
    assert f["run_min"] == 0.0 and f["heating"] is False
    hass.states.async_set("sensor.avg_home", "unavailable")
    f = bs.live_flags(_snap(stooklijn_advies={"state": "unknown"}),
                      SimpleNamespace(hass=hass, indoor_temp_entity="sensor.avg_home", options={}))
    assert f["room_c"] is None and f["curve_learning"] is False   # unknown = not computed yet


def test_automation_attrs_needs_an_entry(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    assert bs.automation_attrs(_snap(), SimpleNamespace()) == {}
    c = SimpleNamespace(hass=hass, entry=SimpleNamespace(entry_id="E", data={}, options={}))
    monkeypatch.setattr(bs, "entity_map", lambda *a: (_ for _ in ()).throw(KeyError("x")))
    assert bs.automation_attrs(_snap(), c) == {}


def test_num_helper() -> None:
    assert bs._num("x") is None and bs._num(float("nan")) is None and bs._num("inf") is None and bs._num("2") == 2.0
    assert bs._slug("Daikin Cycle ML - LWT trim!") == "daikin_cycle_ml_lwt_trim" and bs._slug("!!") == "message"


class _Coord:
    def __init__(self, options: dict[str, Any], ok: bool = True) -> None:
        self.options = options
        self.ok = ok
        self.sent: list[tuple[str, str, str, str]] = []

    async def _dispatch_notify(self, svc: str, msg: str, context: str = "alert", *, title: str = "") -> bool:
        self.sent.append((svc, msg, context, title))
        return self.ok


async def test_notify_sends_like_the_alerts(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    pn = async_mock_service(hass, "persistent_notification", "create")
    c = _Coord({"notify_service": "notify.telegram_home"})
    res = await bs.async_notify(hass, c, {"message": "Offset 0 → 1 K", "title": "LWT trim"})
    assert res == {"sent": True, "target": "notify.telegram_home", "persistent": False, "reason": None}
    assert c.sent == [("notify.telegram_home", "Offset 0 → 1 K", "blueprint", "LWT trim")]
    # failed send -> persistent notification (Configure's persistent_enabled)
    c = _Coord({"notify_service": "notify.gone"}, ok=False)
    res = await bs.async_notify(hass, c, {"message": "m", "title": "T"})
    await hass.async_block_till_done()
    assert res["persistent"] is True and pn[-1].data == {
        "title": "T", "message": "m", "notification_id": "daikin_cycle_ml_blueprint_t"}
    # no target, persistent off -> nothing, said so
    res = await bs.async_notify(hass, _Coord({"persistent_enabled": False}), {"message": "m"})
    assert res == {"sent": False, "target": None, "persistent": False, "reason": "no_target"}
    # forced persistent copy next to a sent message
    res = await bs.async_notify(hass, _Coord({"notify_service": "notify.x"}), {"message": "m", "persistent": True})
    await hass.async_block_till_done()
    assert res["sent"] and res["persistent"] and pn[-1].data["title"] == "Daikin Cycle ML"


async def test_blueprint_persistent_notifications_are_scoped(hass: HomeAssistant) -> None:
    created = async_mock_service(hass, "persistent_notification", "create")
    common = {"message": "Heating stopped", "title": "Heating", "category": "stopped"}
    for entry, owner in (("unit-a", "automation.a"), ("unit-b", "automation.a"),
                         ("unit-a", "automation.b"), ("unit-a", "automation.a")):
        await bs.async_notify(hass, None, {**common, "entry_id": entry, "automation": owner})
    await hass.async_block_till_done()
    cards = [call.data["notification_id"] for call in created]
    assert len(set(cards)) == 3 and cards[0] == cards[3]
    assert all(call.data["title"] == "Heating" for call in created)
    assert all("unit-a" not in card and "automation.a" not in card for card in cards)


async def test_notify_respects_quiet_hours(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    opts = {"notify_service": "notify.x", "quiet_hours_enabled": True,
            "quiet_hours_start": "00:00", "quiet_hours_end": "23:59"}
    monkeypatch.setattr(bs.time, "time", lambda: 1_798_027_200.0)  # 12:00 UTC
    c = _Coord(opts)
    assert (await bs.async_notify(hass, c, {"message": "m"}))["reason"] == "quiet_hours" and not c.sent
    assert (await bs.async_notify(hass, c, {"message": "m", "respect_quiet_hours": False}))["sent"]
    assert bs._quiet_now({}, time.time()) is False


async def test_notify_service_on_a_real_entry(hass: HomeAssistant) -> None:
    await _setup(hass, {"compressor_rps_threshold": 3, "persistent_enabled": True})
    pn = async_mock_service(hass, "persistent_notification", "create")
    res = await hass.services.async_call(DOMAIN, "notify", {"message": "hello", "title": "Blueprint"},
                                         blocking=True, return_response=True)
    await hass.async_block_till_done()
    assert res == {"sent": False, "target": None, "persistent": True, "reason": None}
    assert pn[-1].data["message"] == "hello"


async def test_blueprint_detection_template_finds_the_real_sensor(hass: HomeAssistant) -> None:
    """The template every blueprint uses to find Daikin Cycle ML, on a real setup."""
    from homeassistant.helpers.template import Template
    entry = await _setup(hass)
    root = Path(__file__).parents[1] / "blueprints"
    for path in root.glob("*/daikin_cycle_ml/*.yaml"):
        text = path.read_text()
        start = text.index("{{ states.sensor | selectattr('attributes.entity_map'")
        expr = text[start:text.index("}}", start) + 2]
        found = Template(expr.replace("\n", " "), hass).async_render(parse_result=False)
        assert found == _cycle_state(hass, entry), path.name
        attr = Template("{{ (state_attr('%s', 'entity_map') or {}).get('sensor', {}).get('heating_curve_advice') }}"
                        % found, hass).async_render(parse_result=False)
        assert attr.startswith("sensor."), path.name


@pytest.mark.parametrize(("language", "expected_title", "expected_room"), [
    ("en", "Heating paused", "Indoor: 20.5 °C"),
    ("nl", "Verwarming gepauzeerd", "Binnen: 20,5 °C"),
    ("fr", "Chauffage en pause", "Intérieur: 20,5 °C"),
    ("it", "Riscaldamento in pausa", "Interno: 20,5 °C"),
])
async def test_localized_room_notice_through_service(
    hass: HomeAssistant, language: str, expected_title: str, expected_room: str,
) -> None:
    await _setup(hass, {"compressor_rps_threshold": 3, "notification_language": language})
    created = async_mock_service(hass, "persistent_notification", "create")
    hass.states.async_set("automation.room", "on", {"friendly_name": "Living room"})
    payload = {
        "title": "Heating paused", "message": "Indoor: 20.5 °C", "automation": "automation.room",
        "category": "heating_paused", "localize_blueprint": True,
        "notice_readings": {"room": 20.5, "target": 20.0, "outdoor": None, "cause": "warm_room"},
    }
    await hass.services.async_call(DOMAIN, "notify", payload, blocking=True)
    await hass.async_block_till_done()
    assert expected_title in created[-1].data["title"]
    assert expected_room in created[-1].data["message"]
    assert "automation.room" not in created[-1].data["message"]
    if language != "en":
        assert "Living room" in created[-1].data["message"]
    assert "None" not in created[-1].data["message"]
    await hass.services.async_call(DOMAIN, "notify", {
        **payload, "title": "My message", "message": "Keep me 20.5", "localize_blueprint": False,
    }, blocking=True)
    await hass.async_block_till_done()
    assert created[-1].data["title"] == "My message" and created[-1].data["message"] == "Keep me 20.5"


async def test_notice_auto_locale_and_unstructured_body_fallback(hass: HomeAssistant) -> None:
    await _setup(hass, {"compressor_rps_threshold": 3, "notification_language": "auto"})
    hass.config.language = "fr"
    created = async_mock_service(hass, "persistent_notification", "create")
    await hass.services.async_call(DOMAIN, "notify", {
        "title": "Curve sent", "message": "Cold point: -10 °C → 36 °C",
        "category": "heating_curve_sent", "localize_blueprint": True,
    }, blocking=True)
    await hass.async_block_till_done()
    assert created[-1].data["title"] == "Daikin Cycle ML · Courbe de chauffe envoyée"
    assert created[-1].data["message"] == "Cold point: -10 °C → 36 °C"


def test_localized_room_resume_has_owner_and_no_savings_claim() -> None:
    from custom_components.daikin_cycle_ml.blueprint_notice_text import localized_notice

    _, body = localized_notice({
        "automation": "automation.room", "category": "heating_resumed", "localize_blueprint": True,
        "notice_readings": {"owner": "Living room", "outdoor": -0.5, "cause": "frost", "room": False},
    }, "fr", "Heating resumed", "Original")
    assert "Automatisation: Living room" in body
    assert "Extérieur: -0,5 °C" in body
    assert "protection antigel" in body
    assert "Économies" not in body and "Intérieur" not in body


def test_official_notice_body_catalog_has_locale_parity() -> None:
    from custom_components.daikin_cycle_ml import blueprint_notice_text as notice

    assert notice._DETAIL.keys() == notice._BLUEPRINTS.keys()
    for category in notice._DETAIL:
        for locale in ("nl", "fr", "it"):
            title, message = notice.localized_notice({
                "category": category, "localize_blueprint": True,
                "notice_readings": {"owner": "Living room"},
            }, locale, "English fallback", "Untranslated fallback")
            assert title != "English fallback"
            assert message != "Untranslated fallback" and "Living room" in message


def test_localized_release_values_and_curve_risk_are_preserved() -> None:
    from datetime import UTC, datetime, timedelta, timezone

    from custom_components.daikin_cycle_ml.blueprint_notice_text import localized_notice

    def render(category, fields):
        return localized_notice({
            "category": category, "localize_blueprint": True, "notice_readings": fields,
        }, "nl", "Title", "Fallback", zone=timezone(timedelta(hours=1)))[1]

    assert "68,5 °F" in render("solar_boost_ended", {"restored": 68.5, "unit": "°F", "reason": "the grid delivers"})
    assert "De woning neemt stroom af" in render("solar_boost_ended", {"restored": "off", "reason": "the grid delivers"})
    assert "Herstelde waarde: uit" in render("hot_water_boost_ended", {"restored": "off", "reason": "window over"})
    when = datetime(2026, 12, 15, 8, 30, tzinfo=UTC).timestamp()
    assert "Begin: 09:30" in render("price_shift", {"start": when})
    assert "Begin: 09:30" in render("good_moment_for_hot_water", {"start": "09:30"})
    assert "Begin:" not in render("price_shift", {"start": "automation.room"})
    note = render("heating_curve_sent", {"cold_out": -8, "cold_water": 35, "offset_reset": True})
    assert "niet door de warmtepomp bevestigd" in note and "35 °C" in note and "0 K" in note
    assert "meer dan 50" in render("curve_sync_refused", {"problem": "budget", "writes": 30})


def test_localized_room_notice_does_not_repeat_owner_id() -> None:
    from custom_components.daikin_cycle_ml.blueprint_notice_text import localized_notice

    _, body = localized_notice({
        "automation": "automation.room", "category": "heating_resumed", "localize_blueprint": True,
        "notice_readings": {"owner": "automation.room", "cause": "cold_room"},
    }, "it", "Heating resumed", "Original")
    assert "automation.room" not in body
    assert "più fredda" in body


def test_persistent_warning_locales() -> None:
    from custom_components.daikin_cycle_ml.blueprint_notice_text import persistent_warnings

    expected = {"trim_fixed_water", "trim_thermostat", "learning_unverified"}
    for language in ("nl", "fr", "it"):
        cards = persistent_warnings(language)
        assert cards.keys() == expected
        assert all(title and message for title, message in cards.values())
    assert persistent_warnings("en") == {}


async def test_localized_notice_skips_missing_friendly_name(hass: HomeAssistant) -> None:
    await _setup(hass, {"compressor_rps_threshold": 3, "notification_language": "nl"})
    created = async_mock_service(hass, "persistent_notification", "create")
    hass.states.async_set("automation.room", "on")
    await hass.services.async_call(DOMAIN, "notify", {
        "title": "Heating resumed", "message": "Heating resumed", "automation": "automation.room",
        "category": "heating_resumed", "localize_blueprint": True,
        "notice_readings": {"room": 18.5, "cause": "cold_room"},
    }, blocking=True)
    await hass.async_block_till_done()
    [notice] = created
    assert "Binnen: 18,5 °C" in notice.data["message"]
    assert "automation.room" not in notice.data["message"]
