"""#1614: which temperature the tank is heated to, who decides that, and which control may change it."""
from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import dhw_target, native_p1p2, native_pairing
from custom_components.daikin_cycle_ml import dhw_usage as du
from custom_components.daikin_cycle_ml.engine import dhw_comfort as comfort
from custom_components.daikin_cycle_ml.native_profiles import HOT
from custom_components.daikin_cycle_ml.native_provider import Blocked

TANK = "sensor.espaltherma_dhw_tank_temp_r5t"
OWN = dict(min=45, max=60, step=1, unit_of_measurement="°C", effective=53, ceiling=61, curve_low=60, saved=-1,
           curve_orig_hi=-1, curve_orig_lo=-1, restoring=False, ram_only=False, held=-1)


@pytest.fixture
def heat_pump(hass: Any) -> Any:
    entry = MockConfigEntry(domain="mqtt")
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mqtt", "esp")}).id

    def add(domain: str, name: str, state: str = "", owner: str | None = device, **attrs: Any) -> str:
        # ESPAltherma's own ids (include/topics.h): number.x_hot_water_target has the unique id x_dhw_target
        entity = registry.async_get_or_create(domain, "mqtt", name.replace("hot_water_target", "dhw_target"), suggested_object_id=name, device_id=owner,
                                              config_entry=entry).entity_id
        hass.states.async_set(entity, state, attrs)
        return entity

    add("sensor", TANK.split(".")[1], "45")
    coordinator = NS(entry=MockConfigEntry(domain="daikin_cycle_ml"), control=None)

    def facts(target: float | None = 58.0, source: str | None = "espaltherma", tank: str | None = TANK) -> Any:
        return dhw_target.facts(hass, coordinator, target_c=target, source=source, tank=tank)

    def another(name: str) -> str:
        return dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("mqtt", name)}).id

    return NS(add=add, facts=facts, another=another, coordinator=coordinator, hass=hass)


def test_the_units_own_curve(heat_pump: Any) -> None:
    number = heat_pump.add("number", "espaltherma_hot_water_target", "58", **OWN)
    assert heat_pump.facts() == dict(target_c=58.0, route="espaltherma", entity=number, by="curve", curve=[58.0, 60.0],
                                     restore=None, reason=None, min=45, max=60, step=1, saved=True)
    heat_pump.add("number", "espaltherma_hot_water_target", "58", **{**OWN, "curve_low": None})
    assert heat_pump.facts()["curve"] is None


def test_a_target_set_by_hand_can_go_back(heat_pump: Any) -> None:
    heat_pump.add("number", "espaltherma_hot_water_target", "55", **{**OWN, "curve_orig_hi": 58, "curve_orig_lo": 60, "ram_only": True})
    got = heat_pump.facts(55.0)
    assert (got["by"], got["restore"], got["saved"]) == ("set", None, False)
    button = heat_pump.add("button", "espaltherma_hot_water_target_restore", "unknown")
    assert heat_pump.facts(55.0)["restore"] == button
    heat_pump.add("number", "espaltherma_hot_water_target", "55", **{**OWN, "restoring": True})
    assert heat_pump.facts(55.0)["reason"] == "restoring"


@pytest.mark.parametrize(("action", "smart"), [
    (None, False), ({"via": "onecta", "returning": False, "confirmed_at": 1.0}, False),
    ({"via": "espaltherma_v2", "returning": False, "confirmed_at": None}, True),
    ({"via": "espaltherma_v2", "returning": True, "confirmed_at": None}, True),
    ({"via": "espaltherma_v2", "returning": True, "confirmed_at": 2.0}, False),
])
def test_smart_hot_water_keeps_its_own_target(heat_pump: Any, action: Any, smart: bool) -> None:
    heat_pump.add("number", "espaltherma_hot_water_target", "58", **OWN)
    heat_pump.coordinator.control = NS(native=NS(notifications=NS(actions={HOT: action} if action else {})))
    assert (heat_pump.facts()["reason"] == "smart") is smart


