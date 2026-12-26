"""HA configuration, import, independent advice and recovery without device calls."""
import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from custom_components.daikin_cycle_ml import native_profiles as p, native_decisions as nd
from custom_components.daikin_cycle_ml.native_provider import Blocked
from tests.test_1086_nc1_trim_shadow import prepare, blueprint, real_reload, TARGET, register  # noqa: F401
from tests.test_1086_live_provider import call
from tests.test_1086_nc4_plan import FRAME


def edit(view, name, **values):
    row = view["profiles"][name]
    own = {"follow_room_setpoint": False} if "follow_room_setpoint" in row["values"] else {}   # an own target (#1662)
    return dict(feature=name, mode="advise", revision=view["revision"], scope=row["scope"],
                values={**row["values"], **own, **values})


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_settings(hass, tmp_path, monkeypatch):
    entry, cycle, _ = await prepare(hass, tmp_path)
    try:
        view = await call(hass, entry, "read_profiles")
        assert view["revision"] == 1, view["profiles"][p.TRIM]
        assert view["profiles"][p.TRIM]["source"] == "imported"
        assert view["profiles"][p.TRIM]["effective"] == "advise"
        assert view["profiles"][p.ROOM]["effective"] == "off"
        assert len(view["profiles"]) == 9
        msg = edit(view, p.ROOM, setpoint=22)
        await call(hass, entry, "undo_profile", error="no_previous_settings", **msg)
        await call(hass, entry, "reset_profile", error="unchanged_binding", **msg)
        await call(hass, entry, "save_profile", error="invalid_preferences", **dict(msg, values={}))
        await call(hass, entry, "save_profile", error="incomplete_evidence", **edit(view, p.ROOM, setpoint=200))
        saved = await call(hass, entry, "save_profile", **msg)
        await call(hass, entry, "save_profile", error="stale_preferences", **msg)
        assert saved["profiles"][p.ROOM]["effective"] == "advise"
        assert saved["profiles"][p.ROOM]["values"]["setpoint"] == 22
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        again = await call(hass, entry, "read_profiles")
        assert again["profiles"] == saved["profiles"]
        runtime = entry.runtime_data.control.native
        with monkeypatch.context() as patch:
            patch.setattr(nd, "idle_room", lambda *_: "consider_start")
            assert (await runtime.scan())["native_advice"]["priority"] == p.ROOM
            patch.setattr(nd, "idle_room", lambda *_: "keep_native")
            assert (await runtime.scan())["native_advice"]["priority"] == "keep_native"
        assert p.ROOM in runtime.status["native_advice"]["decisions"]
        assert runtime.status["native_advice"]["room_stop"]["pauses"] == 0
        assert "bridge0" not in str(runtime.status)
        restored = await call(hass, entry, "undo_profile", **edit(again, p.ROOM))
        assert restored["profiles"][p.ROOM]["effective"] == "off"
        assert restored["revision"] == 3
        await call(hass, entry, "save_profile", **edit(restored, p.PRICE))
        assert runtime.status["native_advice"]["observations"]["matched"] == 0
        await runtime.scan()
        restored = await call(hass, entry, "read_profiles")
        assert hass.states.is_state("automation.nc1", "on")
        assert (await runtime.journal.read()).phase == "shadow"
        before = p.identity
        with monkeypatch.context() as patch:
            patch.setattr(p, "identity", lambda h, e: None if e == TARGET else before(h, e))
            changed = await call(hass, entry, "read_profiles")
            assert changed["profiles"][p.TRIM]["effective"] == "off"
            assert runtime.status["settings_status"] == "deferred"
            await call(hass, entry, "save_profile", error="binding_changed", **edit(restored, p.TRIM))
        with monkeypatch.context() as patch:
            patch.setattr(runtime, "current", lambda: False)
            await call(hass, entry, "read_profiles", error="no_verified_source")
        with monkeypatch.context() as patch:
            async def missing(cycle):
                return (), {}
            patch.setattr(runtime, "inventory", missing)
            fresh = await call(hass, entry, "read_profiles")
            assert fresh["profiles"][p.TRIM]["reason"] == "binding_changed"
            await call(hass, entry, "save_profile", error="binding_changed", **edit(fresh, p.TRIM))
            fresh = await call(hass, entry, "reset_profile", **edit(fresh, p.TRIM))
            assert fresh["profiles"][p.TRIM]["effective"] == "off"
            assert fresh["profiles"][p.TRIM]["source"] == "native"
        path = runtime.journal.path
        def corrupt():
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("UPDATE model_state SET value_json='[]' WHERE key=?", (p.KEY,))
        await hass.async_add_executor_job(corrupt)
        assert (await runtime.scan())["settings_status"] == "recovery"
        assert hass.states.is_state("automation.nc1", "on")
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


