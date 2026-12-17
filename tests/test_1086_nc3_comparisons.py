"""Cross-check read-only policy results with separately loaded HA automations."""
from dataclasses import replace
from pathlib import Path
import time

import pytest

from custom_components.daikin_cycle_ml.engine.native_feature_advice import Opportunity, comparison, learning_changes
from custom_components.daikin_cycle_ml.engine.native_feature_inventory import inventory
from tests import test_574_blueprints as bp
from tests import test_641_solar_boost_bp as sun
from tests import test_642_smart_hot_water_bp as water
from tests import test_643_preheat_bp as price
from tests.test_1086_nc4_plan import FRAME, HEAT, SOLAR, WATER, copy


def slot(kind):
    return Opportunity("onecta", "offset", 0, -10, 10, 0, 3600, kind, True, True,
                       battery_ready=True, spare_kwh=4.2, demand_kwh=1.5, heat_kwh=6, extra_k=.6)


@bp.HASS
@pytest.mark.parametrize("kind", ["coast", "preheat", "solar", "boost"])
@pytest.mark.parametrize("edge", [False, True])
async def test_numeric_comparison(hass, tmp_path, freezer, kind, edge):
    freezer.move_to("2026-12-14T12:01:30+00:00")
    now = time.time()
    data = replace(slot(kind), start=now-60, end=now+3600)
    inputs = {"run_mode": "act"}
    if kind == "boost":
        module = water
        inputs["strategy"] = "extra"
        target = water.ESP["entity_id"]
        controls = {"espaltherma_v2": {"dhw_target": target}}
        flags = water._plan()
        data = replace(data, backend="espaltherma_v2", role="target", minimum=30, maximum=60,
                       current=59 if edge else 51, tank_c=40, ram_only=True)
    else:
        module = sun if kind == "solar" else price
        target = price.OFFSET
        controls = {"onecta": {"lwt_offset": target}}
        flags = sun._solar() if kind == "solar" else price._shift(kind)
        if edge:
            data = replace(data, current=-9 if kind == "coast" else 9)
    hass.states.async_set(target, str(data.current), {"min": data.minimum, "max": data.maximum})
    await module._ctrl(hass)
    calls = await bp._setup(hass, tmp_path, module.BP, inputs, module._attrs(controls, flags))
    try:
        await bp._run(hass)
        item = copy(Path(module.BP).stem, **inputs)
        live = replace(FRAME, observed=now, room_c=20 if kind == "solar" else 20.5)
        value = comparison(live, item, data, now)
        assert item.effective == "off" and value is not None
        assert [c.data["value"] for c in calls["number.set_value"]] == [value]
        assert comparison(replace(live, manual=True), item, data, now) is None
        assert comparison(live, item, replace(data, end=now), now) is None
    finally:
        await bp._stop(hass)


def test_constraints():
    solar = slot("solar")
    for patch in (dict(peak_clear=False), dict(battery_ready=False), dict(spare_kwh=1),
                  dict(demand_kwh=.001), dict(backend="espaltherma_v1"), dict(verified=False),
                  dict(minimum=1), dict(extra_k=float("nan")), dict(backend="p1p2", bridge_budget=10)):
        assert comparison(FRAME, SOLAR, replace(solar, **patch), 0) is None
    assert comparison(FRAME, SOLAR, replace(solar, backend="p1p2", bridge_budget=11), 0) == 2
    assert comparison(FRAME, HEAT, replace(slot("preheat"), solar_active=True), 0) is None
    assert comparison(replace(FRAME, room_c=23), HEAT, slot("preheat"), 0) is None
    assert comparison(replace(FRAME, room_c=19), HEAT, slot("coast"), 0) is None
    assert comparison(FRAME, WATER, slot("boost"), 0) is None
    assert comparison(FRAME, copy("smart_hot_water", strategy="extra"),
                      replace(slot("boost"), backend="espaltherma_v2", role="target", ram_only=True,
                              current=51, maximum=60, tank_c=51), 0) is None


def test_learning_ownership():
    name = "learning_phase_guard.yaml"
    targets = ["automation.a", "automation.b"]
    item = inventory("one", "automation.guard", "daikin_cycle_ml/"+name, (bp.BP_DIR/name).read_bytes(),
                     True, {"automations": targets})
    item = item.associate("one", "main", frozenset(("automations", name) for name in targets))
    context = dict(running=frozenset({"automation.a", "automation.other"}),
                   paused_here=frozenset({"automation.b", "automation.foreign"}), settled=True)
    assert learning_changes(replace(FRAME, learning=True), item, 0, **context) == ("automation.a",)
    assert learning_changes(FRAME, item, 0, **context) == ("automation.b",)
    assert not learning_changes(FRAME, item, 0, **(context | {"settled": False}))
    assert not learning_changes(replace(FRAME, manual=True), item, 0, **context)


@bp.HASS
@pytest.mark.parametrize("kind", ["coast", "preheat", "solar"])
async def test_thermostat_comparison(hass, tmp_path, freezer, kind):
    freezer.move_to("2026-12-14T12:01:30+00:00")
    module = sun if kind == "solar" else price
    flags = sun._solar(extra_k=.4) if kind == "solar" else price._shift(kind)
    inputs = {"method": "room", "run_mode": "act"}
    hass.states.async_set(module.ROOM, "heat", {"temperature": 20.5, "temperature_unit": "°C"})
    await module._ctrl(hass)
    attrs = module._attrs({"onecta": {"room_climate": module.ROOM}}, flags, room_c=20.5)
    calls = await bp._setup(hass, tmp_path, module.BP, inputs, attrs)
    try:
        await bp._run(hass)
        item = copy(Path(module.BP).stem, **inputs)
        data = replace(slot(kind), role="room", current=20.5, minimum=15, maximum=28, extra_k=.4)
        value = comparison(replace(FRAME, room_c=20.5), item, data, 0)
        assert [c.data["temperature"] for c in calls["climate.set_temperature"]] == [value]
        assert value == {"coast": 20, "preheat": 21.5, "solar": 21}[kind]
    finally:
        await bp._stop(hass)