def test_without_a_control_the_target_is_only_shown(heat_pump: Any) -> None:
    got = heat_pump.facts()
    assert got["target_c"] == 58 and got["entity"] is None and got["reason"] == "no_control"
    assert heat_pump.facts(52.0, "observed") is None and heat_pump.facts(None, None) is None     # a guess is no target
    heat_pump.add("number", "espaltherma_hot_water_target", "unavailable")
    assert heat_pump.facts()["entity"] is None
    heat_pump.add("number", "espaltherma_hot_water_target", "130", **{**OWN, "unit_of_measurement": "°F"})
    assert heat_pump.facts()["entity"] is None


def test_two_heat_pumps_are_never_mixed(heat_pump: Any) -> None:
    other = heat_pump.another("other")
    theirs = heat_pump.add("number", "other_hot_water_target", "50", other, **OWN)
    got = heat_pump.facts()                      # the only number there is, but of another heat pump
    assert (got["entity"], got["reason"], got["target_c"]) == (None, "not_linked", 58.0)
    mine = heat_pump.add("number", "espaltherma_hot_water_target", "58", **OWN)
    assert heat_pump.facts()["entity"] == mine
    er.async_get(heat_pump.hass).async_update_entity(mine, disabled_by=er.RegistryEntryDisabler.USER)
    assert heat_pump.facts()["entity"] is None and theirs != mine        # never the other one instead
    er.async_get(heat_pump.hass).async_update_entity(mine, disabled_by=None)
    heat_pump.add("number", "second_hot_water_target", "50", **OWN)
    assert heat_pump.facts()["entity"] is None and heat_pump.facts(tank=None)["entity"] is None


def test_onecta_and_p1p2_count_once_the_user_linked_them(heat_pump: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    hass, registry = heat_pump.hass, er.async_get(heat_pump.hass)
    cloud = MockConfigEntry(domain="daikin_onecta")
    cloud.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=cloud.entry_id, identifiers={("daikin_onecta", "cloud")}).id
    tank = registry.async_get_or_create("water_heater", "daikin_onecta", "tank", suggested_object_id="altherma",
                                        device_id=device, config_entry=cloud).entity_id
    hass.states.async_set(tank, "heat_pump", dict(min_temp=30, max_temp=60, temperature=52, target_temp_step=.5))
    linked = [tank]
    monkeypatch.setattr(dhw_target, "paired_targets", lambda *_: linked if linked[0] else [])
    linked[0] = ""
    assert heat_pump.facts(None, None) is None and heat_pump.facts()["reason"] == "not_linked"
    linked[0] = tank
    got = heat_pump.facts(None, None)
    assert (got["entity"], got["target_c"], got["by"], got["step"]) == (tank, 52, "set", 1)
    hass.states.async_set(tank, "performance", dict(min_temp=-127, max_temp=127, temperature=58))
    assert heat_pump.facts()["entity"] is None          # weather dependent: the unit decides
    hass.states.async_set(tank, "heat_pump", dict(min_temp=30, max_temp=60, temperature=52))
    owner = registry.async_get(TANK).config_entry_id
    mqtt = hass.config_entries.async_get_entry(owner)
    assert mqtt is not None
    def device(name: str) -> str:
        return dr.async_get(hass).async_get_or_create(
            config_entry_id=owner, identifiers={("mqtt", name)}, model="P1P2MQTT_bridge").id
    dhw, heating = device("bridge0_house_DHW"), device("bridge0_house_LWT")
    bridge = heat_pump.add("climate", "P1P2MQTT_bridge0_house_S0_DHW_Setpoint_0", "heat", dhw,
                           min_temp=30, max_temp=60, temperature=50)
    offset = heat_pump.add("climate", "P1P2MQTT_bridge0_house_LWT_Heating", "heat", heating)
    foreign = heat_pump.add("climate", "P1P2MQTT_bridge0_S0_DHW_Setpoint_0", "heat", device("bridge0_DHW"),
                            min_temp=30, max_temp=60, temperature=49)
    curve = [True]
    monkeypatch.setattr(native_p1p2, "tank_on_curve", lambda *_: curve[0])
    assert heat_pump.facts()["route"] == "onecta"
    linked.append(offset)
    assert heat_pump.facts()["route"] == "onecta"
    curve[0] = False
    assert heat_pump.facts()["entity"] == bridge
    hass.states.async_set(bridge, "unavailable")
    assert heat_pump.facts()["entity"] != foreign
    assert heat_pump.facts()["entity"] == tank