def native(name, **changes):
    source = p.Source("one", "sensor.cycle", "scope", None)
    settings = p.defaults(name, source)
    settings["mode"] = "advise"
    if name in (p.ROOM, p.TRIM):
        settings["values"]["follow_room_setpoint"] = False      # these tests use an own target
    settings["values"].update(changes)
    return p.materialize(name, source, settings)


def decide(*items, frame=FRAME, now=0, **changes):
    from custom_components.daikin_cycle_ml.engine.native_heat_plan import room_advice
    args = dict(blocked=frozenset(), advice={"room": room_advice(frame, items, now)}, auto={},
                day={}, water={}, hybrid={}, curve=(), joint_reason="joint_model_unverified")
    return nd.review(frame, now, items, **(args | changes))


def test_all_families():
    items = tuple(native(k) for k in p.CATALOG)
    result = decide(*items)
    assert result["decisions"][p.ROOM] == "conflicting_controllers"
    assert result["decisions"][p.CURVE] == "curve_unverified"
    assert result["decisions"][p.GUARD] == "learning_clear"
    assert result["decisions"][p.HOT] == "no_opportunity"
    assert decide(*items, frame=replace(FRAME, learning=True))["decisions"][p.GUARD] == "pause_dependents"
    for kw, reason in (({"defrost": True}, "defrost"), ({"manual": True}, "protected_or_stale")):
        assert set(decide(*items, frame=replace(FRAME, **kw))["decisions"].values()) == {reason}
    assert decide(*items, blocked={items[0].instance})["decisions"][p.TRIM] == "existing_owner"
    curve = native(p.CURVE)
    assert decide(curve, curve=(-10, 15, 35, 25))["decisions"][p.CURVE] == "matches"
    assert decide(curve, curve=(-10, 15, 36, 25))["curve_differences"] == ["low_amb_lwt"]
    assert decide(native(p.ROOM, setpoint=20))["priority"] == p.ROOM
    assert decide(native(p.MILD, target_temp=20))["priority"] == p.MILD
    assert decide(native(p.MILD, house_settings=True))["decisions"][p.MILD] == "settings_unresolved"
    assert decide(native(p.TRIM, target_temp=22))["decisions"][p.TRIM] == "room_cold"
    assert decide(native(p.TRIM, follow_room_setpoint=True))["decisions"][p.TRIM] == "settings_unresolved"
    assert decide(native(p.TRIM), native(p.ROOM))["decisions"][p.TRIM] == "inside_deadband"
    assert decide(native(p.TRIM), hybrid=dict(eta_source="measured", cheaper="heat_pump"))["lower_cost_source"] == "heat_pump"
    assert "lower_cost_source" not in decide(curve, hybrid=dict(eta_source="assumed", cheaper="boiler"))
    assert decide(native(p.PRICE), native(p.SUN), advice={p.PRICE: 1, p.SUN: 2})["comparison"] == 2
    assert decide(native(p.PRICE), advice={p.PRICE: 1})["priority"] == p.PRICE


def test_tank_priority():
    hot, extra = native(p.HOT), native(p.HOT, strategy="extra")
    enough = {"status": "enough", "tank_c": 48}
    def review(item=hot, **kw):
        return decide(item, native(p.PRICE), **({"water": enough, "advice": {p.PRICE: 2}} | kw))["decisions"][p.HOT]
    assert review(joint_reason="disinfection_not_cleared") == "tank_or_schedule_guard"
    assert review(auto={"dhw_move": {"want": "restore"}}) == "restore_with_original_owner"
    assert review(water={"status": "low"}) == "preserve_reserve"
    assert review(water={"status": "low"}, joint_reason="draw_profile_unverified") == "preserve_reserve"      # #1610
    assert review(joint_reason="draw_profile_unverified") == "tank_or_schedule_guard"
    assert review(auto={"dhw_move": {"want": "move"}}) == "review_schedule_move"
    assert review(extra, auto={"dhw_boost": {"want": True, "target_c": 53}}) == "review_boost"
    assert review(extra, auto={"dhw_boost": {"want": True, "target_c": 56}}) == "keep_schedule"


