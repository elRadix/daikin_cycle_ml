"""Upgrade of an existing install: an imported blueprint hands over to native control.

The original Solar boost automation runs in Act on the registered integration.
Native control takes over only after a verified switch-off, never writes while
the original is on, keeps the imported settings and finishes a return that was
interrupted by a restart.
"""
import time
from types import SimpleNamespace as NS

import pytest
import yaml
from freezegun.api import real_monotonic
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.daikin_cycle_ml.native_profiles import SUN
from tests import test_574_blueprints as blueprint
from tests.test_1086_device_reports import wire
from tests.test_1086_live_provider import call, pilot, real_reload  # noqa:F401

PATH = "daikin_cycle_ml/solar_boost.yaml"
AUTO = "automation.solar_original"
TARGET = "number.hp_leaving_water_offset"
INITIAL, DESIRED = [0], [2]


async def upgrade(hass, tmp_path, monkeypatch, freezer, user):
    monkeypatch.setattr(hass.loop, "time", real_monotonic)
    entry, runtime, sensor, _, _, _ = await pilot(hass, tmp_path, monkeypatch, freezer, "onecta", "act",
                                                  standalone=True)
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    origin = registry.async_get(sensor)
    bridge = hass.config_entries.async_get_entry(origin.config_entry_id)
    now = time.time()
    t = NS(entry=entry, runtime=runtime, coordinator=coordinator, sequence=0, writes=[])
    data = dict(entry.data)
    data.pop("p1p2_map")
    hass.config_entries.async_update_entry(entry, data=data)
    # Start from what the integration itself publishes for this Onecta install.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = entry.runtime_data
    t.runtime = runtime = coordinator.control.native

    def configure(coordinator):
        # The house model and room sensor this install had before and after a restart.
        coordinator._heat_loss = {"published": True}
        coordinator.indoor_temp_entity = "sensor.indoor"
        coordinator.backtest = {"history_days": 15, "blueprints": {SUN: {"days": 15}}}
        coordinator.solar_plan = {"learning": {"skill": .8}}
        coordinator.energy_setup = {"lines": {"solar": {"forecast_entries": ["pv"]}, "import_price": {"status": "found"}}}
        coordinator.day_plan = {"now": time.time(), "house": {"ok": True, "cop": "measured"}, "price_kind": "dynamic"}
    configure(coordinator)
    t.configure = configure
    # The Onecta offset the integration detects itself, with its independent feedback.
    target = TARGET
    feedback = registry.async_get_or_create("sensor", bridge.domain, registry.async_get(target).unique_id+"_feedback",
                                            suggested_object_id="offset_feedback", device_id=origin.device_id,
                                            config_entry=bridge).entity_id
    cycle = hass.states.get(registry.async_get_entity_id("sensor", "daikin_cycle_ml",
                                                         f"daikin_cycle_ml_{entry.entry_id}_cycle_state"))
    auto = dict(cycle.attributes["automation"], mode="heating", heating=True, lw_setpoint_c=35, room_c=20, outdoor_c=12, running=True, run_min=90, defrost=False,
                curve_learning=False, safe_to_adjust=True,
                price_shift={"want": "preheat", "window": {"start": now-50, "end": now+500}},
                solar_boost={"want": True, "boost": dict(start=now-20, end=now+7200, extra_k=.6, heat_kwh=6,
                                                         boost_kwh=1.5, window_spare_kwh=4.2)})

    def publish(values):
        data = t.entry.runtime_data.data
        data.last_sample_ts = data.last_success_ts = time.time()
        hass.states.async_set(target, str(values[0]), {"min": -10, "max": 10}, force_update=True)
        hass.states.async_set(feedback, str(values[0]), {"unit_of_measurement": "K"}, force_update=True)
        live = hass.states.get(cycle.entity_id)
        hass.states.async_set(cycle.entity_id, live.state, dict(live.attributes, automation=dict(auto)))
    publish(INITIAL)
    await hass.async_block_till_done(wait_background_tasks=True)
    # Seeding the actuator is not a manual change (as in pilot()).
    runtime.tracker.state["changes"] = []
    # The installation before the upgrade: the repository blueprint, in Act.
    t.inputs = {"dcm_sensor": cycle.entity_id, "run_mode": "act", "control_entity": TARGET,
                "offset_up_k": 2, "max_room_c": 22.0, "notify_changes": False}
    row = {"id": "solar_original", "alias": "Solar original", "use_blueprint": {"path": PATH, "input": t.inputs}}
    artifact = (blueprint.BP_ROOT / "automation" / PATH).read_bytes()

    def install():
        dest = tmp_path / "blueprints" / "automation" / PATH
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(artifact)
        (tmp_path / "configuration.yaml").write_text(yaml.safe_dump({"automation": [row]}))
    await hass.async_add_executor_job(install)
    assert await async_setup_component(hass, "automation", {"automation": [row]})
    await hass.async_block_till_done(wait_background_tasks=True)

    @callback
    def track(event):
        # Every write to the actuator, with the state of the original at that moment.
        data = event.data
        if data["domain"] in ("number", "automation"):
            t.writes.append((data["domain"]+"."+data["service"], hass.states.get(AUTO).state))
    t.unsubscribe = hass.bus.async_listen(EVENT_CALL_SERVICE, track)

    async def command(action, **kw):
        return await call(hass, entry, action, user=user, **kw)

    async def scan():
        # After a restart t.runtime is the new load generation.
        t.runtime.schedule()
        await hass.async_block_till_done(wait_background_tasks=True)
        return t.runtime.status["functions"][SUN]

    t.command, t.scan, t.publish = command, scan, publish
    return t