def test_only_an_unchanged_link_counts(hass: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = MockConfigEntry(domain="daikin_cycle_ml")
    assert native_pairing.paired_targets(hass, entry) == []
    review = native_pairing._review(hass)
    review.saved = {entry.entry_id: {k: {"backend": k, "operation": o, "target": f"x.{k}"} for k, o in (
        ("p1p2", "heating_offset"), ("onecta", "hot_water_schedule"), ("espaltherma_v2", "hot_water_target"))}}

    def alternate(_hass: Any, _entry: Any, backend: str, _operation: str, live: bool) -> Any:
        assert live is False
        if backend == "onecta":
            raise Blocked("review_required")
        return None

    monkeypatch.setattr(native_pairing, "reviewed_alternate", alternate)
    monkeypatch.setattr(native_pairing, "reviewed_p1p2", lambda *_: object())
    assert native_pairing.paired_targets(hass, entry) == ["x.p1p2"]


@pytest.mark.parametrize(("layout", "reading", "expected"), [
    (True, {"temp_c": 46.3, "reported_ts": 990.0}, 46.3), (False, {"temp_c": 46.3, "reported_ts": 990.0}, None),
    (True, {"temp_c": 46.3, "reported_ts": 1000.0 - comfort.FRESH_S - 1}, None), (True, {"temp_c": 46.3, "reported_ts": None}, None),
    (True, None, None),
])
def test_the_upper_probe_counts_only_when_its_place_is_known(monkeypatch: pytest.MonkeyPatch, layout: bool, reading: Any, expected: Any) -> None:
    monkeypatch.setattr(du, "documented_layout", lambda *_: layout)
    monkeypatch.setattr(du, "companion", lambda *_: reading)
    usage = du.DhwUsage(None, NS())             # type: ignore[arg-type]
    assert usage._upper_probe(1000.0, TANK) == expected and usage._upper_probe(1000.0, None) is None



def test_hygiene_fields_use_only_the_paired_bridge(heat_pump: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    hass = heat_pump.hass
    registry = er.async_get(hass)
    owner = registry.async_get(TANK).config_entry_id
    mqtt = hass.config_entries.async_get_entry(owner)
    assert mqtt is not None
    paired = []
    monkeypatch.setattr(dhw_target, "paired_targets", lambda *_: paired)

    def bridge(name: str, day: int) -> tuple[str, str]:
        lwt = dr.async_get(hass).async_get_or_create(
            config_entry_id=owner, identifiers={("mqtt", name + "_LWT")}, model="P1P2MQTT_bridge")
        ff = dr.async_get(hass).async_get_or_create(
            config_entry_id=owner, identifiers={("mqtt", name + "_FieldSettings")}, model="P1P2MQTT_bridge")
        target = registry.async_get_or_create(
            "climate", "mqtt", f"P1P2MQTT_{name}_LWT_Heating",
            device_id=lwt.id, config_entry=mqtt).entity_id
        for code, value in zip(dhw_target.DISINFECTION_FIELDS, (day, 1, 11, 60, 40), strict=True):
            suffix = dhw_target.DISINFECTION_FIELDS[code]
            field = registry.async_get_or_create(
                "sensor", "mqtt", f"P1P2MQTT_{name}_FF_{code.replace('-', '_')}_{suffix}_F",
                device_id=ff.id, config_entry=mqtt).entity_id
            hass.states.async_set(field, str(value))
            if code == "2-04":
                duration = field
        return target, duration

    mine, duration = bridge("bridge0_house", 7)
    other, _ = bridge("bridge0", 3)
    def read() -> dict[str, dict[str, Any]]:
        return dhw_target.hygiene_fields(hass, heat_pump.coordinator, TANK)
    assert dhw_target.hygiene_fields(hass, NS(), TANK) == {}
    assert read() == {}
    paired.append(mine)
    fields = read()
    expected = {"2-00": 7, "2-01": 1, "2-02": 11, "2-03": 60, "2-04": 40}
    assert {k: v["value"] for k, v in fields.items()} == expected

    # A bridge target with no verified MQTT owner cannot identify its fields.
    registry.async_update_entity(mine, disabled_by=er.RegistryEntryDisabler.USER)
    assert read() == {}
    registry.async_update_entity(mine, disabled_by=None)
    assert read() == fields

    # A sibling field may be missing, disabled, stale, on the wrong device,
    # owned by another MQTT account, or non-finite. Never use its value.
    field_device = registry.async_get(duration).device_id
    assert field_device is not None
    without_duration = {k: v for k, v in fields.items() if k != "2-04"}
    for raw in ("unavailable", "NaN", "inf"):
        hass.states.async_set(duration, raw)
        assert read() == without_duration
    hass.states.async_remove(duration)
    assert read() == without_duration
    hass.states.async_set(duration, "40")
    registry.async_update_entity(duration, disabled_by=er.RegistryEntryDisabler.USER)
    assert read() == without_duration
    registry.async_update_entity(duration, disabled_by=None)
    registry.async_update_entity(duration, device_id=heat_pump.another("wrong_field_device"))
    assert read() == without_duration
    registry.async_update_entity(duration, device_id=field_device)
    foreign = MockConfigEntry(domain="mqtt")
    foreign.add_to_hass(hass)
    foreign_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=foreign.entry_id, identifiers={("mqtt", "foreign_FieldSettings")},
        model="P1P2MQTT_bridge")
    registry.async_update_entity(duration, device_id=foreign_device.id, config_entry_id=foreign.entry_id)
    assert read() == without_duration
    registry.async_update_entity(duration, device_id=field_device, config_entry_id=owner)
    hass.states.async_set(duration, "40")
    assert read() == fields
    # Fresh static installer fields: Sunday 11:00, 60°C, 40 min.
    # A previous natural hot observation is thermal evidence, not a command.
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from custom_components.daikin_cycle_ml.engine import dhw_schedule as dsch
    from custom_components.daikin_cycle_ml import native_tank_curve as tc
    from homeassistant.util import dt as dt_util
    zone = ZoneInfo("Europe/Brussels")
    dt_util.set_default_time_zone(zone)
    def stamp(day: str, clock: str) -> float:
        return datetime.fromisoformat(day + "T" + clock).replace(tzinfo=zone).timestamp()
    last_hot = stamp("2026-12-27", "12:51")
    now = stamp("2027-01-03", "08:00")
    first = stamp("2026-12-01", "00:00")
    tank_target = heat_pump.add("number", "espaltherma_hot_water_target", "58", **OWN)
    state = hass.states.get(tank_target)
    # Freeze the previously valid cache; mutate the actual registry states.
    coordinator = heat_pump.coordinator
    coordinator.hass = hass
    coordinator.dhw_tank = NS(tank_entity=lambda: TANK)
    coordinator.dhw_schedule = {"legionella": dsch.legionella(last_hot, first, now, read())}
    def gate(at: float) -> bool:
        return tc.hygiene(coordinator, state, at)
    # Otherwise-valid target is admitted outside, not inside, the actual
    # Sunday 10:00–13:40 protective window (one-hour candidate horizon).
    from dataclasses import replace
    from custom_components.daikin_cycle_ml.engine.native_control_admission_policy import GuardKind, GuardState, DecisionStatus
    from tests.test_1087_native_control_admission_policy import GUARDS, FACTS, ACT_FACTS, ACT_PROPOSAL, _decision
    def admission(at: float, permitted: bool) -> None:
        clear = gate(at)
        assert clear is permitted
        guards = tuple(replace(g, state=GuardState.PASS if clear else GuardState.BLOCK)
                       if g.kind is GuardKind.OEM_SAFETY else g for g in GUARDS)
        assert _decision(replace(FACTS, guards=guards)).status is (
            DecisionStatus.ASK_ELIGIBLE if permitted else DecisionStatus.DENIED)
        assert _decision(replace(ACT_FACTS, guards=guards), ACT_PROPOSAL, ACT_PROPOSAL).status is (
            DecisionStatus.ACT_ELIGIBLE if permitted else DecisionStatus.DENIED)
    admission(now, True)
    admission(stamp("2027-01-03", "10:00"), False)
    admission(stamp("2027-01-03", "13:40"), False)
    admission(stamp("2027-01-03", "13:41"), True)
    # HA-restored value is not a report by the actual bridge. It must not
    # authorize even the outside-window candidate until current facts arrive.
    hass.states.async_set(duration, "40", {"restored": True})
    admission(now, False)
    assert read() == without_duration
    for raw in ("unknown", "unavailable"):
        hass.states.async_set(duration, raw)
        assert not gate(now)
    hass.states.async_set(duration, "40")
    assert gate(now) and read() == fields
    registry.async_remove(duration)
    assert read() == without_duration
    assert not gate(now)
    paired.append(other)
    assert read() == {}
    paired.clear()
    assert read() == {}


def simulated_installer_fields(_hass, coordinator, _tank):
    from custom_components.daikin_cycle_ml.engine.dhw_schedule import LEGIONELLA_FIELDS
    timer = ((getattr(coordinator, "dhw_schedule", None) or {}).get("legionella") or {}).get("scheduled") or {}
    return {code: {"value": timer[name]} for code, name in LEGIONELLA_FIELDS.items() if name in timer}


def test_bridge_binding_rejects_non_stock_identifiers_and_foreign_rows(hass):
    owner = MockConfigEntry(domain="mqtt")
    owner.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=owner.entry_id,
        identifiers={("other", "foreign_LWT"), ("mqtt", "not-a-stock-role"), ("mqtt", "house_LWT")},
        model="P1P2MQTT_bridge")
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", "mqtt", "P1P2MQTT_foreign_LWT_Heating", config_entry=owner, device_id=device.id)
    assert dhw_target._bridge_bindings(hass, None, {device.id}) == set()
    registry.async_get_or_create("sensor", "mqtt", "P1P2MQTT_house_LWT_Heating", config_entry=owner, device_id=device.id)
    assert dhw_target._bridge_bindings(hass, None, {device.id}) == {("house", "house", owner.entry_id)}