def test_forecast_selection_and_holdout():
    heat = native(p.PRICE)
    model = dict(starts=[0, 900], ends=[900, 4500], heat_kw=[2, 0], room_low_c=[20, 20],
                 room_high_c=[21, 21], modeled_saving=.2, reference_feasible=True, model="measured_heat_arrival")
    def check(**changes):
        return decide(heat, day={"now": 0, "delayed_heat_advice": model | changes}, advice={p.PRICE: 2})
    for changes in (dict(starts=[0]), dict(starts=[0, 901]), dict(room_high_c=[21, 25]), dict(heat_kw=[-1, 0]),
                    dict(reference_feasible=False), dict(modeled_saving=float("nan"))):
        assert check(**changes)["decisions"][p.PRICE] == "forecast_outside_limits"
    interval = check()["forecast"]
    assert interval["through"] == 900
    first = nd.match_interval({}, "a", 0, 0, 21, interval, True)
    assert nd.match_interval(first, "a", 200, 200, 21, dict(interval, low_c=19), True) == first
    assert nd.match_interval(first, "a", 901, 898, 21, None, True) == first
    good = nd.match_interval(first, "a", 901, 900, 20.25, None, True)
    assert good["matched"] == good["inside"] == 1 and good["absolute_error"] == .25
    assert nd.match_interval(good, "a", 902, 902, 20, None, True) == good
    assert nd.match_interval(first, "a", 950, 940, 24, None, True)["inside"] == 0
    assert nd.match_interval(first, "a", 1021, 1020, 21, None, True)["missed"] == 1
    assert nd.match_interval(first, "a", 500, 500, 21, None, False)["missed"] == 1
    assert nd.match_interval(first, "b", 901, 901, 21, None, True)["matched"] == 0


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_curve_and_changed_references(hass, tmp_path):
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from homeassistant.core import State
    import time

    entry, cycle, _ = await prepare(hass, tmp_path)
    try:
        runtime = entry.runtime_data.control.native
        items, sources = await runtime.inventory(cycle)
        disabled = replace(items[0], enabled=False)
        found = p.sources(hass, runtime.journal, cycle, (disabled,), sources)
        assert p.present(found, {"revision": 0, "profiles": {}})[0]["profiles"][p.TRIM]["reason"] == "original_disabled"
        assert not p.identity(hass, "sensor.missing")
        auto = items[0].instance
        assert p.sources(hass, runtime.journal, cycle, (), sources)[p.TRIM].reason == "ambiguous_or_unverified"
        assert p.sources(hass, runtime.journal, cycle, items, {
            **sources, "automation.any": dict(blueprint="other", targets={TARGET})
        })[p.TRIM].reason == "shared_target"
        unbound = {auto: dict(sources[auto], target=None)}
        assert not p.sources(hass, runtime.journal, cycle, items, unbound)[p.TRIM].reason
        target = er.async_get(hass).async_get(TARGET)
        mqtt = hass.config_entries.async_get_entry(target.config_entry_id)
        device = dr.async_get(hass).async_get(target.device_id)
        ids = tuple(f"number.field_{i}" for i in range(4))
        for entity, value in zip(ids, (-10, 15, 35, 25), strict=True):
            register(hass, mqtt, device, entity)
            hass.states.async_set(entity, str(value), {"unit_of_measurement": "°C"})
        bridge = {f"curve_1_0{i}": name for i, name in enumerate(ids)}
        def sensor(offset):
            return State(cycle.entity_id, "idle", {"controls": {"p1p2": dict(bridge, lwt_offset=offset)}})
        current = sensor(TARGET)
        now = time.time()
        assert p.curve_values(hass, current, {}, now) == (-10, 15, 35, 25)
        assert p.curve_values(hass, current, {"other": sensor(TARGET)}, now) == ()
        assert p.curve_values(hass, current, {}, now+121) == ()
        assert p.curve_values(hass, sensor("number.other"), {}, now) == ()
        assert decide(native(p.PRICE))["decisions"][p.PRICE] == "no_opportunity"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


def test_idle_dwell():
    from types import SimpleNamespace
    snap = SimpleNamespace(last_record={"end_ts": 100, "mode": "heating"}, last_sample_ts=2800,
                           last_success_ts=2800, state="idle")
    room = native(p.ROOM)
    frame = replace(FRAME, room_c=20, running=False, observed=2800, protections_clear=False)
    def advice(live=frame):
        return nd.idle_room(live, 2800, (room,), {"mode":"heating"}, snap, False)
    assert advice() == "consider_start"
    snap.last_record["end_ts"] = 101
    assert advice() == "keep_native"
    assert advice(replace(frame, manual=True)) is None
    snap.last_record.clear()
    assert advice() is None