async def connect(hass, tmp_path, freezer, t):
    s = await wire(hass, tmp_path, NS(), SUN, t.entry.entry_id)
    s.pin.update(expires=time.time()+3600)
    s.save()

    async def report(values, rollback=False, permitted=True):
        t.sequence += 1
        freezer.tick(2)
        t.publish(values)
        await hass.async_block_till_done(wait_background_tasks=True)
        await s.call(dict(channel=await s.call(), sequence=t.sequence, measured=time.time(), cached=False,
                          rows=[["K", v] for v in values], exclusive=True, permitted=permitted, reserve=100,
                          disinfection_clear=True, settled=False, release=False, rollback=rollback,
                          curve_request="request", last_sync=time.time()-864000))
        return await t.scan()
    t.report, t.field = report, s


# Two full entry reloads under freezegun take ~45 s locally (not a shutdown delay).
@pytest.mark.timeout(600)
@blueprint.HASS
@pytest.mark.usefixtures("real_reload")
async def test_upgrade_takeover_and_restart(hass, tmp_path, monkeypatch, freezer, hass_admin_user):
    t = await upgrade(hass, tmp_path, monkeypatch, freezer, hass_admin_user.id)
    try:
        # The imported profile keeps the original's settings; nothing changes before reports.
        row = (await t.command("read_profiles"))["profiles"][SUN]
        assert row["source"] == "imported" and not row["reason"]
        assert row["values"]["offset_up_k"] == 2 and row["values"]["max_room_c"] == 22.0
        assert await t.scan() == "qualification_required" and not t.writes
        now = time.time()
        # Production keeps the completed advice period of the original (#653 gate).
        t.runtime.tracker.state.setdefault("advise", {})[AUTO] = {
            "blueprint": SUN, "since": now-20*86400, "seen": now, "done": now-5*86400}
        await connect(hass, tmp_path, freezer, t)
        assert await t.report(INITIAL) == "fresh_reports_required" and not t.writes
        # The original is switched off and confirmed before native control writes.
        assert await t.report(INITIAL) == "native"
        assert await t.report(INITIAL) == "waiting_readback"
        assert t.runtime.status["migration_phases"][SUN] == "readback_pending"
        assert SUN not in t.runtime.status["requested_modes"]
        # One writer: the original is off before the first native write.
        assert t.writes == [("automation.turn_off", "on"), ("number.set_value", "off")]
        await t.report(DESIRED)
        assert await t.scan() == "holding"
        # A signed rollback starts the return; HA restarts before its readback.
        await t.report(DESIRED, rollback=True, permitted=False)
        assert t.writes[-1] == ("number.set_value", "off") and len(t.writes) == 3
        assert t.runtime.status["migration_phases"][SUN] == "readback_pending"
        assert await hass.config_entries.async_reload(t.entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        t.runtime = t.entry.runtime_data.control.native
        t.configure(t.entry.runtime_data)
        # The reloaded integration republishes its cycle sensor; restore the test's mapping.
        t.publish(DESIRED)
        # The journal still owns the return after the restart: no second write, no re-enable.
        assert await t.scan() in ("waiting_readback", "qualification_required", "fresh_reports_required")
        assert t.runtime.status["migration_phases"][SUN] == "readback_pending"
        assert hass.states.get(AUTO).state == "off" and len(t.writes) == 3
        await connect(hass, tmp_path, freezer, t)
        for _ in range(4):
            await t.report(INITIAL, rollback=True, permitted=False)
        # The original runs again only after the verified return, with its settings intact.
        assert t.writes[3:] == [("automation.turn_on", "off")], t.writes
        assert hass.states.get(AUTO).state == "on"
        assert t.runtime.status["migration_phases"][SUN] == "restored"
        from custom_components.daikin_cycle_ml.loaded_blueprint import original_inputs
        assert original_inputs(hass.data["automation"].get_entity(AUTO), PATH) == t.inputs
        assert (await t.command("read_profiles"))["profiles"][SUN]["values"] == row["values"]
    finally:
        t.unsubscribe()
        await hass.config_entries.async_unload(t.entry.entry_id)
