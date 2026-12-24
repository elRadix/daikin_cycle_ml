"""Findings of the live control test on an EPRA12EAV3 (#1561)."""
import json
from pathlib import Path

import pytest

from custom_components.daikin_cycle_ml import native_p1p2, native_routes
from custom_components.daikin_cycle_ml.native_pairing import review_candidates
from custom_components.daikin_cycle_ml.native_profiles import HOT
from custom_components.daikin_cycle_ml.native_provider import Blocked
from custom_components.daikin_cycle_ml.native_routes import route_reason
from tests.test_1338_native_pairing import _esp
from tests.test_1461_p1p2_review import site
from tests.test_1463_route_fallback import item, review, select
from tests.test_1508_routing import tank

ROOT = Path(native_p1p2.__file__).parent
# The unit's own values on 2026-12-23: 7.371 °C outside, ESPAltherma read 53.7 °C.
CURVE = {"B_A47_DHW_WD_Curve_High_Amb_Setpoint": "51", "C_A47_DHW_WD_Curve_Low_Amb_Setpoint": "60",
         "D_A47_DHW_WD_Curve_High_Amb": "15", "E_A47_DHW_WD_Curve_Low_Amb": "-10"}


def curve(s, outdoor="7.371", actual="53.7"):
    fields = s.device("fixture_FieldSettings")
    out = {key: s.role(fields, "sensor", f"P1P2MQTT_fixture_FF_0_0{key}_F", "field_" + key.lower(), value)
           for key, value in CURVE.items()}
    out["outdoor"] = s.role(s.device("fixture_Sensors"), "sensor", "P1P2MQTT_fixture_T1_Temperature_Outside_1",
                            "outside", outdoor)
    out["actual"] = s.role(s.device("esp"), "sensor", "espaltherma_dhw_setpoint", "esp_tank_setpoint", actual)
    return out


async def test_weather_dependent_tank_leaves_the_fixed_target_alone(hass):
    s = site(hass)
    pick = tank(s)
    await review(hass, s, pick)
    _, esp = _esp(hass)
    hass.states.async_set(esp["target"], "47", {"ram_only": True})
    await review(hass, s, esp)
    copy = item(s, HOT, strategy="extra", peak_limit_kw=0, min_write_budget=10, boost_k=5)
    fixed = select(hass, s, copy)
    assert fixed.backend == "p1p2" and route_reason(hass, fixed, copy) == ""
    seen = curve(s)
    assert route_reason(hass, fixed, copy) == "tank_weather_dependent"
    assert select(hass, s, copy).backend == "espaltherma_v2"        # the next controller takes over
    row, = review_candidates(hass, s.entry, "p1p2-hot_water_target")
    assert row["reason"] == "weather" and not row["selectable"]
    # A mandate that already owns the route keeps it, so it can still return.
    assert select(hass, s, copy, pinned=fixed.binding) == fixed
    # The curve passes a whole degree: that says nothing about a fixed target.
    hass.states.async_set(seen["outdoor"], "9.444")
    hass.states.async_set(seen["actual"], "53.0")
    assert route_reason(hass, fixed, copy) == "tank_weather_dependent"
    # Set to a fixed target at the unit: DCM may use it again.
    hass.states.async_set(seen["actual"], "48")
    assert route_reason(hass, fixed, copy) == ""


@pytest.mark.parametrize("actual,change", [
    ("55.0", {}), ("48.7", {}), ("unknown", {}), ("nan", {}),
    ("53.7", {"outdoor": "unavailable"}), ("53.7", {"D_A47_DHW_WD_Curve_High_Amb": "-10"}),
])
async def test_no_proof_keeps_the_fixed_target(hass, actual, change):
    """The curve settings exist on every unit, also when the target is fixed."""
    s = site(hass)
    pick = tank(s)
    seen = curve(s, actual=actual)
    for key, value in change.items():
        hass.states.async_set(seen[key], value)
    assert native_p1p2.tank_on_curve(hass, s.entry, pick["target"]) is False


@pytest.mark.parametrize("outdoor,actual", [("20", "51.2"), ("-15", "59.8")])
async def test_curve_is_flat_outside_its_range(hass, outdoor, actual):
    s = site(hass)
    pick = tank(s)
    curve(s, outdoor=outdoor, actual=actual)
    assert native_p1p2.tank_on_curve(hass, s.entry, pick["target"]) is True


async def test_main_source_attribute_and_other_controls(hass):
    s = site(hass)
    pick = tank(s)
    curve(s, actual="unknown")
    source = {**s.entry.data, **s.entry.options}["source_sensor"]
    old = hass.states.get(source)
    hass.states.async_set(source, "on", {**(old.attributes if old else {}), "DHW setpoint": 53.7})
    assert native_p1p2.tank_on_curve(hass, s.entry, pick["target"]) is True
    assert native_p1p2.tank_on_curve(hass, s.entry, s.target) is False
    assert native_p1p2.tank_on_curve(hass, s.entry, "climate.missing") is False


@pytest.mark.parametrize("selectable,reason", [(True, "review_required"), (False, "device_mismatch")])
async def test_never_connected_is_not_called_a_changed_device(hass, monkeypatch, selectable, reason):
    s = site(hass)

    def other_device(*args, **kwargs):
        raise Blocked("device_mismatch")

    monkeypatch.setattr(native_routes, "_bind", other_device)
    monkeypatch.setattr("custom_components.daikin_cycle_ml.native_pairing.review_candidates",
                        lambda *args: [{"selectable": selectable}])
    with pytest.raises(Blocked, match=reason):
        select(hass, s, item(s, HOT, strategy="extra"))


def test_every_language_explains_both_reasons():
    card = (ROOT / "frontend/dcm-planner-control.js").read_text(encoding="utf-8")
    assert 'review_required:"connect"' in card and 'tank_weather_dependent:"weather"' in card
    assert card.count('"connect": "') == card.count('"weather": "') == 6
    for path in (ROOT / "translations").glob("*.json"):
        text = path.read_text(encoding="utf-8")
        assert '"route_weather"' in text, path.name
        step = json.loads(text)["options"]["step"]
        assert step["controllers"]["menu_options"]["native_pairing"] in card