def test_saved_source_guard():
    import json
    item = native(p.CURVE)
    use = {"path": "daikin_cycle_ml/p1p2_curve_sync.yaml",
           "input": {k: v for k, v in item.inputs if k in item.explicit}}
    cfg = {"script": {"curve": {"use_blueprint": use}}}
    assert json.loads(p.saved_config(cfg, item, "curve")) == cfg["script"]["curve"]
    assert not p.saved_config(cfg, item, "wrong")
    use["input"]["high_amb"] = 20
    assert not p.saved_config(cfg, item, "curve")


@pytest.mark.usefixtures("real_reload")
async def test_no_blueprints_isolated_entries(hass, tmp_path):
    """Start from the recorded telemetry sources without any legacy automation."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from tests.test_1086_nc_backend_entries import setup_source, SOURCES, P12, V2, V1
    from homeassistant.const import EVENT_CALL_SERVICE
    from homeassistant.core import callback

    hass.config.config_dir = str(tmp_path)
    (tmp_path / ".storage").mkdir(exist_ok=True)
    mqtt = MockConfigEntry(domain="mqtt")
    mqtt.add_to_hass(hass)
    entries = {}
    writes = []

    @callback
    def track(event):
        if event.data.get("domain") in ("climate", "number", "automation", "switch", "water_heater"):
            writes.append(event.data)

    unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, track)
    try:
        for key in (V1, V2, P12):
            device = dr.async_get(hass).async_get_or_create(config_entry_id=mqtt.entry_id, identifiers={("mqtt", key)})
            entries[key] = await setup_source(hass, key, mqtt, device)
        for key, entry in entries.items():
            view = await call(hass, entry, "read_profiles")
            assert view["revision"] == 0
            assert all(row["effective"] == "off" for row in view["profiles"].values())
        v2 = entries[V2]
        current = await call(hass, v2, "read_profiles")
        for name in p.CATALOG:
            current = await call(hass, v2, "save_profile", **edit(current, name))
            # This model cannot use the curve or quiet settings of the bridge (#1561).
            off = name in (p.CURVE, p.SCHEDULE)
            assert current["profiles"][name]["effective"] == ("off" if off else "advise")
            assert current["profiles"][name].get("unsuitable") == ("model_unconfirmed" if off else None)
        assert set(current["review"]["coordination"]["decisions"]) == set(p.CATALOG) - {p.CURVE, p.SCHEDULE}
        for key in (V1, P12):
            assert (await call(hass, entries[key], "read_profiles"))["revision"] == 0
        assert await hass.config_entries.async_reload(v2.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert (await call(hass, v2, "read_profiles"))["profiles"] == current["profiles"]
        er.async_get(hass).async_update_entity(SOURCES[V2], new_unique_id="replacement")
        changed = await call(hass, v2, "read_profiles")
        assert all(row["reason"] == "binding_changed" for row in changed["profiles"].values())
        assert not writes
    finally:
        unsubscribe()
        for entry in entries.values():
            await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_bound_budget_and_room(hass, tmp_path):
    from tests.test_1086_nc1_trim_shadow import BUDGET
    from homeassistant.core import State
    entry, cycle, _ = await prepare(hass, tmp_path, write_budget_entity=BUDGET)
    try:
        assert (await call(hass, entry, "read_profiles"))["profiles"][p.TRIM]["source"] == "imported"
        from homeassistant.helpers import entity_registry as er
        room = er.async_get(hass).async_get_or_create("sensor", "mqtt", "actual_room_sensor",
            config_entry=hass.config_entries.async_get_entry(er.async_get(hass).async_get(TARGET).config_entry_id))
        entry.runtime_data.indoor_temp_entity = room.entity_id
        assert p.references(hass, entry, cycle)["room_sensor"] == room.entity_id
        other = State(cycle.entity_id, "idle", {"controls": {"p1p2": {"write_budget":BUDGET}}})
        assert "write_budget_entity" not in p.references(hass, entry, other)
    finally:
        await hass.config_entries.async_unload(entry.entry_id)


@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_learning_guard_advice_saved_and_published(hass, tmp_path):
    entry, _, _ = await prepare(hass, tmp_path)
    try:
        view = await call(hass, entry, "read_profiles")
        assert view["profiles"][p.GUARD]["mode"] == "off"
        saved = await call(hass, entry, "save_profile", **edit(view, p.GUARD))
        assert saved["profiles"][p.GUARD]["mode"] == "advise"
        await hass.async_block_till_done(wait_background_tasks=True)
        runtime = entry.runtime_data.control.native
        assert runtime.status["requested_modes"][p.GUARD] == "advise"
        assert runtime.status["function_modes"][p.GUARD] == "advise"
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert (await call(hass, entry, "read_profiles"))["profiles"][p.GUARD]["mode"] == "advise"
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
