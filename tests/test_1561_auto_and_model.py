"""#1561: DCM connects what is certain by itself and keeps functions off that the model cannot run."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.daikin_cycle_ml import native_autoconnect, native_routes, native_pairing, native_suitability
from custom_components.daikin_cycle_ml.native_profiles import CURVE, HOT, MILD, SCHEDULE
from tests import test_652_planner_card as card
from tests.test_1006_planner_control import CONTROL
from tests.test_1463_route_fallback import review
from tests.test_1474_control import blocked_case
from tests.test_1561_p1p2_only import bridge_only


def entry(model, tank=True):
    return SimpleNamespace(data={"model": model}, options={}, runtime_data=SimpleNamespace(dhw_present=tank))


@pytest.mark.parametrize(("model", "tank", "expected"), [
    ("epra12eav3", True, dict.fromkeys((CURVE, SCHEDULE), "all_electric")),
    ("epra12eav3", False, {**dict.fromkeys((CURVE, SCHEDULE), "all_electric"), HOT: "no_tank"}),
    ("custom", True, dict.fromkeys((CURVE, SCHEDULE), "model_unconfirmed")),
    (None, None, dict.fromkeys((CURVE, SCHEDULE), "model_unconfirmed")),
    ("evlq08cv3", True, {}),
    ("ejha04aav3", True, {}),
])
def test_reason_per_model(model, tank, expected):
    assert native_suitability.unsuitable(entry(model, tank)) == expected


@pytest.mark.parametrize(("model", "select", "stops"), [
    ("evlq08cv3", "select.quiet", False), ("ejha04aav3", "select.quiet", False),
    ("evlq08cv3", "", True),                                    # a hybrid with only Onecta
    ("epra12eav3", "select.quiet", True),
])
def test_how_the_mild_weather_guard_works_per_model(model, select, stops):
    item = SimpleNamespace(feature=MILD, instance="native.x", inputs=())
    cycle = SimpleNamespace(attributes={"controls": {"p1p2": {"quiet_mode": select}} if select else {}})
    assert native_routes._stops_heating(entry(model, True), item, cycle) is stops


def test_a_tank_control_counts_as_a_tank():
    item = entry("epra12eav3", False)
    assert HOT not in native_suitability.unsuitable(item, {"p1p2": {"dhw_boost": "switch.boost"}})
    assert HOT in native_suitability.unsuitable(item, {"p1p2": {"lwt_offset": "number.x"}, "bad": None})


def test_only_a_function_without_a_mandate_is_switched_off():
    rows = {name: dict(source="native", enrolled=name == MILD, effective="advise") for name in (CURVE, MILD, HOT)}
    rows[SCHEDULE] = dict(source="imported", enrolled=False, effective="advise")
    enabled = tuple(SimpleNamespace(feature=name) for name in rows)
    view, left = native_suitability.apply(dict.fromkeys((CURVE, MILD, SCHEDULE), "all_electric"),
                                          {"profiles": rows}, enabled)
    assert view["profiles"][CURVE] == dict(source="native", enrolled=False, effective="off", unsuitable="all_electric")
    assert [item.feature for item in left] == [MILD, HOT, SCHEDULE]


async def saved(hass, item):
    """The connections of this heat pump, by route."""
    return {f'{row["backend"]}-{row["operation"]}': row
            for row in (await native_pairing.administer(hass, item, "", {"action": "list"}))["routes"]}


def runtime(hass, s):
    return SimpleNamespace(hass=hass, entry=s.entry)


async def test_dcm_connects_what_is_certain_and_respects_the_user(hass):
    s = bridge_only(hass)
    run = runtime(hass, s)
    assert await native_autoconnect.connect(run)
    links = await saved(hass, s.entry)
    assert links["p1p2-space_heating"]["target"] == s.switch and links["p1p2-hot_water_boost"]["target"] == s.boost
    assert await native_autoconnect.connect(run) is False              # at most once per five minutes
    # A removed connection stays away, a connection made by the user is never replaced.
    await native_pairing.administer(hass, s.entry, "u", {"action": "remove", "backend": "p1p2",
                                                         "operation": "space_heating"})
    assert not await native_autoconnect.connect(runtime(hass, s))
    assert "p1p2-space_heating" not in await saved(hass, s.entry)
    await review(hass, s, s.space)
    assert "p1p2-space_heating" in await saved(hass, s.entry)


async def test_dcm_never_guesses(hass):
    s = bridge_only(hass)
    # A second bridge with the same control: only the user knows which one it is.
    s.role(s.device("other_Mode"), "switch", "P1P2MQTT_other_S0_Altherma_On_0", "other_on", "on")
    await native_autoconnect.connect(runtime(hass, s))
    links = await saved(hass, s.entry)
    assert "p1p2-space_heating" not in links and "p1p2-hot_water_boost" in links


async def test_a_second_heat_pump_leaves_the_choice_to_the_user(hass):
    s = bridge_only(hass)
    MockConfigEntry(domain="daikin_cycle_ml", entry_id="second").add_to_hass(hass)
    assert not await native_autoconnect.connect(runtime(hass, s))
    assert not await saved(hass, s.entry)


async def other_source(hass, monkeypatch, water):
    """DCM reads pump A. The only P1/P2 bridge is on pump B, with the same water setpoint."""
    s = bridge_only(hass)
    esp = s.device("ESPAltherma", "ESP32")
    s.bit = s.role(esp, "binary_sensor", "espaltherma_space_heating_operation_onoff", "space_bit", "on")
    s.own = s.role(esp, "sensor", "espaltherma_lw_setpoint", "own_setpoint", water, unit_of_measurement="°C")
    hass.config_entries.async_update_entry(s.entry, data=dict(source_sensor=s.own, model="epra12eav3"))
    s.coordinator.data.source_entity_ids = (s.own,)
    return s


@pytest.mark.parametrize("age", [0, 7200])
async def test_an_equal_setpoint_never_connects_another_heat_pump(hass, monkeypatch, freezer, age):
    s = await other_source(hass, monkeypatch, "31.0")
    freezer.tick(age)
    assert not await native_autoconnect.connect(runtime(hass, s))
    assert not await saved(hass, s.entry)


async def test_one_confirmation_connects_the_rest_of_that_bridge(hass, monkeypatch):
    s = await other_source(hass, monkeypatch, "45.0")                       # the value does not matter
    await review(hass, s, dict(s.space, feedback=s.bit))
    mine = (await saved(hass, s.entry))["p1p2-space_heating"]
    assert await native_autoconnect.connect(runtime(hass, s))
    links = await saved(hass, s.entry)
    assert links["p1p2-hot_water_boost"]["target"] == s.boost and links["p1p2-space_heating"] == mine
    # What DCM added itself is no evidence for anything else.
    data = {key: dict(link, auto=True) for key, link in links.items()}
    assert len(native_autoconnect.known_devices(hass, s.entry, data)) == 1


async def test_the_tank_of_a_confirmed_onecta_unit(hass):
    s = bridge_only(hass)
    devices, entry_id = dr.async_get(hass), s.mqtt.entry_id if hasattr(s, "mqtt") else s.entry.entry_id
    def add(name, parent=None):
        device = devices.async_get_or_create(config_entry_id=entry_id, identifiers={("daikin_onecta", name)})
        return devices.async_update_device(device.id, via_device_id=parent.id) if parent else device
    account = add("account")
    unit = add("unit", account)
    tank = add("tank", unit)
    other = add("other", account)
    related = native_autoconnect._related
    assert related(hass, tank.id, {unit.id}) and related(hass, unit.id, {tank.id})
    assert not related(hass, other.id, {unit.id}) and not related(hass, None, {unit.id})


def test_the_same_bridge_reads_only_the_single_owner(monkeypatch):
    """HA 2027.10 removes DeviceEntry.config_entries (#1713)."""
    class Device:
        via_device_id = None
        config_entries = property(lambda _: pytest.fail("deprecated DeviceEntry.config_entries"))

        def __init__(self, owner):
            self.config_entry_id = owner

    def older(*owners):
        return SimpleNamespace(via_device_id=None, config_entries=set(owners))

    rows = {"a": Device("mqtt"), "b": Device("mqtt"), "c": Device("other"), "d": Device(None), "e": Device(None),
            "f": older("mqtt", "x"), "g": older("mqtt"), "h": older()}
    monkeypatch.setattr(native_autoconnect.dr, "async_get", lambda _: SimpleNamespace(async_get=rows.get))
    monkeypatch.setattr(native_autoconnect, "discovery_stem", lambda *_: "P1P2/bridge0")
    pairs = {("a", "b"): True, ("a", "c"): False, ("d", "e"): False, ("f", "g"): True, ("f", "h"): False}
    for (one, other), same in pairs.items():
        assert native_autoconnect._related(None, one, {other}) is same, (one, other)


def test_the_card_says_why_a_function_is_off(monkeypatch):
    monkeypatch.setattr(card, "TABS", ("control",))
    reasons = {CURVE: "all_electric", SCHEDULE: "model_unconfirmed", HOT: "no_tank", MILD: "unknown_code"}
    cases = {}
    for lang in card.LANGS:
        case = blocked_case("unverified_source", lang)
        case["states"][CONTROL]["attributes"]["native_control"]["unsuitable_functions"] = reasons
        cases[lang] = case
    screens = card._node(cases)["cases"]
    texts = set()
    for lang in card.LANGS:
        html = screens[lang]["html"]["control"]
        assert "undefined" not in html and "unknown_code" not in html
        rows = {name: html.split(f'data-pc-feature="{name}"')[1].split("</li>")[0] for name in reasons}
        assert all("data-pc-unsuitable" in rows[name] and "pc-action" not in rows[name] for name in (SCHEDULE, CURVE, HOT))
        assert "data-pc-unsuitable" not in rows[MILD]
        texts.add(rows[CURVE])
    assert len(texts) == len(card.LANGS)


def test_which_heating_connection_the_guard_uses(monkeypatch):
    """Onecta first, then P1/P2. The reason of the last one tried is reported."""
    from custom_components.daikin_cycle_ml import native_pairing as pairing
    from custom_components.daikin_cycle_ml.native_provider import Blocked

    item = SimpleNamespace(feature=MILD, instance="native.x", inputs=())
    answers, reasons, offered = {}, {}, []

    def alternate(*args, **_):
        answer = answers.get(args[6])
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(native_routes, "_alternate", alternate)
    monkeypatch.setattr(native_routes, "route_reason", lambda _, route, item: reasons.get(route.binding, ""))
    monkeypatch.setattr(pairing, "review_candidates", lambda *_: [dict(selectable=True)] if offered else [])

    def pick(pinned=""):
        return native_routes._heating_stop(None, None, None, item, "", None, pinned)

    with pytest.raises(Blocked, match="missing_target"):            # nothing saved, nothing to connect
        pick()
    offered.append(1)
    with pytest.raises(Blocked, match="review_required"):           # it only has to be connected
        pick()
    cloud, bus = SimpleNamespace(binding="cloud", former=""), SimpleNamespace(binding="bus", former="")
    answers.update(onecta=Blocked("untrusted_feedback"), p1p2=bus)
    assert pick() is bus
    reasons["bus"] = "device_unavailable"
    with pytest.raises(Blocked, match="device_unavailable"):
        pick()
    answers["onecta"] = cloud
    assert pick() is cloud and pick("bus") is bus                   # a running change keeps its own route
    with pytest.raises(Blocked, match="binding_changed"):
        pick("gone")


def test_an_offset_function_can_be_connected_to_the_bridge(monkeypatch):
    from custom_components.daikin_cycle_ml import native_pairing as pairing
    from custom_components.daikin_cycle_ml.native_profiles import SUN

    monkeypatch.setattr(pairing, "review_candidates",
                        lambda _, __, route: [dict(selectable=route == "p1p2-heating_offset")])
    assert native_routes._connectable(None, None, SimpleNamespace(feature=SUN, inputs=()))
    assert not native_routes._connectable(None, None, SimpleNamespace(feature=SUN, inputs=(("backend", "onecta"),)))


def test_a_command_that_ended_without_an_answer_is_not_called_confirmed(monkeypatch):
    from custom_components.daikin_cycle_ml import native_self_check as check

    row = SimpleNamespace(unique_id="P1P2MQTT_x_S1_Valve_Zone_Main_1", platform="mqtt")
    monkeypatch.setattr(check.er, "async_get", lambda _: SimpleNamespace(async_get=lambda _: row))
    change = dict(sent=100, waiting=False, returning=False, confirmed_at=50)
    routes = {MILD: SimpleNamespace(sensors=("binary_sensor.valve",))}
    assert check.feedback(None, routes, {MILD: change}) == {}
    assert check.feedback(None, routes, {MILD: dict(change, confirmed_at=102)})[MILD] == dict(
        state="confirmed", by="p1p2", seconds=2)


async def test_a_control_refused_at_the_last_check_is_left_out(hass, monkeypatch):
    """What looked usable in the preview can still be refused right before saving."""
    s = bridge_only(hass)
    choose, check, picked = native_autoconnect._only, native_pairing._check_owner, []

    def only(hass, entry, route, known):
        pick = choose(hass, entry, route, known)
        picked.append(route)
        return pick

    def owner(*args):
        if picked[-1:] == ["p1p2-space_heating"] and args[2]["operation"] == "space_heating":
            raise native_pairing.Blocked("another_installation_uses_route")
        return check(*args)

    monkeypatch.setattr(native_autoconnect, "_only", only)
    monkeypatch.setattr(native_pairing, "_check_owner", owner)
    assert await native_autoconnect.connect(runtime(hass, s))
    links = await saved(hass, s.entry)
    assert "p1p2-space_heating" not in links and "p1p2-hot_water_boost" in links