@pytest.mark.parametrize("stem", ["bridge0", "HC"])
async def test_the_tank_and_its_fields_follow_the_bridge_of_the_source(hass: Any, stem: str) -> None:
    from tests.test_1072_discovery_names import broker_device, renamed, use

    s, registry = renamed(hass, stem), er.async_get(hass)
    limits = dict(min_temp=30, max_temp=60, target_temp_step=1, temperature=50, temperature_unit="°C")
    target = s.role(s.device(stem + "_DHW"), "climate", "P1P2MQTT_bridge0_S0_DHW_Setpoint_0", "tank", "heat", **limits)
    day = s.role(s.device(stem + "_FieldSettings"), "sensor",
                 f"P1P2MQTT_bridge0_FF_2_00_{dhw_target.DISINFECTION_FIELDS['2-00']}_F", "day", "7")
    coordinator = NS(entry=s.entry, control=None)

    def found() -> tuple[Any, list[str]]:
        facts = dhw_target.facts(hass, coordinator, target_c=50, source="p1p2", tank=None)
        return (facts or {})["entity"], list(dhw_target.hygiene_fields(hass, coordinator, None))

    assert found() == (target, ["2-00"])
    for entity, group, missing in ((target, "_DHW", (None, ["2-00"])), (day, "_FieldSettings", (target, []))):
        row = registry.async_get(entity)
        assert row is not None
        for change in (dict(device_id=s.device("other" + group).id), broker_device(hass, stem + group),
                       dict(new_unique_id=row.unique_id.replace("bridge0", "other"))):
            registry.async_update_entity(entity, **change)
            assert found() == missing, change
            registry.async_update_entity(entity, new_unique_id=row.unique_id) if "new_unique_id" in change else None
            registry.async_update_entity(entity, device_id=row.device_id, config_entry_id=row.config_entry_id)
    assert found() == (target, ["2-00"])
    if stem == "HC":                        # only the source proves a name that differs from the bridge
        use(hass, s, s.flow)
        assert found() == (None, [])
